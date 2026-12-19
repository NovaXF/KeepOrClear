"""Local recurrence candidates, independent of training split and deletion."""
from datetime import datetime
from pathlib import Path
import numpy as np
from client_services import coordinates, within_radius

def recurring(entries, minimum=.78):
    # Fixed seed for time, running scene centroid, first available location.
    clusters=[]
    for key,stamp,gps,feature in sorted(entries,key=lambda x:str(x[1])):
        try:
            moment=datetime.fromisoformat(stamp)
        except (ValueError,TypeError):
            continue
        try:
            lat,lon=coordinates(gps)
            place=dict(lat=lat,lon=lon,km=.35)
        except ValueError:
            place=None
        minute=moment.hour*60+moment.minute
        best=None
        score=minimum
        for c in clusters:
            delta=abs(c['minute']-minute)
            if min(delta,1440-delta)>25:continue
            sim=float(c['center']@feature)
            if sim<score:continue
            if place and c['place'] and not within_radius(gps,c['place']):continue
            score=sim
            best=c
        if best is None:
            best=dict(minute=minute,place=place,total=np.zeros_like(feature),keys=[],days=set())
            clusters.append(best)
        best['place']=best['place'] or place
        best['keys'].append(key)
        best['days'].add(moment.date())
        best['total']+=feature
        best['center']=best['total']/max(np.linalg.norm(best['total']),1e-8)
    return [(c['keys'],len(c['days'])) for c in sorted(clusters,key=lambda c:-len(c['days'])) if len(c['days'])>=3]

captions="""students working together in a busy crowded engineering lab
a group of classmates attending a lesson in a classroom
people gathering for a social event or a party
a live concert or festival with spectators and a stage
athletes competing in a race at a sports event
a group of people competing or practicing at a robotics competition
a computer desk setup with monitor, laptop, keyboard, mouse and desk accessories
a wide view of an electronics lab workbench cluttered with instruments wires tools and computers
a student's study desk with books stationery and laptop
a dormitory bedroom interior, beds, furniture, shelves and desks
a wide view of a laboratory, classroom or office with tables chairs and equipment
a photo of a room interior and its furnishings
a close up of a circuit board, electronics or an oscilloscope display
a close up of a computer screen with code, a lecture or diagram
a screenshot of a mobile app
a document, handwritten notes or textbook
a person or group of people
a close up of a single object
a plate of food
an outdoor landscape
a game or animation screenshot
a stage performance or sports event""".splitlines()

def scene_groups(entries,scores):
    # Recurring meal shots, notes and screens also have strong time patterns.
    result=[]
    for group,days in recurring(entries):
        values=np.stack([scores[k] for k in group])
        margin=values[:,:12].max(1)-values[:,12:].max(1)
        if margin.mean()>=.04:
            result.append((group,days))
    return result

def scan_photos(entries,read):
    import torch
    from transformers import SiglipModel,AutoProcessor
    from PIL import Image
    folder=Path(__file__).resolve().parents[1]/'runtime/siglip-base-patch16-224'
    device='cuda' if torch.cuda.is_available() else 'cpu'
    model=SiglipModel.from_pretrained(folder,local_files_only=True,use_safetensors=True).to(device).eval()
    processor=AutoProcessor.from_pretrained(folder,local_files_only=True,use_fast=False)
    vectors=[]
    scores={}
    with torch.inference_mode():
        data=processor(text=['This is a photo of '+s+'.' for s in captions],padding='max_length',return_tensors='pt').to(device)
        text=model.get_text_features(**data)
        if not isinstance(text,torch.Tensor):text=text.pooler_output
        text=torch.nn.functional.normalize(text.float())
        for start in range(0,len(entries),16):
            keys=[];batch=[]
            for entry in entries[start:start+16]:
                image=read(entry[0])
                if image is None:continue
                batch.append(np.asarray(image.convert('RGB').resize((224,224),Image.Resampling.BICUBIC)))
                keys.append(entry)
            if not batch:continue
            pixels=torch.from_numpy(np.stack(batch)).to(device).permute(0,3,1,2).float()/127.5-1
            features=torch.nn.functional.normalize(model.vision_model(pixel_values=pixels).pooler_output.float())
            vectors.extend((*entry,x) for entry,x in zip(keys,features.cpu().numpy()))
            scores.update((entry[0],x) for entry,x in zip(keys,(features@text.T).cpu().numpy()))
    return scene_groups(vectors,scores),len(entries)-len(vectors)
