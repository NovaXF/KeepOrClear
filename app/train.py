"""Single-label baseline and transfer learning. No automatic test-set tuning."""
import argparse
import hashlib
import json
import random
import os
from pathlib import Path
import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader
from torchvision import models, transforms
from PIL import Image, ImageOps
from album import unusable_for_training
from album import LABELS, model_version, read_manifest, save_manifest
os.environ.setdefault('TORCH_HOME',str(Path(__file__).resolve().parent.parent/'runtime/torch-cache'))

def views(im, mode):
    yield im
    if mode == 'tiles' and im.height > im.width*2:
        size = min(im.height, im.width*2)
        # At most six overlapping local views, processed sequentially.
        count = min(6, max(2, (im.height+size-1)//size))
        for i in range(count):
            top = round((im.height-size)*i/(count-1))
            yield im.crop((0, top, im.width, top+size))

def transform(im):
    im = ImageOps.pad(im, (224,224), color=(255,255,255))
    return transforms.functional.normalize(transforms.functional.to_tensor(im), [.485,.456,.406], [.229,.224,.225])

class Images(Dataset):
    def __init__(self, rows): self.rows = rows
    def __len__(self): return len(self.rows)
    def __getitem__(self, i):
        r = self.rows[i]
        with Image.open(r['path']) as im:
            x = transform(ImageOps.exif_transpose(im).convert('RGB'))
        return x, LABELS.index(r['label'])

def build(name, pretrained=False):
    if name == 'cnn':
        return nn.Sequential(nn.Conv2d(3,16,3,padding=1), nn.ReLU(), nn.MaxPool2d(2), nn.Conv2d(16,32,3,padding=1), nn.ReLU(), nn.AdaptiveAvgPool2d(1), nn.Flatten(), nn.Linear(32,len(LABELS)))
    model = models.resnet18(weights=models.ResNet18_Weights.DEFAULT if pretrained else None)
    model.fc = nn.Linear(model.fc.in_features, len(LABELS))
    return model

def metrics(truth, pred):
    matrix = [[0]*len(LABELS) for _ in LABELS]
    for t,p in zip(truth,pred): matrix[t][p] += 1
    per_class = {}
    for i,label in enumerate(LABELS):
        tp = matrix[i][i]; support = sum(matrix[i]); predicted = sum(row[i] for row in matrix)
        precision = tp/predicted if predicted else 0
        recall = tp/support if support else 0
        per_class[label] = dict(precision=precision, recall=recall, f1=2*precision*recall/(precision+recall) if precision+recall else 0, support=support)
    return dict(accuracy=sum(t==p for t,p in zip(truth,pred))/len(truth), macro_f1=sum(v['f1'] for v in per_class.values())/len(LABELS), per_class=per_class, confusion_matrix=matrix, labels=LABELS)

def validate(rows):
    seen = {}; hashes = {}; group_labels={}
    for r in rows:
        if not r['split']: continue
        if unusable_for_training(r):raise ValueError('划分中含模糊误拍图片，请重新划分数据集')
        if r['split'] not in {'train','val','test'} or r['error'] or r['label'] not in LABELS or r['disputed'] not in {'','0','false','否'}:
            raise ValueError('划分包含无效/争议样本')
        for field, registry in [('group',seen),('sha256',hashes)]:
            if not r[field]: raise ValueError('分组/哈希缺失')
            if r[field] in registry and registry[r[field]] != r['split']:
                raise ValueError('检测到跨集合泄漏: '+field)
            registry[r[field]] = r['split']
        if r['group'] in group_labels and group_labels[r['group']]!=r['label']:
            raise ValueError('同组标签冲突，请复核')
        group_labels[r['group']]=r['label']

@torch.no_grad()
def evaluate(model, rows, device, mode='whole'):
    truth=[]; pred=[]; cases=[]; loss_total=0
    model.eval()
    for r in rows:
        with Image.open(r['path']) as source:
            im = ImageOps.exif_transpose(source).convert('RGB')
            probabilities = [model(transform(v).unsqueeze(0).to(device)).softmax(1)[0].cpu() for v in views(im,mode)]
        scores = torch.stack(probabilities).mean(0)
        truth.append(LABELS.index(r['label'])); pred.append(int(scores.argmax()))
        loss_total -= float(scores[truth[-1]].clamp_min(1e-12).log())
        cases.append({'id':r['id'],'truth':r['label'],'prediction':LABELS[pred[-1]],'score':float(scores.max()),'correct':truth[-1]==pred[-1]})
    if not truth: raise ValueError('评价集为空')
    return metrics(truth,pred)|{'loss':loss_total/len(truth),'cases':cases}

@torch.no_grad()
def predict_rows(model,rows,device,mode='whole',prediction_model=''):
    model.eval()
    for row in rows:
        row['prediction']='';row['score']='';row['prediction_model']=''
        if row['error']:continue
        try:
            with Image.open(row['path']) as source:
                im=ImageOps.exif_transpose(source).convert('RGB')
                scores=torch.stack([model(transform(v).unsqueeze(0).to(device)).softmax(1)[0].cpu() for v in views(im,mode)]).mean(0)
            row['prediction']=LABELS[int(scores.argmax())];row['score']=f'{float(scores.max()):.6f}'
            row['prediction_model']=prediction_model
        except (OSError,ValueError,Image.DecompressionBombError) as exc:
            row['error']='预测读取失败：'+str(exc)
    return rows

def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['train','evaluate','predict'])
    p.add_argument('manifest'); p.add_argument('output')
    p.add_argument('--model',choices=['cnn','resnet18'],default='cnn')
    p.add_argument('--checkpoint'); p.add_argument('--pretrained',action='store_true')
    p.add_argument('--epochs',type=int,default=10); p.add_argument('--batch',type=int,default=16)
    p.add_argument('--seed',type=int,default=42); p.add_argument('--lr',type=float,default=.0003)
    p.add_argument('--views',choices=['whole','tiles'],default='whole')
    p.add_argument('--subset',choices=['val','test'],default='val')
    p.add_argument('--pilot',action='store_true',help='AI初标流程试跑，允许部分类别缺样本；结果不是人工真值效果')
    a=p.parse_args()
    random.seed(a.seed); torch.manual_seed(a.seed)
    device='cuda' if torch.cuda.is_available() else 'cpu'
    rows=read_manifest(a.manifest)
    out=Path(a.output)
    if out.exists(): raise ValueError('输出路径已存在，请使用新名称')
    if a.action=='train':
        if a.epochs<1: raise ValueError('epochs必须大于0')
        validate(rows)
        training=[r for r in rows if r['split']=='train']; validation=[r for r in rows if r['split']=='val']
        for subset in [training,validation]:
            supported={r['label'] for r in subset}
            if not a.pilot and supported != set(LABELS): raise ValueError('训练/验证集需覆盖全部类别')
            if a.pilot and len(supported)<2:raise ValueError('流程试跑至少需要2个可划分类别')
        unreviewed=[r for r in training+validation if r.get('label_source','').startswith('ai') and r.get('label_review')!='confirmed']
        if unreviewed and not a.pilot:raise ValueError('含未经人工复核的AI初标，请用--pilot进行流程试跑')
        out.mkdir(parents=True)
        model=build(a.model,a.pretrained).to(device)
        optimizer=torch.optim.AdamW(model.parameters(),lr=a.lr)
        loader=DataLoader(Images(training),batch_size=a.batch,shuffle=True,num_workers=0)
        best=-1; history=[]
        config=vars(a)|{'device':device,'labels':LABELS,'manifest_sha256':hashlib.sha256(Path(a.manifest).read_bytes()).hexdigest(),'torch':torch.__version__,'training_support':{label:sum(r['label']==label for r in training) for label in LABELS},'evaluation_basis':'AI initial labels / pipeline only' if a.pilot else 'manifest annotations'}
        (out/'config.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf-8')
        for epoch in range(a.epochs):
            model.train(); loss_total=0
            for x,y in loader:
                optimizer.zero_grad(); loss=nn.functional.cross_entropy(model(x.to(device)),y.to(device)); loss.backward(); optimizer.step()
                loss_total+=loss.item()*len(y)
            result=evaluate(model,validation,device)
            record={'epoch':epoch+1,'train_loss':loss_total/len(training),'val':result}
            history.append(record); print(json.dumps(record,ensure_ascii=False),flush=True)
            (out/'history.json').write_text(json.dumps(history,ensure_ascii=False,indent=2),encoding='utf-8')
            if result['macro_f1']>best:
                best=result['macro_f1']; torch.save({'model':a.model,'labels':LABELS,'state':model.state_dict(),'pilot':a.pilot},out/'best.pt')
    else:
        if not a.checkpoint: raise ValueError('需要--checkpoint，仅加载自己信任的项目权重')
        ck=torch.load(a.checkpoint,map_location='cpu',weights_only=True)
        if ck['labels']!=LABELS: raise ValueError('权重标签不匹配')
        model=build(ck['model']).to(device); model.load_state_dict(ck['state']); model.eval()
        if a.action=='evaluate':
            validate(rows)
            pending=[r for r in rows if r['split']==a.subset and r.get('label_source','').startswith('ai') and r.get('label_review')!='confirmed']
            if (pending or ck.get('pilot',False)) and not a.pilot:raise ValueError('AI初标试跑模型/评价集需显式--pilot，不是独立人工真值测试')
            result=evaluate(model,[r for r in rows if r['split']==a.subset],device,a.views)
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_text(json.dumps(result|{'subset':a.subset,'views':a.views,'pilot':a.pilot,'evaluation_basis':'AI初标一致率，非人工真值准确率' if a.pilot else 'manifest annotations'},ensure_ascii=False,indent=2),encoding='utf-8')
        else:
            predict_rows(model,rows,device,a.views,model_version(ck['model'],a.checkpoint))
            save_manifest(out,rows)
            print(json.dumps({'predicted':sum(bool(r['prediction']) for r in rows),'read_errors':sum(bool(r['error']) for r in rows)},ensure_ascii=False))

if __name__=='__main__': main()
