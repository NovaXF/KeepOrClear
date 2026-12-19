"""Learn a residual over the OCR baseline from independently inspected labels."""
import argparse
from collections import Counter
import json
import random

import torch
from torch import nn

from experiment import AUDIT_CODES, HERE, INDEX, NAMES, ROOT, RUN, audited, load_inputs, objective, teacher_candidates, write
from album import read_manifest
from next_iteration import OUT as ROUND_TWO, FORMER, TEACHER, audited_labels, panels
import next_iteration


OUT = RUN/'verified-supervision-v3'


def load_json(path):
    return json.loads(path.read_text(encoding='utf8'))


def sources():
    prior = load_json(HERE/'visual_audit.json')
    second = load_json(ROUND_TWO/'review.json')
    probabilities = torch.load(RUN/'ocr/predictions.pt',map_location='cpu',weights_only=True)
    return prior,second,probabilities


def prepare():
    OUT.mkdir(exist_ok=True)
    _,samples,features,slices,ocr,_ = load_inputs('ocr')
    prior,second,prob = sources()
    base = prob['probabilities'][TEACHER]
    global_labels = set(int(key) for batch in [*prior.values(),*second.values()] for key in batch)
    reserved_groups = {samples[i]['group'] for i in global_labels}
    train = []
    sampled_groups = set()
    for code,count in [('A',14),('O',10),('G',12)]:
        category = INDEX[AUDIT_CODES[code]]
        picks = []
        for i in prob['indices']:
            if samples[i]['group'] in reserved_groups or '/Camera' in samples[i]['row']['source_album']:
                continue
            facts = ocr.get(str(i),{}).get('counts',{})
            tag = AUDIT_CODES[code]
            rank = .6*base[i,category]+.4*prob['probabilities']['SigLIP原始'][i,category]+.10*min(facts.get(tag,0),3)
            picks.append((float(rank),i))
        for _,i in sorted(picks,reverse=True):
            group = samples[i]['group']
            if group in sampled_groups:
                continue
            train.append(i)
            sampled_groups.add(group)
            count -= 1
            if not count:
                break

    old_split = read_manifest(ROOT/'app/private/ai-pilot-20261202/split.csv')
    old_hashes = {row['sha256'] for row in old_split if row['split']=='train'}
    older_groups = {s['group'] for s in samples if s['row']['sha256'] in old_hashes}
    eligible = []
    for s in samples:
        group = s['group']
        if s['split']=='test' and s['eligible_eval'] and group not in reserved_groups|older_groups:
            eligible.append(s['id'])
    rng = random.Random('keeporclear-verified-v3-never-scored')
    rng.shuffle(eligible)
    rng.shuffle(train)
    test = []
    groups = set()
    for i in eligible:
        group = samples[i]['group']
        if group not in groups:
            test.append(i)
            groups.add(group)
        if len(test)==60:
            break
    write(OUT/'panel_plan.json',{'train':train,'test':test})
    next_iteration.OUT=OUT
    panels(samples,train,'train')
    panels(samples,test,'test')
    print('Planned label reviews',len(train),len(test),flush=True)


def build_features(samples,features,slices,ocr):
    candidates,evidence = teacher_candidates(samples,features,slices,ocr)
    base = candidates[TEACHER]
    camera = torch.tensor([['/Camera' in s['row']['source_album']] for s in samples],dtype=torch.float32)
    facts = torch.tensor([[ocr.get(str(s['id']),{}).get(field,0) for field in ('left','right','dense','green','green_blocks')]
                          for s in samples],dtype=torch.float32)
    cues = torch.cat((base,features['legacy'],evidence,facts.log1p(),camera),1)
    vectors = torch.cat((features['sig_average'],features['imagenet']),1)
    return base,cues,vectors


def model_input(name,cues,vectors):
    if name=='文字与版式':
        return cues
    if name=='视觉特征':
        return vectors
    return torch.cat((cues,vectors),1)


def correction_model(base,features,indices,labels,validation,decay):
    fit = torch.tensor(indices)
    targets = torch.tensor(labels)
    mean = features[fit].mean(0)
    deviation = features[fit].std(0,unbiased=False).clamp_min(.04)
    values = ((features-mean)/deviation).clamp(-10,10)
    head = nn.Linear(values.shape[1],len(NAMES))
    nn.init.zeros_(head.weight)
    nn.init.zeros_(head.bias)
    optim = torch.optim.AdamW(head.parameters(),lr=.008,weight_decay=.02)
    best,chosen,history = -1,None,[]
    for step in range(1,81):
        residual = head(values[fit])
        loss = nn.functional.cross_entropy(base[fit]+residual,targets)
        loss = loss+decay*residual.square().mean()
        optim.zero_grad()
        loss.backward()
        optim.step()
        if step%4:
            continue
        with torch.inference_mode():
            adjusted = base+head(values).clamp(-4,4)
            scores = audited(adjusted.argmax(1),validation)
        history.append({'step':step,'loss':float(loss.detach()),'validation':scores})
        score = objective(scores)
        if score>best:
            chosen = (adjusted.clone(),{'step':step,'mean':mean,'std':deviation,
                                         'state':{k:v.detach().clone() for k,v in head.state_dict().items()}})
            best=score
    return chosen,history


def finish():
    torch.set_num_threads(2)
    _,samples,features,slices,ocr,audit = load_inputs('ocr')
    prior,second,previous = sources()
    plan = load_json(OUT/'panel_plan.json')
    new = load_json(HERE/'third_labels.json')
    for part in plan:
        assert set(map(int,new[part])) == set(plan[part]),part
    old_partition = audited_labels(prior['test']|second['test'])
    earlier_review = audited_labels(second['train'])
    newly_verified = audited_labels(new['train'])
    verified = old_partition|earlier_review|newly_verified
    verified_ids = list(verified)
    groups = {samples[i]['group'] for i in verified}
    assert not groups.intersection(samples[i]['group'] for i in audit['val'])
    assert not groups.intersection(samples[i]['group'] for i in plan['test'])
    baseline,cues,vectors = build_features(samples,features,slices,ocr)
    baseline = baseline*.85
    previous_prob = previous['probabilities'][FORMER]
    variants = {'OCR初标':baseline,'上轮融合':previous_prob}
    keys = sorted(variants)
    logs = {}
    for name,weight in [('文字与版式',.20),('视觉特征',.35),('视觉与文字',.35)]:
        view = model_input(name,cues,vectors)
        (pred,checkpoint),history = correction_model(baseline,view,verified_ids,list(verified.values()),audit['val'],weight)
        path = f'head-{name}.pt'
        torch.save(checkpoint,OUT/path)
        variants[name]=pred
        logs[name]={'checkpoint':path,'best_step':checkpoint['step'],'features':name,
                    'regularisation':weight,'history':history}
        for ratio in (.25,.5,.75):
            # Mix logits with the OCR baseline, keeping the small residual bounded.
            key=f'{name}/{ratio:g}'
            variants[key]=baseline.lerp(pred,ratio)
            logs[key]={'head':name,'ratio':ratio}
    val = {key:audited(value.argmax(1),audit['val']) for key,value in variants.items()}
    best = max(logs,key=lambda key:objective(val[key]))
    metadata = {'selection':best,'validation':val,'configurations':logs,'n_verified':len(verified),
                'n_prior_heldout_promoted':len(old_partition),'n_prior_train_review':len(earlier_review),
                'n_new_review':len(newly_verified),'verified_counts':dict(Counter(NAMES[v] for v in verified.values()))}
    write(OUT/'selection.json',metadata)
    write(OUT/'review.json',new)
    torch.save(variants,OUT/'predictions.pt')
    reference = audited_labels(new['test'])
    evaluation = {}
    for key in dict.fromkeys([*keys,best,'文字与版式','视觉特征','视觉与文字']):
        predicted = variants[key].argmax(1)
        old = previous_prob.argmax(1)
        result = audited(predicted,reference)
        result['fixed'] = sum(int(old[i])!=y and int(predicted[i])==y for i,y in reference.items())
        result['regressed'] = sum(int(old[i])==y and int(predicted[i])!=y for i,y in reference.items())
        evaluation[key]=result
        print(key,val[key]['correct'],round(val[key]['macro_f1'],4),result['correct'],result['n'],
              round(result['macro_f1'],4),result['fixed'],result['regressed'],flush=True)
    write(OUT/'evaluation.json',{'n_sampled':len(plan['test']),'results':evaluation})


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('step',choices=['prepare','train'])
    if parser.parse_args().step=='prepare':
        prepare()
    else:
        finish()
