"""Local-only selection and reproducible group-aware training snapshots."""
from collections import Counter,defaultdict
from pathlib import Path
import random
import sys
from album import check_photo_path,annotation_category,read_manifest,save_manifest,unusable_for_training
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

def ratios(values,fixed=False):
    try:
        parts=tuple(int(str(x)) for x in values)
    except (TypeError,ValueError):
        parts=()
    if len(parts)!=(2 if fixed else 3) or min(parts)<int(fixed) or sum(parts)!=100:
        if fixed:raise ValueError('训练、验证各填正整数，合计 100%')
        raise ValueError('训练、验证、测试请填 0 至 100 的整数，合计 100%')
    return parts

def grouped_indices(rows,fingerprints,similar):
    """Keep explicit groups and transitive near duplicates together."""
    parent=list(range(len(rows)))
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    groups={}
    for i,r in enumerate(rows):
        h=r.get('sha256')
        if h:parent[root(i)]=root(groups.setdefault(('hash',h),i))
        g=r['group']
        if g:parent[root(i)]=root(groups.setdefault(g,i))
        if fingerprints[i] is not None:
            for j in range(i):
                if similar(fingerprints[i],fingerprints[j]):parent[root(i)]=root(j)
    packs=defaultdict(list)
    for i in range(len(rows)):packs[root(i)].append(i)
    return list(packs.values())

def fixed_pool(rows,prints,bench,similar,excluded):
    # Check entire connected groups before removing any duplicates.
    tests=bench['rows']
    groups=grouped_indices(rows+tests,prints+bench['fingerprints'],similar)
    hashes=set(bench['hashes'])
    blocked=set()
    for pack in groups:
        roles={tests[i-len(rows)]['split'] for i in pack if i>=len(rows)}
        if len(roles)>1:
            raise ValueError('验证集和测试集含相同、同组或高度相似的图片，请更换评测集。')
        if any(i>=len(rows) or rows[i]['sha256'] in hashes for i in pack):
            blocked.update(i for i in pack if i<len(rows))
    excluded['benchmark_overlap']+=len(blocked)
    return ([r for i,r in enumerate(rows) if i not in blocked],
            [p for i,p in enumerate(prints) if i not in blocked])

def assign(rows,fingerprints,percent,similar,fixed=False):
    percent=ratios(percent,fixed)
    units=grouped_indices(rows,fingerprints,similar)
    classes=[annotation_category(r['label']) for r in rows]
    active=[i for i,p in enumerate(percent) if p]
    partial=0 in percent
    if len(units)<len(active):
        raise ValueError('独立图片组不足，请增加图片或将不需要的比例设为 0%。')
    if not partial and (len(units)<(3 if fixed else 4) or len(set(classes))<2):
        if fixed:raise ValueError('排除固定测试集及相似图后，训练和验证至少需要 2 个类别、3 组不同图片。')
        raise ValueError('请至少选 2 个类别、4 组不同图片。重复图和相似图按同组计算。')
    random.Random(42701).shuffle(units)
    units.sort(key=len,reverse=True)
    counts=Counter(classes)
    targets=[p/100 for p in percent]
    totals=[0]*len(targets)
    used=[Counter() for _ in targets]
    for index,pack in enumerate(units):
        labels=Counter(classes[i] for i in pack)
        # Reserve space for two distinct training classes and all holdouts.
        missing=[i for i in active if (partial or i) and not totals[i]]
        need=0 if partial else 2-len(used[0])
        adds=bool(labels.keys()-used[0].keys())
        choices=active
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
    if any(not totals[i] for i in active) or (not partial and len(used[0])<2):
        raise ValueError('可独立划分的样本不足，请再选择几个类别和不同场景。')
    return dict(zip(SPLITS,totals))

def prepare(request,folder):
    from team_learning import verified_rows,close_signature
    from lab_reference import create,exclusion
    spec=read(request)
    creating=spec.get('create_reference',False)
    selected=[]
    for source in spec['sources']:
        check_photo_path(source['path'])
        path=Path(source['path'])
        if creating and 'indices' not in source:
            from lab_reference import check_import
            check_import(path)
        rows=read_manifest(path)
        if sha(path)!=source['sha256']:raise ValueError('标注已变化，请返回训练数据管理刷新选图')
        if creating and 'indices' not in source:selected.extend(rows)
        else:selected.extend(rows[i] for i in source['indices'])
    if spec.get('member') and (spec.get('batch_sets') or creating):
        from lab_portable import remember
        for r in selected:remember(r,spec['member'],spec['name'])
    if creating and spec.get('collection'):
        from tempfile import TemporaryDirectory
        names=spec['collection']
        if not set(names)<=set(SPLITS) or {r['split'] for r in selected}!=set(names):
            raise ValueError('CSV 中的用途与预览不一致，请重新导入')
        folder.parent.mkdir(parents=True,exist_ok=True)
        staging=folder.parent.parent/'staging'
        staging.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=staging) as tmp:
            bundle=Path(tmp)/'data'
            for role,name in names.items():
                part=[r for r in selected if r['split']==role]
                if len({r['sha256'] for r in part})!=len(part):
                    raise ValueError('同一子集中存在重复图片，请检查 CSV')
                create(bundle/role,name,part,role,'CSV 导入')
            write(bundle/'collection.json',dict(name=spec['name']))
            bundle.rename(folder)
        print('已导入组合',spec['name'],len(selected),'张',flush=True)
        return
    if creating:
        imported=any('indices' not in src for src in spec['sources'])
        create(folder,spec['name'],selected,spec.get('role','test'),
               'CSV 导入' if imported else '本地选图')
        return
    training=spec.get('training')
    if training:
        if selected or not spec.get('evaluation'):raise ValueError('组合方案需要三份独立清单')
        part,meta=exclusion(training['path'],'train')
        if meta['snapshot_sha256']!=training['snapshot_sha256']:raise ValueError('训练集已变化，请重新选择')
        selected=part['rows']
    fixed=spec.get('fixed_reference')
    pair=spec.get('evaluation')
    if pair is not None and (not isinstance(pair,dict) or set(pair)!={'val','test'} or fixed or spec.get('exclude_reference')):
        raise ValueError('固定评测需要分别选择验证集和测试集')
    percent=None if pair else ratios(spec['ratios'],bool(fixed))
    if percent and 0 in percent and not spec.get('batch_sets'):
        raise ValueError('完整训练方案需要训练、验证、测试三份数据。')
    bench=info=None
    evaluation={}
    if pair:
        bench=dict(rows=[],hashes=[],fingerprints=[])
        for role,item in pair.items():
            part,meta=exclusion(item['path'],role)
            if meta['snapshot_sha256']!=item['snapshot_sha256']:
                raise ValueError('评测集已变化，请重新选择')
            evaluation[role]=dict(name=meta['name'],count=len(part['rows']),snapshot_sha256=meta['snapshot_sha256'])
            for key in bench:bench[key].extend(part[key])
    elif fixed:
        bench,info=exclusion(fixed)
        if info['snapshot_sha256']!=spec.get('reference_sha256'):
            raise ValueError('固定测试集已变化，请重新选择')
    elif spec.get('exclude_reference'):
        bench,info=exclusion(spec['exclude_reference'])
    print(f'已选择 {len(selected)} 张，正在检查重复和相似图。',flush=True)
    rows,prints,excluded=verified_rows(selected,None if fixed or pair else bench)
    if fixed or pair:
        if any(sha(r['path'])!=r['sha256'] for r in rows):
            raise ValueError('选中原图已变化，请重新确认标注')
        rows,prints=fixed_pool(rows,prints,bench,close_signature,excluded)
    if pair:
        if len({annotation_category(r['label']) for r in rows})<2:
            raise ValueError('排除评测集及相似图片后，训练图片至少需要覆盖两个类别。')
        for r in rows:r['split']='train'
        rows.extend(bench['rows'])
        counts=dict(Counter(r['split'] for r in rows))
    else:
        counts=assign(rows,prints,percent,close_signature,bool(fixed))
    if fixed:
        rows.extend(dict(r,split='test') for r in bench['rows'])
        counts['test']=len(bench['rows'])
    if spec.get('batch_sets'):
        # Publish requested lists together only after every image has passed validation.
        staging=folder.parent.parent/'staging'/folder.name
        for role in SPLITS:
            if not counts[role]:continue
            create(staging/role,spec['name'],[r for r in rows if r['split']==role],role,'本地划分')
        folder.parent.mkdir(parents=True,exist_ok=True)
        staging.rename(folder)
        print('已创建数据集',{k:n for k,n in counts.items() if n},flush=True)
        return
    folder.mkdir(parents=True,exist_ok=False)
    snapshot=folder/'本轮数据划分.csv'
    save_manifest(snapshot,rows)
    sources=[{k:v for k,v in source.items() if k!='indices'} for source in spec['sources']]
    write(folder/'计划.json',dict(name=spec['name'],origin='本地组合' if pair else '本地划分',ratios=percent,sources_local=sources,
          input_count=len(selected),excluded_reference=None if fixed else info,split_counts=counts,
          fixed_reference=info if fixed else None,evaluation=evaluation,training=training,
          snapshot_sha256=sha(snapshot),excluded_counts=dict(excluded)))
    print('已保存方案',counts,flush=True)

if __name__=='__main__':
    try:prepare(Path(sys.argv[1]),Path(sys.argv[2]))
    except (OSError,ValueError) as exc:sys.exit(str(exc))
