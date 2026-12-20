"""Same-image evaluation for native heads and verified T09/T10 research heads."""
import csv,sys,os,hashlib,json
from pathlib import Path
import lab_engine as e
from album import annotation_category,read_manifest,check_photo_path
ROOT=Path(__file__).resolve().parents[1]
T09='7053aea2fb70d90d91d2ca7c8c876b78bdbc8d3cb8259ae9c53ac08173dc8bed'
T10='20bc1364a8b45a7dfaa233017cb4ff51c9bfd67e0a0ac7870a7785be6d665fb2'
ARCH={T09:'T09',T10:'T10'}

def historical(folder):
    with (folder/'训练快照.csv').open(encoding='utf-8-sig') as f:
        chosen=[r for r in csv.DictReader(f) if r['split']=='test' and r['human']=='1']
    files={r['sha256']:r['path'] for p in (folder/'标注结果').glob('训练集*.csv') for r in read_manifest(p)}
    if len(chosen)!=86:raise ValueError('历史人工回归清单不完整')
    return [dict(path=files[r['sha256']],sha256=r['sha256'],label=r['category']) for r in chosen]

def dataset(job):
    folder=Path(job['plan'])
    if job.get('historical'):rows=historical(folder)
    else:
        p=folder/'本轮数据划分.csv'
        if e.sha(p)!=e.read(folder/'计划.json')['snapshot_sha256']:raise ValueError('测试集快照已修改，请重新划分')
        rows=[r for r in read_manifest(p) if r['split']=='test']
        if any(r['label_review']!='confirmed' for r in rows):raise ValueError('测试集含未经人工确认的标签')
    if not rows or len(set(r['sha256'] for r in rows))!=len(rows):raise ValueError('测试集为空或包含重复图片')
    return rows

def load(w):
    key=w['key'];p=w['path']
    if key not in ARCH:return e.load_head(p,key)
    if e.sha(p)!=key:raise ValueError('权重文件已变化，请重新选择')
    m=torch.load(p,weights_only=True,map_location='cpu')
    labels=[annotation_category(c) for c in m['classes']]
    if sorted(labels)!=sorted(e.NAMES):raise ValueError('分类定义不匹配')
    m['order']=[labels.index(k) for k in e.NAMES]
    return m

BLOCKS={'full':768,'detail':768,'bars':768,'crops':1536,'alt':768,'ocr':4123}
TITLES={'full':'整图','detail':'高清','bars':'上下区域','crops':'局部裁剪','alt':'长图适配','ocr':'OCR 文字'}
def validate_blocks(keys):
    if not isinstance(keys,list) or 'full' not in keys or keys!=[k for k in BLOCKS if k in keys]:
        raise ValueError('特征配置不完整或顺序不匹配')
    return sum(BLOCKS[k] for k in keys)

def visual(rows,keys):
    from PIL import Image,ImageOps
    from round4_model import Features
    import numpy as np
    from torch.nn.functional import normalize
    net=Features(ROOT)
    print('已加载视觉模型',flush=True)
    def embed(images,size=224):
        arr=np.stack([np.array(im.resize((size,size),Image.Resampling.BICUBIC)) for im in images])
        x=torch.from_numpy(arr).to(net.device).permute(0,3,1,2).float()/127.5-1
        with torch.autocast('cuda',enabled=net.device=='cuda',dtype=torch.float16):
            out=net.net(pixel_values=x,interpolate_pos_encoding=size!=224).pooler_output
        return normalize(out.float()).cpu()
    def photo(row,size):
        with Image.open(row['path']) as im:
            im.draft('RGB',(size,size))
            return ImageOps.exif_transpose(im).convert('RGB')
    chunks=[]
    for start in range(0,len(rows),12):
        part=rows[start:start+12]
        full=embed([photo(r,500) for r in part])
        parts={'full':full}
        if set(keys)-{'full','ocr'}:
            bars=[];crops=[];small=[];detail=[]
            for r in part:
                im=photo(r,448)
                if 'bars' in keys:
                    w,h=im.size;strip=max(1,min(h//2,max(1,w//2)))
                    panel=Image.new('RGB',(224,224))
                    for j,y in enumerate([0,h-strip]):
                        panel.paste(im.crop((0,y,w,y+strip)).resize((224,112),Image.Resampling.BICUBIC),(0,112*j))
                    bars.append(panel)
                if 'detail' in keys:detail.append(im.resize((336,336),Image.Resampling.BICUBIC))
                im.thumbnail((640,960))
                if 'alt' in keys:small.append(im)
                if 'crops' in keys:
                    w,h=im.size;side=min(w,h)
                    crops.extend([im.crop((0,0,side,side)),im.crop((w-side,h-side,w,h))])
            if detail:parts['detail']=embed(detail,336)*.55
            if bars:parts['bars']=embed(bars)*.4
            if crops:parts['crops']=embed(crops).reshape(len(part),-1)*.45
            if small:parts['alt']=net.batch(small)[:,768:]*.55
        chunks.append(parts)
        print(f'已处理视觉特征 {start+len(part)}/{len(rows)}',flush=True)
    return {k:torch.cat([chunk[k] for chunk in chunks]) for k in chunks[0]}

def ocr_data(rows):
    print('开始识别文字',flush=True)
    from lab_ocr import build,extract
    engine=build()
    tf=torch.zeros(len(rows),4096);cues=[];layout=[]
    for i,r in enumerate(rows):
        data=extract(r['path'],engine)
        for k,n in data['tokens'].items():tf[i,int(k)]=n
        cues.append(data['cues']);layout.append(data['layout'])
        print(f'已处理 OCR {i+1}/{len(rows)}',flush=True)
    return tf,torch.tensor(cues)*.7,torch.tensor(layout,dtype=torch.float32)*.3

def legacy_head(w):
    m=load(w)
    keys=['full'] if w['key']==T09 else list(BLOCKS)
    order=m['order']
    head=torch.nn.Linear(validate_blocks(keys),len(e.NAMES))
    head.load_state_dict(dict(weight=m['W'][:,order].T,bias=m['bias'][order]))
    head.recipe=dict(ancestor=w['key'],blocks=keys,mean=m['mean'],scale=float(m['scale']),idf=m.get('idf'))
    return head

def matrices(rows,recipes,train=None):
    # Reuse the raw views and OCR once per batch, but keep each parent's own transforms.
    keys={k for rec in recipes if rec for k in rec['blocks']}
    if not keys:return [e.features(rows)]*len(recipes)
    for r in rows:
        if e.sha(r['path'])!=r['sha256']:raise ValueError('原图变化，请重新生成快照')
    with torch.no_grad():
        parts=visual(rows,keys)
        if 'ocr' in keys:tf,cues,layout=ocr_data(rows)
        native=e.features(rows) if None in recipes else None
        result=[]
        for rec in recipes:
            if rec is None:
                result.append(native)
                continue
            if 'ocr' in rec['blocks']:
                if 'idf' not in rec:
                    df=(tf[train]>0).sum(0)
                    rec['idf']=torch.log((1+len(train))/(1+df))+1
                words=torch.nn.functional.normalize(tf.log1p()*rec['idf'])
                parts['ocr']=torch.cat([words,cues,layout],1)*.45
            x=torch.cat([parts[k] for k in rec['blocks']],1)
            if 'mean' not in rec:rec['mean']=x[train].mean(0)
            result.append((x-rec['mean'])*rec['scale'])
    return result

def predict(rows,weights,origins=None):
    models={w['key']:e.load_head(w['path'],w['key']) for w in weights}
    if origins is not None:
        for key,m in models.items():
            if m.recipe and m.recipe.get('ancestor') in ARCH:origins[key]=m.recipe['ancestor']
    if not models or len(models)!=len(weights):raise ValueError('请选择不同的权重')
    with torch.inference_mode():
        xs=matrices(rows,[m.recipe for m in models.values()])
        result={k:m(x).argmax(1) for (k,m),x in zip(models.items(),xs)}
    for r in rows:
        if e.sha(r['path'])!=r['sha256']:raise ValueError('复测期间原图变化，结果未保存')
    return result

def overlap(key,rows):
    if key not in ARCH:return None
    pattern='第18轮*/训练快照.csv' if key==T09 else '第19轮*/训练快照.csv'
    path=next((ROOT/'训练迭代').glob(pattern),None)
    if not path:return None
    hashes={r['sha256'] for r in rows}
    try:
        with path.open(encoding='utf-8-sig') as f:
            saved={r['sha256']:r['split'] for r in csv.DictReader(f)}
        return {part:sum(saved.get(h)==part for h in hashes) for part in ('train','val','test')}
    except (KeyError,OSError,ValueError,csv.Error):return None

def local_overlap(key, rows, private):
    for file in (private/'train').glob('*/run.json'):
        try:
            if e.read(file)['candidate_sha256'] != key:continue
            folder=Path(e.read(file.parent/'local.json')['plan'])
            check_photo_path(str(folder))
            if folder.resolve().parent != (private.parent/'training-plans').resolve():continue
            snap=folder/'本轮数据划分.csv'
            if e.sha(snap)!=e.read(folder/'计划.json')['snapshot_sha256']:continue
            saved={r['sha256']:r['split'] for r in read_manifest(snap)}
            return {part:sum(saved.get(r['sha256'])==part for r in rows) for part in ('train','val','test')}
        except (OSError,ValueError,KeyError,TypeError):continue
    return None

def run(job):
    rows=dataset(job)
    plan={} if job.get('historical') else e.read(Path(job['plan'])/'计划.json')
    y=torch.tensor([e.NAMES.index(annotation_category(r['label'])) for r in rows])
    version=hashlib.sha256(json.dumps(sorted((r['sha256'],annotation_category(r['label'])) for r in rows)).encode()).hexdigest()
    weights=job['weights']
    origins={}
    results=predict(rows,weights,origins)
    dest=Path(job['out'])
    base=job.get('reference')
    if base and base not in results:raise ValueError('对照不在本轮权重中')
    entries=[]
    for w in weights:
        k=w['key'];p=results[k]
        record=dict(pipeline=e.PIPE,labels=e.NAMES,author=job['author'],date=dest.name,test_version=version,
                    batch_id=dest.name,ancestor=origins.get(k),known_overlap=overlap(origins.get(k,k),rows),model_type=ARCH.get(k,'工作台'),candidate_sha256=k,candidate=e.metrics(p,y),
                    dataset_kind='历史人工回归' if job.get('historical') else '个人留出',baseline_sha256=None)
        if plan.get('kind')=='reference':
            record.update(dataset_kind='自定义对照集',reference_name=plan['name'])
            own=local_overlap(k,rows,dest.parent.parent)
            if own is not None:
                record.update(known_overlap=own,local_overlap=True)
        if base and k!=base:
            b=results[base]
            record.update(baseline_sha256=base,baseline=e.metrics(b,y),fixed=int(((b!=y)&(p==y)).sum()),regressed=int(((b==y)&(p!=y)).sum()))
        entries.append(record)
        print(ARCH.get(k,k[:10]),record['candidate']['correct'],'/',len(y),flush=True)
    tmp=dest.with_name('.pending-'+dest.name)
    tmp.mkdir(parents=True,exist_ok=False)
    for i,r in enumerate(entries):e.write(tmp/f'{i:03}.json',r)
    tmp.rename(dest)
if __name__=='__main__':
    os.environ['HF_HUB_OFFLINE']='1'
    sys.path.append(str(ROOT/'runtime/team-deps'))
    import torch
    e.torch=torch
    torch.set_num_threads(4)
    run(e.read(Path(sys.argv[1])))
