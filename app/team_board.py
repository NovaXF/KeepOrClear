"""Git-friendly summaries. Reading a leaderboard never loads a checkpoint."""
import hashlib
import json
from pathlib import Path
import re

HOME = Path(__file__).resolve().parent
FIELDS = ('method reason pipeline baseline_sha256 team_benchmark_sha256 input_count '
          'unit_sample_weight steps learning_rate regularization partition_seed selection '
          'split_counts excluded_counts labels_by_split training_snapshot_sha256').split()


def read(path):
    if path.stat().st_size > 2_000_000:
        raise ValueError('记录过大')
    return json.loads(path.read_text(encoding='utf-8-sig'))


def summary(run):
    config = read(run/'输入来源.json')
    result = read(run/'对比结果.json')
    author = run/'成员.json'
    return dict(author=read(author) if author.exists() else '未署名', date=run.name,
                config={k:config[k] for k in FIELDS if k in config},
                **{k:result[k] for k in ('candidate_sha256','team','personal','best_step','curve','recommended')})


def publish(record, home=HOME):
    payload = json.dumps({k:v for k,v in record.items() if k!='local'},
                         ensure_ascii=False, indent=2, allow_nan=False).encode()
    directory = home/'team-results'
    directory.mkdir(exist_ok=True)
    target = directory/(hashlib.sha256(payload).hexdigest()+'.json')
    if not target.exists():
        with target.open('xb') as stream:
            stream.write(payload)
    return target


def check_score(score):
    n = score['n']
    if type(n)!=int or n<=0 or type(score['correct'])!=int or not 0<=score['correct']<=n:
        raise ValueError
    if abs(score['correct']/n-score['accuracy'])>1e-6 or not 0<=score['accuracy']<=1:
        raise ValueError
    if not 0<=score['macro_f1']<=1 or not isinstance(score['per_class'],dict):
        raise ValueError
    for values in score['per_class'].values():
        if not 0<=values['f1']<=1 or not 0<=values['correct']<=values['support']<=n:
            raise ValueError


def board(home=HOME, runs=None):
    ref = read(home/'reference.json')
    score = ref['score']
    first = dict(author='团队基线', date='20261203', candidate_sha256=ref['candidate_sha256'],
                 config=dict(method='第三轮 · 人工复核纠错', **{k:ref[k] for k in ('pipeline','team_benchmark_sha256')}),
                 team=dict(candidate=score), recommended=False)
    entries = [first]
    skipped = []
    runs = runs or home.parent/'训练迭代/团队训练'
    sources = [(p.parent,True) for p in runs.glob('*/对比结果.json')]
    sources.extend((p,False) for p in (home/'team-results').glob('*.json'))
    seen = {}
    for path, local in sources:
        try:
            row = summary(path) if local else read(path)
            if not isinstance(row,dict):
                raise ValueError
            row.pop('local',None)
            cfg = row['config']
            key = row['candidate_sha256']
            if not re.fullmatch('[0-9a-f]{64}',key) or type(row['recommended'])!=bool:
                raise ValueError
            if not all(isinstance(x,str) for x in (row['author'],row['date'],cfg['method'])):
                raise ValueError
            if not isinstance(cfg.get('split_counts',{}),dict) or not isinstance(cfg.get('reason',''),str):
                raise ValueError
            for section in ('team','personal'):
                group = row[section]
                for name in ('baseline','candidate'):
                    metric = group[name]
                    check_score(metric)
                    if section=='team' and {k:v['support'] for k,v in metric['per_class'].items()} != {
                            k:v['support'] for k,v in score['per_class'].items()}:
                        raise ValueError
                if group['baseline']['n']!=group['candidate']['n']:
                    raise ValueError
            if any(cfg[k]!=ref[k] for k in ('pipeline','team_benchmark_sha256')) or row['team']['candidate']['n']!=score['n']:
                raise ValueError
            identity = (key,row['date'])
            if identity in seen:
                if not local and 'local' in seen[identity]:
                    seen[identity]['author']=row['author']
                    seen[identity]['shared']=True
                continue
            if local:
                row['local']=path
            row['shared']=not local
            seen[identity]=row
            entries.append(row)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
            skipped.append(path.name)
    entries.sort(key=lambda r:(r['team']['candidate']['correct'],r['team']['candidate']['macro_f1']),reverse=True)
    return entries,skipped


def advice(row):
    current = row['team']['candidate']['per_class']
    prior = row['team'].get('baseline',{}).get('per_class',{})
    weak = [(v['f1']-prior.get(k,v)['f1'],v['f1'],k) for k,v in current.items() if v['support']]
    if not weak:
        return '先补充人工复核的参考样本。'
    delta,score,name = min(weak)
    item = current[name]
    if score==1 and delta>=0:
        return '在独立测试集复评，检查新场景下的表现。'
    note = f'「{name}」F1 下降 {-delta:.3f}' if delta<0 else f'「{name}」F1 最低（{score:.3f}）'
    return f"{note}，命中 {item['correct']}/{item['support']}。下一轮可补标不同来源的同类图，先在验证集检查效果。"
