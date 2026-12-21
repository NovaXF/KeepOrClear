"""Training dashboard. All Tk operations run on the main thread."""
import queue
import re
import shutil
import subprocess
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
from ui_layout import button
from ui_polish import WHITE,INK,MUTED,LINE,TINT,ACCENT,GREEN,RED,BG,help_icon

STAGES=('加载模型','提取特征','识别文字','训练分类层','测试评估','保存模型')
TRAIN='#285CE8'
VALID='#078577'
SOFT='#F5F8FD'
FAINT='#E8EEF7'
FONT='Microsoft YaHei UI'

def plot(canvas,top,width,height,title,points,best,accuracy,live=False):
    def label(x,y,text,color=MUTED,anchor='w',bold=False):
        canvas.create_text(x,y,text=text,fill=color,anchor=anchor,font=(FONT,10 if bold else 9,'bold' if bold else 'normal'))
    left,right=56,width-20
    y0,y1=top+34,top+height-29
    label(10,top+13,title,INK,bold=True)
    colors=(TRAIN,VALID)
    for i,name in enumerate(() if live else ('训练','验证')):
        x=right-134+i*74
        canvas.create_line(x,top+13,x+19,top+13,fill=colors[i],width=2)
        label(x+24,top+13,name,colors[i])
    maximum=1 if accuracy or not points else max(.001,max(max(v[1:]) for v in points))*1.05
    ticks=4 if y1-y0>=95 else 2
    for i in range(ticks+1):
        y=y0+(y1-y0)*i/ticks
        v=maximum*(1-i/ticks)
        label(left-9,y,f'{v:.0%}' if accuracy else f'{v:.3g}',anchor='e')
        canvas.create_line(left,y,right,y,fill=FAINT)
    if not points:
        label((left+right)/2,(y0+y1)/2-9,'等待训练数据',anchor='center')
        return
    start,stop=points[0][0],points[-1][0]
    def px(step):return left+(step-start)*(right-left)/max(1,stop-start)
    if start<=best<=stop:
        x=px(best)
        canvas.create_line(x,y0,x,y1,fill='#8093AE',dash=(4,3))
    for j,color in enumerate(colors,1):
        path=[]
        for row in points:
            path.extend((px(row[0]),y1-(y1-y0)*row[j]/maximum))
        if len(path)>2:canvas.create_line(*path,fill=color,width=2)
        x,y=path[-2:]
        canvas.create_oval(x-3,y-3,x+3,y+3,fill=color,outline='')
    label(left,y1+14,f'第 {start} 步')
    if start!=stop:label(right,y1+14,f'{stop} 步',anchor='e')
    if not live and start<=best<=stop:label((left+right)/2,y1+14,f'最佳步 {best}',anchor='center')

def gpu_samples(stop,output,index):
    exe=shutil.which('nvidia-smi')
    if not exe:return
    while not stop.is_set():
        try:
            report=subprocess.check_output([exe,'-i',str(index),'--query-gpu=utilization.gpu,memory.used,memory.total',
                '--format=csv,noheader,nounits'],timeout=3,stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            use,used,total=map(int,report.decode().strip().split(','))
            output.put((f'{use}%',f'{used/1024:.1f} / {total/1024:.1f} GB'))
        except (OSError,ValueError,subprocess.SubprocessError):
            output.put(('—','—'))
            return
        if stop.wait(1):return

class Monitor:
    def __init__(self,lab):
        self.lab=lab
        page=lab.page('训练进度','','')
        self.page=page
        self.active=False
        self.started=None
        self.stopping=False
        self.timer=None
        self.gpu_stop=threading.Event()
        self.loss=[];self.acc=[];self.best=0
        self.stage=-1;self.ocr=None;self.total=0
        def label(parent,txt='',color=INK,size=10,bold=False):
            return tk.Label(parent,text=txt,bg=WHITE,fg=color,font=(FONT,size,'bold' if bold else 'normal'))
        top=tk.Frame(page,bg=WHITE)
        top.pack(fill='x',pady=(0,9))
        label(top,'训练进度',INK,15,True).pack(side='left')
        self.caption=label(top,'尚未开始',MUTED)
        self.caption.pack(side='left',padx=14)
        self.badge=label(top,'等待训练',ACCENT,10,True)
        self.badge.config(bg=TINT,padx=10,pady=4)
        self.badge.pack(side='right')
        self.step_font=tkfont.Font(root=page,family=FONT,size=10)
        self.step_bold=tkfont.Font(root=page,family=FONT,size=10,weight='bold')
        self.stages=tk.Canvas(page,height=44,bg=SOFT,highlightthickness=0,width=1)
        self.stages.pack(fill='x',pady=(0,14))
        self.stages.bind('<Configure>',lambda e:self.draw_stages())
        bottom=tk.Frame(page,bg=WHITE)
        bottom.pack(side='bottom',fill='x',pady=(7,1))
        self.toggle=button(bottom,'展开日志',self.toggle_log)
        self.toggle.pack(side='left')
        self.cancel=button(bottom,'停止训练',lab.stop)
        self.result=label(top,'',INK,11,True)
        self.result.pack(side='right',padx=12)
        self.compare=button(bottom,'模型对比',self.open_compare,True)
        self.compare.pack(side='right')
        button(bottom,'训练设置',lambda:lab.show('开始训练')).pack(side='right',padx=7)
        self.log=tk.Text(page,bg=BG,fg=INK,relief='flat',height=4,state='disabled',wrap='word',padx=8,pady=5)
        self.center=tk.Frame(page,bg=WHITE)
        self.center.pack(fill='both',expand=True)
        sidebar=tk.Frame(self.center,bg=SOFT,padx=14,pady=10)
        sidebar.pack(side='right',fill='y',padx=(14,0))
        self.labels={}
        def cell(i,j,word,color=MUTED,bold=False,span=1,anchor='w',size=10):
            lab=label(sidebar,word,color,size,bold)
            lab.config(bg=SOFT)
            lab.grid(row=i,column=j,columnspan=span,sticky=anchor,pady=3)
            return lab
        def divider(i):
            tk.Frame(sidebar,height=1,bg='#DBE4F1').grid(row=i,column=0,columnspan=3,sticky='ew',pady=8)
        def pair(i,key,title,color=INK):
            cell(i,0,title)
            self.labels[key]=cell(i,1,'—',color,True,2,'e')
        for j,n in enumerate((74,68,68)):sidebar.columnconfigure(j,minsize=n)
        cell(0,0,'训练概况',INK,True,3)
        pair(1,'当前步数','当前步数')
        pair(2,'最佳步','最佳步',TRAIN)
        pair(3,'学习率','学习率')
        pair(4,'耗时','耗时')
        divider(5)
        cell(6,0,'当前步',INK,True)
        cell(6,1,'训练',TRAIN,True,anchor='e')
        cell(6,2,'验证',VALID,True,anchor='e')
        for i,metric in enumerate(('准确率','损失'),7):
            cell(i,0,metric)
            for j,group in enumerate(('训练','验证'),1):
                self.labels[group+metric]=cell(i,j,'—',INK,False,anchor='e')
        divider(9)
        cell(10,0,'硬件资源',INK,True,3)
        self.cpu_role=cell(11,0,'CPU · 训练分类层',span=3,size=9)
        self.cpu_model=cell(12,0,'—',INK,True,3,size=10)
        self.gpu_role=cell(13,0,'GPU · 提取特征',span=3,size=9)
        self.gpu_model=cell(14,0,'—',INK,True,3,size=10)
        for model in (self.cpu_model,self.gpu_model):
            model.config(wraplength=210,justify='left')
        pair(15,'gpu','GPU 占用')
        pair(16,'显存','显存')
        self.gpu_rows=[w for w in sidebar.winfo_children() if int(w.grid_info()['row'])>=13]
        def fit_sidebar(event):
            compact=event.height<540
            if compact==getattr(self,'compact',None):return
            self.compact=compact
            for child in sidebar.winfo_children():
                if not child.winfo_manager():continue
                gap=8 if isinstance(child,tk.Frame) else 3
                child.grid_configure(pady=1 if compact else gap)
        sidebar.bind('<Configure>',fit_sidebar)
        legend=tk.Frame(self.center,bg=WHITE)
        legend.pack(fill='x',pady=(0,4))
        label(legend,'训练曲线',INK,11,True).pack(side='left',padx=8)
        for word,color in [('最佳步',MUTED),('验证',VALID),('训练',TRAIN)]:
            label(legend,word,MUTED,9).pack(side='right',padx=(4,15))
            swatch=tk.Canvas(legend,width=18,height=12,bg=WHITE,highlightthickness=0)
            swatch.pack(side='right')
            swatch.create_line(0,6,18,6,fill=color,width=2,dash=(3,2) if word=='最佳步' else ())
        help_icon(top,'虚线标记当前验证损失最低的一步，最终保存这一步的权重。右侧显示最新一步。特征提取优先使用 CUDA，分类层在 CPU 上训练。GPU 占用和显存为整卡用量，无法读取时显示横线。').pack(side='left')
        self.canvas=tk.Canvas(self.center,bg=WHITE,highlightthickness=0,width=1,height=1)
        self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',lambda e:self.draw())
        page.bind('<Destroy>',self.close)
    def open_compare(self):
        self.lab.show('模型对比')
        if self.stage==6:self.lab.reveal_chart(4)
    def close(self,event):
        if event.widget is self.page:
            self.gpu_stop.set()
            if self.timer:self.page.after_cancel(self.timer)
    def toggle_log(self):
        if self.log.winfo_manager():
            self.log.pack_forget()
            self.toggle.config(text='展开日志')
        else:
            self.log.pack(before=self.center,side='bottom',fill='x')
            self.toggle.config(text='收起日志')
    def append(self,line):
        self.log.config(state='normal')
        self.log.insert('end',line+'\n')
        self.log.delete('1.0','end-250lines')
        self.log.see('end')
        self.log.config(state='disabled')
    def start(self,job,parent):
        if self.log.winfo_manager():self.toggle_log()
        self.active=True;self.started=time.monotonic();self.stopping=False
        self.cancel.pack(side='left',padx=8)
        self.acc=[];self.loss=[];self.best=0;self.stage=0;self.ocr=None
        self.total=job['steps'];self.counts={}
        self.log.config(state='normal');self.log.delete('1.0','end');self.log.config(state='disabled')
        self.append('开始加载模型')
        self.title='父模型  '+parent[:24] if parent else '新建模型'
        self.caption.config(text=self.title)
        self.badge.config(text='加载中',fg=ACCENT,bg=TINT)
        self.result.config(text='')
        for v in self.labels.values():v.config(text='—')
        self.labels['学习率'].config(text=str(job['lr']))
        self.labels['当前步数'].config(text=f'0 / {self.total}')
        self.gpu_stop=threading.Event();self.gpu=queue.SimpleQueue()
        self.cpu_role.config(text='CPU · 训练分类层')
        self.cpu_model.config(text='正在识别…')
        self.gpu_model.config(text='正在识别…')
        self.gpu_role.config(text='GPU · 提取特征')
        for widget in self.gpu_rows:widget.grid()
        self.tick()
    def hardware(self,info):
        self.cpu_model.config(text=info['cpu'])
        if not info['gpu']:
            self.cpu_role.config(text='CPU · 提取特征与训练分类层')
            for widget in self.gpu_rows:widget.grid_remove()
            return
        self.gpu_model.config(text=info['gpu'])
        index=info['index']
        if index is not None:
            self.gpu_role.config(text=f'GPU {index} · 提取特征')
            threading.Thread(target=gpu_samples,args=(self.gpu_stop,self.gpu,index),daemon=True).start()
    def tick(self):
        self.timer=None
        if not self.active:return
        while not self.gpu.empty():
            use,mem=self.gpu.get()
            self.labels['gpu'].config(text=use)
            self.labels['显存'].config(text=mem)
        self.elapsed()
        self.timer=self.page.after(500,self.tick)
    def elapsed(self):
        secs=int(time.monotonic()-self.started)
        self.labels['耗时'].config(text=f'{secs//60:02}:{secs%60:02}')
    def line(self,line):
        self.append(line)
        if line=='已加载视觉模型':self.stage=1
        if line=='开始识别文字':self.stage=2
        m=re.match(r'已处理(视觉特征| OCR)?\s*(\d+)\s*/\s*(\d+)',line)
        if m:
            self.stage=2 if m[1]==' OCR' else 1
            self.counts[self.stage]=(int(m[2]),int(m[3]))
    def event(self,d):
        self.stage=d['stage']
        if self.stage==0:
            if d.get('hardware'):self.hardware(d['hardware'])
            self.ocr=d['ocr']
            self.counts[1]=(0,d['total'])
            if self.ocr:self.counts[2]=(0,d['total'])
            self.caption.config(text=d['name']+'    /    '+self.title)
        if 'loss' in d:
            self.loss.extend(d['loss']);self.acc.extend(d['acc']);self.best=d['best']
            self.counts[3]=(self.loss[-1][0],self.total)
    def draw_stages(self):
        c=self.stages
        c.delete('all')
        width=c.winfo_width()
        if width<50:return
        names=list(STAGES)
        if self.ocr is False:names[2]='OCR 跳过'
        gap=28
        sizes=[self.step_bold.measure(s)+gap for s in names]
        if sum(sizes)+110>width:
            names=['加载','特征','跳过' if self.ocr is False else 'OCR','训练','评估','保存']
            sizes=[self.step_bold.measure(s)+gap for s in names]
        pad=16
        space=(width-2*pad-sum(sizes))/5
        x=pad
        y=22
        for i,(name,size) in enumerate(zip(names,sizes)):
            skip=i==2 and self.ocr is False
            current=i==self.stage
            done=i<self.stage and not skip
            color=TRAIN if current and self.active else RED if current else MUTED if done else '#798AA3'
            fill=('#E4EEFF' if done else color if current else '#E3EAF4')
            cx=x+9
            c.create_oval(cx-9,y-9,cx+9,y+9,fill=fill,outline='')
            if done:
                c.create_line(cx-4,y,cx-1,y+3,cx+4,y-3,width=2,fill=TRAIN,joinstyle='round')
            elif skip:
                c.create_line(cx-4,y,cx+4,y,fill=MUTED,width=2)
            else:
                c.create_text(cx,y,text=str(i+1),fill=WHITE if current else MUTED,font=('Segoe UI',9,'bold'))
            c.create_text(x+25,y,text=name,anchor='w',font=self.step_bold if current else self.step_font,fill=color)
            if i<5 and space>16:
                c.create_line(x+size+6,y,x+size+space-9,y,fill='#CAD8EF')
            x+=size+space
        if self.active:
            count=self.counts.get(self.stage)
            self.badge.config(text='正在停止' if self.stopping else '进行中'+(f'  {count[0]} / {count[1]}' if count else ''))

    def draw(self):
        if self.loss:
            step,tl,vl=self.loss[-1]
            _,ta,va=self.acc[-1]
            for key,v in (('当前步数',f'{step} / {self.total}'),('最佳步',self.best),
                          ('训练准确率',f'{ta:.1%}'),('验证准确率',f'{va:.1%}'),
                          ('训练损失',f'{tl:.4f}'),('验证损失',f'{vl:.4f}')):
                self.labels[key].config(text=v)
        self.draw_stages()
        c=self.canvas;c.delete('all')
        w=c.winfo_width();h=c.winfo_height()/2
        if w<100 or h<70:return
        if not self.loss:
            msg='进入训练阶段后显示曲线' if self.active else '暂无训练曲线'
            count=getattr(self,'counts',{}).get(self.stage)
            if self.active and count and count[1]:
                start=w*.20
                c.create_text(w/2,h-24,text=f'{STAGES[self.stage]}   {count[0]/count[1]:.0%}',font=(FONT,12,'bold'),fill=INK)
                c.create_line(start,h,w-start,h,width=4,fill=FAINT)
                if count[0]:c.create_line(start,h,start+(w-2*start)*count[0]/count[1],h,width=4,fill=TRAIN)
            c.create_text(w/2,h+25,text=msg,font=(FONT,10),fill=MUTED)
            return
        plot(c,0,w,h,'准确率',self.acc,self.best,True,live=True)
        plot(c,h,w,h,'损失',self.loss,self.best,False,live=True)
    def finish(self,record=None):
        self.cancel.pack_forget()
        self.active=False;self.gpu_stop.set();self.elapsed()
        if self.timer:self.page.after_cancel(self.timer);self.timer=None
        if record:
            self.stage=6;self.loss=record['curve'];self.acc=record['accuracy_curve'];self.best=record['best_step']
            self.badge.config(text='已保存',fg=GREEN,bg='#E5F6EF')
            self.caption.config(text=record['config']['method']+'    /    '+self.title)
            score=record['candidate']
            a=record.get('known_overlap')
            note=' · 仅供回归对比' if a and a['train']+a['val'] else ''
            self.result.config(text=f"测试集 {score['accuracy']:.2%}（{score['correct']}/{score['n']}）"+note)
        else:
            self.badge.config(text='已停止' if self.stopping else '训练失败',fg=RED)
            if not self.log.winfo_manager():self.toggle_log()
        if self.lab.active_page=='训练进度':
            self.lab.stop_button.master.pack_forget()
        self.draw()
