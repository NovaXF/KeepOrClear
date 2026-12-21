"""Training-only selection of immutable dataset lists and historical splits."""
import tkinter as tk
from tkinter import ttk,messagebox
from lab_reference import ROLES,RESERVED
from lab_groups import index
from lab_engine import read,write,sha
from ui_layout import WHITE,INK,LINE,button,text
from ui_polish import MUTED,ACCENT

class DataSelection:
    def __init__(self,lab,page):
        self.lab=lab
        self.frame=tk.Frame(page,bg=WHITE)
        header=tk.Frame(self.frame,bg=WHITE)
        header.pack(fill='x')
        text(header,'数据配置',12,True).pack(side='left')
        button(header,'新建数据集',lambda:lab.show('准备数据')).pack(side='right')
        text(header,'组合',color=MUTED).pack(side='left',padx=(14,0))
        self.group=ttk.Combobox(header,width=21,state='readonly')
        self.group.pack(side='left',padx=6)
        self.group.bind('<MouseWheel>',lambda e:'break')
        self.group.bind('<<ComboboxSelected>>',self.pick_group)
        self.active_group=None
        self.groups={}
        self.history=ttk.Combobox(header,width=23,state='readonly')
        self.history.pack(side='right',padx=8)
        self.history.bind('<MouseWheel>',lambda e:'break')
        self.history.bind('<<ComboboxSelected>>',self.restore)
        text(header,'复用历史划分',color=MUTED).pack(side='right')
        grid=tk.Frame(self.frame,bg=WHITE)
        grid.pack(fill='x',pady=(6,4))
        self.boxes={}
        self.counts={}
        self.options={}
        self.selected={}
        self.plans={}
        self.first=True
        self.last=lab.private/'last-training-plan.json'
        for i,(role,title) in enumerate(ROLES.items()):
            grid.columnconfigure(i,weight=1,uniform='role')
            col=tk.Frame(grid,bg=WHITE)
            col.grid(row=0,column=i,sticky='ew',padx=(0 if not i else 7,0 if i==2 else 7))
            head=tk.Frame(col,bg=WHITE)
            head.pack(fill='x')
            text(head,title,bold=True).pack(side='left')
            count=self.counts[role]=text(head,'',color=ACCENT,bold=True)
            count.pack(side='right')
            box=self.boxes[role]=ttk.Combobox(col,state='readonly',width=12)
            box.pack(fill='x',pady=(3,0))
            box.bind('<MouseWheel>',lambda e:'break')
            box.bind('<<ComboboxSelected>>',lambda e,r=role:self.changed(r))
        self.note=text(self.frame,'',size=9,color=MUTED)
        self.note.pack(fill='x')
        tk.Frame(self.frame,bg=LINE,height=1).pack(fill='x',pady=(8,10))

    def refresh(self,plans):
        self.plans=dict(plans)
        _,groups,choices=index(self.lab.private)
        self.groups={g['label']:g for g in groups}
        self.group['values']=['选择数据集组合',*self.groups]
        if self.active_group:
            current=next((g for g in groups if g['path']==self.active_group),None)
            if current:self.selected={r:c['path'] for r,c in current['children'].items()}
            else:self.active_group=None
        self.history['values']=['自定义选择',*plans]
        if self.first and plans:
            try:
                key=read(self.last)['folder'] if self.last.exists() else next(iter(plans.values())).name
                folder=next(p for p in plans.values() if p.name==key)
                self.selected=dict.fromkeys(ROLES,folder)
            except (OSError,ValueError,KeyError,TypeError,StopIteration):pass
        self.first=False
        for role,title in ROLES.items():
            options=self.options[role]=choices[role]
            for path in plans.values():
                try:
                    info=read(path/'计划.json')
                    short=f"历史 · {info['name']} · {path.name[4:8]} {path.name[9:11]}:{path.name[11:13]}"
                    options[short if short not in options else short+' · '+path.name]=path
                except (OSError,ValueError,KeyError,TypeError):continue
            values=['请选择'+title,*options]
            if role=='test':values.extend('统一 · '+name for name in RESERVED)
            self.boxes[role]['values']=values
            if self.selected.get(role) not in options.values():self.selected.pop(role,None)
        self.render()

    def pick_group(self,event):
        group=self.groups.get(self.group.get()) if self.group.current()>0 else None
        self.active_group=group['path'] if group else None
        self.selected={r:c['path'] for r,c in group['children'].items()} if group else {}
        self.render()

    def restore(self,event):
        self.active_group=None
        folder=self.plans.get(self.history.get())
        self.selected=dict.fromkeys(ROLES,folder) if folder else {}
        self.render()

    def reuse(self,folder,only_eval):
        self.active_group=None
        self.selected={k:folder for k in ROLES if not only_eval or k!='train'}
        self.render()
        self.lab.show('开始训练')
        if only_eval:self.boxes['train'].focus_set()

    def changed(self,role):
        box=self.boxes[role]
        name=box.get()
        if name in ['统一 · '+t for t in RESERVED]:
            self.render()
            return messagebox.showinfo('待开发',name+' 暂未开放，已保留原选择。',parent=self.lab.window)
        path=self.options[role].get(name)
        if path!=self.selected.get(role):self.active_group=None
        if path:self.selected[role]=path
        else:self.selected.pop(role,None)
        self.render()

    def render(self):
        self.group.current(next((i for i,g in enumerate(self.groups.values(),1) if g['path']==self.active_group),0))
        for role,box in self.boxes.items():
            path=self.selected.get(role)
            box.current(next((i for i,p in enumerate(self.options[role].values(),1) if p==path),0))
            count=''
            if path:
                try:
                    info=read(path/'计划.json')
                    n=info['count'] if 'count' in info else info['split_counts'][role]
                    count=f'{n} 张'
                except (OSError,ValueError,KeyError,TypeError):
                    self.selected.pop(role,None)
                    box.current(0)
            self.counts[role].config(text=count)
        folder=self.selected.get('train')
        self.lab.team_plan=folder if folder in self.plans.values() and all(self.selected.get(k)==folder for k in ROLES) else None
        self.history.current(next((i for i,p in enumerate(self.plans.values(),1) if p==self.lab.team_plan),0))
        missing='、'.join(v for k,v in ROLES.items() if k not in self.selected)
        note='请选择'+missing if missing else ('沿用历史划分，训练前会校验原方案。' if self.lab.team_plan else
             '训练前会排除与评测集重合的训练图。验证集和测试集有重合时会停止。')
        self.note.config(text=note)
        if hasattr(self.lab,'eval_options') and hasattr(self.lab,'team_train_button'):self.lab.sync_models()

    def configure_job(self,job,uid):
        if self.lab.team_plan:
            folder=self.lab.team_plan
            if (folder/'removed').exists():raise ValueError('方案已删除，请重新选择')
            info=read(folder/'计划.json')
            from album import check_photo_path
            for item in info['sources_local']:check_photo_path(item['path'])
            if sha(folder/'本轮数据划分.csv')!=info['snapshot_sha256'] or any(
                    sha(item['path'])!=item['sha256'] for item in info['sources_local']):
                raise ValueError('历史划分或标注已变化，请重新选择数据集')
        else:
            refs={}
            for role,title in ROLES.items():
                folder=self.selected.get(role)
                if not folder or (folder/'removed').exists():raise ValueError('请重新选择'+title)
                info=read(folder/'计划.json')
                refs[role]=dict(path=str(folder),name=info['name'],snapshot_sha256=info['snapshot_sha256'])
            training=refs.pop('train')
            path=self.lab.private/'selections'/(uid+'.json')
            name=self.group.get() if self.active_group else training['name']
            write(path,dict(name=name,sources=[],training=training,evaluation=refs))
            job['selection']=str(path)
            folder=self.lab.home/'private/training-plans'/uid
        job['plan']=str(folder)
