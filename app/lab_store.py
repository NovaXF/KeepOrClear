import json, re, math, hashlib
from lab_discovery import snapshot,digest
from lab_engine import PIPE,FLEX,NAMES,read,sha,write
def memo_parts(r):
    memo=r.get('memo')
    if not isinstance(memo,dict):return None
    author=memo.get('author')
    text=memo.get('text')
    if author!=r.get('author') or not isinstance(text,str) or not text.strip():return None
    from datetime import datetime
    try:stamp=datetime.fromisoformat(memo['created_at']).strftime('%Y-%m-%d %H:%M')
    except (ValueError,TypeError,KeyError):return None
    return f"{author}  ·  {stamp}",text.strip()

def key(v):
    return isinstance(v,str) and re.fullmatch('[a-f0-9]{64}',v)
def check(b):
    if not b:raise ValueError('记录缺字段、指标不一致或版本不兼容')
def validate(r,training):
    check(r['pipeline'] in (PIPE,FLEX) and r['labels']==NAMES and key(r['candidate_sha256']) and key(r['test_version']))
    check(all(isinstance(r[k],str) and 0<len(r[k])<=80 for k in ('author','date')))
    for s in [r['candidate']]+([r['baseline']] if r['baseline_sha256'] else []):
        m=s['matrix']
        check(len(m)==len(NAMES) and all(len(t)==len(NAMES) and all(type(x)==int and 0<=x<=100000000 for x in t) for t in m))
        n=sum(map(sum,m));hits=sum(t[i] for i,t in enumerate(m))
        fs=[2*t[i]/(sum(t)+sum(z[i] for z in m)) for i,t in enumerate(m) if sum(t)]
        check(n>0 and n==s['n'] and hits==s['correct'] and abs(s['accuracy']-hits/n)<1e-6 and abs(s['macro_f1']-sum(fs)/len(fs))<1e-6)
    if r['baseline_sha256']:
        check(key(r['baseline_sha256']) and list(map(sum,r['baseline']['matrix']))==list(map(sum,r['candidate']['matrix'])))
        check(r['fixed']-r['regressed']==r['candidate']['correct']-r['baseline']['correct'])
    if not training and 'batch_id' in r:
        overlap=r.get('known_overlap')
        if overlap is not None:
            check(isinstance(overlap,dict) and all(type(overlap.get(k))==int and 0<=overlap[k]<=r['candidate']['n'] for k in ('train','val','test')))
        check(isinstance(r['batch_id'],str) and r['batch_id']==r['date'] and r['dataset_kind'] in ('历史人工回归','个人留出','自定义对照集'))
    if training:
        c=r['config']
        check(all(isinstance(c[k],str) for k in ('method','reason')))
        check(all(type(c['split_counts'][k])==int and c['split_counts'][k]>0 for k in ('train','val','test')))
        check(c['split_counts']['test']==r['candidate']['n'])
        check(0<len(r['curve'])<=2000 and all(len(t)==3 and all(math.isfinite(x) and 0<=x<1e9 for x in t) for t in r['curve']))
        if 'accuracy_curve' in r:
            acc=r['accuracy_curve']
            check(len(acc)==len(r['curve']) and all(len(t)==3 and t[0]==i+1 and
                  all(0<=v<=1 for v in t[1:]) for i,t in enumerate(acc)))
        check(type(r['best_step'])==int and 1<=r['best_step']<=len(r['curve']))
    return r
def review(s,r):
    m=re.fullmatch(r'```json\s*([\s\S]*?)\s*```',s.strip())
    body=m[1] if m else s.strip()
    if not body.startswith('{'):
        raise ValueError('请只保留一个 json 围栏代码块或一个 JSON 对象')
    a=json.loads(body)
    if not isinstance(a,dict) or set(a)!={'schema','candidate_sha256','date','changes','evidence','risks','actions'}:
        raise ValueError('复盘必须使用模板规定的七个字段')
    if a['schema']!='koc.review.v1' or a['date']!=r['date'] or a['candidate_sha256']!=r['candidate_sha256']:
        raise ValueError('权重、时间或复盘版本不匹配')
    for f in ('changes','evidence','risks','actions'):
        check(isinstance(a[f],list) and 1<=len(a[f])<=4 and all(isinstance(v,str) and v.strip() and len(v)<=180 for v in a[f]))
    return a
def record_key(p):
    return hashlib.sha256(p.read_text('utf-8-sig').encode('utf8')).hexdigest()

def scan(home,inventory=None):
    private=home/'private/lab'
    runs={};tests={};paths={};errors=[]
    for mode,name,shared,dest in [('train','run','team-results',runs),('eval','eval','team-evaluations',tests)]:
        sources=[(home/shared,'**/*.json'),(home.parent/shared,'**/*.json'),(private/mode,'*/'+name+'.json')]
        if mode=='eval':sources.append((private/'batches','[0-9]*/*.json'))
        for folder,pattern in sources:
            for p in folder.glob(pattern):
                try:
                    r=read(p)
                    if 'personal' in r and 'team' in r:continue
                    validate(r,mode=='train')
                    dest[record_key(p)]=(r,p)
                except Exception:errors.append(p.name)
    known={r['candidate_sha256'] for r,p in runs.values()}
    if inventory is None:inventory=snapshot(home)
    for p,(size,_) in inventory.items():
        if p.suffix.lower()!='.pt' or size>=10_000_000:continue
        dedicated=p.is_relative_to(private) or p.parent in (home,home.parent) or any(name in ('weights','team-weights','权重','模型权重','KeepOrClear-Weights') for name in p.relative_to(home.parent).parts)
        if not dedicated and not known:continue
        try:
            h=digest(p)
            if dedicated or h in known:paths[h]=p
        except OSError:errors.append(p.name)
    return runs,tests,paths,errors
def latest(records):
    result={}
    for r,p in records.values():
        k=(r['candidate_sha256'],r['author'],r['test_version'],r['baseline_sha256'])
        if k not in result or r['date']>result[k]['date']:result[k]=r
    return result
