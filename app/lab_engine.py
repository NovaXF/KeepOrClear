"""13-class frozen SigLIP linear probe. CLI runs outside the Tk event loop."""
import sys, json, hashlib, os, re
from pathlib import Path
from datetime import datetime
from album import ANNOTATION_TAGS, annotation_category, read_manifest, save_manifest
HOME=Path(__file__).resolve().parent
NAMES=list(ANNOTATION_TAGS)
PIPE='koc-siglip224-linear-v1'
FLEX='koc-siglip-views-linear-v2'
def split_versions(rows):
    parts={part:[] for part in ('train','val','test')}
    for r in rows:
        parts[r['split']].append((r['sha256'],annotation_category(r['label'])))
    return {k:hashlib.sha256(json.dumps(sorted(v)).encode()).hexdigest() for k,v in parts.items()}

def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def read(p):
    if p.stat().st_size>2000000:raise ValueError('记录过大')
    return json.loads(p.read_text('utf-8-sig'))
def write(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),'utf8')
    tmp.replace(p)
def load_head(path,key):
    if sha(path)!=key:raise ValueError('权重指纹已变化，请刷新权重库')
    import lab_batch as batch
    batch.torch=torch
    if key in batch.ARCH:return batch.legacy_head(dict(key=key,path=path))
    m=torch.load(path,map_location='cpu',weights_only=True)
    if not isinstance(m,dict) or m.get('pipeline') not in (PIPE,FLEX) or m.get('labels')!=NAMES:
        raise ValueError('权重格式或分类定义不兼容')
    recipe=None
    dim=768
    if m['pipeline']==FLEX:
        recipe=m['recipe']
        dim=batch.validate_blocks(recipe['blocks'])
        if recipe.get('ancestor') not in (None,*batch.ARCH):raise ValueError('历史来源标记无效')
        if recipe['mean'].shape!=(dim,) or recipe['scale']!=10.0:raise ValueError('特征标准化参数不匹配')
        if 'ocr' in recipe['blocks'] and recipe['idf'].shape!=(4096,):raise ValueError('OCR 参数不匹配')
    head=torch.nn.Linear(dim,len(NAMES))
    head.recipe=recipe
    head.load_state_dict(m['state'])
    return head
def features(rows):
    from PIL import Image,ImageOps
    from transformers import SiglipVisionModel, SiglipImageProcessor
    path=HOME.parent/'runtime/siglip-base-patch16-224'
    device='cuda' if torch.cuda.is_available() else 'cpu'
    print('正在加载本地 SigLIP · '+device,flush=True)
    processor=SiglipImageProcessor.from_pretrained(path,local_files_only=True)
    net=SiglipVisionModel.from_pretrained(path,local_files_only=True,use_safetensors=True).to(device).eval()
    print('已加载视觉模型',flush=True)
    chunks=[]
    with torch.no_grad():
        for i in range(0,len(rows),12):
            images=[]
            for row in rows[i:i+12]:
                if sha(row['path'])!=row['sha256']:raise ValueError('图片内容已变化，请更新清单')
                with Image.open(row['path']) as im:images.append(ImageOps.exif_transpose(im).convert('RGB'))
            pixels=processor(images=images,return_tensors='pt').pixel_values.to(device)
            chunks.append(torch.nn.functional.normalize(net(pixels).pooler_output,dim=1).cpu()*10)
            print(f'已处理 {i+len(images)} / {len(rows)} 张',flush=True)
    return torch.cat(chunks)
def metrics(pred,y):
    n=len(NAMES)
    cm=torch.bincount(y*n+pred,minlength=n*n).reshape(n,n)
    support=cm.sum(1)
    f1=2*cm.diag()/(support+cm.sum(0)).clamp_min(1)
    return dict(n=len(y),correct=int(cm.diag().sum()),accuracy=float(cm.diag().sum())/len(y),
                macro_f1=float(f1[support>0].mean()),matrix=cm.tolist())
def training_hardware():
    """Report the local worker's devices without storing identifiers in results."""
    import platform, subprocess
    cpu = ''
    try:
        if sys.platform == 'win32':
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                    r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
                cpu = winreg.QueryValueEx(key,'ProcessorNameString')[0]
        elif sys.platform.startswith('linux'):
            for line in Path('/proc/cpuinfo').read_text().splitlines():
                if line.startswith('model name'):
                    cpu = line.partition(':')[2]
                    break
    except (OSError,ValueError):
        pass
    cpu = ' '.join((cpu or platform.processor() or platform.machine()).split())
    info = dict(cpu=cpu or '型号未知',gpu=None,index=None)
    if not torch.cuda.is_available():
        return info
    info['gpu']='CUDA 显卡'
    try:
        props=torch.cuda.get_device_properties(torch.cuda.current_device())
        info['gpu']=props.name
        # CUDA_VISIBLE_DEVICES can reorder cards. Match locally, emit only the index.
        uid=str(getattr(props,'uuid','')).removeprefix('GPU-').lower()
        cards=subprocess.check_output(['nvidia-smi','--query-gpu=index,uuid','--format=csv,noheader'],
                timeout=2,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        pairs=[line.split(',') for line in cards.decode().splitlines()]
        for idx,card in pairs:
            if (uid and uid==card.strip().removeprefix('GPU-').lower()) or len(pairs)==1:
                info['index']=int(idx)
                break
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
        pass
    return info


def progress(stage,**fields):
    print('@progress '+json.dumps(dict(stage=stage,**fields),allow_nan=False),flush=True)

def run(job):
    from time import monotonic
    started=monotonic()
    import lab_batch as batch
    batch.torch=torch
    out=Path(job['out'])
    weights=[load_head(x['path'],x['key']) for x in job['weights']]
    if job['mode']=='predict':
        rows=read_manifest(job['source'])
        valid=[r for r in rows if r['path'] and not r['error'] and Path(r['path']).is_file()]
        if not valid:raise ValueError('没有可预测的图片')
        scores=weights[0](batch.matrices(valid,[weights[0].recipe])[0]).softmax(1).detach()
        for r,v in zip(valid,scores):
            r.update(prediction=NAMES[int(v.argmax())],score=f'{float(v.max()):.6f}',prediction_model=(FLEX if weights[0].recipe else PIPE)+' '+job['weights'][0]['key'][:12])
        if out.exists():raise ValueError('请另选新文件名，原清单不会覆盖')
        save_manifest(out,rows)
        return
    folder=Path(job['plan'])
    if job['mode']=='train' and job.get('selection'):
        from lab_dataset import prepare
        prepare(Path(job['selection']),folder)
    plan=read(folder/'计划.json')
    snap=folder/'本轮数据划分.csv'
    if sha(snap)!=plan['snapshot_sha256']:raise ValueError('划分快照变化，请重新划分')
    training=job['mode']=='train'
    if training and any(sha(x['path'])!=x['sha256'] for x in plan['sources_local']):
        raise ValueError('标注已变化，请重新划分')
    rows=[r for r in read_manifest(snap) if training or r['split']=='test']
    test=[i for i,r in enumerate(rows) if r['split']=='test']
    if not test:raise ValueError('没有测试样本')
    versions=split_versions(rows)
    version=versions['test']
    tr=[i for i,r in enumerate(rows) if r['split']=='train']
    blocks=job.get('blocks',['full'])
    if weights:
        recipe=weights[0].recipe
    else:
        batch.validate_blocks(blocks)
        recipe=None if blocks==['full'] else dict(blocks=blocks,scale=10.)
    pipeline=FLEX if recipe else PIPE
    ancestor=recipe.get('ancestor') if recipe else None
    if ancestor in batch.ARCH:
        overlap=batch.overlap(ancestor,[rows[i] for i in test])
        if overlap:
            print('测试集与',batch.ARCH[ancestor],'原训练、验证重合',overlap['train']+overlap['val'],'张',flush=True)
        else:print('无法核实历史训练重合情况',flush=True)
    recipes=[recipe] if training else [w.recipe for w in weights]
    if training:
        method=job.get('method')
        if not method:
            keys=recipe['blocks'] if recipe else ['full']
            view='多视图' if set(keys)-{'full','ocr'} else '整图'
            if 'ocr' in keys:view+='+OCR'
            method=view+' · '+out.name[4:8]+'-'+out.name[9:15]
        progress(0,ocr=bool(recipe and 'ocr' in recipe['blocks']),name=method,total=len(rows),hardware=training_hardware())
    xs=batch.matrices(rows,recipes,tr)
    x=xs[0]
    y=torch.tensor([NAMES.index(annotation_category(r['label'])) for r in rows])
    has_base=len(weights)==(1 if training else 2)
    record=dict(pipeline=pipeline,labels=NAMES,author=job['author'],date=out.name,test_version=version,
                baseline_sha256=job['weights'][-1]['key'] if has_base else None)
    if ancestor in batch.ARCH:
        record.update(ancestor=ancestor,known_overlap=overlap)
    if training:
        progress(3)
        human=bool(job.get('human_weight'))
        sample_weights=torch.tensor([.65 if human and rows[i].get('label_source','').startswith('ai') else 1. for i in tr])
        print('训练特征',recipe['blocks'] if recipe else ['full'],x.shape[1],'维，AI 来源降权',int((sample_weights<1).sum()),'张',flush=True)
        val=[i for i,r in enumerate(rows) if r['split']=='val']
        torch.manual_seed(42701)
        head=torch.nn.Linear(x.shape[1],len(NAMES))
        if weights:head.load_state_dict(weights[0].state_dict())
        opt=torch.optim.AdamW(head.parameters(),lr=job['lr'])
        history=[];accuracy=[];best=float('inf')
        emitted=0;last=monotonic()
        train_x,train_y=x[tr],y[tr]
        val_x,val_y=x[val],y[val]
        normalizer=sample_weights.sum()
        def train_loss(logits):
            losses=torch.nn.functional.cross_entropy(logits,train_y,reduction='none')
            return (losses*sample_weights).sum()/normalizer
        logits=head(train_x)
        for step in range(1,job['steps']+1):
            opt.zero_grad();train_loss(logits).backward();opt.step()
            # Measure both sets with the same updated parameters. Reuse logits next step.
            logits=head(train_x)
            with torch.no_grad():
                valid=head(val_x)
                vl=float(torch.nn.functional.cross_entropy(valid,val_y))
                history.append([step,float(train_loss(logits)),vl])
                accuracy.append([step,float((logits.argmax(1)==train_y).float().mean()),
                                 float((valid.argmax(1)==val_y).float().mean())])
                if vl<best:
                    best=vl;state={k:v.clone() for k,v in head.state_dict().items()};chosen=step
            now=monotonic()
            if step==1 or step==job['steps'] or now-last>=.08:
                progress(3,loss=history[emitted:],acc=accuracy[emitted:],best=chosen)
                last=now;emitted=step
        progress(4)
        head.load_state_dict(state)
    else:
        head=weights.pop(0)
        record.update(candidate_sha256=job['weights'][0]['key'])
    pred=head(x[test]).argmax(1)
    record['candidate']=metrics(pred,y[test])
    if weights:
        old=weights[0](xs[-1][test]).argmax(1)
        record.update(baseline=metrics(old,y[test]),fixed=int(((old!=y[test])&(pred==y[test])).sum()),
                      regressed=int(((old==y[test])&(pred!=y[test])).sum()))
    print('测试集正确数',record['candidate']['correct'],'/',len(test),flush=True)
    if training:
        progress(5)
        out.mkdir(parents=True)
        name=re.sub(r'[^\w-]','_',method)[:24]+'.pt'
        if job.get('memo'):
            record['memo']=dict(author=job['author'],created_at=job['memo_time'],text=job['memo'])
        torch.save(dict(pipeline=pipeline,labels=NAMES,state=state,recipe=recipe),out/name)
        record.update(candidate_sha256=sha(out/name),curve=history,best_step=chosen,
                      config=dict(split_versions=versions,blocks=recipe['blocks'] if recipe else ['full'],dimensions=x.shape[1],
                                  human_weight=human,ai_weight=.65 if human else 1.,ai_downweighted=int((sample_weights<1).sum()),
                                  method=method,reason=job.get('reason',''),split_counts=plan['split_counts'],
                                  excluded_counts=plan['excluded_counts'],learning_rate=job['lr'],steps=job['steps'],
                                  seed=42701,train_counts=torch.bincount(y[tr],minlength=len(NAMES)).tolist()))
        write(out/'local.json',dict(plan=str(folder),file=name))
        record.update(accuracy_curve=accuracy,elapsed_seconds=round(monotonic()-started,3))
    write(out/('run.json' if training else 'eval.json'),record)
if __name__=='__main__':
    sys.modules['lab_engine']=sys.modules[__name__]
    os.environ['HF_HUB_OFFLINE']='1'
    sys.path.append(str(HOME.parent/'runtime/team-deps'))
    import torch
    torch.set_num_threads(4)
    run(read(Path(sys.argv[1])))
