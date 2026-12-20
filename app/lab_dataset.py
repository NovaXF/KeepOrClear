"""Local-only selection and reproducible group-aware training snapshots."""
from collections import Counter,defaultdict
from pathlib import Path
import random
import sys
from album import annotation_category,read_manifest,save_manifest,unusable_for_training
from dataset_tools import is_disputed
from lab_engine import NAMES,read,sha,write

SPLITS=('train','val','test')

def status(row):
    if row['error'] or not row['sha256'] or not row['path']:return '读取失败'
    if is_disputed(row):return '有争议'
    if unusable_for_training(row):return '模糊误拍'
    if not row['label']:return '未标注'
    if row['label_review']!='confirmed' or annotation_category(row['label']) not in NAMES:return '待复核'
    return '已确认'

def ratios(values):
    try:
        parts=tuple(int(str(x)) for x in values)
    except (TypeError,ValueError):
        parts=()
    if len(parts)!=3 or min(parts)<1 or sum(parts)!=100:
        raise ValueError('训练、验证、测试各填正整数，合计 100%')
    return parts

def assign(rows,fingerprints,percent,similar):
    """Keep explicit groups and transitive near duplicates together."""
    percent=ratios(percent)
    parent=list(range(len(rows)))
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    groups={}
    for i,r in enumerate(rows):
        g=r['group']
        if g:parent[root(i)]=root(groups.setdefault(g,i))
        if fingerprints[i] is not None:
            for j in range(i):
                if similar(fingerprints[i],fingerprints[j]):parent[root(i)]=root(j)
    packs=defaultdict(list)
    for i in range(len(rows)):packs[root(i)].append(i)
    classes=[annotation_category(r['label']) for r in rows]
    if len(packs)<4 or len(set(classes))<2:
        raise ValueError('请至少选 2 个类别、4 组不同图片。重复图和相似图按同组计算。')
    units=list(packs.values())
    random.Random(42701).shuffle(units)
    units.sort(key=len,reverse=True)
    counts=Counter(classes)
    targets=[p/100 for p in percent]
    totals=[0]*3
    used=[Counter() for _ in targets]
    for index,pack in enumerate(units):
        labels=Counter(classes[i] for i in pack)
        # Reserve space for two distinct training classes and both holdouts.
        missing=[i for i in (1,2) if not totals[i]]
        need=2-len(used[0])
        adds=bool(labels.keys()-used[0].keys())
        choices=[0,1,2]
        if need>0 and adds:
            choices=[0]
        elif len(units)-index<=len(missing)+max(0,need):
            choices=missing or [0]
        def cost(j):
            def delta(old,add,total):
                return (2*(old-targets[j]*total)+add)*add/total
            return 2*delta(totals[j],len(pack),len(rows))+sum(
                delta(used[j][k],v,counts[k]) for k,v in labels.items())
        slot=min(choices,key=cost)
        used[slot].update(labels)
        totals[slot]+=len(pack)
        key=rows[pack[0]]['sha256']
        for i in pack:rows[i].update(group=key,split=SPLITS[slot])
    if min(totals)==0 or len(used[0])<2:
        raise ValueError('可独立划分的样本不足，请再选择几个类别和不同场景。')
    return dict(zip(SPLITS,totals))

def prepare(request,folder):
    from team_learning import verified_rows,close_signature
    from lab_reference import create,exclusion
    spec=read(request)
    creating=spec.get('create_reference',False)
    selected=[]
    for source in spec['sources']:
        path=Path(source['path'])
        if creating and 'indices' not in source:
            from album import check_photo_path
            check_photo_path(str(path))
        rows=read_manifest(path)
        if sha(path)!=source['sha256']:raise ValueError('标注已变化，请返回训练数据管理刷新选图')
        if creating and 'indices' not in source:selected.extend(rows)
        else:selected.extend(rows[i] for i in source['indices'])
    if creating:
        create(folder,spec['name'],selected)
        return
    percent=ratios(spec['ratios'])
    bench=info=None
    if spec.get('exclude_reference'):
        bench,info=exclusion(spec['exclude_reference'])
    print(f'已选择 {len(selected)} 张，正在检查重复和相似图。',flush=True)
    rows,prints,excluded=verified_rows(selected,bench)
    counts=assign(rows,prints,percent,close_signature)
    folder.mkdir(parents=True,exist_ok=False)
    snapshot=folder/'本轮数据划分.csv'
    save_manifest(snapshot,rows)
    sources=[{k:v for k,v in source.items() if k!='indices'} for source in spec['sources']]
    write(folder/'计划.json',dict(name=spec['name'],ratios=percent,sources_local=sources,
          input_count=len(selected),excluded_reference=info,split_counts=counts,
          snapshot_sha256=sha(snapshot),excluded_counts=dict(excluded)))
    print('已保存方案',counts,flush=True)

if __name__=='__main__':
    try:prepare(Path(sys.argv[1]),Path(sys.argv[2]))
    except (OSError,ValueError) as exc:sys.exit(str(exc))
