"""Resolve project-relative archives without deserializing model files."""
import re, json
from functools import lru_cache
from pathlib import Path
from lab_engine import sha,read
from urllib.parse import unquote

@lru_cache(maxsize=512)
def _digest(path,size,modified):
    return sha(path)

def digest(p):
    st=p.stat()
    return _digest(p,st.st_size,st.st_mtime_ns)

def files(home):
    root=home.parent
    for folder,patterns in [
        (home,['*.pt','lab-history.json','lab-examples/*.json','lab-examples/*.md']),
        (root,['*.pt']),
        (root/'训练迭代',['模型训练/T*.md','第*轮*/*.pt','团队训练/*/对比结果.json','团队训练/*/候选模型.pt']),
        (home/'private/lab',['train/*/run.json','train/*/*.pt','eval/*/eval.json','batches/[0-9]*/*.json','weights/**/*.pt']),
        (home/'private/training-plans',['*/计划.json']),
        (home/'team-results',['**/*.json']),
        (home/'team-evaluations',['**/*.json']),
        (home/'team-reviews',['**/*.md']),
        (root/'runtime/team-base',['基线模型.pt']),
        (root/'work/night-tenclass-20261203',['*/*.pt'])]:
        for pattern in patterns:yield from folder.glob(pattern)
    for base in (home,root):
        for name in ('weights','team-weights','models','权重','模型权重','KeepOrClear-Weights'):
            yield from (base/name).rglob('*.pt')
        if base==root:
            for name in ('team-results','team-evaluations','team-reviews'):
                yield from (base/name).rglob('*.*')

def snapshot(home):
    state={}
    for p in files(home):
        try:
            st=p.stat()
            state[p]=(st.st_size,st.st_mtime_ns)
        except OSError:continue
    return state

def report(p,root,direct=None):
    if p.stat().st_size>2_000_000:raise ValueError
    s=p.read_text('utf-8-sig')
    lines=[t.strip() for t in s.splitlines() if t.strip()]
    date=re.search(r'\d{4}-\d\d-\d\d',s)
    title=re.sub(r'^#+\s*T\d+\s*[·:：-]?\s*','',lines[0])
    summary=lines[2] if len(lines)>2 else ''
    pairs=re.findall(r'(\d+)\s*/\s*(\d+)',summary.split('，宏')[0].split('。')[0])
    if 'AI 参考' in summary: pairs=re.findall(r'(\d+)/(\d+)',summary.split('AI 参考')[0])
    counts=re.search(r'训练\s+([\d,]+)\s*(?:张|（|，)|使用\s+([\d,]+) 张复核样本|分别为 [\d,]+ 和 ([\d,]+) 张',s)
    train=int(next(x for x in counts.groups() if x).replace(',','')) if counts else '—'
    paths=[]
    for link in re.findall(r'\]\(<?([^)>\n]+)>?\)',s):
        link=unquote(link)
        if ':' in link or link.startswith(('/','\\')):continue
        f=(p.parent/link).resolve()
        if not f.is_relative_to(root):continue
        if f.suffix=='.pt':paths.append(f)
        if f.name=='selection.json' and 'targeted-review' in f.parent.name:
            paths.extend(sorted(f.parent.glob('head-复核训练标签-*.pt')))
    if direct is not None:
        for f in paths:
            if f.is_file() and f.stat().st_size<128_000_000:direct[digest(f)]=f
    return dict(id=p.stem,title=title,date=date[0].replace('-','') if date else '',train=train,
                result='/'.join(pairs[-1]) if pairs else '见报告',summary=summary,
                weights=[digest(f) for f in dict.fromkeys(paths) if f.is_file() and f.stat().st_size<128_000_000],
                path=p,body=s,author='项目归档')

def archives(home,paths,errors,inventory=None):
    root=home.parent.resolve()
    records={}
    direct={}
    index=home/'lab-history.json'
    if index.exists():
        try:
            for a in read(index):
                if not re.fullmatch(r'T\d+',a['id']) or not all(isinstance(a[k],str) for k in ('title','date','result','summary','author')):raise ValueError
                if not isinstance(a['weights'],list) or not all(re.fullmatch('[a-f0-9]{64}',h) for h in a['weights']):raise ValueError
                records[a['id']]=dict(a,path=index,body=a['summary']+'\n\n本机只有共享索引，完整报告未随仓库提供。')
        except Exception:errors.append(index.name)
    for p in (root/'训练迭代/模型训练').glob('T*.md'):
        if not re.fullmatch(r'T\d+',p.stem):continue
        try:
            a=report(p,root,direct)
            if p.stem in records:
                a['author']=records[p.stem]['author']
            if not a['weights'] and p.stem in records and records[p.stem]['title']==a['title']:
                a['weights']=records[p.stem]['weights']
            records[p.stem]=a
        except Exception:errors.append(p.name)
    from team_board import summary
    for p in (root/'训练迭代/团队训练').glob('*/对比结果.json'):
        try:
            r=summary(p.parent)
            legacy(records,r,p)
        except Exception:errors.append(p.name)
    for directory in (home/'team-results',root/'team-results'):
        for p in directory.rglob('*.json'):
            try:
                r=read(p)
                if 'team' in r and 'personal' in r:legacy(records,r,p)
            except Exception:continue
    needed={h for a in records.values() for h in a['weights']}
    found={h:p for h,p in paths.items() if h in needed}
    found.update(direct)
    if inventory is None:inventory=snapshot(home)
    for p,(size,_) in inventory.items():
        if p.suffix.lower()!='.pt' or size>128_000_000 or not needed.difference(found):continue
        if p.stem in ('features','views','oof','logits','aux','spatial','predictions'):continue
        try:
            h=digest(p)
            if h in needed:found.setdefault(h,p)
        except OSError:continue
    for a in records.values():
        a['local']=[found[h] for h in a['weights'] if h in found]
    return records,found

def legacy(records,r,p):
    h=r['candidate_sha256'];s=r['personal']['candidate'];cfg=r['config']
    if not re.fullmatch('[a-f0-9]{64}',h):raise ValueError
    name='旧版 '+h[:10]
    records[name]=dict(id=name,title=str(cfg['method']),date=str(r['date']),train=cfg.get('split_counts',{}).get('train','—'),
        result=f"{s['correct']}/{s['n']}",author=str(r['author']),summary=str(cfg.get('reason','')),path=p,
        weights=[h],body=json.dumps(r,ensure_ascii=False,indent=2))
