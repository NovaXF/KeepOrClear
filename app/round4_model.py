from pathlib import Path
import torch
from torch.nn.functional import normalize
from PIL import Image,ImageOps
import numpy as np

class Features:
    def __init__(self,root):
        from transformers import SiglipVisionModel
        self.device='cuda' if torch.cuda.is_available() else 'cpu'
        self.net=SiglipVisionModel.from_pretrained(str(root/'runtime/siglip-base-patch16-224'),local_files_only=True,use_safetensors=True).eval().to(self.device)

    @torch.inference_mode()
    def batch(self,images):
        views=[]
        for im in images:
            w,h=im.size
            views.extend([im,im.crop((0,0,w,min(h,int(w*1.9)))) if h>2*w else ImageOps.pad(im,(224,224),color='white')])
        arr=np.stack([np.asarray(v.resize((224,224),Image.Resampling.BICUBIC)) for v in views])
        pixels=torch.from_numpy(arr).to(self.device).permute(0,3,1,2).float()/127.5-1
        with torch.autocast('cuda',enabled=self.device=='cuda',dtype=torch.float16):
            output=self.net(pixel_values=pixels).pooler_output
        return normalize(output.float()).reshape(len(images),-1).cpu()

class Classifier:
    def __init__(self,root,path):
        self.model=torch.load(path,map_location='cpu',weights_only=True)
        self.features=Features(root)
        self.labels=self.model['labels']
    def predict(self,images):
        x=self.features.batch(images)
        return probabilities(x,self.model)
    def classify(self,image):
        p=self.predict([image])[0]
        return self.labels[int(p.argmax())],float(p.max())

def probabilities(x,model):
    z=normalize(x-model['mean'])
    scores=z@model['weights']+model['bias']
    return (scores/model.get('temperature',1.)).softmax(1)
