import os, subprocess, shutil, json, tkinter as tk
from tkinter import messagebox,filedialog,ttk
from datetime import datetime
from pathlib import Path
from ui_layout import WHITE,BG,ACCENT,INK,TINT,LINE,button,text
from studio import box,action,line,GRAY,GREEN
from lab_engine import NAMES,read,write,sha
from lab_discovery import archives,snapshot
from lab_store import memo_parts,scan,review,latest,record_key
from lab_views import Charts
from lab_compare import Compare
from ui_polish import help_icon,SELECT,HOVER
from lab_retest import Retest,dataset_label
from lab_batch import ARCH,BLOCKS,TITLES,T09
from lab_archive_views import examples,prompt_body
from lab_identity import detect
import threading
import ai_analysis

def stamp():return datetime.now().strftime('%Y%m%d-%H%M%S-%f')
def table(p,cols):
    frame=tk.Frame(p,bg=WHITE)
    frame.pack(fill='both',expand=True,pady=6)
    t=ttk.Treeview(frame,show='headings',columns=list(cols),height=4,selectmode='browse',style='Lab.Treeview')
    for col,width in cols.items():
        t.heading(col,text=col);t.column(col,width=width,minwidth=52,anchor='center')
    scroll=ttk.Scrollbar(frame,command=t.yview);scroll.pack(side='right',fill='y')
    t.config(yscrollcommand=scroll.set);t.pack(fill='both',expand=True)
    return t
def choose(widget,items,preferred=None):
    old=preferred or widget.get()
    widget['values']=items
    widget.set(old if old in items else items[0] if items else '')
def combo(p,items=(),width=32):
    w=ttk.Combobox(p,width=width,state='readonly')
    w.pack(side='left',padx=(0,8));choose(w,items)
    return w
def feature_text(c):
    names=' + '.join(TITLES[k] for k in TITLES if k in c.get('blocks',['full']))
    return names+f"   ·   {c.get('dimensions',768):,} 维"

def score(s):return f"{s['correct']}/{s['n']}  ·  {s['accuracy']:.1%}"
def delta(r):
    return f"{100*(r['candidate']['accuracy']-r['baseline']['accuracy']):+.2f} pp" if r['baseline_sha256'] else '无对照'
def reveal(path):
    if path and path.exists():subprocess.Popen(['explorer.exe','/select,',str(path.resolve())])
def view(parent,title,body,actions=(),*,verbatim=False):
    w=tk.Toplevel(parent);w.title(title);w.geometry('790x570');w.configure(bg=WHITE)
    bar=box(w)
    for name,fn in actions:action(bar,name,fn)
    t=tk.Text(w,wrap='word',relief='flat',bg=BG,fg=INK,padx=20,pady=14,spacing3=6)
    s=ttk.Scrollbar(w,command=t.yview);s.pack(side='right',fill='y');t.config(yscrollcommand=s.set)
    t.pack(fill='both',expand=True);t.insert('end',body if verbatim else body.replace('留出集','测试集').replace('留出','测试集'));t.config(state='disabled')
    return w

class Lab(Retest,Compare,Charts):
    def build_lab(self):
        self.private=self.home/'private/lab'
        self.profile=self.home/'private/member.txt'
        self.author=tk.StringVar(value=self.profile.read_text('utf-8-sig').strip() if self.profile.exists() else '')
        self.manual=bool(self.author.get())
        self.member_draft=tk.StringVar(value=self.author.get())
        panel=tk.Frame(self.rail,bg=WHITE)
        panel.pack(side='bottom',fill='x',pady=4)
        tk.Frame(panel,bg=LINE,height=1).pack(fill='x',pady=(0,8))
        head=tk.Frame(panel,bg=WHITE)
        head.pack(fill='x')
        text(head,'成员 ID',10,True).pack(side='left')
        help_icon(head,'用于新训练和复测的署名，队友可见。按回车保存。清空后保存可恢复 GitHub 自动识别。').pack(side='left',padx=5)
        self.member_entry=self.member_input(panel)
        self.member_entry.pack(fill='x',pady=6)
        self.id_button=button(panel,'保存 ID',self.save_member)
        self.id_button.pack(fill='x')
        self.member_draft.trace_add('write',self.member_changed)
        self.member_changed()
        self.active_page=''
        self.team_plan=None
        self.build_library()
        from lab_weights import WeightLibrary
        self.weight_library=WeightLibrary(self)
        from lab_tree import Overview
        self.overview=Overview(self)
        self.build_prepare()
        self.build_training()
        from lab_monitor import Monitor
        self.monitor=Monitor(self)
        for table in (self.library,self.history):
            table.tag_configure('mine',background='#F0F6FF',foreground=HOVER)
        if not self.manual:self.request_login()
        self.watch_id=None
        self.host.bind('<Map>',self.auto_scan,add='+')
        self.host.bind('<Unmap>',self.stop_scan,add='+')
        self.host.bind('<Destroy>',self.stop_scan,add='+')
    def stop_scan(self,event):
        if event.widget is self.host and self.watch_id:
            self.host.after_cancel(self.watch_id)
            self.watch_id=None
    def auto_scan(self,event=None):
        if event and event.widget is not self.host:return
        if self.watch_id:self.host.after_cancel(self.watch_id)
        self.watch_id=self.host.after(4000,self.auto_scan)
        if not self.busy and snapshot(self.home)!=getattr(self,'inventory',{}):
            self.reload()
            self.notice('已自动同步本地目录')
    def archived(self):
        ids=self.library.selection()
        return self.archive.get(ids[0]) if ids else None
    def compare_archive(self,tag):
        if tag in self.records:
            self.checked.add(tag)
            self.library.focus(tag)
            self.library.selection_set(tag)
            self.library.see(tag)
            self.reveal_chart(0)
            self.paint_ticks()
            self.focus_source(tag)
            self.show('模型对比')
    def open_archive(self,a):
        if a['id'] in self.examples:
            r=self.examples[a['id']]
            def jump():
                w.destroy()
                self.compare_archive(a['id'])
            actions=[('查看图表',jump),('定位复盘 MD',lambda:reveal(self.home/'lab-examples'/(a['id']+'.md'))),
                     ('定位摘要 JSON',lambda:reveal(self.home/'lab-examples'/(a['id']+'.json'))),('定位原报告',lambda:reveal(a['path']))]
            w=view(self.window,a['id']+' · 训练复盘','作者  '+a['author']+'\n'+prompt_body(r)+'\n\n原始训练报告\n'+a['body'],actions)
            return
        paths=a['local']
        actions=[('定位 '+p.name,lambda p=p:reveal(p)) for p in paths]
        actions.append(('定位报告' if a['path'].suffix=='.md' else '定位记录',lambda:reveal(a['path'])))
        view(self.window,a['id']+' · '+a['title'],'作者  '+a['author']+'\n\n本地权重\n'+('\n'.join(str(p) for p in paths) or '未找到')+'\n\n'+a['body'],actions)
    def show(self,name):
        if self.team:
            name={'团队看板':'模型对比','发起训练':'准备数据','权重与实验':'模型对比','分析图表':'模型对比'}.get(name,name)
            if name=='训练数据管理':name='准备数据'
            if name in ('开始训练','交叉复测'):
                self.switch_mode('train' if name=='开始训练' else 'eval')
                name='模型训练'
            footer=self.stop_button.master
            if name=='训练进度' and (not self.busy or self.monitor.active):
                footer.pack_forget()
            elif not footer.winfo_manager():
                footer.pack(side='bottom',fill='x')
            self.active_page=name
            if name=='权重管理':self.weight_library.refresh()
            if name=='准备数据':self.picker_data.sync()
            if name=='模型对比':self.redraw_compare()
        super().show(name)
    def notice(self,s):self.status.config(text=s)
    def build_library(self):
        p=self.page('模型对比','','')
        for item in p.winfo_children():item.destroy()
        bar=self.make_compare(p)
        self.batch_eval_btn=button(bar,'复测勾选项',self.checked_test,True)
        help_icon(bar,'用同一份测试集复测已勾选的本地权重。只做推理，不改变原图和模型。').pack(side='right',padx=(5,0))
        self.batch_eval_btn.pack(side='right')
        button(bar,'新建训练',lambda:self.show('开始训练')).pack(side='right',padx=6)
        ttk.Style().configure('Lab.Treeview',rowheight=33,background=WHITE,fieldbackground=WHITE)
        holder=tk.Frame(p,bg=WHITE,height=114)
        holder.pack(fill='x')
        holder.pack_propagate(False)
        self.library=table(holder,{'日期':85,'训练记录':205,'作者 ID':100,'训练量':65,'原评测命中':136,'本机权重':78})
        self.library.bind('<<TreeviewSelect>>',self.selected)
        self.setup_ticks()
        bar=self.make_analysis(p)
        def resize(event):
            h=event.height
            holder.config(height=max(114,min(190,int(h*.22))))
            self.notes.config(height=3 if h<640 else 4 if h<780 else 5)
        p.bind('<Configure>',resize)
        self.actions=ttk.Menubutton(bar,text='记录操作')
        self.actions.pack(side='right',padx=5)
        self.action_menu=tk.Menu(self.actions,tearoff=False,postcommand=self.fill_actions)
        self.actions.configure(menu=self.action_menu)
        self.open_btn=button(bar,'管理此权重',self.manage_weight)
        self.open_btn.pack(side='right',padx=7)
        button(bar,'完整档案',self.inspect).pack(side='right')
        self.reuse_btn=ttk.Menubutton(bar,text='复用数据划分',state='disabled')
        self.reuse_btn.pack(side='right',padx=6)
        help_icon(bar,'选择一条有本机划分快照的训练记录。完整复用会打开原方案，仅复用评测集会保留验证和测试图片供新方案使用。').pack(side='right')
        menu=tk.Menu(self.reuse_btn,tearoff=False)
        self.reuse_btn.config(menu=menu)
        menu.add_command(label='完整复用 · 保留全部划分',command=lambda:self.reuse_data(False))
        menu.add_command(label='仅复用评测集 · 重选训练图片',command=lambda:self.reuse_data(True))

    def local_split(self,key):
        from album import read_manifest
        from lab_engine import split_versions
        if key not in self.runs:return None
        r,path=self.runs[key]
        if path.parent.parent.resolve()!=(self.private/'train').resolve():return None
        from album import check_photo_path
        plan_path=read(path.with_name('local.json'))['plan']
        check_photo_path(plan_path)
        folder=Path(plan_path).resolve()
        if folder.parent!=(self.home/'private/training-plans').resolve():return None
        plan=read(folder/'计划.json')
        snap=folder/'本轮数据划分.csv'
        if sha(snap)!=plan['snapshot_sha256']:return None
        rows=read_manifest(snap)
        cfg=r['config']
        versions=split_versions(rows)
        if versions['test']!=r['test_version'] or cfg.get('split_versions',versions)!=versions:return None
        if any(sum(row['split']==part for row in rows)!=cfg['split_counts'][part] for part in versions):return None
        return folder,versions

    def reuse_data(self,only_eval):
        if not self.available():return
        key=next(iter(self.library.selection()),None)
        try:result=self.local_split(key)
        except (OSError,ValueError,KeyError,TypeError):result=None
        if not result:return self.notice('缺少可核实的本机划分快照，无法复用。')
        if (result[0]/'removed').exists():return self.notice('原方案已删除，请先到数据集库恢复。')
        self.data_selection.reuse(result[0],only_eval)

    def fill_actions(self):
        from round4_history import show_history
        menu=self.action_menu
        menu.delete(0,'end')
        r=self.current()
        h=self.selected_weight()
        if h:
            menu.add_command(label='查看复测历史',command=lambda:self.model_history(h))
        if r:
            if h in self.paths:
                menu.add_command(label='批量预测并另存',command=self.predict_lab)
            menu.add_command(label='生成共享记录',command=self.publish_run)
            menu.add_command(label='复制 AI 复盘材料（精简）',command=lambda:self.copy_prompt(r))
            menu.add_command(label='复制本地 AI 指令',command=lambda:self.copy_prompt(r,local=True))
            menu.add_command(label='导入 AI 复盘',command=self.import_note)
            menu.add_separator()
        from lab_run_bin import delete, restore_dialog
        if r:
            key=self.library.selection()[0]
            if self.runs[key][1].parent.parent==self.private/'train':
                menu.add_command(label='删除整个实验…',command=lambda:delete(self,key))
        menu.add_command(label='实验回收站',command=lambda:restore_dialog(self))
        menu.add_separator()
        menu.add_command(label='重新扫描',command=self.reload)
        menu.add_command(label='如何共享',command=self.help_lab)
        menu.add_command(label='历史报告',command=lambda:show_history(self.window))
    def matrix(self):
        tested={r['candidate_sha256'] for r,p in self.tests.values()}
        self.checked.update(k for k,r in self.records.items() if r['candidate_sha256'] in tested)
        self.paint_ticks()
        self.show('模型对比')
        self.reveal_chart(7)
    def help_lab(self):
        view(self.window,'共享与复测','1   在训练数据管理中保存数据集或按比例批量创建。在模型训练中选择三份数据集或复用历史划分。\n\n2   在模型对比中选中训练记录，通过「记录操作」复制精简材料或本地 AI 指令。核实后导入 AI 复盘，无需生成共享 JSON。\n\n3   只提交 app/team-results、team-reviews、team-evaluations 中检查过的新增文件。没有自动上传。拉取后工作台自动更新。\n\n4   在「权重管理」同步团队权重。共享前检查模型名、作者和日期。公开仓库中的权重任何人都能下载。仅使用可信来源。\n\n5   复测时选同一基线与同一份个人测试集快照。换人时分别查看各自变化，无法核实是否与作者训练集重叠。\n\n此处使用 13 类 SigLIP 线性分类头。T09、T10 均可继承训练和同批复测。', [('打开 AI 模板',lambda:reveal(self.home/'AI复盘模板.md'))])
    def reload(self,focus=None):
        self.inventory=snapshot(self.home)
        self.runs,self.tests,self.paths,errors=scan(self.home,self.inventory)
        self.archive,old_paths=archives(self.home,self.paths,errors,self.inventory)
        self.examples=examples(self.home,self.archive)
        for h in ARCH:
            if h in self.paths:old_paths[h]=self.paths[h]
        for h in old_paths:self.paths.pop(h,None)
        previous=self.history.selection()
        if not focus and self.library.selection():focus=self.library.selection()[0]
        self.library.delete(*self.library.get_children())
        self.options={}
        self.records={}
        self.split_info={}
        self.tree_notes={}
        self.hidden=set(self.archive)-set(self.examples)
        self.fold.config(text=('收起档案  ▴' if self.expanded else f'历史档案  ·  {len(self.hidden)}  ▾'))

        for k,(r,p) in sorted(self.runs.items(),key=lambda x:x[1][0]['date'],reverse=True):
            self.records[k]=r
            try:
                result=self.local_split(k)
                if result:self.split_info[k]=result
            except (OSError,ValueError,KeyError,TypeError):pass
            h=r['candidate_sha256'];c=r['config']
            self.library.insert('','end',iid=k,values=(r['date'][:8],c['method'][:21],r['author'],c['split_counts']['train'],score(r['candidate']),'已有' if h in self.paths else '待索取'))
            if h in self.paths:self.options[f"{h[:12]} · {r['author']} · {c['method'][:14]}"]=h
        known={r['candidate_sha256'] for r,p in self.runs.values()}
        for h in self.paths.keys()-known:
            item=self.weight_library.metadata(h)
            title=item.get('name') or '未同步作者摘要'
            self.options[f"{h[:12]} · {title[:24]}"]=h
        for k,a in sorted(self.archive.items(),key=lambda x:(x[0] in self.examples,x[1]['date'],x[0]),reverse=True):
            if k in self.hidden and not self.expanded:continue
            if k in self.examples:self.records[k]=self.examples[k]
            result=a['result']
            local='已有' if a['local'] else '仅记录'
            if k in self.examples:
                result=score(self.examples[k]['candidate'])
                local='已有' if self.examples[k]['candidate_sha256'] in old_paths else '待索取'
            self.library.insert('','end',iid=k,values=(a['date'][:8],(k+' · '+a['title'])[:21],a['author'],a['train'],result,local))
            if k in self.hidden:self.library.item(k,tags=('old',),text='档案')
        for h in self.paths.keys()-known:
            if not self.expanded:continue
            p=self.paths[h];k='pt-'+h
            self.archive[k]=dict(local=[p],id=h[:12],title=p.name,summary='尚未找到对应训练摘要',weights=[h],path=p,body='SHA-256  '+h)
            self.library.insert('','end',iid=k,values=('—',p.name[:20],'未匹配','—','—','待核对'))
        pending=len(self.paths.keys()-known)
        if pending:self.fold.config(text=('收起档案  ▴' if self.expanded else f'历史档案  ·  {len(self.hidden)+pending}  ▾'))
        if errors:self.notice(f'跳过 {len(errors)} 条异常记录，详见运行日志')
        if self.checked is None:self.checked=set(self.records)
        else:self.checked.intersection_update(self.records)
        self.paint_ticks()
        self.overview.refresh()
        if errors:self.append('跳过无效文件：'+', '.join(errors))
        ids=self.library.get_children()
        if ids:
            k=focus if focus in ids else ids[0]
            self.library.selection_set(k);self.library.see(k)
        self.plans={}
        for p in sorted((self.home/'private/training-plans').glob('*/计划.json'),reverse=True):
            if (p.parent/'removed').exists():continue
            try:
                data=read(p);d=data['split_counts']
                title=(data.get('name','')+' · ' if data.get('name') else '')+p.parent.name
                if data.get('evaluation'):title='固定评测 · '+title
                self.plans[f"{title}   ·   测试集 {d['test']} 张"]=p.parent
            except Exception:continue
        training_plans=dict(self.plans)
        self.eval_choices(old_paths)
        self.data_selection.refresh(training_plans)
        choose(self.base_box,['仅测候选',*self.eval_options])
        choose(self.snap_box,list(self.plans))
        self.sync_models()
        self.render_history(previous)
        self.refresh_colors()
        self.selected()
        if self.active_page=='权重管理':self.weight_library.refresh()

    def render_history(self,previous=()):
        self.history.delete(*self.history.get_children())
        for k,(r,p) in sorted(self.tests.items(),key=lambda x:x[1][0]['date'],reverse=True):
            if self.history_filter and r['candidate_sha256']!=self.history_filter:continue
            self.history.insert('','end',iid=k,values=(r['author'],ARCH.get(r['candidate_sha256'],r['candidate_sha256'][:9]),r['test_version'][:8],score(r['candidate']),f"{r['candidate']['macro_f1']:.3f}",delta(r), '已生成' if (self.home/'team-evaluations'/('lab-'+k+'.json')).exists() else '本机'))
        if previous and self.history.exists(previous[0]):self.history.selection_set(previous[0])
        count=len(self.history.get_children())
        title='复测历史' if not self.history_filter else '复测历史 · '+self.history_filter[:12]
        self.history_title.config(text=f'{title}  ({count})')
        self.all_tests.config(state='normal' if self.history_filter else 'disabled')

    def model_history(self,h=None):
        self.history_filter=h
        if h:self.open_model(h,'eval')
        else:self.show('交叉复测')
        self.render_history()
        self.refresh_colors()

    def selected_weight(self):
        r=self.current()
        if r:return r['candidate_sha256']
        a=self.archived()
        if a and len(a['weights'])==1:return a['weights'][0]

    def current(self):
        ids=self.library.selection()
        return self.runs[ids[0]][0] if ids and ids[0] in self.runs else None
    def selected(self,event=None):
        a=self.archived();r=self.current()
        if a:caption='管理此权重' if self.selected_weight() and a['local'] else '查看档案' if a['local'] else '定位记录'
        else:caption='管理此权重' if r and r['candidate_sha256'] in self.eval_paths else '复制索取信息'
        self.open_btn.config(text=caption,state='normal' if a or r else 'disabled')
        self.show_note()
        key=next(iter(self.library.selection()),None)
        self.reuse_btn.config(state='normal' if key in self.split_info and not (self.split_info[key][0]/'removed').exists() else 'disabled')
        if key in self.checked and key not in self.group_keys():self.focus_source(key)
        if {3,4}.intersection(self.modes()):self.redraw_compare(False)
    def manage_weight(self):
        a=self.archived()
        if a:
            if not a['local']:return reveal(a['path'])
            h=self.selected_weight()
            if not h:return self.open_archive(a)
            return self.weight_library.select_weight(h)
        r=self.current()
        if not r:return self.notice('请先选择一份记录')
        h=r['candidate_sha256']
        if h in self.eval_paths:return self.weight_library.select_weight(h)
        self.window.clipboard_clear();self.window.clipboard_append(f"{r['author']}，请发我「{r['config']['method']}」的权重用于复测，SHA-256 为 {h}")
        self.notice('索取信息已复制，可粘贴到聊天软件')
    def import_pt(self):
        path=filedialog.askopenfilename(parent=self.window,title='选择可信的 13 类工作台权重',filetypes=[('PyTorch','*.pt')])
        if not path:return
        try:
            if Path(path).stat().st_size>=10000000:raise ValueError('文件超过工作台线性分类头大小范围')
            h=sha(path);dest=self.private/'weights'/(h+'.pt')
            dest.parent.mkdir(parents=True,exist_ok=True)
            if h not in self.paths:shutil.copyfile(path,dest)
            match=next((k for k,(r,p) in self.runs.items() if r['candidate_sha256']==h),None)
            self.reload(match)
            if self.active_page=='权重管理':
                return self.weight_library.select_weight(h)
            mode=self.training_mode if self.active_page=='模型训练' else 'eval'
            self.open_model(h,mode)
            self.notice('已选中导入的权重，运行时将校验格式')
        except Exception as e:self.notice(str(e))
    def option(self,h):return next(k for k,v in self.options.items() if v==h)
    def remember_model(self,h,mode):
        self.model_keys[mode]=h
        if mode=='train':self.inherit=bool(h)
        if self.history_filter and self.history_filter!=h:
            self.history_filter=None
            self.render_history()
            self.refresh_colors()

    def open_model(self,h,mode):
        self.remember_model(h,mode)
        if mode=='eval':
            r=self.current()
            baseline=r.get('baseline_sha256') if r and r['candidate_sha256']==h else None
            self.base_box.set(next((k for k,v in self.eval_options.items() if v==baseline),'仅测候选'))
        self.switch_mode(mode)
        self.show('模型训练')
    def publish_run(self):
        if self.current():self.publish_local(self.library,'team-results',self.runs)
        else:self.notice('请先完成一次训练')
    def publish_local(self,t,folder,records):
        if not t.selection():return self.notice('请先选中一条记录')
        k=t.selection()[0];r,p=records[k]
        dest=self.home/folder/('lab-'+k+'.json')
        if dest.exists():return reveal(dest)
        def save():
            if record_key(p)!=k:return self.notice('记录变化，请刷新')
            dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,dest);w.destroy()
            self.reload(k);self.notice('已生成共享文件，尚未上传');reveal(dest)
        w=view(self.window,'提交前请检查成员 ID和文字中的隐私信息',p.read_text('utf8'),[('确认生成共享 JSON',save)])
    def note_path(self,k=None):
        if k is None:k=self.library.selection()[0]
        for folder in (self.home/'team-reviews',self.home.parent/'team-reviews'):
            for name in ('lab-'+k+'.md',k+'.md',self.runs[k][1].stem+'.md'):
                if name!='run.md' and (folder/name).is_file():return folder/name
            for p in sorted(folder.rglob('*.md')):
                try:
                    if p.stat().st_size>2_000_000:continue
                    review(p.read_text('utf-8-sig'),self.runs[k][0])
                    return p
                except (OSError,ValueError,KeyError,TypeError):continue
        return self.home/'team-reviews'/('lab-'+k+'.md')
    def import_note(self):
        r=self.current()
        if not r:return self.notice('请先选中训练记录')
        k=self.library.selection()[0]
        file=ai_analysis.folder(self.home,r)/'复盘结果.md'
        if file.is_file():
            use=messagebox.askyesnocancel('发现本地复盘','是否预览本轮的复盘结果.md？选择“否”可另选文件。',parent=self.window)
            if use is None:return
            if not use:file=None
        else:file=None
        if not file:
            file=filedialog.askopenfilename(parent=self.window,filetypes=[('AI 复盘','*.md *.json'),('所有文件','*.*')])
        if not file:return
        try:
            if Path(file).stat().st_size>2_000_000:raise ValueError('复盘文件超过 2 MB')
            data=review(Path(file).read_text('utf-8-sig'),r)
            body=json.dumps(data,ensure_ascii=False,indent=2)
            def save():
                if k not in self.runs or self.current()!=r:
                    return messagebox.showwarning('记录已切换','请重新选择原记录再导入。',parent=w)
                try:
                    p=self.note_path(k)
                    if p.exists() and not messagebox.askyesno('已有复盘','替换现有复盘？',parent=w):return
                    p.parent.mkdir(exist_ok=True)
                    p.write_text('```json\n'+body+'\n```\n',encoding='utf8')
                    w.destroy()
                    self.tree_notes.clear();self.overview.refresh()
                    self.show_note();self.notice('已保存至 team-reviews，提交前请检查内容')
                except OSError as exc:self.notice('保存失败 · '+str(exc))
            w=view(self.window,'检查复盘内容和隐私后再导入',body,[('确认导入',save)],verbatim=True)
        except Exception as exc:self.notice('复盘未导入 · '+str(exc))

    def copy_prompt(self,r,local=False):
        try:
            summary,details=ai_analysis.build(r,self.runs,self.tests,self.checked or (),self.base_key)
            body=(ai_analysis.local_prompt(self.home,r,summary,details) if local
                  else ai_analysis.material(self.home,summary))
            self.window.clipboard_clear()
            self.window.clipboard_append(body)
            hint=('已复制含本机路径的指令，仅粘贴给可访问此目录的本地 AI。生成复盘结果.md 后点击「导入 AI 复盘」。'
                  if local else '已复制规范和精简统计。请先检查，再发给 AI。将回复保存为 .md 或 .json，回到本条记录导入。')
            messagebox.showinfo('复盘材料已复制',hint,parent=self.window)
        except Exception as exc:self.notice('复制失败 · '+str(exc))

    def inspect(self):
        if self.archived():return self.open_archive(self.archived())
        r=self.current()
        if not r:return self.notice('请先选择一条记录')
        c=r['config'];p=self.note_path()
        lines=[c['method'],c['reason'],f"作者 {r['author']}    测试集 {score(r['candidate'])}   宏 F1 {r['candidate']['macro_f1']:.4f}   {delta(r)}",
               f"学习率 {c.get('learning_rate')}   最佳步 {r['best_step']} / {len(r['curve'])}",'权重 '+r['candidate_sha256'],'父权重 '+str(r['baseline_sha256'] or '无')]
        if memo:=memo_parts(r):lines.extend(['备注    '+memo[0],memo[1]])
        lines.append('特征    '+feature_text(c))
        a=r.get('known_overlap')
        if a and a['train']+a['val']:lines.append(f"历史训练或验证重合 {a['train']+a['val']} 张，仅供回归对比。")
        lines.append('人工标注加权    '+('开启 · AI 来源 × 0.65' if c.get('human_weight') else '关闭'))
        if p.exists():
            try:
                a=review(p.read_text('utf-8-sig'),r)
                for k,t in [('changes','主要改动'),('evidence','证据'),('risks','风险'),('actions','下一步建议')]:
                    lines.extend(['\n'+t,*a[k]])
            except Exception:lines.append('复盘格式或指纹不匹配')
        else:lines.append('尚未导入 AI 复盘')
        lines+=['\n跨成员复测']+[f"{x['author']}   {x['test_version'][:8]}   {score(x['candidate'])}   {delta(x)}" for x in latest(self.tests).values() if x['candidate_sha256']==r['candidate_sha256']]
        lines+=['\n训练配置',json.dumps(c,ensure_ascii=False,indent=2)]
        key=self.library.selection()[0]
        def jump():
            w.destroy();self.compare_archive(key)
        w=view(self.window,'实验档案','\n'.join(lines),[('复制本轮 AI 复盘材料',lambda:self.copy_prompt(r)),('定位 AI 模板',lambda:reveal(self.home/'AI复盘模板.md')),('查看图表',jump)])

    def build_prepare(self):
        from lab_picker import Picker
        page=self.page('准备数据','','')
        for child in page.winfo_children():child.destroy()
        self.links['准备数据'].config(text='训练数据管理')
        self.picker_data=Picker(self,page)

    def request_login(self):
        def worker():
            self.events.put(('github-login',detect(self.home)))
        threading.Thread(target=worker,daemon=True).start()

    def apply_login(self,member):
        if self.manual or not member or self.member_draft.get()!=self.author.get():return
        self.author.set(member)
        self.member_draft.set(member)
        self.refresh_colors()

    def refresh_colors(self):
        for table,records in ((self.library,self.runs),(self.history,self.tests)):
            for k,(r,_) in records.items():
                if table.exists(k):
                    table.item(k,tags=('mine',) if r['author']==self.author.get() else ())

        for k,a in self.archive.items():
            if self.library.exists(k) and a.get('author'):
                self.library.item(k,tags=('mine',) if a['author']==self.author.get()
                                  else ('old',) if k in self.hidden else ())

    def member_input(self,parent):
        entry=ttk.Entry(parent,textvariable=self.member_draft,width=18)
        entry.bind('<Return>',lambda event:self.save_member())
        entry.bind('<Escape>',lambda event:self.member_draft.set(self.author.get()))
        return entry

    def member_changed(self,*args):
        dirty=self.member_draft.get()!=self.author.get()
        caption='保存 ID' if dirty or not self.author.get() else ('已保存' if self.manual else 'GitHub 自动识别')
        self.id_button.configure(text=caption,state='normal' if dirty else 'disabled')

    def ensure_member(self):
        if self.member_draft.get()!=self.author.get():
            return self.save_member()
        if self.author.get():return True
        self.notice('请在左下角填写成员 ID 并保存')
        self.member_entry.focus_set()
        return False

    def save_member(self):
        value=self.member_draft.get().strip()
        if value and (len(value)>40 or not value.isprintable()):
            messagebox.showwarning('无法保存','请填写 1 到 40 个可显示的字符。',parent=self.window)
            return False
        try:
            self.profile.parent.mkdir(parents=True,exist_ok=True)
            self.profile.write_text(value,encoding='utf8')
        except OSError as exc:
            messagebox.showerror('成员 ID 保存失败',str(exc),parent=self.window)
            return False
        self.manual=bool(value)
        self.author.set(value)
        self.member_draft.set(value)
        self.refresh_colors()
        if not value:
            self.notice('已恢复自动识别。没有识别到 GitHub 账号时可手动填写。')
            self.request_login()
            return False
        self.notice('已保存成员 ID · '+value+'，下次打开自动使用')
        return True
    def build_training(self):
        page=self.page('模型训练','','')
        self.training_mode='train'
        self.model_keys={'train':None,'eval':None}
        self.history_filter=None
        top=box(page)
        self.mode_buttons={}
        for mode,title in [('train','自主训练'),('eval','交叉复测')]:
            self.mode_buttons[mode]=action(top,title,lambda m=mode:self.switch_mode(m))
        self.mode_hint=text(top,'',color=GRAY)
        self.mode_hint.pack(side='left',padx=6)
        tk.Frame(page,bg=LINE,height=1).pack(fill='x',pady=(0,12))
        from lab_selection import DataSelection
        self.data_selection=DataSelection(self,page)
        self.inherit=False
        self.start_row=tk.Frame(page,bg=WHITE)
        text(self.start_row,'训练方式',width=10).pack(side='left')
        self.new_button=action(self.start_row,'创建全新模型',lambda:self.set_start(False))
        self.inherit_button=action(self.start_row,'继承已有模型',lambda:self.set_start(True))
        help_icon(self.start_row,'两种方式都保留 SigLIP 的看图能力。新建会重新学习分类，继承会从父模型的分类参数继续训练，另存新权重。继承时自动沿用原特征和归一化参数。').pack(side='left')
        bar=self.model_row=tk.Frame(page,bg=WHITE)
        self.model_label=text(bar,'父模型',width=10)
        self.model_label.pack(side='left')
        self.model_box=combo(bar,width=46)
        self.model_box.bind('<<ComboboxSelected>>',self.pick_model)
        action(bar,'导入权重',self.import_pt)
        self.model_box.bind('<MouseWheel>',lambda e:'break')
        self.parent_info=tk.Label(page,bg=TINT,fg=INK,justify='left',anchor='w',padx=12,pady=6,
                                  font=('Microsoft YaHei UI',10))
        self.feature_row=tk.Frame(page,bg=WHITE)
        text(self.feature_row,'图像特征',width=10).pack(side='left')
        self.blocks={}
        for key,title in TITLES.items():
            var=self.blocks[key]=tk.BooleanVar(value=key=='full')
            w=ttk.Checkbutton(self.feature_row,text=title,variable=var)
            w.pack(side='left',padx=(0,12))
            if key=='full':w.state(['disabled'])
        help_icon(self.feature_row,
                  '整图（必选）  看整张图的内容和布局，输入为 224 × 224 像素。\n\n'
                  '高清  再看一遍 336 × 336 的整图，保留更多小图标和细节。\n\n'
                  '上下区域  把顶部和底部拼在一起，突出标题栏、导航栏等线索。\n\n'
                  '局部裁剪  竖图看上下两端，横图看左右两端，各取一个正方形。\n\n'
                  '长图适配  超长竖图另看上段，其他图片补白成正方形，保留比例。\n\n'
                  'OCR 文字  在本机识别文字，利用关键词和排版辅助分类，耗时较长。').pack(side='left')
        self.forms={mode:tk.Frame(page,bg=WHITE) for mode in self.mode_buttons}
        self.build_fit(self.forms['train'])
        self.build_eval(self.forms['eval'])
        self.switch_mode('train')

    def switch_mode(self,mode):
        self.training_mode=mode
        for key,panel in self.forms.items():
            panel.pack_forget()
            self.mode_buttons[key].config(style='Primary.TButton' if key==mode else 'TButton')
        self.forms[mode].pack(fill='both',expand=True)
        train=mode=='train'
        self.model_label.config(text='父模型' if train else '待测模型')
        self.layout_start()
        if hasattr(self,'eval_options'):self.sync_models()

    def layout_start(self):
        for w in (self.data_selection.frame,self.start_row,self.model_row,self.parent_info,self.feature_row):w.pack_forget()
        train=self.training_mode=='train'
        panel=self.forms[self.training_mode]
        if train:
            self.data_selection.frame.pack(before=panel,fill='x')
            self.start_row.pack(before=panel,fill='x',pady=(0,10))
            self.new_button.config(style='TButton' if self.inherit else 'Primary.TButton')
            self.inherit_button.config(style='Primary.TButton' if self.inherit else 'TButton')
            self.mode_hint.config(text='沿用父模型的分类参数，另存新权重。' if self.inherit else '保留 SigLIP，重新学习十三分类。')
        if train and not self.inherit:
            self.feature_row.pack(before=panel,fill='x',pady=(0,10))
        if not train or self.inherit:
            self.model_row.pack(before=panel,fill='x',pady=(0,10))
        if train and self.inherit:
            self.parent_info.pack(before=panel,fill='x',pady=(0,10))

    def set_start(self,inherit):
        self.inherit=inherit
        if inherit and not self.model_keys['train']:
            self.model_keys['train']=next(iter(self.eval_options.values()),None)
        self.layout_start()
        self.sync_models()

    def history_warning(self,h):
        test_path=self.data_selection.selected.get('test')
        if not test_path:return ''
        from lab_batch import dataset,overlap
        origin=h if h in ARCH else next((r.get('ancestor') for r,_ in self.runs.values() if r['candidate_sha256']==h),None)
        if origin not in ARCH:return ''
        try:
            snap=test_path/'本轮数据划分.csv'
            key=(origin,snap,snap.stat().st_mtime_ns)
            if getattr(self,'overlap_key',None)!=key:
                self.overlap_value=overlap(origin,dataset(dict(plan=test_path)))
                self.overlap_key=key
            counts=self.overlap_value
        except (OSError,ValueError,KeyError):counts=None
        if counts is None:return '未找到历史划分，无法核实测试集重合。'
        n=counts['train']+counts['val']
        return f"测试集有 {n} 张参与过 {ARCH[origin]} 的训练或验证，仅供回归对比。" if n else ''

    def parent_summary(self,h):
        if h in ARCH and h in self.eval_paths:
            tag=ARCH[h]
            model=self.examples.get(tag)
            desc='整图 · 768 维' if h==T09 else '整图 + 高清 + 上下区域 + 局部裁剪 + 长图适配 + OCR · 8,731 维'
            title=tag+'    ·    已锁定    '+desc
            if model:
                m=model['candidate']
                title+=f"\n{model['author']}    ·    训练 {model['config']['split_counts']['train']:,} 张    ·    原人工评测 {score(m)}    ·    宏 F1 {m['macro_f1']:.4f}"
            return title
        if not h or h not in self.eval_paths:
            return ('父模型不在本机，请重新选择或导入。' if h else '请导入新版工作台权重，或先创建全新模型。')
        for k,(r,_) in sorted(self.runs.items(),key=lambda item:item[1][0]['date'],reverse=True):
            if r['candidate_sha256']!=h:continue
            from lab_tree import changes
            c=r['config']
            m=r['candidate']
            change=' '.join(changes(self,k,r).split())
            author=r['author'][:20]
            return (f"{author}    ·    训练 {c['split_counts']['train']:,} 张    ·    原测试集 {score(m)}    ·    宏 F1 {m['macro_f1']:.4f}\n"
                    +'主要改动    '+change[:48]+('…' if len(change)>48 else '')+'\n已锁定    '+feature_text(c))
        return '本机权重  '+h[:12]+'    ·    未同步训练记录，作者、改动和成绩未知。'

    def sync_models(self):
        mode=self.training_mode
        train=mode=='train'
        options=self.eval_options
        items=list(options)
        h=self.model_keys[mode]
        selected=next((name for name,key in options.items() if key==h),None)
        self.model_box.config(values=items)
        self.model_box.set(selected or (items[0] if items and not train and not h else ''))
        self.model_box.config(state='readonly' if items else 'disabled')
        if not train:
            if not h and self.model_box.get():self.model_keys[mode]=options[self.model_box.get()]
            if self.base_box.get()==self.model_box.get():self.base_box.current(0)
            self.eval_button.config(state='normal' if self.model_box.get() and self.snap_box.get() else 'disabled')
            if not self.model_box.get():self.mode_hint.config(text='请先导入待测模型，或在自主训练中生成权重。')
            elif not self.snap_box.get():self.mode_hint.config(text='请先新建快照，保存测试集后即可复测。')
            else:self.mode_hint.config(text='在同一份测试集上评估模型，不修改权重。')
        else:
            if self.inherit:
                warning=self.history_warning(h)
                summary=self.parent_summary(h)
                self.parent_info.config(text=summary+('\n'+warning if warning else ''),
                                        bg='#FFF5E5' if warning else TINT,fg='#84410D' if warning else INK)
            ready=len(self.data_selection.selected)==3 and (not self.inherit or selected)
            self.team_train_button.config(state='normal' if ready else 'disabled')

    def pick_model(self,event):
        self.remember_model(self.eval_options.get(self.model_box.get()),self.training_mode)
        self.sync_models()

    def steps_hint(self):
        train='全部训练图片'
        if 'train' in self.data_selection.selected:
            train='去重并排除重合后的训练图'
        return (f'训练步数决定更新多少次。每一步用{train}的特征，更新一次分类层。\n\n'
                '填 80 就更新 80 次。每步都用验证集检查，最终保留验证损失最低的一步。\n\n'
                '可填 1–2000。太少可能没学够，太多可能只记住训练图。建议先用 80。')

    def weight_hint(self):
        body=('不勾选  每张训练图权重都是 1。\n\n'
              '勾选  人工标注或人工改过的标签权重为 1。来源仍是 AI 的标签，即使已确认，权重也降到 0.65。\n\n'
              '只影响训练时各图的相对贡献，图片都保留。验证和测试始终等权。')
        if 'train' in self.data_selection.selected:
            from album import read_manifest
            try:
                rows=[r for r in read_manifest(self.data_selection.selected['train']/'本轮数据划分.csv') if r['split']=='train']
                ai=sum(r.get('label_source','').startswith('ai') for r in rows)
                body+=f'\n\n排除重合前  {len(rows)-ai} 张 × 1，{ai} 张 × 0.65。'
            except (OSError,ValueError,KeyError):pass
        return body

    def build_fit(self,p):
        bar=box(p)
        text(bar,'训练参数',12,True).pack(side='left')
        self.training_memo=tk.StringVar()
        bar=box(p)
        text(bar,'备注（选填）',width=10).pack(side='left')
        help_icon(bar,'最多 180 字。开始训练时自动记录成员 ID 和时间。备注会随共享记录和 AI 复盘材料一起提供，请勿填写隐私信息。权重按特征和时间自动命名。').pack(side='right',padx=6)
        ttk.Entry(bar,textvariable=self.training_memo).pack(side='left',fill='x',expand=True)
        bar=box(p)
        self.steps=tk.StringVar(value='80');self.lr=tk.StringVar(value='0.008')
        for label,var in [('训练步数',self.steps),('学习率',self.lr)]:
            text(bar,label).pack(side='left')
            hint=self.steps_hint if var is self.steps else (
                '学习率控制每次调整参数的幅度。0.008 是更新系数，不代表准确率每步提高 0.8%。\n\n'
                '太大可能反复跳过合适的位置，太小则需要更多步才能学到变化。\n\n'
                '先用 0.008。若验证损失反复大幅波动，可固定其他设置，试试 0.004。')
            help_icon(bar,hint).pack(side='left',padx=4)
            ttk.Entry(bar,textvariable=var,width=10).pack(side='left',padx=10)
        self.human_weight=tk.BooleanVar(value=False)
        ttk.Checkbutton(bar,text='人工标注加权',variable=self.human_weight).pack(side='left',padx=(12,4))
        help_icon(bar,self.weight_hint).pack(side='left')
        self.team_train_button=action(box(p),'开始训练并保存权重',lambda:self.start_lab('train'),True)
        self.team_train_button.config(state='disabled')
    def build_eval(self,p):
        for name,label in [('base_box','对照模型'),('snap_box','测试集快照')]:
            bar=box(p)
            text(bar,label,width=10).pack(side='left')
            setattr(self,name,combo(bar,width=46))
            if name=='snap_box':action(bar,'新建快照',lambda:self.picker_data.for_retest('交叉复测'))
            else:help_icon(bar,'可只评估待测模型。选择对照后会统计改对、改错的图片数量。').pack(side='left')
        self.eval_button=action(box(p),'开始复测',lambda:self.start_lab('eval'),True)
        bar=box(p)
        self.history_title=text(bar,'复测历史',11,True)
        self.history_title.pack(side='left',padx=(0,12))
        self.all_tests=action(bar,'全部记录',self.model_history)
        action(bar,'同批结果',self.reopen_batch)
        action(bar,'查看矩阵',self.matrix)
        action(bar,'生成共享记录',lambda:self.publish_local(self.history,'team-evaluations',self.tests))
        self.history=table(p,{'测试者 ID':110,'权重':100,'测试集':95,'准确率':128,'宏 F1':78,'变化':90,'共享':76})
        self.history.bind('<Double-1>',self.test_detail)
    def reopen_batch(self):
        if not self.history.selection():return self.notice('请先选择一条复测记录')
        r=self.tests[self.history.selection()[0]][0]
        if not r.get('batch_id'):return self.test_detail()
        self.batch_results((r['batch_id'],r['author'],r['test_version']))
    def test_detail(self,event=None):
        if not self.history.selection():return
        r=self.tests[self.history.selection()[0]][0]
        lines=[r['author']+'    '+r['date'],'候选权重 '+r['candidate_sha256'],'基线 '+str(r['baseline_sha256'] or '未选'),
               '测试集 '+r['test_version'],score(r['candidate'])+'   '+delta(r)]
        if r.get('dataset_kind'):lines.insert(1,dataset_label(r['dataset_kind'])+' · '+ARCH.get(r['candidate_sha256'],'工作台模型'))
        if 'baseline' in r:lines.append(f"原准确率 {score(r['baseline'])}   改对 {r['fixed']}   改错 {r['regressed']}")
        for i,name in enumerate(NAMES):
            a=r['candidate']['matrix'][i]
            if sum(a):lines.append(f"{name}    {a[i]}/{sum(a)}")
        view(self.window,'复测详情','\n'.join(lines))
    def predict_lab(self):
        if not self.manifest:return self.notice('请先在标注页打开清单')
        self.start_lab('predict')
    def start_lab(self,mode):
        if not self.available():return
        if mode!='predict' and not self.ensure_member():return
        author=self.author.get()
        uid=stamp()
        job=dict(mode=mode,author=author,weights=[],out=str(self.private/mode/uid))
        if mode=='train':
            if len(self.data_selection.selected)!=3:return self.notice('请选择训练、验证和测试集')
            try:
                steps=int(self.steps.get());lr=float(self.lr.get())
                if not 1<=steps<=2000 or not 0<lr<=1:raise ValueError
            except ValueError:return self.notice('步数填 1–2000 的整数，学习率大于 0 且不超过 1')
            memo=self.training_memo.get().strip()
            if len(memo)>180:return self.notice('备注请控制在 180 字以内')
            if memo:job.update(memo=memo,memo_time=datetime.now().astimezone().isoformat(timespec='seconds'))
            job.update(steps=steps,lr=lr)
            job['human_weight']=self.human_weight.get()
            if not self.inherit:job['blocks']=[k for k,v in self.blocks.items() if v.get()]
            opts=[]
            if self.inherit:
                name=self.model_box.get()
                h=self.eval_options.get(name)
                if not h or h!=self.model_keys['train'] or h not in self.eval_paths:
                    return self.notice('请先选择可继承的父模型')
                opts=[name]
        elif mode=='eval':
            if not self.model_box.get():return self.notice('先导入权重或完成训练')
            if not self.snap_box.get():return self.notice('请点「新建快照」准备测试集')
            opts=[self.model_box.get(),self.base_box.get()]
            if opts[0]==opts[1]:return self.notice('候选与对照相同，请更换对照')
            keys=[self.eval_options[v] for v in opts if v in self.eval_options]
            if len(set(keys))!=len(keys):return self.notice('候选和对照是同一文件，请重新选择')
            return self.launch_batch(keys,keys[-1] if len(keys)>1 else None,self.snap_box.get())
        else:
            opts=[self.option(self.current()['candidate_sha256'])]
            out=filedialog.asksaveasfilename(parent=self.window,initialdir=self.manifest.parent,initialfile='十三类预测.csv',defaultextension='.csv')
            if not out:return
            if Path(out).exists():return self.notice('请使用新文件名，避免覆盖已有清单')
            job.update(out=out,source=str(self.manifest))
        for name in opts:
            h=self.eval_options[name]
            job['weights'].append(dict(key=h,path=str(self.eval_paths[h])))
        if mode=='train':
            try:self.data_selection.configure_job(job,uid)
            except (OSError,KeyError,ValueError,TypeError) as exc:return self.notice('数据检查失败 · '+str(exc))
        path=self.private/'jobs'/(uid+'.json');write(path,job)
        def done():
            if mode=='predict':return self.open_result(job['out'])
            result=Path(job['out'])/('run.json' if mode=='train' else 'eval.json')
            if mode=='train':
                self.checked.add(record_key(result))
                try:write(self.data_selection.last,dict(folder=Path(job['plan']).name))
                except OSError:self.append('无法记住上次训练划分')
                if self.training_memo.get().strip()==memo:self.training_memo.set('')
            self.reload(record_key(result))
            if mode=='train':
                self.reveal_chart(0)
                self.focus_source(record_key(result))
                self.remember_model(read(result)['candidate_sha256'],'eval')
                self.sync_models()
                if self.monitor.active:self.monitor.finish(read(result))
            else:
                self.history.selection_set(record_key(result));self.show('交叉复测')
            saved=read(result)
            overlap=saved.get('known_overlap')
            hint='    仅供回归对比' if overlap and overlap['train']+overlap['val'] else ''
            self.notice('完成 · 测试集 '+score(saved['candidate'])+hint+'    记录已保存到本机')
        self.launch([self.home/'lab_engine.py',path],done)
        if self.busy and mode=='train':
            self.monitor.start(job,opts[0] if opts else '')
            self.show('训练进度')
        elif self.busy:self.show('运行日志')
