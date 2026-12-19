"""13-class frozen SigLIP linear probe. CLI runs outside the Tk event loop."""
import sys, json, hashlib, os, re
from pathlib import Path
from datetime import datetime
from album import ANNOTATION_TAGS, annotation_category, read_manifest, save_manifest
HOME=Path(__file__).resolve().parent
NAMES=list(ANNOTATION_TAGS)
PIPE='koc-siglip224-linear-v1'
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
    m=torch.load(path,map_location='cpu',weights_only=True)
    if not isinstance(m,dict) or m.get('pipeline')!=PIPE or m.get('labels')!=NAMES:
        raise ValueError('仅支持本工作台生成的 13 类 SigLIP 权重')
    head=torch.nn.Linear(768,len(NAMES))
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
def run(job):
    out=Path(job['out'])
    weights=[load_head(x['path'],x['key']) for x in job['weights']]
    if job['mode']=='predict':
        rows=read_manifest(job['source'])
        valid=[r for r in rows if r['path'] and not r['error'] and Path(r['path']).is_file()]
        if not valid:raise ValueError('没有可预测的图片')
        scores=weights[0](features(valid)).softmax(1).detach()
        for r,v in zip(valid,scores):
            r.update(prediction=NAMES[int(v.argmax())],score=f'{float(v.max()):.6f}',prediction_model=PIPE+' '+job['weights'][0]['key'][:12])
        if out.exists():raise ValueError('请另选新文件名，原清单不会覆盖')
        save_manifest(out,rows)
        return
    folder=Path(job['plan'])
    plan=read(folder/'计划.json')
    snap=folder/'本轮数据划分.csv'
    if sha(snap)!=plan['snapshot_sha256']:raise ValueError('划分快照变化，请重新划分')
    training=job['mode']=='train'
    if training and any(sha(x['path'])!=x['sha256'] for x in plan['sources_local']):
        raise ValueError('标注已变化，请重新划分')
    rows=[r for r in read_manifest(snap) if training or r['split']=='test']
    test=[i for i,r in enumerate(rows) if r['split']=='test']
    if not test:raise ValueError('没有留出样本')
    version=hashlib.sha256(json.dumps(sorted((rows[i]['sha256'],annotation_category(rows[i]['label'])) for i in test)).encode()).hexdigest()
    x=features(rows)
    y=torch.tensor([NAMES.index(annotation_category(r['label'])) for r in rows])
    has_base=len(weights)==(1 if training else 2)
    record=dict(pipeline=PIPE,labels=NAMES,author=job['author'],date=out.name,test_version=version,
                baseline_sha256=job['weights'][-1]['key'] if has_base else None)
    if training:
        tr=[i for i,r in enumerate(rows) if r['split']=='train']
        val=[i for i,r in enumerate(rows) if r['split']=='val']
        torch.manual_seed(42701)
        head=torch.nn.Linear(x.shape[1],len(NAMES))
        if weights:head.load_state_dict(weights[0].state_dict())
        opt=torch.optim.AdamW(head.parameters(),lr=job['lr'])
        history=[];best=float('inf')
        for step in range(1,job['steps']+1):
            loss=torch.nn.functional.cross_entropy(head(x[tr]),y[tr])
            opt.zero_grad();loss.backward();opt.step()
            with torch.no_grad():
                vl=float(torch.nn.functional.cross_entropy(head(x[val]),y[val]))
                history.append([step,float(loss.detach()),vl])
                if vl<best:
                    best=vl;state={k:v.clone() for k,v in head.state_dict().items()};chosen=step
        head.load_state_dict(state)
        out.mkdir(parents=True)
        name=re.sub(r'[^\w-]','_',job['method'])[:24]+'.pt'
        torch.save(dict(pipeline=PIPE,labels=NAMES,state=state),out/name)
        record.update(candidate_sha256=sha(out/name),curve=history,best_step=chosen,
                      config=dict(method=job['method'],reason=job['reason'],split_counts=plan['split_counts'],
                                  excluded_counts=plan['excluded_counts'],learning_rate=job['lr'],steps=job['steps'],
                                  seed=42701,train_counts=torch.bincount(y[tr],minlength=len(NAMES)).tolist()))
        write(out/'local.json',dict(plan=str(folder),file=name))
    else:
        head=weights.pop(0)
        record.update(candidate_sha256=job['weights'][0]['key'])
    pred=head(x[test]).argmax(1)
    record['candidate']=metrics(pred,y[test])
    if weights:
        old=weights[0](x[test]).argmax(1)
        record.update(baseline=metrics(old,y[test]),fixed=int(((old!=y[test])&(pred==y[test])).sum()),
                      regressed=int(((old==y[test])&(pred!=y[test])).sum()))
    print('留出集正确数',record['candidate']['correct'],'/',len(test),flush=True)
    write(out/('run.json' if training else 'eval.json'),record)
if __name__=='__main__':
    os.environ['HF_HUB_OFFLINE']='1'
    sys.path.append(str(HOME.parent/'runtime/team-deps'))
    import torch
    torch.set_num_threads(4)
    run(read(Path(sys.argv[1])))
