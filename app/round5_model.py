"""Local twelve-class album inference, round five."""
import numpy as np
from PIL import Image, ImageOps
import torch
from torch.nn.functional import normalize
from round4_model import Features, probabilities

def geometry(images):
    rows=[]
    for im in images:
        w,h=im.size
        v=np.log(h/w)
        a=np.asarray(im.resize((32,64))).astype('float32')/255
        r,g,b=a.transpose(2,0,1)
        green=((g-r>.08)&(g-b>.14)&(r>.38)&(r<.88)&(g>.68))
        rows.append(np.r_[np.exp(-((v-np.arange(-1.4,1.7,.12))/.11)**2),v,
                         green.mean(0)[16:].mean()*8,green.mean(0)[:16].mean()*8,
                         (a.min(2)>.91).mean(),(a.max(2)<.15).mean()])
    return torch.tensor(np.stack(rows),dtype=torch.float32)

class Classifier:
    def __init__(self,root,path):
        from torchvision.models import resnet18
        self.model=torch.load(path,map_location='cpu',weights_only=True)
        self.labels=self.model['labels']
        self.encoder=Features(root)
        self.device=self.encoder.device
        self.res=resnet18(weights=None)
        weight=root/'runtime/torch-cache/hub/checkpoints/resnet18-f37072fd.pth'
        self.res.load_state_dict(torch.load(weight,weights_only=True,map_location='cpu'))
        self.res.fc=torch.nn.Identity()
        self.res.eval().to(self.device)
        self.mu=torch.tensor([.485,.456,.406],device=self.device)
        self.sd=torch.tensor([.229,.224,.225],device=self.device)

    @torch.inference_mode()
    def predict(self,images):
        views=[]
        for im in images:
            w,h=im.size
            side=min(w,h)
            views.extend([im,im.crop((0,0,w,int(w*1.9))) if h>2*w else ImageOps.pad(im,(224,224),color='white'),
                          im.crop((0,0,side,side)),im.crop((w-side,h-side,w,h))])
        return self.finish(images,self.encode(views).reshape(len(images),-1))

    def encode(self,views):
        arr=np.stack([np.asarray(v.resize((224,224),Image.Resampling.BICUBIC)) for v in views])
        pixels=torch.from_numpy(arr).to(self.device).permute(0,3,1,2).float()/127.5-1
        with torch.autocast('cuda',enabled=self.device=='cuda',dtype=torch.float16):
            output=self.encoder.net(pixel_values=pixels).pooler_output
        return normalize(output.float())

    def finish(self,images,vectors):
        rgb=np.stack([np.asarray(im.resize((224,224),Image.Resampling.BILINEAR)) for im in images])
        res_input=(torch.from_numpy(rgb).to(self.device)/255-self.mu)/self.sd
        texture=normalize(self.res(res_input.permute(0,3,1,2)))
        w=self.model['features']
        visual=torch.cat([vectors[:,:1536]*w['base'],texture*w['res'],vectors[:,1536:]*w['crops']],1)
        x=torch.cat([visual.cpu(),geometry(images)*w['geom']],1)
        return probabilities(x,self.model)
    def classify(self,image):
        p=self.predict([image])[0]
        return self.labels[int(p.argmax())],float(p.max())



class Cascade(Classifier):
    threshold = .80

    def __init__(self, root, path, standard):
        super().__init__(root, path)
        self.standard = torch.load(standard, map_location='cpu', weights_only=True)
        if self.standard['labels'] != self.labels:
            raise ValueError('两轮模型分类顺序不一致，无法智能分流。')

    @torch.inference_mode()
    def route(self, images):
        base = self.encoder.batch(images)
        scores = probabilities(base, self.standard)
        hard = scores.amax(1) < self.threshold
        if hard.any():
            subset = [images[i] for i in hard.nonzero().flatten().tolist()]
            views = []
            for im in subset:
                w, h = im.size
                side = min(w, h)
                views.extend([im.crop((0, 0, side, side)), im.crop((w-side, h-side, w, h))])
            crops = self.encode(views).reshape(len(subset), -1)
            vectors = torch.cat([base[hard].to(self.device), crops], 1)
            scores[hard] = self.finish(subset, vectors)
        return scores, hard.tolist()

    def predict(self, images):
        return self.route(images)[0]
