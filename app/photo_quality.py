from PIL import Image
import numpy as np

def measurements(image):
    a=np.asarray(image.convert('RGB').resize((144,144),Image.Resampling.BILINEAR),dtype=np.float32)
    y=a@np.array([.299,.587,.114],dtype=np.float32)
    edge=np.maximum(np.abs(np.diff(y,axis=0)[:,:-1]),np.abs(np.diff(y,axis=1)[:-1]))
    return float(np.percentile(edge,99)),float(edge.mean()),float(y.std()),float(y.mean()),float(np.ptp(a.mean(axis=(0,1))))
def detail(image):
    gray=image.convert('L')
    gray.thumbnail((640,640),Image.Resampling.LANCZOS)
    v=np.asarray(gray,dtype=np.float32)
    if min(v.shape)<8:return 1.
    mid=v[1:-1,1:-1]
    energy=0.
    for a,b in [(v[:-2,1:-1],v[2:,1:-1]),(v[1:-1,:-2],v[1:-1,2:])]:
        energy+=float(np.mean((a+b-2*mid)**2))
    return energy**.5

def quality_hint(image):
    edge,mean,contrast,light,cast=measurements(image)
    if edge<4 and contrast<7:
        return '近乎空白'
    if edge<15 and mean<3.2 and contrast>9:
        return '严重模糊或遮挡'
    return ''
