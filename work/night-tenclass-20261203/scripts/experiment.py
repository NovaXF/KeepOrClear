"""Ten-class local teacher/student experiments with a frozen visual audit."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import sys

import torch
from torch import nn

from prepare import APP, ROOT, RUN, write
from album import ANNOTATION_TAGS, LABELS, annotation_category, model_version


NAMES = list(ANNOTATION_TAGS)
INDEX = {name:i for i,name in enumerate(NAMES)}
AUDIT_CODES = dict(zip('SECOQGB TAL'.replace(' ', ''),NAMES))
LOSS = nn.CrossEntropyLoss()
SEED = 617410
HERE = Path(__file__).resolve().parent


def load_inputs(mode):
    frozen=json.loads((RUN/'frozen.json').read_text(encoding='utf8'))
    samples=frozen['samples']
    parts=[torch.load(path,map_location='cpu',weights_only=True) for path in sorted((RUN/'feature-chunks').glob('*.pt'))]
    if not parts or sum(len(bundle['valid']) for bundle in parts)!=len(samples):
        raise ValueError('视觉特征还没收齐')
    features={key:(torch.cat([p[key] for p in parts]) if isinstance(parts[0][key],torch.Tensor)
                   else [value for p in parts for value in p[key]]) for key in parts[0]}
    slices={key:slice(*value) for key,value in json.loads((RUN/'prompts.json').read_text(encoding='utf8')).items()}
    ocr=json.loads((RUN/'ocr.json').read_text(encoding='utf8')) if mode=='ocr' else {}
    audit=json.loads((HERE/'visual_audit.json').read_text(encoding='utf8'))
    audit={split:{int(key):INDEX[AUDIT_CODES[label]] for key,label in rows.items() if label != '?'} for split,rows in audit.items()}
    return frozen,samples,features,slices,ocr,audit


def metrics(predictions, ids, targets):
    preds=[int(predictions[i]) for i in ids]
    support=Counter(targets)
    guessed=Counter(preds)
    hits=Counter(y for y,p in zip(targets,preds) if p==y)
    per_class={NAMES[k]:{'support':support[k],'correct':hits[k],'predicted':guessed[k],
                         'f1': (2*hits[k]/(support[k]+guessed[k]) if support[k]+guessed[k] else 0)}
               for k in range(len(NAMES))}
    return {'n':len(ids),'correct':sum(hits.values()),'accuracy':sum(hits.values())/max(1,len(ids)),
            'macro_f1':sum(per_class[NAMES[k]]['f1'] for k in support)/max(1,len(support)),
            'per_class':per_class}


def audited(pred, references):
    return metrics(pred,list(references),list(references.values()))


def objective(result):
    return .55*result['accuracy']+.45*result['macro_f1']


def visual_and_legacy(features,slices):
    both=.72*features['text_whole']+.28*features['text_peak']
    visual=torch.stack([both[:,slices[name]].amax(1) for name in NAMES],dim=1)
    legacy=torch.zeros_like(visual)
    for source,label in enumerate(LABELS):
        legacy[:,INDEX[annotation_category(label)]]+=features['legacy'][:,source]
    return visual,legacy


def ocr_vector(facts):
    out=torch.zeros(len(NAMES))
    counts=facts.get('counts',{})
    scale={'学习与笔记':1.35,'订单与交易':1.4,'应用界面':1.35,'聊天记录':.75,
           '文字与资讯':.55,'游戏与娱乐':.75,'电子与电路':.50,'二维码与条形码':.9}
    for category, value in scale.items():
        out[INDEX[category]]=value*min(counts.get(category,0),3)
    if facts.get('green',0)>=5 and facts.get('green_blocks',0)>=4 and facts.get('left',0)>=4 and facts.get('right',0)>=2:
        out[INDEX['聊天记录']]+=2.65
    if facts.get('left',0)+facts.get('right',0)>=13 and facts.get('left',0)>=4 and facts.get('right',0)>=3:
        out[INDEX['聊天记录']]+=.55
    if facts.get('dense',0)>=9 and facts.get('right',0)<=3:
        out[INDEX['文字与资讯']]+=1.25
    if counts.get('订单与交易',0)>=2 or counts.get('学习与笔记',0)>=2:
        out[INDEX['电子与电路']]*=.2
        out[INDEX['聊天记录']]*=.3
    return out


def code_overrides(values, codes, floor=6.5):
    fixed=values.clone()
    for i,code in enumerate(codes):
        if code:
            fixed[i,INDEX['二维码与条形码']]=fixed[i].max()+floor
    return fixed


def teacher_candidates(samples,features,slices,ocr):
    visual,legacy=visual_and_legacy(features,slices)
    context=torch.zeros_like(visual)
    camera=torch.tensor(['/Camera' in s['row']['source_album'] for s in samples])
    context[camera,INDEX['生活与其他']]+=.95
    context[camera,INDEX['聊天记录']]-=.75
    context[camera,INDEX['文字与资讯']]-=.30
    evidence=torch.stack([ocr_vector(ocr.get(str(s['id']),{})) for s in samples])
    outputs={'旧ResNet18':legacy.clamp_min(1e-8).log(), 'SigLIP原始':visual}
    for multiplier in (0,1.25,2.5):
        base=visual+multiplier*legacy+context
        outputs[f'视觉初标-{multiplier:g}']=code_overrides(base,features['barcodes'])
        if ocr:
            for weight in (.8,1.2,1.7):
                outputs[f'视觉加OCR-{multiplier:g}-{weight:g}']=code_overrides(base+weight*evidence,features['barcodes'])
    return outputs,evidence


def select_teacher(samples,features,slices,ocr,audit_val):
    candidates,evidence=teacher_candidates(samples,features,slices,ocr)
    scores={key:audited(value.argmax(1),audit_val) for key,value in candidates.items()}
    eligible=[key for key in scores if key.startswith(('视觉初标','视觉加OCR'))]
    name=max(eligible,key=lambda key:objective(scores[key]))
    teacher=candidates[name];raw_labels=teacher.argmax(1);labels=raw_labels.clone()
    for i,sample in enumerate(samples):
        row=sample['row'];label=annotation_category(row['label'])
        if label in INDEX and (row['label_review']=='confirmed' or row['label_source']=='ai_visual_checked'):
            labels[i]=INDEX[label]
    return name,teacher,labels,candidates,scores,evidence


def build_head(input_dim, width, dropout):
    return (nn.Sequential(nn.Linear(input_dim,width),nn.LayerNorm(width),nn.GELU(),nn.Dropout(dropout),nn.Linear(width,len(NAMES)))
            if width else nn.Linear(input_dim,len(NAMES)))


def feature_matrix(keys,features,evidence,samples):
    columns=[]
    for key in keys:
        if key=='ocr':
            columns.append(evidence)
        elif key=='camera':
            columns.append(torch.tensor([['/Camera' in s['row']['source_album']] for s in samples],dtype=torch.float32))
        else:
            columns.append(features[key])
    return torch.cat(columns,dim=1)


def train_head(config,features,evidence,samples,labels,fit,audit_val,device):
    torch.manual_seed(SEED+config['seed']); random.seed(SEED+config['seed'])
    x=feature_matrix(config['features'],features,evidence,samples)
    indices=torch.tensor(fit,device=device)
    mean=x[fit].mean(0); std=x[fit].std(0,unbiased=False).clamp_min(.012)
    x=((x-mean)/std).to(device)
    y=labels.to(device)
    model=build_head(x.shape[1],config['width'],config['dropout']).to(device)
    optimizer=torch.optim.AdamW(model.parameters(), lr=config['lr'], weight_decay=.04)
    checkpoint=None; champion=-1; patience=0; history=[]
    for epoch in range(1,46):
        model.train()
        shuffle=indices[torch.randperm(len(indices),device=device)]
        for batch in shuffle.split(96):
            optimizer.zero_grad(set_to_none=True)
            loss=LOSS(model(x[batch]),y[batch])
            loss.backward();optimizer.step()
        model.eval()
        with torch.inference_mode():
            scores=model(x).softmax(1).cpu()
        result=audited(scores.argmax(1),audit_val)
        quality=objective(result)
        history.append({'epoch':epoch,'accuracy':result['accuracy'],'macro_f1':result['macro_f1']})
        if quality>champion+1e-8:
            champion=quality;patience=0
            checkpoint={'config':config,'mean':mean,'std':std,
                        'state':{k:v.detach().cpu().clone() for k,v in model.state_dict().items()},'epoch':epoch,'val':result}
            best=scores
        else:
            patience+=1
        if patience>=9:
            break
    return checkpoint,best,history


def params(mode):
    both=['sig_whole','sig_average']
    combo=both+['imagenet']
    context=['camera','ocr'] if mode=='ocr' else ['camera']
    return [
        ('线性-SigLIP',['sig_whole'],0,0,.002,1),
        ('线性-整图切片',both,0,0,.0015,2),
        ('线性-双编码器',combo,0,0,.0015,3),
        ('小网络-双编码器',combo,128,.13,.001,4),
        ('小网络-整图切片',both,192,.20,.0007,5),
        ('小网络-融合线索',combo+context,128,.2,.0008,6),
        ('线性-融合线索',combo+context,0,0,.0010,7),
        ('较宽网络-融合线索',combo+context,256,.32,.0006,8),
        ('重复种子-融合线索',combo+context,128,.2,.0008,17),
    ]


def run(mode):
    _,samples,features,slices,ocr,audit=load_inputs(mode)
    teacher_name,teacher,targets,baseline,baseline_val,evidence=select_teacher(samples,features,slices,ocr,audit['val'])
    fit=[i for i,sample in enumerate(samples) if sample['split']=='train' and features['valid'][i]]
    device='cuda' if torch.cuda.is_available() else 'cpu'
    print('Selected teacher on validation:',teacher_name,objective(baseline_val[teacher_name]),flush=True)
    print('Training',len(fit),'hard labels, every sample weight=1',flush=True)
    out=RUN/mode;out.mkdir(exist_ok=True)
    candidates={key:(value*.85).softmax(1) for key,value in baseline.items()}
    histories={}; check_meta={}; mixtures={}
    peak=-1; stagnant=0
    params_list=params(mode)
    for name,keys,width,dropout,lr,seed in params_list:
        config={'name':name,'features':keys,'width':width,'dropout':dropout,'lr':lr,'seed':seed}
        checkpoint,probs,history=train_head(config,features,evidence,samples,targets,fit,audit['val'],device)
        candidate='学生/'+name
        histories[candidate]=history
        checkpoint_path=out/f'student-{seed}.pt'
        checkpoint.update(labels=NAMES, label_sample_weight=1, teacher=teacher_name)
        torch.save(checkpoint,checkpoint_path)
        check_meta[candidate]=checkpoint_path.name;candidates[candidate]=probs
        for fraction in (.25,.5,.75):
            key=f'融合/{name}/{fraction:g}'
            combined=probs*fraction+(1-fraction)*candidates[teacher_name]
            candidates[key]=code_overrides(combined,features['barcodes'],floor=1)
            mixtures[key]={'student':candidate,'weight':fraction,'teacher':teacher_name}
        quality=max(objective(audited(candidates[k].argmax(1),audit['val']))
                    for k in [candidate]+[f'融合/{name}/{frac:g}' for frac in (.25,.5,.75)])
        print(candidate,'best epoch',checkpoint['epoch'],'validation accuracy',round(checkpoint['val']['accuracy'],4),
              'validation F1',round(checkpoint['val']['macro_f1'],4),'best student/blend score',round(quality,4),flush=True)
        if quality>peak+.004:
            peak=quality;stagnant=0
        else:
            stagnant+=1
        if len(histories)>=6 and stagnant>=3:
            break
    results={key:audited(value.argmax(1),audit['val']) for key,value in candidates.items()}
    sorted_keys=sorted(results,key=lambda key:objective(results[key]),reverse=True)
    student=max(check_meta,key=lambda key:objective(results[key]))
    torch.save({'probabilities':candidates,'targets':targets,'indices':fit},out/'predictions.pt')
    write(out/'validation.json',{'mode':mode,'teacher':teacher_name,'best':sorted_keys[0],'student':student,
                                'checkpoints':check_meta,'mixtures':mixtures,'metrics':results,'ranked':sorted_keys,
                                'trials':len(histories),'last_trials_without_gain':stagnant,'histories':histories})
    print('Best validation candidate',sorted_keys[0],'best student',student,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['visual','ocr'])
    run(parser.parse_args().mode)
