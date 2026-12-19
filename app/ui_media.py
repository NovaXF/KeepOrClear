"""Background thumbnails and coalesced pixel scrolling for Tk."""
import hashlib
import queue
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image,ImageOps

class ThumbnailLoader:
    def __init__(self,root,folder):
        self.root=root;self.folder=Path(folder);self.folder.mkdir(parents=True,exist_ok=True)
        self.executor=ThreadPoolExecutor(max_workers=2,thread_name_prefix='thumb')
        self.events=queue.Queue();self.jobs={};self.closed=False;self.timer=root.after(20,self.poll)

    def request(self,path,width,height,callback):
        path=Path(path);stat=path.stat();key=(str(path),stat.st_mtime_ns,stat.st_size,width,height)
        if key in self.jobs:self.jobs[key].append(callback);return key
        self.jobs[key]=[callback]
        future=self.executor.submit(self.load,key)
        future.add_done_callback(lambda result:self.events.put((key,result)))
        return key

    def load(self,key):
        path,mtime,size,width,height=key
        cache=self.folder/(hashlib.sha256(repr(key).encode()).hexdigest()+'.jpg')
        if cache.exists():
            try:
                with Image.open(cache) as im:return im.convert('RGB')
            except OSError:pass
        with Image.open(path) as source:
            source.draft('RGB',(width*2,height*2))
            im=ImageOps.exif_transpose(source).convert('RGB')
            if im.height>im.width*2.7:im=ImageOps.fit(im,(width-8,height-8),centering=(.5,0))
            else:im.thumbnail((width-8,height-8),Image.Resampling.BILINEAR,reducing_gap=3)
        tile=Image.new('RGB',(width,height),'#F0F2F7');tile.paste(im,((width-im.width)//2,(height-im.height)//2))
        temp=cache.with_suffix('.partial')
        try:tile.save(temp,format='JPEG',quality=86);temp.replace(cache)
        except OSError:temp.unlink(missing_ok=True)
        return tile

    def poll(self):
        if self.closed:return
        for _ in range(4):
            try:key,future=self.events.get_nowait()
            except queue.Empty:break
            callbacks=self.jobs.pop(key,[])
            try:result=future.result()
            except Exception:result=None
            for callback in callbacks:callback(key,result)
        self.timer=self.root.after(20,self.poll)

    def close(self):
        self.closed=True
        try:self.root.after_cancel(self.timer)
        except Exception:pass
        self.executor.shutdown(wait=False,cancel_futures=True)
        self.jobs.clear()

class PixelScroller:
    def __init__(self,canvas):
        self.canvas=canvas;self.remaining=0.;self.timer=None;self.frames=0
        canvas.configure(yscrollincrement=1)
        canvas.bind('<Destroy>',self.close,add='+')

    def wheel(self,delta):
        self.remaining-=float(delta)/120*72
        self.remaining=max(-720,min(720,self.remaining))
        if self.timer is None:self.timer=self.canvas.after(0,self.tick)

    def tick(self):
        self.timer=None
        if abs(self.remaining)<.5:self.remaining=0;return
        step=round(self.remaining*.38)
        if not step:step=1 if self.remaining>0 else -1
        before=self.canvas.yview();self.canvas.yview_scroll(step,'units');after=self.canvas.yview();self.frames+=1
        self.remaining-=step
        if before==after:self.remaining=0
        if abs(self.remaining)>=.5:self.timer=self.canvas.after(16,self.tick)

    def close(self,event=None):
        if event is not None and event.widget is not self.canvas:return
        if self.timer:
            try:self.canvas.after_cancel(self.timer)
            except Exception:pass
        self.timer=None;self.remaining=0

def bind_scroll(app,widget,canvas):
    widget._scroll_target=canvas
    if not hasattr(canvas,'_pixel_scroller'):canvas._pixel_scroller=PixelScroller(canvas)

def wheel_router(app,event):
    widget=event.widget
    try:
        if widget.winfo_class() in {'TCombobox','Text'}:return
    except Exception:return
    while widget is not None:
        canvas=getattr(widget,'_scroll_target',None)
        if canvas is not None:
            canvas._pixel_scroller.wheel(event.delta);return 'break'
        widget=getattr(widget,'master',None)
