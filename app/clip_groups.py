"""Detect adjacent landscape screen captures with changing captions. No transcript is stored."""
from datetime import datetime
from pathlib import Path
from functools import lru_cache
import re,sys
import numpy as np

from difflib import SequenceMatcher

def candidates(entries):
    # (key, timestamp, album, width, height)
    lanes={}
    for key,stamp,album,w,h in entries:
        if not w or not h or h<=0 or w/h<1.3:continue
        try: date=datetime.fromisoformat(stamp)
        except (TypeError,ValueError):continue
        lanes.setdefault((album,w,h),[]).append((date,key))
    for lane in lanes.values():
        lane.sort()
        for (a,x),(b,y) in zip(lane,lane[1:]):
            if x!=y and 0<(b-a).total_seconds()<=75:yield x,y

def signature(im):
    return np.asarray(im.resize((48,30)),dtype='float32')[2:21]
def similar(u,v):
    d=np.abs(u-v)
    return d.mean()<31 and np.percentile(d,65)<25 and min(u.std(),v.std())>14

@lru_cache(maxsize=1)
def engine():
    runtime=Path(__file__).resolve().parents[1]/'runtime'
    sys.path.append(str(runtime/'team-deps'))
    from rapidocr import RapidOCR
    w=runtime/'team-base/ocr'
    return RapidOCR(params={'EngineConfig.onnxruntime.intra_op_num_threads':3,
        'EngineConfig.onnxruntime.inter_op_num_threads':1,'Global.use_cls':False,
        'Det.model_path':str(w/'PP-OCRv6_det_small.onnx'),'Rec.model_path':str(w/'PP-OCRv6_rec_small.onnx')})
def caption(im):
    w,h=im.size
    crop=im.crop((int(.14*w),int(.68*h),int(.86*w),int(.96*h)))
    crop.thumbnail((1050,350))
    res=engine()(np.asarray(crop)[:,:,::-1].copy(),use_cls=False)
    lines=[]
    if res.txts:
        for t,box,s in zip(res.txts,res.boxes,res.scores):
            pos=box[:,0].mean()/crop.width
            t=''.join(re.findall('[一-鿿a-zA-Z]',t))
            if .34<pos<.66 and s>=.68 and 3<=len(t)<=42:lines.append(t)
    return max(lines,key=len,default='')

def groups(edges,read,*,with_lines=False):
    # read(key) returns the RGB screenshot. Process only adjacent pairs.
    @lru_cache(maxsize=3)
    def frame(key):return read(key)
    @lru_cache(maxsize=3)
    def line(key):return caption(frame(key))
    chains=[]
    lines={}
    for a,b in edges:
        left,right=frame(a),frame(b)
        if left is None or right is None or not similar(signature(left),signature(right)):continue
        u,v=line(a),line(b)
        if not u or not v or SequenceMatcher(None,u,v).ratio()>.83:continue
        if with_lines:
            lines[a],lines[b]=u,v
        if chains and chains[-1][-1]==a:chains[-1].append(b)
        else:chains.append([a,b])
    return (chains,lines) if with_lines else chains
