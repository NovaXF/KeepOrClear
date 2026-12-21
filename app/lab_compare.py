"""Selection-driven comparison for completed 13-class runs."""
import json
import tkinter as tk
from tkinter import ttk
from lab_store import review
from ui_polish import (BG,WHITE,ALT,INK,MUTED as GRAY,LINE,TINT,ACCENT,RED,GREEN,Hint,help_icon)

OVERVIEW='全部原评测 · 按测试集分组'

CHARTS=[
    ('综合对比','同组内比较准确率和宏 F1。宏 F1 对有真实样本的类别等权平均。只有逐图对照可核实时才显示改对与改错。'),
    ('各类命中率','格内为命中数 / 该类样本数，颜色越深命中率越高。横线表示无样本。'),
    ('分类变化','相对基准，左侧表示少答对的张数，右侧表示多答对的张数。'),
    ('混淆热力图','点选训练记录切换模型。行是真实类别，列是预测类别，数字为图片数，颜色按行占比。'),
    ('训练过程曲线','显示选中行的训练与验证准确率、损失。虚线为验证损失最低的一步。早期记录只有损失曲线。'),
    ('准确率趋势','横轴为模型按训练时间排列的序号，纵轴为同一评测集上的准确率。'),
    ('训练量与准确率','横轴为训练图片数，纵轴为准确率。数据量和准确率之间的关系不代表因果。'),
    ('跨成员评测矩阵','列为成员、测试集与对照权重。星号标记同 ID 自测，颜色表示相对基准的变化。'),
]

def checkbox(master,on):
    image=tk.PhotoImage(master=master,width=16,height=16)
    image.put(ACCENT if on else '#8191A6',to=(0,0,16,16))
    if not on:image.put(WHITE,to=(1,1,15,15))
    else:
        for x in range(3,14):
            y=7+x-3 if x<7 else 10-(x-6)
            image.put(WHITE,to=(x,y,x+1,y+2))
    return image

class Compare:
    def make_compare(self,p):
        self.checked=None
        self.expanded=False
        self.records={}
        self.icons=[checkbox(p,i) for i in (0,1)]
        self.base_key=None
        self.sources={}
        self.labels={}
        top=tk.Frame(p,bg=WHITE);top.pack(fill='x',pady=(0,4))
        tk.Label(top,text='模型对比',fg=INK,bg=WHITE,font=('Microsoft YaHei UI',15,'bold')).pack(side='left')
        help_icon(top,'勾选方框对比多条记录。点击行切换复盘、热力图和训练曲线。双击查看完整档案。').pack(side='left',padx=(6,0))
        self.counter=tk.Label(top,bg=WHITE,fg=GRAY)
        self.counter.pack(side='left',padx=8)
        for title,cmd in [('全选',lambda:self.mark_all(True)),('清空',lambda:self.mark_all(False))]:
            ttk.Button(top,text=title,command=cmd,style='Compact.TButton').pack(side='left',padx=3)
        self.fold=ttk.Button(top,command=self.toggle_history,style='Link.TButton')
        self.fold.pack(side='left',padx=8)
        return top
    def make_analysis(self,p):
        bar=tk.Frame(p,bg=WHITE);bar.pack(fill='x',pady=(4,9))
        def pick(name,width,tip):
            tk.Label(bar,text=name,bg=WHITE,fg=INK).pack(side='left')
            help_icon(bar,tip).pack(side='left',padx=(4,7))
            widget=ttk.Combobox(bar,state='readonly',width=width)
            widget.pack(side='left',padx=(0,14),expand=True,fill='x')
            widget.bind('<MouseWheel>',lambda e:'break')
            return widget
        self.scope=pick('评测数据',24,'默认按测试集分组展示原评测。选择单组可调整基准，也可切换到 AI 参考或同批复测。')
        self.baseline=pick('基准',13,'相对变化按当前基准计算。切换基准不会修改已保存的记录或复盘。')
        self.scope.bind('<<ComboboxSelected>>',lambda e:self.update_base())
        self.baseline.bind('<<ComboboxSelected>>',lambda e:self.set_base())
        self.chart_button=ttk.Button(bar,command=self.toggle_picker,width=14)
        self.chart_button.pack(side='left')
        self.picker=tk.Frame(p,bg=WHITE,highlightbackground=LINE,highlightthickness=1,padx=10,pady=6)
        self.chart_flags=[]
        self.chart_checks=[]
        self.prefs=self.private/'display.json'
        defaults=[0]
        try:
            saved=json.loads(self.prefs.read_text('utf8'))['charts']
            if isinstance(saved,list) and all(type(i)==int for i in saved):
                defaults=[i for i in saved if 0<=i<len(CHARTS)] or ([0] if saved else [])
        except (OSError,TypeError,ValueError,KeyError):pass
        for i,(title,tip) in enumerate(CHARTS):
            self.picker.columnconfigure(i%3,weight=1,uniform='pick')
            cell=tk.Frame(self.picker,bg=WHITE)
            cell.grid(row=i//3,column=i%3,sticky='ew',pady=2)
            flag=tk.BooleanVar(master=p,value=i in defaults)
            self.chart_flags.append(flag)
            b=ttk.Checkbutton(cell,text=title,variable=flag,command=self.save_charts)
            b.pack(side='left');self.chart_checks.append(b)
            help_icon(cell,tip).pack(side='left',padx=6)
        self.chart_bar=bar
        self.picker.bind('<Escape>',lambda e:self.toggle_picker())
        for b in self.chart_checks:b.bind('<Escape>',lambda e:self.toggle_picker())
        self.update_caption()
        foot=tk.Frame(p,bg=WHITE)
        foot.pack(side='bottom',fill='x',pady=(9,0))
        title=tk.Frame(foot,bg=WHITE);title.pack(fill='x')
        self.note_title=ttk.Button(title,style='Link.TButton',command=self.toggle_notes)
        self.note_title.pack(side='left')
        self.note_mode=ttk.Combobox(title,state='readonly',width=12,values=['改动与建议','完整 AI 复盘','训练参数'])
        self.note_mode.current(0)
        self.note_mode.bind('<<ComboboxSelected>>',lambda e:self.show_note())
        pane=self.note_pane=tk.Frame(foot,bg=WHITE)
        self.notes=tk.Text(pane,height=3,wrap='word',bg=ALT,fg=INK,relief='flat',bd=0,padx=10,pady=6,spacing3=2,cursor='arrow')
        scroll=ttk.Scrollbar(pane,command=self.notes.yview)
        scroll.pack(side='right',fill='y')
        self.notes.config(yscrollcommand=scroll.set)
        self.notes.tag_configure('lead',foreground=GREEN,font=('Microsoft YaHei UI',10,'bold'))
        self.notes.pack(fill='x')
        box=tk.Frame(p,bg=WHITE);box.pack(fill='both',expand=True)
        self.graph=c=tk.Canvas(box,bg=ALT,height=100,highlightthickness=1,highlightbackground=LINE,yscrollincrement=15)
        self.horizontal=ttk.Scrollbar(box,orient='horizontal',command=c.xview)
        c.configure(xscrollcommand=self.horizontal.set)
        scroll=ttk.Scrollbar(box,command=c.yview)
        scroll.pack(side='right',fill='y')
        c.configure(yscrollcommand=scroll.set)
        c.pack(fill='both',expand=True)
        self.plot_hint=Hint(c,'')
        c.bind('<Configure>',lambda e:self.redraw_compare(False))
        c.bind('<MouseWheel>',self.wheel)
        c.bind('<Shift-MouseWheel>',lambda e:c.xview_scroll(-1 if e.delta>0 else 1,'units'))
        return title

    def wheel(self,event):
        self.plot_hint.hide()
        self.graph.yview_scroll((-1 if event.delta>0 else 1)*max(1,round(abs(event.delta)/40)),'units')
        return 'break'

    def toggle_notes(self):
        if self.note_pane.winfo_manager():
            self.note_pane.pack_forget();self.note_mode.pack_forget()
        else:
            self.note_mode.pack(side='left',padx=7)
            self.note_pane.pack(fill='x',pady=(5,0))
        self.show_note()

    def toggle_picker(self):
        if self.picker.winfo_manager():
            self.picker.pack_forget()
        else:
            self.picker.pack(after=self.chart_bar,fill='x',pady=(0,8))
        self.update_caption()

    def update_caption(self):
        arrow='▴' if self.picker.winfo_manager() else '▾'
        self.chart_button.config(text=f'选择图表  {len(self.modes())}  {arrow}')

    def modes(self):
        return [i for i,v in enumerate(self.chart_flags) if v.get()]

    def save_charts(self):
        self.update_caption()
        self.redraw_compare(False)
        try:
            self.prefs.parent.mkdir(parents=True,exist_ok=True)
            self.prefs.write_text(json.dumps({'charts':self.modes()}),'utf8')
        except OSError:self.notice('显示偏好仅在本次打开期间有效')

    def reveal_chart(self,index):
        self.chart_flags[index].set(True)
        self.update_caption()
        self.redraw_compare()
        if index in self.chart_y:
            self.graph.yview_moveto(self.chart_y[index]/max(1,self.total_height))

    def show_note(self):
        if not hasattr(self,'notes'):return
        k=next(iter(self.library.selection()),None)
        r=self.records.get(k)
        n=self.notes;n.config(state='normal');n.delete('1.0','end')
        def row(title,body):
            n.insert('end',title+'   ','lead');n.insert('end',body+'\n')
        if not r:
            a=self.archived()
            self.note_title.config(text='历史档案' if a else '训练复盘')
            row('记录',a['summary'] if a else '选中一行查看复盘，勾选方框加入对比。')
        else:
            cfg=r['config'];note=r.get('note')
            self.note_title.config(text=self.labels.get(k,k[:10])[:14]+'  ·  原始复盘')
            if k in self.runs:
                try:
                    path=self.note_path()
                    if path.is_file():note=review(path.read_text('utf-8-sig'),r)
                except Exception:row('提示','复盘格式或权重不匹配。')
            from lab_store import memo_parts
            if memo:=memo_parts(r):row('备注',memo[0]+'\n'+memo[1])
            mode=self.note_mode.current()
            if mode==2:
                d=cfg['split_counts']
                row('数据',f"训练 {d['train']}    验证 {d['val']}    测试集 {d['test']}")
                row('训练',f"学习率 {cfg.get('learning_rate','—')}    最佳步 {r['best_step']} / {cfg.get('steps','—')}")
                row('权重',r['candidate_sha256'])
            elif note:
                fields=[('changes','改动'),('actions','建议')] if mode==0 else [('changes','改动'),('evidence','依据'),('risks','风险'),('actions','建议')]
                for key,title in fields:row(title,'  '.join(note[key]))
            else:
                row('改动',cfg['method']+'   '+cfg['reason'])
                row('建议','尚未导入 AI 复盘。点击「记录操作」可复制材料或导入回复。')
        n.config(state='disabled')
        self.note_title.config(text=('▾  ' if self.note_pane.winfo_manager() else '▸  ')+self.note_title.cget('text'))
    def set_base(self):
        ids=self.group_keys()
        if self.baseline.current()>=0:self.base_key=ids[self.baseline.current()]
        self.redraw_compare()
    def group_keys(self):
        if self.scope.get()==OVERVIEW:return list(self.checked)
        return list(self.sources.get(self.scope.get(),{}))
    def update_base(self):
        if self.scope.get()==OVERVIEW:
            self.baseline['values']=()
            self.baseline.set('各组独立，选单组可调整')
            self.redraw_compare(False)
            return
        keys=self.group_keys()
        self.baseline['values']=[self.labels[k] for k in keys]
        if keys:
            if self.base_key not in keys:self.base_key=keys[-1]
            self.baseline.current(keys.index(self.base_key))
        else:self.baseline.set('')
        self.redraw_compare(False)
    def update_charts(self):
        current=self.scope.get()
        self.sources={}
        chosen={k:r for k,r in self.records.items() if k in (self.checked or ())}
        self.labels={k:(k if k in self.examples else r['config']['method'][:16]) for k,r in self.records.items()}
        names=list(self.labels.values())
        for k,name in self.labels.items():
            if names.count(name)>1 and k not in self.examples:
                self.labels[k]=name[:7]+' · '+k[:6]
        def add(scope,k,r,group):
            self.sources.setdefault(scope,{})[k]=dict(r | group,id=self.labels[k])
        for source,title in [('main','人工'),('ai','AI 参考')]:
            for k,r in chosen.items():
                group=r if source=='main' else r.get('ai')
                if not group:continue
                token=group['test_version']
                scope=f"{title} {group['candidate']['n']} 张 · {token[:8]}"
                for other in self.sources.get(scope,{}).values():
                    if other['test_version']!=token or other['labels']!=r['labels']:
                        scope+=' · '+k[:8];break
                add(scope,k,r,group)
        for r,p in sorted(self.tests.values(),key=lambda x:x[0]['date'],reverse=True):
            for k,training in chosen.items():
                if training['candidate_sha256']!=r['candidate_sha256']:continue
                scope='复测 '+r['author']+' · '+r['test_version'][:10]+' / '+r.get('batch_id',r['date'])
                add(scope,k,training,r)
        self.originals=[name for name in self.sources if name.startswith('人工 ')]
        options=list(self.sources)
        if len(self.originals)>1:options.insert(0,OVERVIEW)
        self.scope['values']=options
        self.scope.set(current if current in options else next(iter(options),''))
        self.update_base()

    def focus_source(self,k):
        for scope,records in self.sources.items():
            if k in records:
                self.scope.set(scope);self.update_base()
                return
    def toggle_history(self):
        self.expanded=not self.expanded
        self.reload()
        if self.expanded:
            old=next((k for k in self.library.get_children() if k in self.hidden),None)
            if old:self.library.see(old)
    def setup_ticks(self):
        t=self.library
        t.config(show='tree headings',height=3)
        t.column('#0',width=51,minwidth=51,stretch=False,anchor='center')
        t.heading('#0',text='对比')
        t.bind('<Button-1>',self.click_mark)
        t.bind('<space>',lambda e:self.mark(t.focus()))
        t.bind('<Double-1>',lambda e:self.click_mark(e) if t.identify_column(e.x)=='#0' else self.inspect())
        t.tag_configure('old',foreground=GRAY,background='#F7F8FA')
    def click_mark(self,e):
        t=self.library
        if t.identify_column(e.x)=='#0':
            key=t.identify_row(e.y)
            if key in self.records:
                t.focus(key);t.selection_set(key)
                self.mark(key)
            return 'break'
    def mark(self,k):
        if k in self.records:
            self.checked.symmetric_difference_update([k])
            if k in self.checked and k not in self.group_keys():self.scope.set('')
            self.paint_ticks()
            if k in self.checked and k not in self.group_keys():
                self.focus_source(k)
        return 'break'
    def mark_all(self,on):
        self.scope.set('')
        self.checked=set(self.records) if on else set()
        self.paint_ticks()
    def paint_ticks(self):
        for k in self.records:
            self.library.item(k,image=self.icons[int(k in self.checked)])
        self.counter.config(text=f'已选 {len(self.checked)} / {len(self.records)} 项')
        self.batch_eval_btn.config(state='normal' if self.checked else 'disabled')
        self.update_charts()
    def split_caption(self,keys):
        if len(keys)<2:return ''
        versions=[]
        for k in keys:
            cfg=self.records[k].get('config',{})
            v=getattr(self,'split_info',{}).get(k,(None,cfg.get('split_versions')))[1]
            if not isinstance(v,dict) or v.get('test')!=self.records[k]['test_version']:
                v={}
            versions.append(v)
        from lab_store import key
        for part,changed,missing in [('val','验证条件不同','验证集无法核实'),
                                     ('train','训练数据变化','训练集无法核实')]:
            known=[v[part] for v in versions if key(v.get(part))]
            if len(set(known))>1:return changed
            if len(known)!=len(keys):return missing
        return '数据划分一致'

    def redraw_compare(self,reset=True):
        if not hasattr(self,'graph'):return
        c=self.graph
        self.plot_hint.hide()
        prior=c.canvasy(0) if not reset else 0
        c.delete('all')
        if reset:c.xview_moveto(0)
        modes=self.modes()
        self.chart_y={}
        chosen={k:r for k,r in self.records.items() if k in (self.checked or ())}
        overview=self.scope.get()==OVERVIEW
        group=self.sources.get(self.scope.get(),{})
        self.scope.configure(state='readonly' if self.sources and set(modes)-{4,7} else 'disabled')
        self.baseline.configure(state='readonly' if len(group)>1 and set(modes)&{0,1,2} else 'disabled')
        if not chosen or not modes:
            c.create_text(19,30,anchor='w',fill=GRAY,text='请勾选训练记录' if not chosen else '点击「选择图表」勾选要显示的内容')
        y=0
        for m in modes if chosen else []:
            title,tip=CHARTS[m]
            self.chart_y[m]=y
            if y:c.create_line(12,y,max(720,c.winfo_width()-18),y,fill=LINE)
            heading=c.create_text(14,y+21,text=title,font=('Microsoft YaHei UI',11,'bold'),anchor='w',fill=INK)
            x=c.bbox(heading)[2]+17
            tag=f'help{m}'
            c.create_oval(x-9,y+12,x+9,y+30,fill=TINT,outline='',tags=tag)
            c.create_text(x,y+21,text='?',fill=ACCENT,font=('Segoe UI',10,'bold'),tags=tag)
            c.tag_bind(tag,'<Enter>',lambda e,s=tip:self.plot_hint.defer(e.x_root+10,e.y_root+17,s))
            c.tag_bind(tag,'<Leave>',self.plot_hint.hide)
            c.tag_bind(tag,'<Button-1>',lambda e,s=tip:self.show_plot_help(e,s))
            grouped=overview and m not in (4,7)
            scopes=[self.scope.get()]
            if grouped:
                scopes=self.originals
                if m==2:scopes=[s for s in scopes if len(self.sources[s])>=2]
                if m==3:
                    focus=next(iter(self.library.selection()),None)
                    scopes=[next((s for s in scopes if focus in self.sources[s]),scopes[0])]
                if m==0 or (m==2 and 0 not in modes):
                    c.create_text(x+22,y+21,anchor='w',fill=GRAY,text='测试集不同，跨组需统一复测。请点「复测勾选项」。')
            elif m not in (4,7) and len(group)!=len(chosen):
                c.create_text(x+22,y+21,anchor='w',fill=GRAY,text=f'当前组 {len(group)} / {len(chosen)} 项 · 切换评测数据查看其他组')
            y+=39
            if not scopes:
                c.create_text(14,y+12,anchor='w',fill=GRAY,text='各组都只有一个模型，请用同一测试集复测勾选项。')
                y+=40
            for i,scope in enumerate(scopes):
                if grouped:
                    c.create_text(14,y+9,anchor='w',fill=ACCENT,text=f'{scope}   ·   {len(self.sources[scope])} 项')
                    y+=23
                if m==next((n for n in modes if n not in (4,7)),None) and scope in self.sources:
                    caption=self.split_caption(list(self.sources[scope]))
                    if caption:
                        color={'数据划分一致':GREEN,'训练数据变化':ACCENT,'验证条件不同':'#98560A'}.get(caption,GRAY)
                        c.create_text(14,y+9,anchor='w',fill=color,text='组内比较 · '+caption)
                        y+=23
                previous=len(c.find_all())
                self.draw_one(m,scope)
                block=f'body{m}_{i}'
                for item in c.find_all()[previous:]:c.addtag_withtag(block,item)
                c.move(block,0,y)
                bounds=c.bbox(block)
                y=(bounds[3] if bounds else y+11)+18
        bounds=c.bbox('all') or (0,0,1,1)
        self.total_height=max(y,bounds[3]+8)
        c.configure(scrollregion=(0,0,bounds[2]+12,self.total_height))
        if bounds[2]+12>c.winfo_width() and c.winfo_width()>1:
            if not self.horizontal.winfo_manager():self.horizontal.pack(side='bottom',fill='x',before=c)
        else:self.horizontal.pack_forget()
        c.yview_moveto(max(0,prior)/self.total_height)

    def show_plot_help(self,event,tip):
        self.plot_hint.body=tip
        self.plot_hint.show(event.x_root+10,event.y_root+17)

    def draw_one(self,mode,scope):
        c=self.graph
        w=max(715,c.winfo_width()-28)
        def label(x,y,s,color=INK,bold=False,anchor='w',**kw):
            c.create_text(x,y,text=s,fill=color,anchor=anchor,font=('Microsoft YaHei UI',10,'bold' if bold else 'normal'),**kw)
        def rect(x,y,width,height,color):
            c.create_rectangle(x,y,x+width,y+height,fill=color,outline='')
        def end():pass
        data=self.sources.get(scope,{})
        keys=list(data)
        chosen={k:r for k,r in self.records.items() if k in (self.checked or ())}

        ids=self.library.selection()
        focus=ids[0] if ids else None
        if mode in (4,7):
            data={k:dict(r,id=self.labels[k]) for k,r in chosen.items()}
            keys=list(data)
        if not data:
            label(16,36,'没有匹配的评测数据。',GRAY)
            return end()
        ref=self.base_key if self.base_key in data else keys[-1]
        candidate=focus if focus in data else keys[0]
        base=data[ref]
        if mode in (3,4,5,6,7):
            self.render_detail(mode,list(data.values()),data[candidate],label,rect,end)
            return
        others=[k for k in keys if k!=ref]
        ordering=[ref,*others]
        y=18
        is_ai=scope.startswith('AI')
        if mode==0:
            x1=int(w*.26);x2=int(w*.59);x3=int(w*.84)
            label(14,y,'模型',GRAY,True)
            label(x1,y,'匹配率' if is_ai else '准确率',ACCENT,True)
            label(x2,y,'宏 F1',GREEN,True)
            label(x3,y,'相对基准',GRAY,True)
            y+=32
            for k in ordering:
                r=data[k];s=r['candidate'];b=base['candidate']
                label(14,y,self.labels[k][:16],INK,True)
                for left,right,value,desc,color in [(x1,x2-126,s['accuracy'],f"{s['accuracy']:.1%}  {s['correct']}/{s['n']}",ACCENT),(x2,x3-75,s['macro_f1'],f"{s['macro_f1']:.4f}",GREEN)]:
                    length=right-left
                    rect(left,y-5,length,10,'#DFE5F0');rect(left,y-5,length*value,10,color)
                    label(right+7,y,desc,color,True)
                d=s['accuracy']-b['accuracy']
                label(x3,y,'—' if len(keys)==1 else '基准' if k==ref else f'{100*d:+.2f} 个百分点',RED if d<0 else GREEN if d else GRAY)
                y+=30
            if len(keys)==1:
                original=base.get('baseline')
                if original:
                    title=base.get('comparison','原始权重') if not scope.startswith('复测') else base['baseline_sha256'][:10]
                    label(14,y+3,f"原始对照 {title}   ·   命中 {original['correct']} → {base['candidate']['correct']} / {original['n']}    宏 F1 {original['macro_f1']:.4f} → {base['candidate']['macro_f1']:.4f}",GRAY)

            elif len(keys)==2:
                r=data[others[0]];a=base['candidate'];b=r['candidate']
                msg=f"{r['id']} 相对 {base['id']}   ·   宏 F1 {b['macro_f1']-a['macro_f1']:+.4f}"
                for newer,older,reverse in [(r,base,False),(base,r,True)]:
                    if newer.get('baseline_sha256')==older['candidate_sha256'] and newer.get('baseline')==older['candidate'] and 'fixed' in newer:
                        u,v=newer['fixed'],newer['regressed']
                        if reverse:u,v=v,u
                        msg+=f'   ·   改对 {u} 张，改错 {v} 张'
                        break
                label(14,y,msg,INK,True)

            return end()
        if mode==1:
            cell=(w-145)/len(base['labels'])
            label(14,y,'命中 / 样本',GRAY,True)
            for i,name in enumerate(base['labels']):
                short='扫码' if name=='二维码与条形码' else name[:2]+'\n'+name[2:]
                label(150+(i+.5)*cell,y+9,short,GRAY,False,'center')
            y+=50
            for k in ordering:
                label(12,y,self.labels[k][:12],INK,True)
                for i,row in enumerate(data[k]['candidate']['matrix']):
                    n=sum(row);hit=row[i];x=150+i*cell
                    ratio=hit/max(1,n)
                    color=['#E4EEFC','#B3D1FA','#4175C5','#1D4ED8'][min(3,int(ratio*4))] if n else LINE
                    rect(x,y-14,cell-2,28,color)
                    label(x+cell/2,y,f'{hit}/{n}' if n else '—',WHITE if ratio>=.5 else INK,False,'center')
                y+=34
            return end()
        if not others:label(14,y,'请选择同一测试集的两条记录，或点击「复测勾选项」。',GRAY)
        for k in others:
            r=data[k]
            label(14,y,f"{r['id']} 相对 {base['id']}   ·   各类命中数量变化",INK,True)
            y+=30
            changes=[]
            for i,name in enumerate(r['labels']):
                a=base['candidate']['matrix'][i];b=r['candidate']['matrix'][i]
                if a[i]!=b[i]:changes.append((b[i]-a[i],name,a[i],b[i],sum(a)))
            if not changes:label(14,y,'各类命中数均未变化。',GRAY);y+=24
            for d,name,old,new,n in sorted(changes):
                label(14,y,name);label(145,y,f'{old} → {new} / {n}')
                mid=(w+175)//2
                size=(mid-260)*abs(d)/max(abs(v[0]) for v in changes)
                color=RED if d<0 else GREEN
                rect(mid,y-14,1,28,'#93A2BE')
                rect(mid-size if d<0 else mid+1,y-5,size,10,color)
                label(w-55,y,f'{d:+} 张',color,True);y+=27
            y+=10
        end()
