"""Training dataset browser. Filters affect visibility only; selections span pages."""
from collections import Counter
from pathlib import Path
import tkinter as tk
from tkinter import ttk
from PIL import ImageTk
from album import read_manifest,display_category,split_tags,COMMON_TAGS,ANNOTATION_TAGS
from lab_dataset import status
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

def export_zip(target,rows,sources):
    import csv,hashlib,io,os,tempfile,zipfile
    target=Path(target)
    if target.exists():raise ValueError('文件已存在，请使用新文件名。')
    def verify():
        if any(sha(path)!=digest for path,digest in sources):
            raise ValueError('标注已变化，请刷新后重新检查勾选。')
    verify()
    table=io.StringIO(newline='')
    writer=csv.writer(table)
    writer.writerow(['path','label','sha256','tags'])
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as tmp:
        partial=Path(tmp.name)
    try:
        with zipfile.ZipFile(partial,'w') as archive:
            for i,row in enumerate(rows,1):
                source=Path(row['path'])
                name=f'images/{i:06d}{source.suffix.lower()}'
                digest=hashlib.sha256()
                with source.open('rb') as src,archive.open(name,'w') as out:
                    for chunk in iter(lambda:src.read(1024*1024),b''):
                        digest.update(chunk)
                        out.write(chunk)
                if digest.hexdigest()!=row['sha256']:
                    raise ValueError('原图已变化，请重新检查标注。')
                writer.writerow([name,row['label'],row['sha256'],row.get('tags') or ''])
            archive.writestr('labels.csv',table.getvalue().encode('utf-8-sig'))
        verify()
        if target.exists():raise ValueError('文件已存在，请使用新文件名。')
        os.rename(partial,target)
    finally:
        partial.unlink(missing_ok=True)


class Picker:
    def __init__(self,lab,p):
        self.lab=lab
        self.page=p
        self.loader=None
        self.source_hash=None
        self.after_save='开始训练'
        self.source_rows=[]
        self.draft=set()
        self.saved=None
        self.rows=[]
        self.exporting=False
        self.targets=set()
        self.selected=set()
        self.filtered=[]
        self.cards={}
        self.index=0
        self.revision=0
        self.history=[(DRAFT,frozenset())]
        self.position=0
        self.timer=None
        top=strip(p)
        label(top,'训练数据管理',True,size=15).pack(side='left')
        from lab_reference import ROLES,compose,save_set,library,catalog
        btn(top,'返回标注',lab.back,side='right')
        btn(top,'数据集库',lambda:library(self),side='right')
        tk.Frame(p,bg=LINE,height=1).pack(fill='x',pady=(4,6))
        self.selector=strip(p)
        self.selector_title=label(self.selector,'选图预设',True)
        self.selector_title.pack(side='left',padx=(0,10))
        self.plan=ttk.Combobox(self.selector,state='readonly',width=29,values=[DRAFT])
        self.plan.config(values=[*PRESETS,'清空选图',DRAFT])
        self.plan.set(DRAFT)
        self.plan.pack(side='left')
        self.plan.bind('<<ComboboxSelected>>',self.choose)
        self.plan.bind('<MouseWheel>',lambda e:'break')
        self.export_btn=btn(self.selector,'导出已选原图 + CSV',self.export_selected,side='right')
        self.export_btn.config(state='disabled')
        self.hint=label(self.selector,'勾选图片后，在下方选择创建方式。',color=MUTED)
        self.hint.pack(side='left',padx=12,fill='x',expand=True)
        self.hint.config(anchor='w')
        self.actions=strip(p,'bottom')
        self.editor=tk.Frame(self.actions,bg=WHITE)
        self.editor.pack(fill='x')
        label(self.editor,'创建方式',True).pack(side='left')
        self.purpose=ttk.Combobox(self.editor,state='readonly',width=11,values=[*ROLES.values(),'按比例创建'])
        self.purpose.current(0)
        self.purpose.bind('<MouseWheel>',lambda e:'break')
        self.purpose.pack(side='left',padx=(6,14))
        name_label=label(self.editor,'数据集名称')
        self.name=ttk.Entry(self.editor,width=21)
        ratios_bar=tk.Frame(self.editor,bg=WHITE)
        self.ratio_fields=[]
        for title,value in zip(('训练','验证','测试'),(60,20,20)):
            label(ratios_bar,title).pack(side='left')
            field=ttk.Entry(ratios_bar,width=4,justify='center')
            field.insert(0,str(value))
            field.pack(side='left',padx=4)
            label(ratios_bar,'%',color=MUTED).pack(side='left',padx=(0,8))
            self.ratio_fields.append(field)
        extras=tk.Frame(self.actions,bg=WHITE)
        label(extras,'批次名称').pack(side='left')
        self.batch_name=ttk.Entry(extras,width=15)
        self.batch_name.pack(side='left',padx=(6,12))
        self.exclude=ttk.Combobox(extras,state='readonly',width=16,
            postcommand=lambda:self.exclude.configure(values=['不额外排除',*catalog(lab.private)]))
        self.exclude.set('不额外排除')
        self.exclude.bind('<MouseWheel>',lambda e:'break')
        self.exclude.pack(side='left')
        def layout(event=None):
            if self.purpose.current()!=len(ROLES):return
            required=sum(w.winfo_reqwidth() for w in self.editor.pack_slaves() if w!=extras)+extras.winfo_reqwidth()+70
            narrow=self.editor.winfo_width()<required
            target=self.actions if narrow else self.editor
            if extras.winfo_manager() and str(extras.pack_info().get('in'))==str(target):return
            extras.pack_forget()
            extras.pack(in_=target,side='top' if narrow else 'left',anchor='w',pady=(5,0) if narrow else 0)
        self.editor.bind('<Configure>',layout)
        def submit():
            if self.purpose.current()==len(ROLES):compose(self)
            else:save_set(self)
        self.save=btn(self.editor,'保存训练集',submit,True,'right')
        def update_creation(event=None):
            batch=self.purpose.current()==len(ROLES)
            for item in (name_label,self.name,ratios_bar,extras):item.pack_forget()
            if batch:
                ratios_bar.pack(side='left')
                self.editor.after_idle(layout)
            else:
                name_label.pack(side='left')
                self.name.pack(side='left',padx=(6,12))
            self.hint.config(text='比例合计 100%，填 0% 跳过该项。批次名称留空时自动命名。' if batch else '勾选图片后，在下方选择创建方式。')
            self.save.config(text='按比例创建' if batch else '保存'+self.purpose.get())
            if self.purpose.get()!='测试集':self.after_save='开始训练'
        self.purpose.bind('<<ComboboxSelected>>',update_creation)
        update_creation()
        help_icon(self.editor,'保存数据集只记录当前所选图片和用途。按比例创建只生成比例大于 0% 的数据集。同组和近似图会一起划分，实际张数可能略有偏差。请到「模型训练」选择使用。').pack(side='right',padx=6)
        tk.Frame(p,bg=LINE,height=1).pack(side='bottom',fill='x',pady=5)
        side=tk.Frame(p,bg=WHITE,width=204)
        side.pack(side='right',fill='y',padx=(12,0))
        side.pack_propagate(False)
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
        self.states={'已确认'}
        self.tags=set()
        self.row_tags=[]
        self.conditions=button(bar,'已确认 ▾',self.edit_filters)
        self.conditions.config(width=21)
        self.conditions.pack(side='left',fill='x',expand=True,padx=(0,6))
        tools=strip(left)
        self.match=label(tools,'',color=MUTED)
        self.match.configure(width=11,anchor='w')
        self.match.pack(side='left')
        help_icon(tools,'批量操作覆盖筛选结果的所有页，只能勾选已确认图片。筛选不会取消其他勾选。选图预设会替换全部勾选。按住左键框选。向右拖只选完整框住的卡片，向左拖碰到边就选。松开追加勾选，Esc 取消本次框选。').pack(side='left',padx=(3,0))
        self.only=tk.BooleanVar(value=False)
        self.only_box=ttk.Checkbutton(tools,text='只看已选',variable=self.only,command=self.filter)
        self.only_box.pack(side='left',padx=9)
        self.bulk_btn=btn(tools,'全选筛选结果',self.toggle_results,side='right')
        self.bulk_btn.config(state='disabled')
        self.result_count=label(tools,'',color=MUTED)
        self.result_count.pack(side='right',padx=6)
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
            self.refresh_actions()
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

    def for_retest(self,target):
        self.purpose.current(2)
        self.purpose.event_generate('<<ComboboxSelected>>')
        self.after_save=target
        self.lab.show('准备数据')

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
        self.row_tags=[set(split_tags(r.get('tags') or '')) for _,_,r,_,_ in rows]
        # A preset may pick an untagged copy of a sensitive photo in another batch.
        sensitive={r['sha256'] for (_,_,r,_,_),tags in zip(rows,self.row_tags)
                   if r['sha256'] and '敏感信息' in tags}
        for (_,_,r,_,_),tags in zip(rows,self.row_tags):
            if r['sha256'] in sensitive:tags.add('敏感信息')
        self.selected=self.draft
        if initial:self.preset(DEFAULT)
        self.history_controls()
        self.filter()

    def choose(self,event):
        choice=self.plan.get()
        self.cancel_drag()
        self.sync()
        if choice in PRESETS:
            self.preset(choice)
            self.filter()
        elif choice=='清空选图':self.bulk_select('clear')
        self.history_controls()
        self.grid.focus_set()

    def edit_filters(self):
        w=tk.Toplevel(self.root,bg=WHITE,padx=16,pady=12)
        w.title('状态与标签筛选')
        w.transient(self.root)
        w.bind('<Escape>',lambda e:w.destroy())
        def group(title,choices,chosen):
            label(w,title,True).pack(anchor='w',pady=(6,3))
            frame=strip(w)
            variables={}
            for i,key in enumerate(choices):
                variables[key]=tk.BooleanVar(w,value=key in chosen)
                ttk.Checkbutton(frame,text=key,variable=variables[key]).grid(
                    row=i//5,column=i%5,sticky='w',padx=(0,12),pady=2)
            return variables
        states=group('标注状态',STATES[1:],self.states)
        keys=dict.fromkeys([*COMMON_TAGS,*(t for group_tags in ANNOTATION_TAGS.values() for t in group_tags)])
        tags=group('辅助标签',keys,self.tags)
        label(w,'每组可多选，匹配任一项即可。两组同时生效，留空表示不限。',color=MUTED).pack(anchor='w',pady=6)
        label(w,'“敏感信息”也会匹配其他批次中内容完全相同的图片。',color=MUTED).pack(anchor='w')
        def apply():
            self.states={k for k,v in states.items() if v.get()}
            self.tags={k for k,v in tags.items() if v.get()}
            w.destroy()
            self.filter()
        def clear():
            for v in (*states.values(),*tags.values()):v.set(False)
        actions=strip(w)
        btn(actions,'清除条件',clear)
        btn(actions,'应用筛选',apply,True,'right')
        btn(actions,'取消',w.destroy,side='right')
        w.update_idletasks()
        x=max(0,self.root.winfo_rootx()+(self.root.winfo_width()-w.winfo_reqwidth())//2)
        y=max(0,self.root.winfo_rooty()+(self.root.winfo_height()-w.winfo_reqheight())//2)
        w.geometry(f'+{x}+{y}')
        w.grab_set()
        w.focus_set()

    def refresh_actions(self):
        n=len(self.targets & self.selected)
        total=len(self.targets)
        self.result_count.config(text=f'跨页已选 {n} / {total} 可选')
        self.bulk_btn.config(text='取消全选' if n and n==total else '全选筛选结果',
                             state='normal' if total and not self.saved else 'disabled')
        self.export_btn.config(text='正在导出…' if self.exporting else '导出已选原图 + CSV',
                               state='normal' if self.selected and not self.saved and not self.exporting else 'disabled')

    def toggle_results(self):
        if self.targets:
            self.bulk_select('remove' if self.targets<=self.selected else 'add')

    def export_selected(self):
        from tkinter import filedialog,messagebox
        from threading import Thread
        from queue import Queue
        if not self.selected or self.saved or self.exporting:return
        chosen=sorted(self.selected)
        rows=[self.rows[k][2] for k in chosen]
        hidden=len(self.selected.difference(self.filtered))
        count=sum('敏感信息' in self.row_tags[k] for k in chosen)
        tagged=sum(bool(split_tags(r.get('tags') or '')) for r in rows)
        warning=(f'将导出全部已选 {len(rows)} 张，其中 {hidden} 张在当前筛选范围外。\n'
                 f'CSV 包含主分类和辅助标签，其中 {tagged} 张有辅助标签（含自定义文字）。\n'
                 f'含“敏感信息”标签或与其相同的原图共 {count} 张。\n\n'
                 '原图会保留定位等元数据，标签可能漏标。确认已检查并导出？')
        if not messagebox.askyesno('确认导出原图',warning,parent=self.root,default='no',icon='warning'):return
        target=filedialog.asksaveasfilename(parent=self.root,title='导出到新压缩包',defaultextension='.zip',
                                            filetypes=[('ZIP 压缩包','*.zip')],confirmoverwrite=False)
        if not target:return
        if Path(target).suffix.lower()!='.zip':
            messagebox.showerror('导出失败','请选择 .zip 文件名。',parent=self.root)
            return
        sources=list(zip([path for _,path in self.lab.batches],self.source_hash))
        result=Queue()
        def run():
            try:
                export_zip(target,rows,sources)
            except Exception as exc:
                result.put(str(exc) or '导出失败')
            else:result.put(None)
        def finish():
            if result.empty():
                self.root.after(150,finish)
                return
            self.exporting=False
            self.refresh_actions()
            error=result.get()
            if error:messagebox.showerror('导出失败',error,parent=self.root)
            else:messagebox.showinfo('导出完成',f'已导出 {len(rows)} 张原图和 CSV，其中 {tagged} 张有辅助标签。\n{target}',parent=self.root)
        self.exporting=True
        self.refresh_actions()
        Thread(target=run).start()
        finish()

    def filter(self):
        b=self.batch.current()-1
        cat=self.category.current()
        def summary(values,kind):
            if len(values)==1:return next(iter(values))
            return f'{len(values)} 个{kind}' if values else ''
        title=' · '.join(filter(None,[summary(self.states,'状态'),summary(self.tags,'标签')]))
        self.conditions.config(text=(title or '全部状态和标签')+' ▾')
        self.filtered=[k for k,(batch,i,r,name,state) in enumerate(self.rows)
                       if (b<0 or b==batch) and (not cat or name==self.category.get())
                       and (not self.states or state in self.states)
                       and (not self.tags or not self.tags.isdisjoint(self.row_tags[k]))
                       and (not self.only.get() or k in self.selected)]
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
        self.refresh_actions()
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
        self.targets={i for i in self.filtered if self.rows[i][4]=='已确认'}
        self.refresh_actions()
        self.stats()
        if w<100 or h<90:return
        if not self.filtered:
            empty=tk.Frame(grid,bg=BG)
            empty.place(relx=.5,rely=.5,anchor='center')
            if not self.rows:
                msg='还没有导入标注批次'
            elif self.only.get():msg='当前范围没有已选图片'
            elif self.states=={'已确认'} and not self.tags:msg='当前范围没有已确认图片'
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
        self.states.clear()
        self.tags.clear()
        for box in (self.batch,self.category):box.current(0)
        self.filter()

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

    def submit_plan(self,name,spec):
        from datetime import datetime
        uid=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        lab=self.lab
        folder=lab.private/'references'/uid
        request=lab.private/'selections'/(uid+'.json')
        write(request,dict(name=name,batch_sets=True,member=lab.author.get() if hasattr(lab,'author') else '',**spec))
        def done():
            lab.reload()
            from lab_reference import ROLES
            summary='、'.join(f"{title} {read(folder/role/'计划.json')['count']} 张" for (role,title),pct in zip(ROLES.items(),spec['ratios']) if pct)
            lab.notice(f'已创建「{name}」 · {summary}')
        lab.launch([lab.home/'lab_dataset.py',request,folder],done)
