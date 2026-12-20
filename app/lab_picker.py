"""Training dataset browser. Filters affect visibility only; selections span pages."""
from collections import Counter
from pathlib import Path
import tkinter as tk
from tkinter import ttk
from PIL import ImageTk
from album import read_manifest,display_category
from lab_dataset import status,ratios
from lab_engine import NAMES,read,sha,write
from ui_media import ThumbnailLoader
from ui_layout import button
from ui_polish import WHITE,INK,MUTED,LINE,BG,TINT,ACCENT,RED,GREEN,help_icon

LABELS=[display_category(k) for k in NAMES]
DRAFT='自定义选图'
DEFAULT='默认 · 每类最多 30 张'
PRESETS={DEFAULT:30,'每类最多 20 张':20,'每类最多 40 张':40}

def sample_rows(rows,limit):
    # Hash order keeps repeated draws stable and smaller samples nested.
    unique={}
    conflicts=set()
    for k,(_,_,row,cat,state) in enumerate(rows):
        if state!='已确认' or cat not in LABELS:continue
        digest=row['sha256'].lower()
        if unique.setdefault(digest,(cat,k))[0]!=cat:conflicts.add(digest)
    counts=Counter()
    result=set()
    for digest in sorted(unique.keys()-conflicts):
        cat,k=unique[digest]
        if counts[cat]<limit:
            result.add(k)
            counts[cat]+=1
    return result

STATES=['全部状态','已确认','待复核','未标注','有争议','模糊误拍','读取失败']
PARTS={'train':'训练','val':'验证','test':'测试'}

def label(p,s,bold=False,color=INK,size=10):
    return tk.Label(p,bg=p['bg'],text=s,fg=color,font=('Microsoft YaHei UI',size,'bold' if bold else 'normal'))

def strip(p,side='top'):
    f=tk.Frame(p,bg=WHITE)
    f.pack(side=side,fill='x',pady=4)
    return f

def btn(p,title,cmd,primary=False,side='left'):
    b=button(p,title,cmd,primary)
    b.pack(side=side,padx=3)
    return b

class Picker:
    def __init__(self,lab,p):
        self.lab=lab
        self.page=p
        self.loader=None
        self.source_hash=None
        self.restore_pending=True
        self.after_save='开始训练'
        self.last_plan=lab.private/'last-training-plan.json'
        self.source_rows=[]
        self.draft=set()
        self.saved=None
        self.rows=[]
        self.selected=set()
        self.filtered=[]
        self.cards={}
        self.index=0
        self.revision=0
        self.history=[(DRAFT,frozenset())]
        self.position=0
        self.timer=None
        self.plan_paths={}
        top=strip(p)
        label(top,'训练数据管理',True,size=15).pack(side='left')
        help_icon(top,'预设从全部批次的已确认图片中按类去重抽取，数量不足时全选。上限为划分前总数。切换预设可撤销，默认不使用对照集，可在对照集管理中设置排除范围。').pack(side='left',padx=5)
        btn(top,'返回标注',lab.back,side='right')
        self.plan=ttk.Combobox(top,state='readonly',width=30,values=[DRAFT])
        self.plan.current(0)
        self.plan.pack(side='right',padx=6)
        self.plan.bind('<<ComboboxSelected>>',self.choose)
        self.plan.bind('<MouseWheel>',lambda e:'break')
        label(top,'预设与已保存方案',color=MUTED).pack(side='right')
        self.actions=strip(p,'bottom')
        self.editor=tk.Frame(self.actions,bg=WHITE)
        self.editor.pack(fill='x')
        label(self.editor,'方案名').pack(side='left')
        self.name=ttk.Entry(self.editor,width=15)
        self.name.pack(side='left',padx=(5,12))
        self.portions=[]
        for title,n in zip(('训练','验证','测试'),(60,20,20)):
            label(self.editor,title).pack(side='left')
            field=ttk.Entry(self.editor,width=4,justify='center')
            field.insert(0,str(n))
            field.pack(side='left',padx=4)
            label(self.editor,'%',color=MUTED).pack(side='left',padx=(0,6))
            self.portions.append(field)
        help_icon(self.editor,'三项合计 100%。按类别和相似图片组尽量接近目标比例。交叉复测使用本方案的测试集。').pack(side='left')
        self.save=btn(self.editor,'保存并划分',self.prepare,True,'right')
        self.frozen=tk.Frame(self.actions,bg=WHITE)
        self.summary=label(self.frozen,'',True,GREEN)
        self.summary.pack(side='left')
        self.next=btn(self.frozen,'前往训练',lambda:lab.show('开始训练'),True,'right')
        btn(self.frozen,'交叉复测',lambda:lab.show('交叉复测'),side='right')
        btn(self.frozen,'复测勾选项',lab.checked_test,side='right')
        btn(self.frozen,'逐图划分',lab.open_plan,side='right')
        btn(self.frozen,'重新选图',self.new,side='right')
        tk.Frame(p,bg=LINE,height=1).pack(side='bottom',fill='x',pady=5)
        side=tk.Frame(p,bg=WHITE,width=204)
        side.pack(side='right',fill='y',padx=(12,0))
        side.pack_propagate(False)
        from lab_reference import manage
        self.reference=None
        self.ref_button=button(side,'对照集管理',lambda:manage(self))
        self.ref_button.pack(side='bottom',fill='x',pady=3)
        self.ref_status=label(side,'新方案 · 不排除对照集',color=MUTED,size=9)
        self.ref_status.config(wraplength=195)
        self.ref_status.pack(side='bottom',fill='x')
        self.total=label(side,'已选 0 张',True,ACCENT,13)
        self.total.config(anchor='w',width=1)
        self.total.pack(fill='x',pady=(6,3))
        self.chart=tk.Canvas(side,bg=WHITE,highlightthickness=0,width=200)
        self.chart.pack(fill='both',expand=True)
        self.chart.bind('<Configure>',lambda e:self.stats())
        left=tk.Frame(p,bg=WHITE)
        left.pack(fill='both',expand=True)
        bar=strip(left)
        def combo(choices,width):
            w=ttk.Combobox(bar,state='readonly',values=choices,width=width)
            w.current(0)
            w.pack(side='left',fill='x',expand=True,padx=(0,6))
            w.bind('<<ComboboxSelected>>',lambda e:self.filter())
            w.bind('<MouseWheel>',lambda e:'break')
            return w
        self.batch=combo(['全部批次',*[n for n,_ in lab.batches]],16)
        self.category=combo(['所有分类',*LABELS],12)
        self.state=combo(STATES,8)
        self.state.current(1)
        tools=strip(left)
        self.match=label(tools,'',color=MUTED)
        self.match.configure(width=11,anchor='w')
        self.match.pack(side='left')
        help_icon(tools,'按住左键框选。向右拖只选完整框住的卡片，向左拖碰到边就选。松开追加勾选，Esc 取消本次框选。').pack(side='left',padx=(3,0))
        self.only=tk.BooleanVar(value=False)
        self.only_box=ttk.Checkbutton(tools,text='只看已选',variable=self.only,command=self.filter)
        self.only_box.pack(side='left',padx=9)
        self.bulk=[btn(tools,t,lambda v=v:self.bulk_select(v),side='right')
                   for t,v in [('清空已选','clear'),('取消勾选结果','remove'),('全选筛选结果','add')]]
        foot=strip(left,'bottom')
        self.prev=btn(foot,'← 上一页',lambda:self.turn(-1))
        self.paging=label(foot,'',color=MUTED)
        self.paging.pack(side='left',padx=10)
        self.follow=btn(foot,'下一页 →',lambda:self.turn(1))
        self.redo_btn=btn(foot,'重做 Ctrl+Y',lambda:self.travel(1),side='right')
        self.undo_btn=btn(foot,'撤销 Ctrl+Z',lambda:self.travel(-1),side='right')
        self.grid=tk.Canvas(left,bg=BG,highlightthickness=0,width=1,height=1,takefocus=True)
        self.grid.pack(fill='both',expand=True,pady=(2,0))
        self.grid.bind('<Configure>',self.resize)
        self.grid.bind('<Destroy>',self.close)
        self.drag=None
        self.bounds={}
        self.selectable={}
        self.photos={}
        self.icons=lab.icons
        self.frame_timer=self.outline=None
        self.generation=0
        self.chart_size=None
        self.grid.bind('<ButtonPress-1>',self.begin_drag)
        self.grid.bind('<B1-Motion>',self.move_drag)
        self.grid.bind('<ButtonRelease-1>',self.finish_drag)
        for key in ('Left','Right','Up','Down','space'):
            self.grid.bind('<'+key+'>',self.keyboard)
        self.grid.bind('<Escape>',self.cancel_drag)
        self.grid.bind('<Unmap>',self.cancel_drag)
        self.grid.bind('<FocusOut>',self.cancel_drag)
        self.save.config(state='disabled')

        self.root=self.grid.winfo_toplevel()
        self.bindings={seq:self.root.bind(seq,self.key_history,add='+')
                       for seq in ('<Control-z>','<Control-Z>','<Control-y>','<Control-Y>')}
        self.history_controls()

    def history_controls(self):
        self.undo_btn.config(state='normal' if not self.saved and self.position else 'disabled')
        self.redo_btn.config(state='normal' if not self.saved and self.position+1<len(self.history) else 'disabled')
        if not self.saved:self.plan.set(self.history[self.position][0])

    def record(self,label=DRAFT):
        if self.history[self.position][1]==self.selected and label==DRAFT:return
        state=(label,frozenset(self.selected))
        if state==self.history[self.position]:return
        del self.history[self.position+1:]
        self.history.append(state)
        if len(self.history)>81:self.history.pop(0)
        self.position=len(self.history)-1
        self.revision+=1
        self.history_controls()

    def preset(self,label):
        chosen=sample_rows(self.rows,PRESETS[label])
        self.selected.clear()
        self.selected.update(chosen)
        self.record(label)

    def key_history(self,event):
        if self.saved or not self.grid.winfo_ismapped():return
        if event.widget.winfo_class() in ('Entry','TEntry','Text','Spinbox','TSpinbox'):return
        self.travel(-1 if event.keysym.lower()=='z' else 1)
        return 'break'

    def travel(self,step):
        if self.saved:return
        if self.drag:
            self.cancel_drag()
            return
        if not 0<=self.position+step<len(self.history):return
        self.position+=step
        self.selected.clear()
        self.selected.update(self.history[self.position][1])
        self.revision+=1
        self.history_controls()
        if self.only.get():self.filter()
        else:self.update_checks()

    def begin_drag(self,event):
        if self.saved or not self.cards:return 'break'
        self.cancel_drag()
        self.grid.focus_set()
        key=next((k for k,(l,t,r,b) in self.bounds.items()
                  if l<=event.x<=r and t<=event.y<=b),None)
        self.drag=(event.x,event.y,key)
        self.cursor=key
        self.grid.delete('key_focus')
        self.dragged=False
        self.preview=set()
        self.drag_color=None
        self.pending_point=None
        return 'break'

    def move_drag(self,event):
        if not self.drag:return 'break'
        # Keep the newest pointer sample; never queue one repaint per motion event.
        self.pending_point=(event.x,event.y)
        if max(abs(event.x-self.drag[0]),abs(event.y-self.drag[1]))>=5:
            self.dragged=True
        if self.frame_timer is None:
            self.frame_timer=self.grid.after(8,self.paint_drag)
        return 'break'

    def paint_drag(self):
        self.frame_timer=None
        if not self.drag:return
        g=self.grid
        x0,y0,_=self.drag
        x,y=self.pending_point
        x=max(0,min(x,g.winfo_width()-1))
        y=max(0,min(y,g.winfo_height()-1))
        if self.outline is None:
            if max(abs(x-x0),abs(y-y0))<5:return
            self.outline=g.create_rectangle(x0,y0,x,y,width=2)
        left,right=sorted((x0,x))
        top,bottom=sorted((y0,y))
        crossing=x<x0
        color=GREEN if crossing else ACCENT
        g.coords(self.outline,left,top,right,bottom)
        if crossing:
            hits={k for k,(a,b,r,d) in self.selectable.items()
                  if left<=r and right>=a and top<=d and bottom>=b}
        else:
            hits={k for k,(a,b,r,d) in self.selectable.items()
                  if left<=a and top<=b and right>=r and bottom>=d}
        if self.drag_color!=color:
            g.itemconfigure(self.outline,outline=color,dash=(6,4) if crossing else ())
            changed=self.preview|hits
        elif hits!=self.preview:
            changed=self.preview^hits
        else:return
        for k in changed:
            self.paint_card(k,color if k in hits else None)
        self.preview=hits
        self.drag_color=color
        self.match.config(text=('相交' if crossing else '全包')+f' +{len(hits-self.selected)}',fg=color)
        self.stats(self.selected|hits)

    def stop_frame(self):
        if self.frame_timer is not None:
            self.grid.after_cancel(self.frame_timer)
            self.frame_timer=None

    def cancel_drag(self,event=None):
        self.stop_frame()
        if not self.drag:return
        self.drag=None
        if self.outline is not None:
            self.grid.delete(self.outline)
            self.outline=None
            for k in self.preview:self.paint_card(k)
            self.match.config(text=f'符合 {len(self.filtered)} 张',fg=MUTED)
            self.stats()
        return 'break'

    def finish_drag(self,event):
        if not self.drag:return 'break'
        key=self.drag[2]
        self.stop_frame()
        # Release can arrive before the next frame. Commit the actual endpoint.
        self.pending_point=(event.x,event.y)
        self.paint_drag()
        click=self.outline is None and not self.dragged
        if not click and self.preview-self.selected:
            self.selected.update(self.preview)
            self.record()
        self.cancel_drag()
        if click and key is not None:self.toggle(key)
        return 'break'

    def paint_card(self,k,preview=None):
        border,check=self.cards[k]
        checked=k in self.selected or preview is not None
        self.grid.itemconfigure(border,outline=preview or (ACCENT if checked else LINE))
        if check:self.grid.itemconfigure(check,image=self.icons[checked])

    def keyboard(self,event):
        if self.saved or self.drag or not self.selectable:return
        keys=list(self.selectable)
        if event.keysym=='space':
            if self.cursor in self.selectable:self.toggle(self.cursor)
            return 'break'
        step={'Left':-1,'Right':1,'Up':-self.columns,'Down':self.columns}[event.keysym]
        old=self.cursor
        self.cursor=keys[max(0,min(len(keys)-1,keys.index(old)+step))] if old in keys else keys[0]
        self.grid.delete('key_focus')
        a,b,r,d=self.bounds[self.cursor]
        self.grid.create_rectangle(a+3,b+3,r-3,d-3,outline=ACCENT,dash=(3,3),tags='key_focus')
        return 'break'


    def close(self,event):
        if event.widget!=self.grid:return
        for seq,token in self.bindings.items():self.root.unbind(seq,token)
        if self.timer:self.grid.after_cancel(self.timer)
        self.stop_frame()
        if self.loader:self.loader.close()

    def resize(self,event):
        if self.timer:self.grid.after_cancel(self.timer)
        self.timer=self.grid.after(80,self.render)

    def choices(self,plans):
        self.plan_paths=dict(plans)
        self.plan['values']=[*PRESETS,'空白方案',*([DRAFT] if self.saved else []),*plans]
        if self.saved and self.saved not in plans.values():
            self.new()
            self.lab.notice('原方案文件不可用，已返回选图')

    def restore_plan(self):
        if not self.restore_pending:return
        self.restore_pending=False
        if self.saved or self.source_hash is not None or not self.plan_paths:return
        try:
            if self.last_plan.exists():
                saved_id=read(self.last_plan)['folder']
                key=next((k for k,p in self.plan_paths.items() if p.name==saved_id),None)
                if not key:
                    self.lab.ready.config(text='上次方案已移走，请在「训练数据管理」打开其他方案。')
                    return
            else:
                key=next(iter(self.plan_paths))
            folder=self.plan_paths[key]
            info=read(folder/'计划.json')
            active={Path(path) for _,path in self.lab.batches}
            if active and any(Path(d['path']) not in active for d in info['sources_local']):return
            self.plan.set(key)
            self.open_choice(remember=False)
        except (OSError,ValueError,KeyError,TypeError):
            self.lab.notice('无法恢复上次方案，请在训练数据管理中重新打开')

    def for_retest(self,target):
        self.restore_pending=False
        self.new()
        self.after_save=target
        self.lab.show('准备数据')

    def clear_plan(self):
        self.lab.team_plan=None
        self.lab.team_train_button.config(state='disabled')
        self.lab.ready.config(text='暂无方案，请在「训练数据管理」保存并划分。',fg=MUTED)

    def sync(self):
        if self.saved:return
        try:
            signatures=tuple(sha(path) for _,path in self.lab.batches)
            if self.source_hash==signatures:
                self.stats()
                return
            rows=[]
            for b,(_,path) in enumerate(self.lab.batches):
                for i,r in enumerate(read_manifest(path)):
                    st=status(r)
                    if st=='已确认' and not Path(r['path']).is_file():st='读取失败'
                    rows.append((b,i,r,display_category(r['label']) or '未标注',st))
                if sha(path)!=signatures[b]:raise ValueError('标注正在更新，请稍后重新打开')
        except (OSError,ValueError) as exc:
            self.lab.notice(str(exc))
            self.save.config(state='disabled')
            return
        if self.source_hash is not None:
            keep={(b,r['sha256'],r['path'],cat) for b,i,r,cat,st in (self.source_rows[k] for k in self.draft)}
            self.draft={k for k,(b,i,r,cat,st) in enumerate(rows) if st=='已确认' and (b,r['sha256'],r['path'],cat) in keep}
            self.lab.notice('已同步标注，保留仍符合条件的勾选')
        initial=self.source_hash is None
        self.history=[(DRAFT,frozenset(self.draft))]
        self.position=0
        self.revision+=1
        self.source_hash=signatures
        self.source_rows=rows
        self.rows=rows
        self.selected=self.draft
        if initial:self.preset(DEFAULT)
        self.history_controls()
        self.filter()

    def new(self):
        self.plan.set(DRAFT)
        self.open_choice()

    def choose(self,event):
        blank=self.plan.get()=='空白方案'
        self.open_choice()
        if blank:self.bulk_select('clear')
        self.grid.focus_set()

    def open_choice(self,remember=True):
        self.restore_pending=False
        choice=self.plan.get()
        folder=self.plan_paths.get(choice)
        self.cancel_drag()
        if folder:
            try:
                data=read(folder/'计划.json')
                snap=folder/'本轮数据划分.csv'
                if sha(snap)!=data['snapshot_sha256']:raise ValueError('方案划分已损坏，请重新选图')
                records=read_manifest(snap)
                stale=any(not Path(d['path']).is_file() or sha(d['path'])!=d['sha256'] for d in data['sources_local'])
            except (ValueError,OSError,KeyError) as exc:
                self.new()
                return self.lab.notice(str(exc))
        self.clear_plan()
        self.saved=folder
        self.choices(self.plan_paths)
        self.only.set(False)
        self.batch.current(0)
        self.category.current(0)
        if folder:
            self.rows=[(0,i,r,display_category(r['label']),PARTS[r['split']]) for i,r in enumerate(records)]
            self.selected=set(range(len(records)))
            self.state.config(values=['全部用途',*PARTS.values()])
            self.state.current(0)
            self.batch.pack_forget()
            self.only_box.pack_forget()
            for w in self.bulk:w.pack_forget()
            self.editor.pack_forget()
            self.frozen.pack(fill='x')
            d=data['split_counts']
            line=f"训练 {d['train']}    验证 {d['val']}    测试 {d['test']}"
            if data.get('excluded_reference'):line+='  ·  排除 '+data['excluded_reference']['name'][:10]
            self.summary.config(text=line)
            if stale:
                self.lab.ready.config(text='标注已变化，请在「训练数据管理」重新划分。',fg=RED)
                self.lab.notice('标注清单已更改或移动，复测仍可使用快照。训练前请重新选图。')
            else:
                self.lab.team_plan=folder
                from datetime import datetime
                try:when=datetime.strptime(folder.name,'%Y%m%d-%H%M%S-%f').strftime('%Y-%m-%d %H:%M')
                except ValueError:when=folder.name
                title=data.get('name') or '已保存方案'
                self.lab.ready.config(text=f'{title}   ·   {when}      {line}',fg=GREEN)
                if remember:
                    try:write(self.last_plan,dict(folder=folder.name))
                    except OSError:self.lab.notice('本次方案已载入，无法记住下次选择')
                self.lab.sync_models()
            self.next.config(state='disabled' if stale else 'normal')
            self.lab.snap_box.set(self.plan.get())
        else:
            self.rows=self.source_rows
            self.selected=self.draft
            self.state.config(values=STATES)
            self.state.current(1)
            self.batch.pack(before=self.category,side='left',fill='x',expand=True,padx=(0,6))
            self.only_box.pack(side='left',padx=9)
            for w in self.bulk:w.pack(side='right',padx=3)
            self.frozen.pack_forget()
            self.editor.pack(fill='x')
            self.sync()
            if choice in PRESETS:self.preset(choice)
        self.history_controls()
        self.filter()

    def filter(self):
        b=self.batch.current()-1
        cat=self.category.current()
        st=self.state.current()
        self.filtered=[k for k,(batch,i,r,name,state) in enumerate(self.rows)
                       if (b<0 or b==batch) and (not cat or name==self.category.get())
                       and (not st or state==self.state.get()) and (not self.only.get() or k in self.selected)]
        self.index=0
        self.render()

    def turn(self,step):
        self.index+=step
        self.render()

    def bulk_select(self,mode):
        if self.saved:return
        self.grid.focus_set()
        if mode=='clear':self.selected.clear()
        elif mode=='add':self.selected.update(k for k in self.filtered if self.rows[k][4]=='已确认')
        else:self.selected.difference_update(self.filtered)
        self.record()
        if self.only.get():self.filter()
        else:self.update_checks()

    def toggle(self,k):
        if self.saved or self.rows[k][4]!='已确认':return
        self.selected.symmetric_difference_update([k])
        self.record()
        if self.only.get() and k not in self.selected:
            self.filtered.remove(k)
            self.render()
        else:self.update_checks()

    def update_checks(self):
        for k in self.cards:self.paint_card(k)
        self.stats()

    def stats(self,selection=None):
        if selection is None:selection=self.selected
        c=self.chart
        counts=Counter(self.rows[k][3] for k in selection)
        self.total.config(text=f"{'已纳入' if self.saved else '已选'} {len(selection)} 张 · {len(counts)} 类")
        if not self.drag:
            self.save.config(state='normal' if self.selected and not self.saved else 'disabled')
        step=min(32,max(17,(c.winfo_height()-3)/len(LABELS)))
        if self.chart_size!=step:
            c.delete('all')
            self.chart_size=step
            self.bars={}
            for i,name in enumerate(LABELS):
                y=step*(i+.5)
                label=c.create_text(0,y,anchor='w',text=name,font=('Microsoft YaHei UI',9))
                c.create_rectangle(95,y-3,163,y+3,fill=BG,outline='')
                bar=c.create_rectangle(95,y-3,95,y+3,fill=ACCENT,outline='')
                count=c.create_text(201,y,anchor='e')
                self.bars[name]=[label,bar,count,y,None]
        peak=max(counts.values(),default=1)
        for name,items in self.bars.items():
            label,bar,count,y,previous=items
            n=counts[name]
            if previous==(n,peak):continue
            items[-1]=(n,peak)
            c.coords(bar,95,y-3,95+68*n/peak,y+3)
            c.itemconfigure(bar,state='normal' if n else 'hidden')
            c.itemconfigure(label,fill=INK if n else MUTED)
            c.itemconfigure(count,text=str(n),fill=INK if n else MUTED)

    def render(self):
        self.cancel_drag()
        if self.timer:self.grid.after_cancel(self.timer)
        self.timer=None
        grid=self.grid
        for item in grid.winfo_children():item.destroy()
        self.generation+=1
        grid.delete('all')
        self.cursor=None
        self.bounds.clear()
        self.selectable.clear()
        self.photos.clear()
        self.cards.clear()
        w,h=grid.winfo_width(),grid.winfo_height()
        cols=max(1,w//142)
        lines=max(1,h//132)
        self.columns=cols
        size=cols*lines
        total=max(1,(len(self.filtered)+size-1)//size)
        self.index=max(0,min(total-1,self.index))
        self.match.config(text=f'符合 {len(self.filtered)} 张')
        self.paging.config(text=f'{self.index+1} / {total}')
        self.prev.config(state='normal' if self.index else 'disabled')
        self.follow.config(state='normal' if self.index<total-1 else 'disabled')
        can=any(self.rows[i][4]=='已确认' for i in self.filtered)
        for b in self.bulk[1:]:b.config(state='normal' if can else 'disabled')
        self.stats()
        if w<100 or h<90:return
        if not self.filtered:
            empty=tk.Frame(grid,bg=BG)
            empty.place(relx=.5,rely=.5,anchor='center')
            if not self.rows:
                msg='还没有导入标注批次'
            elif self.only.get():msg='当前范围没有已选图片'
            elif self.state.get()=='已确认':msg='当前范围没有已确认图片'
            else:msg='没有符合条件的图片'
            label(empty,msg,True,MUTED,11).pack(pady=9)
            if not self.rows:button(empty,'去标注页导入图片',self.lab.back,True).pack()
            else:button(empty,'重置筛选',self.reset_filters).pack()
            return
        if not self.loader:self.loader=ThumbnailLoader(grid,self.lab.home/'private/thumbnails')
        cw,ch=w//cols,h//lines
        for j,k in enumerate(self.filtered[self.index*size:(self.index+1)*size]):
            b,_,r,name,st=self.rows[k]
            x,y=j%cols*cw+4,j//cols*ch+4
            right,bottom=x+cw-9,y+ch-9
            self.bounds[k]=(x,y,right,bottom)
            border=grid.create_rectangle(x+1,y+1,right,bottom,fill=WHITE,width=2,outline=LINE)
            enabled=st=='已确认' and not self.saved
            cy=bottom-15
            font=('Microsoft YaHei UI',9)
            check=None
            if enabled:
                self.selectable[k]=self.bounds[k]
                check=grid.create_image(x+15,cy,image=self.icons[False])
                grid.create_text(x+29,cy,text=name,anchor='w',font=font,fill=INK)
            else:
                grid.create_text(x+5,cy,text=st,anchor='w',font=font,fill=ACCENT if self.saved else MUTED)
                grid.create_text(right-5,cy,text=name,anchor='e',font=font,fill=INK)
            self.cards[k]=(border,check)
            photo=grid.create_image(x+2,y+2,anchor='nw')
            def loaded(key,tile,item=photo,version=self.generation):
                if version!=self.generation or not grid.winfo_exists():return
                if tile is None:
                    ax,ay=grid.coords(item)
                    grid.create_text(ax+8,ay+16,text='预览不可用',anchor='w',fill=MUTED)
                    return
                self.photos[item]=ImageTk.PhotoImage(tile,master=grid)
                grid.itemconfigure(item,image=self.photos[item])
            try:self.loader.request(r['path'],cw-12,ch-42,loaded)
            except OSError:loaded(None,None)
        self.update_checks()

    def reset_filters(self):
        self.only.set(False)
        for box in (self.batch,self.category,self.state):box.current(0)
        self.filter()

    def set_reference(self,folder):
        self.reference=folder
        self.ref_status.config(text='新方案排除 · '+read(folder/'计划.json')['name'] if folder else '新方案 · 不排除对照集')
        self.revision+=1

    def selection_sources(self):
        lab=self.lab
        sources=[]
        for b,(_,path) in enumerate(lab.batches):
            ids=[self.rows[k][1] for k in sorted(self.selected) if self.rows[k][0]==b]
            if not ids:continue
            if sha(path)!=self.source_hash[b]:
                self.sync()
                raise ValueError('标注有变化，已刷新选图，请确认后重新保存')
            sources.append(dict(path=str(path),sha256=self.source_hash[b],count=len(ids),indices=ids))
        return sources

    def prepare(self):
        lab=self.lab
        if self.saved or not lab.available() or not self.selected:return
        try:
            parts=ratios([p.get() for p in self.portions])
            sources=self.selection_sources()
            if len(self.selected)<4 or len({self.rows[i][3] for i in self.selected})<2:
                raise ValueError('至少选择 2 个类别、4 组不同的已确认图片')
            from datetime import datetime
            uid=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            name=self.name.get().strip() or (self.plan.get() if self.plan.get() in PRESETS else '方案 '+uid[:15])
            if len(name)>36:raise ValueError('方案名请控制在 36 个字符以内')
            folder=lab.home/'private/training-plans'/uid
            request=lab.private/'selections'/(uid+'.json')
            write(request,dict(name=name,ratios=parts,sources=sources,exclude_reference=str(self.reference) if self.reference else None))
        except (OSError,ValueError) as exc:return lab.notice(str(exc))
        target=self.after_save
        revision=self.revision
        settings=(self.name.get(),*[f.get() for f in self.portions])
        def done():
            lab.reload()
            key=next(k for k,p in self.plan_paths.items() if p==folder)
            if revision!=self.revision or self.saved or settings!=(self.name.get(),*[f.get() for f in self.portions]):
                return lab.notice('方案已保存，可从「已保存方案」打开')
            self.plan.set(key)
            self.open_choice()
            data=read(folder/'计划.json')
            labels={'unreadable':'读取失败','unconfirmed':'未确认','blurred':'模糊','duplicate':'重复','benchmark_overlap':'对照集重合'}
            reasons='、'.join(f'{labels.get(k,k)} {v}' for k,v in data['excluded_counts'].items() if v)
            lab.notice('已保存 · '+name+('    排除 '+reasons if reasons else ''))
            self.after_save='开始训练'
            if not lab.team_plan or lab.active_page not in ('准备数据','模型训练','运行日志'):return
            if target=='同批复测':lab.checked_test()
            else:lab.show(target)
        lab.launch([lab.home/'lab_dataset.py',request,folder],done)

        if lab.busy:lab.notice('正在去重并检查相似图，完成后将显示实际划分')
