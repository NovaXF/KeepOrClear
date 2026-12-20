"""Local supervised team runs, paired evaluation and privacy-light delivery."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
from html import escape
import json
import os
from pathlib import Path
import random
import sys
from zipfile import ZIP_DEFLATED, ZipFile

import torch

from album import unusable_for_training
from album import annotation_category, model_version, read_manifest, save_manifest
from dataset_tools import is_disputed


ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT/'runtime/team-base'
SCRIPTS = ROOT/'work/night-tenclass-20261203/scripts'
TRAINING = ROOT/'训练迭代/团队训练'
PIPELINE = 'keeporclear-ocr-cues-v3'
os.environ['KEEPORCLEAR_PROJECT_ROOT'] = str(ROOT)
os.environ['HF_HUB_OFFLINE'] = '1'
sys.path.insert(0,str(SCRIPTS))
sys.path.append(str(ROOT/'runtime/team-deps'))
from experiment import INDEX,NAMES,audited,write
from prepare import signatures
from third_iteration import build_features, correction_model


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def checkpoint(path=None):
    path = path or BASE/'基线模型.pt'
    value = torch.load(path, map_location='cpu', weights_only=True)
    if value.get('pipeline')!=PIPELINE or value.get('labels')!=NAMES or not value.get('heads'):
        raise ValueError('请选择团队训练生成的十分类模型权重')
    return value,sha(path)


def model_logits(base, cues, model):
    result = .85*base
    for head in model['heads']:
        normal = ((cues-head['mean'])/head['std']).clamp(-10,10)
        values = torch.nn.functional.linear(normal,head['state']['weight'],head['state']['bias'])
        result = result + values.clamp(-4,4)
    return result


def encode(rows):
    from extract_features import Encoder
    from ocr_features import build_ocr, recognize
    encoder = Encoder()
    engine = build_ocr()
    samples = [{'id':i,'row':row} for i,row in enumerate(rows)]
    slices = {key:slice(*value) for key,value in encoder.slices.items()}
    logits,cues,valid = [],[],[]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for start in range(0,len(samples),24):
            batch = samples[start:start+24]
            features = encoder.encode(batch,pool)
            ocr = {'default':{}}
            for sample,ok in zip(batch,features['valid']):
                if ok and '/Camera' not in sample['row']['source_album']:
                    try:
                        ocr[str(sample['id'])] = recognize(sample['row']['path'],engine)
                    except (OSError,ValueError,SyntaxError,RuntimeError):
                        pass
            scores,view,_ = build_features(batch,features,slices,ocr)
            logits.append(scores)
            cues.append(view)
            valid.extend(features['valid'])
            print(f'已处理 {len(valid)}/{len(samples)} 张',flush=True)
    return torch.cat(logits),torch.cat(cues),valid


def close_signature(a,b):
    return (a is not None and b is not None and abs(a[2]-b[2])<.045 and
            (a[0]^b[0]).bit_count()<=4 and (a[1]^b[1]).bit_count()<=4)


def verified_rows(raw, bench):
    unique = {}
    blocked_hashes = set(bench['hashes'])
    counts = Counter()
    for row in raw:
        category=annotation_category(row['label'])
        if row['error'] or not row['sha256'] or not Path(row['path']).is_file():
            counts['unreadable'] += 1
        elif unusable_for_training(row):
            counts['blurred'] += 1
        elif row['label_review']!='confirmed' or is_disputed(row) or category not in INDEX:
            counts['unconfirmed'] += 1
        elif row['sha256'] in blocked_hashes:
            counts['benchmark_overlap'] += 1
        elif row['sha256'] in unique:
            if annotation_category(unique[row['sha256']]['label'])!=category:
                raise ValueError('同一张原图有冲突的人工标签，请先在标注端统一。')
            counts['duplicate'] += 1
        else:
            unique[row['sha256']]=row.copy()
    rows = sorted(unique.values(),key=lambda row:row['sha256'])
    with ThreadPoolExecutor(max_workers=6) as pool:
        fingerprints = list(pool.map(signatures,({'row':row} for row in rows)))
    indices = []
    for i,print_ in enumerate(fingerprints):
        if any(close_signature(print_,old) for old in bench['fingerprints']):
            counts['benchmark_overlap'] += 1
        else:
            indices.append(i)
    return [rows[i] for i in indices],[fingerprints[i] for i in indices],counts


def partition(rows, fingerprints):
    groups = list(range(len(rows)))
    explicit = {}

    def root(i):
        while groups[i]!=i:
            groups[i]=groups[groups[i]]
            i=groups[i]
        return i

    for i,row in enumerate(rows):
        marker = row['group']
        if marker:
            previous = explicit.setdefault(marker,i)
            groups[root(i)] = root(previous)
        for j in range(i):
            if close_signature(fingerprints[i],fingerprints[j]):
                groups[root(i)] = root(j)
    bundles = {}
    for i in range(len(rows)):
        bundles.setdefault(root(i),[]).append(i)
    by_label = {}
    for group in bundles.values():
        categories = Counter(annotation_category(rows[i]['label']) for i in group)
        by_label.setdefault(categories.most_common(1)[0][0], []).append(group)
    rng = random.Random(42701)
    subsets = {'train':[],'val':[],'test':[]}
    for category,items in sorted(by_label.items()):
        rng.shuffle(items)
        n = max(1,len(items)//5) if len(items)>=3 else 0
        for split,batch in [('val',items[:n]),('test',items[n:2*n]),('train',items[2*n:])]:
            for group in batch:
                group_id = rows[min(group)]['sha256']
                for i in group:
                    rows[i].update(split=split,group=group_id)
                    subsets[split].append(i)
    train_categories = {annotation_category(rows[i]['label']) for i in subsets['train']}
    if len(train_categories)<2 or not subsets['val'] or not subsets['test']:
        raise ValueError('人工确认样本还无法分成训练、验证、测试集三组。请多标几类，并在至少一类里补足三个不同场景的图。')
    return subsets


def compare(old, new, truth):
    one,two = old.argmax(1),new.argmax(1)
    former,later = audited(one,truth),audited(two,truth)
    return {'baseline':former,'candidate':later,
            'accuracy_delta':later['accuracy']-former['accuracy'],
            'macro_f1_delta':later['macro_f1']-former['macro_f1'],
            'fixed':sum(int(one[i])!=y and int(two[i])==y for i,y in truth.items()),
            'regressed':sum(int(one[i])==y and int(two[i])!=y for i,y in truth.items())}


def improved(team,personal):
    return (team['accuracy_delta']>0 and team['macro_f1_delta']>=0
            and personal['accuracy_delta']>=0 and personal['macro_f1_delta']>=0)


def read_sources(sources):
    raw, inputs = [], []
    for source in dict.fromkeys(path.resolve() for path in sources):
        source_hash = sha(source)
        batch = read_manifest(source)
        if sha(source)!=source_hash:
            raise ValueError('读取期间标注清单已发生变化，请保存后重新准备')
        raw.extend(batch)
        inputs.append({'path':str(source), 'sha256':source_hash, 'count':len(batch)})
    return raw,inputs


def split_counts(subsets):
    return {key:len(indices) for key,indices in subsets.items()}


def plan_training(sources,folder):
    raw,inputs = read_sources(sources)
    bench_path = BASE/'团队对照.pt'
    bench_hash = sha(bench_path)
    bench = torch.load(bench_path,map_location='cpu',weights_only=True)
    print(f'正在检查 {len(inputs)} 个批次，共 {len(raw)} 条记录。',flush=True)
    rows,fingerprints,excluded = verified_rows(raw,bench)
    subsets = partition(rows,fingerprints)
    folder.mkdir(parents=True,exist_ok=False)
    snapshot = folder/'本轮数据划分.csv'
    save_manifest(snapshot,rows)
    write(folder/'计划.json',{'sources_local':inputs,'input_count':len(raw),
                            'team_benchmark_sha256':bench_hash,'split_counts':split_counts(subsets),
                            'snapshot_sha256':sha(snapshot),'excluded_counts':dict(excluded)})
    print(f"已准备 {len(rows)} 张图。训练 {len(subsets['train'])} 张，验证 {len(subsets['val'])} 张，个人测试集 {len(subsets['test'])} 张。",flush=True)


def train(source,out,method,reason,starting, encode_rows=encode, plan=None, author=None):
    model,prior_hash = checkpoint(starting)
    bench_path = BASE/'团队对照.pt'
    bench = torch.load(bench_path,map_location='cpu',weights_only=True)
    bench_hash = sha(bench_path)
    if plan is None:
        raw,inputs = read_sources([source])
        rows,fingerprints,excluded = verified_rows(raw,bench)
        partition(rows,fingerprints)
        input_count = len(raw)
    else:
        planned = load(plan/'计划.json')
        inputs = planned['sources_local']
        snapshot = plan/'本轮数据划分.csv'
        if (bench_hash!=planned['team_benchmark_sha256'] or sha(snapshot)!=planned['snapshot_sha256']
                or any(sha(item['path'])!=item['sha256'] for item in inputs)):
            raise ValueError('清单或团队参考已变化，请重新准备数据。')
        rows = read_manifest(snapshot)
        excluded = Counter(planned['excluded_counts'])
        input_count = planned['input_count']
        subsets = {key:[] for key in ('train','val','test')}
        for i,row in enumerate(rows):
            subsets[row['split']].append(i)
    out.mkdir(parents=True,exist_ok=False)
    if author:
        write(out/'成员.json',author)
    config = {'method':method,'reason':reason,'source_sha256':inputs[0]['sha256'] if len(inputs)==1 else None,
              'source_fingerprints':[item['sha256'] for item in inputs],'pipeline':PIPELINE,
              'baseline_sha256':prior_hash,'team_benchmark_sha256':bench_hash,'input_count':input_count,
              'sources_local':inputs,'unit_sample_weight':1,'steps':80,'learning_rate':.008,
              'regularization':.20,'partition_seed':42701,
              'selection':'0.55 × Accuracy + 0.45 × 宏 F1，使用个人验证集'}
    write(out/'输入来源.json',config)
    base,cues,valid = encode_rows(rows)
    kept = [i for i,ok in enumerate(valid) if ok]
    excluded['decode_after_inventory'] = len(valid)-len(kept)
    rows = [rows[i] for i in kept]
    if not kept:
        raise ValueError('没有读取成功的图片')
    base,cues=base[kept],cues[kept]
    if plan is None:
        subsets = partition(rows,[fingerprints[i] for i in kept])
    elif len(kept)!=len(valid):
        raise ValueError('有图片解码失败，本轮未训练。请修复或从标注批次移除故障图后重新准备。')
    save_manifest(out/'本轮训练清单.csv',rows)
    config['split_counts']=split_counts(subsets)
    config['excluded_counts']=dict(excluded)
    config['labels_by_split']={key:dict(Counter(annotation_category(rows[i]['label']) for i in indices))
                               for key,indices in subsets.items()}
    config['training_snapshot_sha256']=sha(out/'本轮训练清单.csv')
    write(out/'输入来源.json',config)
    baseline = model_logits(base,cues,model)
    targets = [INDEX[annotation_category(row['label'])] for row in rows]
    validation = {i:targets[i] for i in subsets['val']}
    (new_logits,head),curve = correction_model(baseline,cues,subsets['train'],
        [targets[i] for i in subsets['train']],validation,.20)
    candidate = {'pipeline':PIPELINE,'labels':NAMES,'heads':[*model['heads'],head],'parent_sha256':prior_hash}
    saved = out/'候选模型.pt'
    torch.save(candidate,saved)
    torch.testing.assert_close(new_logits,model_logits(base,cues,candidate))
    personal = compare(baseline,new_logits,{i:targets[i] for i in subsets['test']})
    team = compare(model_logits(bench['base'],bench['cues'],model),
                   model_logits(bench['base'],bench['cues'],candidate),dict(enumerate(bench['labels'])))
    result = {'personal':personal,'team':team,'recommended':improved(team,personal),
              'candidate_sha256':sha(saved),'best_step':head['step'],'curve':curve}
    write(out/'对比结果.json',result)
    render_report(out,config,result)
    print(f"团队参考集 {team['baseline']['correct']} → {team['candidate']['correct']} / {team['candidate']['n']}，"
          f"个人测试集 {personal['baseline']['correct']} → {personal['candidate']['correct']} / {personal['candidate']['n']}",flush=True)
    print('建议提交候选模型' if result['recommended'] else '本轮暂不建议提交，报告已保留',flush=True)


def render_report(out,config,result):
    decision = '建议提交团队复评' if result['recommended'] else '保留实验结果，暂不建议提交'
    details=[
        ('训练流程',config.get('pipeline')),
        ('训练步数',config.get('steps')),
        ('划分种子',config.get('partition_seed')),
        ('选型依据',config.get('selection')),
        ('训练快照 SHA-256',config.get('training_snapshot_sha256')),
        ('基线 SHA-256',config.get('baseline_sha256')),
        ('候选 SHA-256',result.get('candidate_sha256')),
        ('团队参考集 SHA-256',config.get('team_benchmark_sha256')),
        ('模糊误拍排除数',config.get('excluded_counts',{}).get('blurred',0)),
    ]
    details=[(k,str(v)) for k,v in details if v is not None]
    parts = ['# 团队训练报告','',decision+'。本次训练未自动替换已启用的模型。','', f"改进方法　{config['method']}",f"采用原因　{config['reason']}",'',
             f"优化器 AdamW，学习率 {config['learning_rate']}，每图权重 {config['unit_sample_weight']}，最佳训练步 {result['best_step']}。",
             f"训练/验证/个人测试集数量　{' / '.join(str(n) for n in config['split_counts'].values())}。", '',
             '| 评估集 | 原正确数 → 新正确数 | 正确率变化 | 原宏 F1 → 新宏 F1 | 改对 / 改错 |',
             '| --- | ---: | ---: | ---: | ---: |']
    for title,key in [('个人测试集','personal'),('固定团队参考','team')]:
        group=result[key];old=group['baseline'];new=group['candidate']
        parts.append(f"| {title} | {old['correct']} → {new['correct']} / {new['n']} | {100*group['accuracy_delta']:+.2f} 个百分点 | {old['macro_f1']:.3f} → {new['macro_f1']:.3f} | {group['fixed']} / {group['regressed']} |")
    parts.extend(['',f'宏 F1 对该评估集中出现的类别取平均。团队参考集是一批固定样本，用于对比，发布前应由负责人用独立人工测试集再验一次。','',
                  '| 类别 | 团队参考图数 | 原 F1 | 新 F1 |','| --- | ---: | ---: | ---: |'])
    for category,values in result['team']['baseline']['per_class'].items():
        new = result['team']['candidate']['per_class'][category]
        parts.append(f"| {category} | {values['support']} | {values['f1']:.3f} | {new['f1']:.3f} |")
    parts.extend(['','## 训练与复现信息','',*[f'- {k}　{v}' for k,v in details]])
    parts.extend(['','[训练曲线及逐类明细](对比结果.json) · [候选模型](候选模型.pt)'])
    (out/'训练报告.md').write_text('\n'.join(parts)+'\n',encoding='utf8')
    comparison = []
    for title,key in [('个人测试集','personal'),('固定团队参考','team')]:
        group=result[key];old=group['baseline'];new=group['candidate']
        colour = 'good' if group['accuracy_delta']>0 else 'bad' if group['accuracy_delta']<0 else ''
        comparison.append(f"<tr><th>{title}</th><td>{old['correct']} → {new['correct']} / {new['n']}</td>"
                          f"<td class='{colour}'>{100*group['accuracy_delta']:+.2f} 个百分点</td>"
                          f"<td>{old['macro_f1']:.3f} → {new['macro_f1']:.3f}</td>"
                          f"<td>{group['fixed']} / {group['regressed']}</td></tr>")
    detail = []
    for category,old in result['team']['baseline']['per_class'].items():
        new = result['team']['candidate']['per_class'][category]
        old_score,new_score = (f"{old['f1']:.3f}",f"{new['f1']:.3f}") if old['support'] else ('—','—')
        detail.append(f"<tr><th>{escape(category)}</th><td>{old['support']}</td>"
                      f"<td>{old_score}</td><td>{new_score}</td></tr>")
    html = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>KeepOrClear 团队训练报告</title>
<style>body{{font:16px system-ui,sans-serif;color:#1b2440;max-width:960px;margin:40px auto;padding:0 20px}}
h1{{margin-bottom:12px}}p{{line-height:1.6}}table{{width:100%;border-collapse:collapse;margin:16px 0 25px}}
td,th{{border-bottom:1px solid #dce2ed;padding:10px;text-align:left}}thead{{background:#edf1ff}}
.good{{color:#0b6b49;font-weight:700}}.bad{{color:#ac3c2a;font-weight:700}}</style>
<h1>团队训练报告</h1><p><strong>{decision}</strong></p>
<p>改进方法　{escape(config['method'])}<br>采用原因　{escape(config['reason'])}</p>
<table><thead><tr><th>评估集</th><th>正确数</th><th>正确率变化</th><th>宏 F1</th><th>改对 / 改错</th></tr></thead>
<tbody>{''.join(comparison)}</tbody></table>
<p>训练 / 验证 / 个人测试集：{' / '.join(str(n) for n in config['split_counts'].values())} 张。最佳训练步：{result['best_step']}。</p>
<h2>团队参考集的分类效果</h2>
<table><thead><tr><th>类别</th><th>参考图数</th><th>原 F1</th><th>新 F1</th></tr></thead><tbody>{''.join(detail)}</tbody></table>
<p>宏 F1 按评估中实际出现的类别平均。发布前由负责人在独立人工测试集复评。</p>
<h2>训练与复现信息</h2>
<dl style="overflow-wrap:anywhere">{''.join(f'<dt>{k}</dt><dd>{escape(v)}</dd>' for k,v in details)}</dl>
<p><a href="输入来源.json">数据划分和版本指纹</a> · <a href="对比结果.json">训练曲线和逐类指标</a></p></html>"""
    (out/'训练报告.html').write_text(html,encoding='utf8')


def package(run,output):
    result = load(run/'对比结果.json')
    if not result['recommended']:
        raise ValueError('这轮对比尚未达到提交条件')
    model=run/'候选模型.pt'
    if sha(model)!=result['candidate_sha256']:
        raise ValueError('权重已变化，请重新训练和对比')
    config=load(run/'输入来源.json')
    config.pop('source_local',None)
    config.pop('sources_local',None)
    with ZipFile(output,'x',compression=ZIP_DEFLATED) as archive:
        archive.write(model,'候选模型.pt')
        archive.write(run/'训练报告.md','训练报告.md')
        archive.write(run/'对比结果.json','对比结果.json')
        archive.writestr('训练记录.json',json.dumps(config,ensure_ascii=False,indent=2))
    print(f'模型包已生成：{output}',flush=True)


def predict(source,output,starting):
    provenance=output.with_name(f'{output.stem}-预测来源.json')
    if output.exists() or provenance.exists():
        raise FileExistsError(output)
    model,model_hash = checkpoint(starting)
    input_hash=sha(source)
    rows = read_manifest(source)
    if sha(source)!=input_hash:
        raise ValueError('读取期间标注清单已发生变化，请保存后重新预测')
    eligible = [(i,row) for i,row in enumerate(rows) if not row['error'] and row['path'] and Path(row['path']).is_file()]
    if not eligible:
        raise ValueError('这份清单里没有可预测的图片')
    base,cues,valid=encode([row for _,row in eligible])
    scores=model_logits(base,cues,model).softmax(1)
    version=model_version('KeepOrClear 团队模型',starting or BASE/'基线模型.pt')
    for (_,row),ok,prob in zip(eligible,valid,scores):
        if ok:
            value,label=prob.max(0)
            row.update(prediction=NAMES[int(label)],score=f'{float(value):.6f}',prediction_model=version)
    save_manifest(output,rows)
    write(provenance,{'source_local':str(source),'source_sha256':input_hash,'model_sha256':model_hash,
                      'output_sha256':sha(output),'input_count':len(rows),'predicted_count':sum(valid),
                      'created':datetime.now().isoformat(timespec='seconds')})
    print(f'预测清单：{output}',flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    commands=parser.add_subparsers(dest='command',required=True)
    task=commands.add_parser('train')
    task.add_argument('source',type=Path)
    task.add_argument('output',type=Path)
    task.add_argument('--method',required=True)
    task.add_argument('--reason',required=True)
    task.add_argument('--author')
    task.add_argument('--baseline',type=Path)
    task.add_argument('--prepared',action='store_true',help='使用预先确认的训练计划目录')
    task=commands.add_parser('prepare')
    task.add_argument('folder',type=Path)
    task.add_argument('sources',type=Path,nargs='+')
    task=commands.add_parser('predict')
    task.add_argument('source',type=Path)
    task.add_argument('output',type=Path)
    task.add_argument('--baseline',type=Path)
    task=commands.add_parser('package')
    task.add_argument('run',type=Path)
    task.add_argument('output',type=Path)
    args=parser.parse_args()
    torch.set_num_threads(2)
    if args.command=='train':
        train(args.source,args.output,args.method,args.reason,args.baseline,
              plan=args.source if args.prepared else None,author=args.author)
    elif args.command=='prepare':
        plan_training(args.sources,args.folder)
    elif args.command=='predict':
        predict(args.source,args.output,args.baseline)
    else:
        package(args.run,args.output)
