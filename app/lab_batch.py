"""Same-image evaluation for native heads and verified T09/T10 research heads."""
import csv,sys,os,hashlib,json
from pathlib import Path
import lab_engine as e
from album import annotation_category,read_manifest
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
        if e.sha(p)!=e.read(folder/'计划.json')['snapshot_sha256']:raise ValueError('留出快照已修改，请重新划分')
        rows=[r for r in read_manifest(p) if r['split']=='test']
        if any(r['label_review']!='confirmed' for r in rows):raise ValueError('留出集含未经人工确认的标签')
    if not rows or len(set(r['sha256'] for r in rows))!=len(rows):raise ValueError('留出集为空或包含重复图片')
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

def historical_features(rows,multi):
    from PIL import Image,ImageOps
    from round4_model import Features
    import numpy as np
    from torch.nn.functional import normalize
    net=Features(ROOT)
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
        if multi:
            bars=[];crops=[];small=[];detail=[]
            for r in part:
                im=photo(r,448)
                w,h=im.size;strip=max(1,min(h//2,max(1,w//2)))
                panel=Image.new('RGB',(224,224))
                for j,y in enumerate([0,h-strip]):
                    panel.paste(im.crop((0,y,w,y+strip)).resize((224,112),Image.Resampling.BICUBIC),(0,112*j))
                bars.append(panel)
                detail.append(im.resize((336,336),Image.Resampling.BICUBIC))
                im.thumbnail((640,960));small.append(im)
                w,h=im.size;side=min(w,h)
                crops.extend([im.crop((0,0,side,side)),im.crop((w-side,h-side,w,h))])
            alt=net.batch(small)[:,768:]
            full=torch.cat([full,embed(detail,336)*.55,embed(bars)*.4,embed(crops).reshape(len(part),-1)*.45,alt*.55],1)
        chunks.append(full)
        print(f'已处理视觉特征 {start+len(part)}/{len(rows)}',flush=True)
    return torch.cat(chunks)

def text_features(rows,idf):
    from lab_ocr import build,extract
    from torch.nn.functional import normalize
    engine=build()
    tf=torch.zeros(len(rows),4096);cues=[];layout=[]
    for i,r in enumerate(rows):
        data=extract(r['path'],engine)
        for k,n in data['tokens'].items():tf[i,int(k)]=n
        cues.append(data['cues']);layout.append(data['layout'])
        print(f'已处理 OCR {i+1}/{len(rows)}',flush=True)
    return torch.cat([normalize(tf.log1p()*idf),torch.tensor(cues)*.7,torch.tensor(layout,dtype=torch.float32)*.3],1)

def predict(rows,weights):
    for r in rows:
        if e.sha(r['path'])!=r['sha256']:raise ValueError('原图变化，请重新生成快照')
    models={w['key']:load(w) for w in weights}
    if not models or len(models)!=len(weights):raise ValueError('请选择不同的权重')
    result={}
    with torch.inference_mode():
        if set(models)&set(ARCH):
            print('正在加载历史模型的 SigLIP 特征提取器',flush=True)
            features=historical_features(rows,T10 in models)
            for key in ARCH:
                if key not in models:continue
                m=models[key]
                x=features[:,:768] if key==T09 else torch.cat([features,text_features(rows,m['idf'])*.45],1)
                logits=((x-m['mean'])*m['scale'])@m['W']+m['bias']
                result[key]=logits[:,m['order']].argmax(1)
        if set(models)-set(ARCH):
            native=e.features(rows)
            for key in set(models)-set(ARCH):result[key]=models[key](native).argmax(1)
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

def run(job):
    rows=dataset(job)
    y=torch.tensor([e.NAMES.index(annotation_category(r['label'])) for r in rows])
    version=hashlib.sha256(json.dumps(sorted((r['sha256'],annotation_category(r['label'])) for r in rows)).encode()).hexdigest()
    weights=job['weights']
    results=predict(rows,weights)
    dest=Path(job['out'])
    base=job.get('reference')
    if base and base not in results:raise ValueError('对照不在本轮权重中')
    entries=[]
    for w in weights:
        k=w['key'];p=results[k]
        record=dict(pipeline=e.PIPE,labels=e.NAMES,author=job['author'],date=dest.name,test_version=version,
                    batch_id=dest.name,known_overlap=overlap(k,rows),model_type=ARCH.get(k,'工作台'),candidate_sha256=k,candidate=e.metrics(p,y),
                    dataset_kind='历史人工回归' if job.get('historical') else '个人留出',baseline_sha256=None)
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
