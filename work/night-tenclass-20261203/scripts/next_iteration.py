"""Review hard training labels and compare targeted correction models."""
import argparse
from collections import Counter
import json
from pathlib import Path
import random

from PIL import Image, ImageDraw, ImageFont, ImageOps
import torch
from torch.nn.functional import normalize, one_hot

from experiment import (AUDIT_CODES, HERE, INDEX, NAMES, ROOT, RUN, audited, code_overrides,
                        load_inputs, objective, select_teacher, teacher_candidates, train_head, write)
from album import read_manifest


OUT = RUN/'targeted-review-v2'
TEACHER = '视觉加OCR-2.5-1.7'
FORMER = '融合/小网络-双编码器/0.25'
CLASS_PLAN = {'G':16,'O':12,'E':12,'A':8}


def audited_labels(document):
    return {int(key): INDEX[AUDIT_CODES[value]] for key,value in document.items() if value != '?'}


def panels(samples, ids, kind):
    font = ImageFont.truetype('C:/Windows/Fonts/consola.ttf',23)
    for start in range(0,len(ids),12):
        panel = Image.new('RGB',(1440,1152),'#eeeef4')
        painter = ImageDraw.Draw(panel)
        for n,index in enumerate(ids[start:start+12]):
            x,y=(n%4)*360,(n//4)*384
            with Image.open(samples[index]['row']['path']) as original:
                original.draft('RGB',(720,720))
                image=ImageOps.exif_transpose(original).convert('RGB')
                if image.height>image.width*3.0:
                    image=image.crop((0,0,image.width,round(image.width*2.7)))
                image.thumbnail((348,352))
            panel.paste(image,(x+(360-image.width)//2,y+30))
            painter.text((x+12,y+4),str(index),font=font,fill='#183048')
        panel.save(OUT/f'{kind}-{start//12+1:02d}.jpg',quality=92)


def prepare():
    OUT.mkdir(exist_ok=True)
    _,samples,features,slices,ocr,_ = load_inputs('ocr')
    predictions=torch.load(RUN/'ocr/predictions.pt',map_location='cpu',weights_only=True)
    baseline=predictions['probabilities'][TEACHER]
    student=predictions['probabilities'][FORMER]
    fit=predictions['indices']
    train=[]; groups=set()
    for code,count in CLASS_PLAN.items():
        label=INDEX[AUDIT_CODES[code]]
        best,indices=baseline.topk(3,dim=1)
        candidate=[i for i in fit if label in indices[i].tolist() and samples[i]['row']['label_review']!='confirmed']
        def priority(i):
            top=int(indices[i,0])
            alternatives=baseline[i,label]+student[i,label]
            if top==label:
                return 2*(1-float(best[i,0]-best[i,1]))+float(alternatives)
            return 3*float(alternatives)
        for i in sorted(candidate,key=priority,reverse=True):
            group=samples[i]['group']
            if group not in groups:
                train.append(i); groups.add(group);count-=1
            if count==0:
                break
    old_plan=json.loads((RUN/'audit_plan.json').read_text(encoding='utf8'))
    prior_groups={samples[i]['group'] for i in old_plan['test']}
    older=read_manifest(ROOT/'app/private/ai-pilot-20261202/split.csv')
    older_hashes={row['sha256'] for row in older if row['split']=='train'}
    older_groups={s['group'] for s in samples if s['row']['sha256'] in older_hashes}
    test=[]; known=set()
    for s in samples:
        g=s['group']
        if s['split']=='test' and s['eligible_eval'] and g not in prior_groups|older_groups|known:
            test.append(s['id']);known.add(g)
    rng=random.Random('keeporclear-targeted-review-v2-20261203')
    rng.shuffle(test);rng.shuffle(train)
    test=test[:48]
    write(OUT/'panel_plan.json',{'train':train,'test':test})
    panels(samples,train,'train')
    panels(samples,test,'test')
    print('Review size',len(train),len(test),flush=True)


def local_delta(representations, old_targets, reviewed):
    anchor=list(reviewed)
    pos=torch.tensor(list(reviewed.values()))
    old=old_targets[anchor]
    vectors=.65*(representations['sig_average']@representations['sig_average'][anchor].T)+.35*(
        representations['imagenet']@representations['imagenet'][anchor].T)
    proximity=((vectors-.57)/.29).clamp(0,1).square()
    transfer=(one_hot(pos,len(NAMES))-one_hot(old,len(NAMES))).float()
    return (proximity@transfer)/proximity.sum(1,keepdim=True).clamp_min(1)


def iterate():
    _,samples,features,slices,ocr,audit=load_inputs('ocr')
    plan=json.loads((OUT/'panel_plan.json').read_text(encoding='utf8'))
    review=json.loads((HERE/'targeted_labels.json').read_text(encoding='utf8'))
    for part in plan:
        assert set(map(int,review[part]))==set(plan[part]),part
    train=audited_labels(review['train'])
    previous=torch.load(RUN/'ocr/predictions.pt',map_location='cpu',weights_only=True)
    fit=previous['indices']
    original=previous['targets']
    revised=original.clone()
    for i,label in train.items():
        assert i in fit
        revised[i]=label
    eligible=[i for i in fit if review['train'].get(str(i))!='?']
    changed={i:label for i,label in train.items() if label!=int(original[i])}
    bases,evidence=teacher_candidates(samples,features,slices,ocr)
    former=previous['probabilities'][FORMER]
    teacher=previous['probabilities'][TEACHER]
    variants={'OCR 初标':teacher,'上轮融合':former}
    meta={}
    # The residual corrects local systematic errors using only the reviewed training images.
    correction=local_delta(features,original,train)
    for weight in (1.0,2.0,3.0):
        name=f'邻域纠错 {weight:g}'
        variants[name]=(.85*code_overrides(bases[TEACHER]+weight*correction,features['barcodes'])).softmax(1)
        meta[name]={'kind':'residual','weight':weight}
    # Same architecture and seed as the previous winning fusion; a linear head is a second control.
    for mode,labels,indices in [('原始训练标签',original,fit),('复核训练标签',revised,eligible)]:
        for width,seed,dropout,rate,keys in [
            (0,3,0,.0015,['sig_whole','sig_average','imagenet']),
            (128,4,.13,.001,['sig_whole','sig_average','imagenet']),
        ]:
            cfg={'name':mode,'features':keys,'width':width,'dropout':dropout,'lr':rate,'seed':seed}
            checkpoint,scores,history=train_head(cfg,features,evidence,samples,labels,indices,audit['val'],'cuda')
            key=f'{mode} / {width}'
            filename=f'head-{mode}-{width}.pt'
            torch.save(checkpoint,OUT/filename)
            variants[key]=scores
            meta[key]={'kind':'head','checkpoint':filename,'epoch':checkpoint['epoch'],'curve':history}
            for weight in (.25,.5):
                combo=f'{key} / {weight:g}'
                variants[combo]=code_overrides(teacher*(1-weight)+scores*weight,features['barcodes'],floor=1)
                meta[combo]={'kind':'blend','model':key,'weight':weight}
    val={name:audited(scores.argmax(1),audit['val']) for name,scores in variants.items()}
    baseline='OCR 初标'
    candidates=[k for k in variants if k.startswith(('邻域','复核训练标签'))]
    best=max(candidates,key=lambda k:objective(val[k]))
    decision={'best_revised':best,'previous':baseline,
              'validation_leader':max([baseline,'上轮融合',best],key=lambda k:objective(val[k])),
              'selection_metric':'0.55*accuracy+0.45*macro_f1','validation':val,
              'changes':{i:[NAMES[int(original[i])],NAMES[label]] for i,label in changed.items()},
              'supplied_train':len(plan['train']),'reviewed_train':len(train),'excluded_train':len(fit)-len(eligible),
              'review_class_counts':dict(Counter(NAMES[y] for y in train.values())),
              'baseline_class_counts':dict(Counter(NAMES[int(original[i])] for i in fit)),
              'revised_class_counts':dict(Counter(NAMES[int(revised[i])] for i in eligible)),
              'configurations':meta}
    write(OUT/'selection.json',decision)
    torch.save({'scores':variants,'correction':correction,'labels':revised},OUT/'predictions.pt')
    write(OUT/'review.json',review)
    test=audited_labels(review['test'])
    summary={}
    for key in dict.fromkeys([baseline,'上轮融合',best,'邻域纠错 2','复核训练标签 / 128 / 0.25','原始训练标签 / 128 / 0.25']):
        predictions=variants[key].argmax(1)
        reference=teacher.argmax(1)
        out=audited(predictions,test)
        out['fixed']=sum(int(reference[i])!=y and int(predictions[i])==y for i,y in test.items())
        out['regressed']=sum(int(reference[i])==y and int(predictions[i])!=y for i,y in test.items())
        summary[key]=out
    write(OUT/'evaluation.json',{'n_sampled':len(plan['test']),'test':summary})
    for name,r in summary.items():
        print(name,'val',val[name]['correct'],round(val[name]['macro_f1'],3),
              'test',r['correct'],r['n'],round(r['macro_f1'],3),'change',r['fixed'],r['regressed'],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('stage',choices=['prepare','train'])
    if parser.parse_args().stage=='prepare':
        prepare()
    else:
        iterate()
