import os, subprocess, shutil, json, tkinter as tk
from tkinter import messagebox,filedialog,ttk
from datetime import datetime
from pathlib import Path
from ui_layout import WHITE,BG,ACCENT,INK,TINT,LINE,button,text
from studio import box,action,line,GRAY,GREEN
from lab_engine import NAMES,read,write,sha
from lab_discovery import archives,snapshot
from lab_store import scan,review,latest,record_key
from lab_views import Charts
from lab_compare import Compare
from ui_polish import help_icon,SELECT,HOVER
from lab_retest import Retest
from lab_batch import ARCH
from lab_archive_views import examples,prompt_body
from lab_identity import detect
import threading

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
def score(s):return f"{s['correct']}/{s['n']}  ·  {s['accuracy']:.1%}"
def delta(r):
    return f"{100*(r['candidate']['accuracy']-r['baseline']['accuracy']):+.2f} pp" if r['baseline_sha256'] else '无对照'
def reveal(path):
    if path and path.exists():subprocess.Popen(['explorer.exe','/select,',str(path.resolve())])
def view(parent,title,body,actions=()):
    w=tk.Toplevel(parent);w.title(title);w.geometry('790x570');w.configure(bg=WHITE)
    bar=box(w)
    for name,fn in actions:action(bar,name,fn)
    t=tk.Text(w,wrap='word',relief='flat',bg=BG,fg=INK,padx=20,pady=14,spacing3=6)
    s=ttk.Scrollbar(w,command=t.yview);s.pack(side='right',fill='y');t.config(yscrollcommand=s.set)
    t.pack(fill='both',expand=True);t.insert('end',body);t.config(state='disabled')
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
        self.build_fit()
        self.build_eval()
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
        help_icon(bar,'用同一份留出集复测已勾选的本地权重。只做推理，不改变原图和模型。').pack(side='right',padx=(5,0))
        self.batch_eval_btn.pack(side='right')
        button(bar,'新建训练',lambda:self.show('准备数据')).pack(side='right',padx=6)
        ttk.Style().configure('Lab.Treeview',rowheight=33,background=WHITE,fieldbackground=WHITE)
        holder=tk.Frame(p,bg=WHITE,height=114)
        holder.pack(fill='x')
        holder.pack_propagate(False)
        self.library=table(holder,{'日期':85,'训练记录':205,'作者 ID':100,'训练量':65,'原评测命中':112,'本机权重':78})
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
        self.open_btn=button(bar,'定位权重',self.locate)
        self.open_btn.pack(side='right',padx=7)
        button(bar,'完整档案',self.inspect).pack(side='right')
    def fill_actions(self):
        from round4_history import show_history
        menu=self.action_menu
        menu.delete(0,'end')
        r=self.current()
        if r:
            if r['candidate_sha256'] in self.paths:
                menu.add_command(label='从此权重继续训练',command=self.to_fit)
                menu.add_command(label='批量预测并另存',command=self.predict_lab)
            menu.add_command(label='生成共享记录',command=self.publish_run)
            menu.add_command(label='复制 AI 复盘材料',command=lambda:self.copy_prompt(r))
            menu.add_command(label='导入 AI 复盘',command=self.import_note)
            menu.add_separator()
        menu.add_command(label='导入权重',command=self.import_pt)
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
        view(self.window,'共享与复测','1   训练数据管理 → 筛选并勾选已确认图片 → 保存并划分。保存后可用于训练或复测。\n\n2   训练完成后选中记录，生成共享 JSON。把 AI复盘模板.md 与摘要给 AI，核实后导入回复。\n\n3   只提交 app/team-results、team-reviews、team-evaluations 中检查过的新增文件。没有自动上传。拉取后工作台自动更新。\n\n4   在「权重管理」同步团队权重。共享前检查模型名、作者和日期。公开仓库中的权重任何人都能下载。仅使用可信来源。\n\n5   复测时选同一基线与同一份个人快照。换人时分别查看各自变化，无法核实是否与作者训练集重叠。\n\n此处使用 13 类 SigLIP 线性分类头。T09、T10 支持同批复测和继承训练。', [('打开 AI 模板',lambda:reveal(self.home/'AI复盘模板.md'))])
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
        self.tree_notes={}
        self.hidden=set(self.archive)-set(self.examples)
        self.fold.config(text=('收起档案  ▴' if self.expanded else f'历史档案  ·  {len(self.hidden)}  ▾'))

        for k,(r,p) in sorted(self.runs.items(),key=lambda x:x[1][0]['date'],reverse=True):
            self.records[k]=r
            h=r['candidate_sha256'];c=r['config']
            self.library.insert('','end',iid=k,values=(r['date'][:8],c['method'][:18],r['author'],c['split_counts']['train'],score(r['candidate']),'已有' if h in self.paths else '待索取'))
            if h in self.paths:self.options[f"{h[:12]} · {r['author']} · {c['method'][:14]}"]=h
        known={r['candidate_sha256'] for r,p in self.runs.values()}
        for h in self.paths.keys()-known:
            item=self.weight_library.metadata(h)
            title=item.get('name') or '未同步作者摘要'
            self.options[f"{h[:12]} · {title[:24]}"]=h
        for k,a in sorted(self.archive.items(),key=lambda x:(x[0] in self.examples,x[1]['date'],x[0]),reverse=True):
            if k in self.hidden and not self.expanded:continue
            if k in self.examples:self.records[k]=self.examples[k]
            h=a['weights'][0] if a['weights'] else ''
            self.library.insert('','end',iid=k,values=(a['date'][:8],(k+' · '+a['title'])[:21],a['author'],a['train'],a['result'],'已找到' if a['local'] else '仅记录'))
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
            try:
                data=read(p);d=data['split_counts']
                title=(data.get('name','')+' · ' if data.get('name') else '')+p.parent.name
                self.plans[f"{title}   ·   留出 {d['test']} 张"]=p.parent
            except Exception:continue
        self.picker_data.choices(self.plans)
        self.eval_choices(old_paths)
        choose(self.parent_box,['从头训练分类层',*self.eval_options])
        choose(self.target_box,list(self.eval_options))
        choose(self.base_box,['仅测候选',*self.eval_options])
        choose(self.snap_box,list(self.plans))
        self.history.delete(*self.history.get_children())
        for k,(r,p) in sorted(self.tests.items(),key=lambda x:x[1][0]['date'],reverse=True):
            self.history.insert('','end',iid=k,values=(r['author'],ARCH.get(r['candidate_sha256'],r['candidate_sha256'][:9]),r['test_version'][:8],score(r['candidate']),f"{r['candidate']['macro_f1']:.3f}",delta(r), '已生成' if (self.home/'team-evaluations'/('lab-'+k+'.json')).exists() else '本机'))
        if previous and previous[0] in self.tests:self.history.selection_set(previous[0])
        self.refresh_colors()
        self.selected()
        if self.active_page=='权重管理':self.weight_library.refresh()
    def current(self):
        ids=self.library.selection()
        return self.runs[ids[0]][0] if ids and ids[0] in self.runs else None
    def selected(self,event=None):
        a=self.archived();r=self.current()
        if a:caption='定位权重' if len(a['local'])==1 else '查看权重文件' if a['local'] else '定位记录'
        else:caption='定位权重' if r and r['candidate_sha256'] in self.paths else '复制索取信息'
        self.open_btn.config(text=caption,state='normal' if a or r else 'disabled')
        self.show_note()
        key=next(iter(self.library.selection()),None)
        if key in self.checked and key not in self.group_keys():self.focus_source(key)
        if {3,4}.intersection(self.modes()):self.redraw_compare(False)
    def locate(self):
        a=self.archived()
        if a:
            if len(a['local'])>1:return self.open_archive(a)
            return reveal(a['local'][0] if a['local'] else a['path'])
        r=self.current()
        if not r:return self.notice('请先选择一份记录')
        h=r['candidate_sha256']
        if h in self.paths:return reveal(self.paths[h])
        self.window.clipboard_clear();self.window.clipboard_append(f"{r['author']}，请发我「{r['config']['method']}」的权重用于复测，SHA-256 为 {h}")
        self.notice('索取信息已复制，可粘贴到聊天软件')
    def import_pt(self):
        path=filedialog.askopenfilename(parent=self.window,title='选择可信的 13 类工作台权重',filetypes=[('PyTorch','*.pt')])
        if not path:return
        try:
            if Path(path).stat().st_size>=10000000:raise ValueError('文件超过工作台线性分类头大小范围')
            h=sha(path);dest=self.private/'weights'/(h+'.pt')
            dest.parent.mkdir(exist_ok=True)
            if h not in self.paths:shutil.copyfile(path,dest)
            match=next((k for k,(r,p) in self.runs.items() if r['candidate_sha256']==h),None)
            self.reload(match)
            if h in ARCH:
                tag=ARCH[h]
                self.checked.add(tag)
                self.paint_ticks()
                if self.library.exists(tag):self.library.selection_set(tag)
                self.notice(tag+' 权重已匹配，请点「复测勾选项」')
                return
            self.target_box.set(self.option(h))
            self.notice('已按指纹匹配作者和记录' if match else '尚无作者摘要，请同步记录。使用前会校验格式。')
            if not match:self.show('交叉复测')
        except Exception as e:self.notice(str(e))
    def option(self,h):return next(k for k,v in self.eval_options.items() if v==h)
    def to_test(self):
        r=self.current()
        self.target_box.set(self.option(r['candidate_sha256']))
        if r['baseline_sha256'] in self.options.values():self.base_box.set(self.option(r['baseline_sha256']))
        elif self.base_box.get()==self.target_box.get():self.base_box.current(0)
        self.show('交叉复测')
    def to_fit(self):
        self.parent_box.set(self.option(self.current()['candidate_sha256']))
        self.show('开始训练' if self.team_plan else '准备数据')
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
            dest.parent.mkdir(exist_ok=True);shutil.copyfile(p,dest);w.destroy()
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
        file=filedialog.askopenfilename(parent=self.window,filetypes=[('Markdown','*.md')])
        if not file:return
        try:
            s=Path(file).read_text('utf-8-sig');review(s,r);p=self.note_path()
            if p.exists() and not messagebox.askyesno('已有复盘','替换现有复盘？',parent=self.window):return
            p.parent.mkdir(exist_ok=True);p.write_text(s,encoding='utf8')
            self.tree_notes.clear();self.overview.refresh()
            self.show_note();self.notice('已保存至 team-reviews，提交前请检查内容')
        except Exception as exc:self.notice('复盘未导入 · '+str(exc))
    def copy_prompt(self,r):
        prompt=(self.home/'AI复盘模板.md').read_text('utf-8-sig')
        body=prompt+'\n\n本次训练的共享摘要如下。请按照上述协议输出。\n'+json.dumps(r,ensure_ascii=False,indent=2)
        self.window.clipboard_clear()
        self.window.clipboard_append(body)
        messagebox.showinfo('复盘材料已复制','已复制 AI 规范和本轮摘要。检查成员 ID、方法与原因后粘贴给 AI，将回复保存为 .md 再导入。',parent=self.window)

    def inspect(self):
        if self.archived():return self.open_archive(self.archived())
        r=self.current()
        if not r:return self.notice('请先选择一条记录')
        c=r['config'];p=self.note_path()
        lines=[c['method'],c['reason'],f"作者 {r['author']}    留出 {score(r['candidate'])}   宏 F1 {r['candidate']['macro_f1']:.4f}   {delta(r)}",
               f"学习率 {c.get('learning_rate')}   最佳步 {r['best_step']} / {len(r['curve'])}",'权重 '+r['candidate_sha256'],'父权重 '+str(r['baseline_sha256'] or '无')]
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
    def identity(self,p):
        bar=box(p)
        text(bar,'成员 ID  ').pack(side='left')
        self.member_input(bar).pack(side='left',padx=(0,8))
        action(bar,'保存 ID',self.save_member)
    def build_fit(self):
        p=self.page('开始训练','训练模型','冻结本地 SigLIP，训练线性分类层。根据验证损失选择最佳步，留出集只用于最后评测。')
        self.ready=line(p,'',color=GREEN)
        bar=box(p);action(bar,'更改数据',lambda:self.show('准备数据'))
        self.parent_box=combo(bar,width=42)
        self.identity(p)
        self.method=tk.StringVar();self.reason=tk.StringVar()
        for t,v in [('权重名称 / 主要改动',self.method),('本次想验证什么',self.reason)]:
            line(p,t,color=GRAY);ttk.Entry(p,textvariable=v).pack(fill='x',pady=(0,9))
        bar=box(p)
        self.steps=tk.StringVar(value='80');self.lr=tk.StringVar(value='0.008')
        for label,var in [('训练步数',self.steps),('学习率',self.lr)]:
            text(bar,label).pack(side='left')
            help_icon(bar,'最多训练 2000 步，保留验证损失最低的一步。' if var is self.steps else '控制每次参数更新的幅度。取值大于 0 且不超过 1。').pack(side='left',padx=4)
            ttk.Entry(bar,textvariable=var,width=10).pack(side='left',padx=10)
        self.team_train_button=action(box(p),'开始训练并保存权重',lambda:self.start_lab('train'),True)
        self.picker_data.clear_plan()
    def build_eval(self):
        p=self.page('交叉复测','交叉复测','只做推理。选同一留出快照和同一对照权重，才能比较提升幅度。双击下方记录查看详细结果。')
        self.identity(p)
        for name,label in [('target_box','候选权重'),('base_box','对照权重'),('snap_box','留出快照')]:
            bar=box(p);text(bar,label,width=8).pack(side='left')
            help_icon(bar,{'target_box':'要评估的本机权重，支持 T09、T10 和工作台模型。','base_box':'用来统计改对和改错的对照模型。也可只评估候选。','snap_box':'选择冻结的个人留出集或历史回归样本。'}[name]).pack(side='left',padx=(0,9))
            setattr(self,name,combo(bar,width=46))
            if name=='target_box':action(bar,'导入权重',self.import_pt)
            if name=='snap_box':action(bar,'新建快照',lambda:self.show('准备数据'))
        bar=box(p)
        action(bar,'开始复测',lambda:self.start_lab('eval'),True)
        action(bar,'生成共享复测记录',lambda:self.publish_local(self.history,'team-evaluations',self.tests))
        action(bar,'同批结果',self.reopen_batch)
        action(bar,'查看矩阵',self.matrix)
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
        if r.get('dataset_kind'):lines.insert(1,r['dataset_kind']+' · '+ARCH.get(r['candidate_sha256'],'工作台模型'))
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
            if not self.team_plan:return self.show('准备数据')
            try:
                steps=int(self.steps.get());lr=float(self.lr.get())
                if not 1<=steps<=2000 or not 0<lr<=1:raise ValueError
            except ValueError:return self.notice('步数填 1–2000 的整数，学习率大于 0 且不超过 1')
            if not self.method.get().strip() or not self.reason.get().strip():return self.notice('请填写改动和验证目标')
            job.update(plan=str(self.team_plan),method=self.method.get().strip(),reason=self.reason.get().strip(),steps=steps,lr=lr)
            opts=[self.parent_box.get()]
        elif mode=='eval':
            if not self.target_box.get():return self.notice('先导入权重或完成训练')
            if not self.snap_box.get():return self.notice('请点「新建快照」准备留出集')
            opts=[self.target_box.get(),self.base_box.get()]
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
            if name in self.eval_options:
                h=self.eval_options[name];job['weights'].append(dict(key=h,path=str(self.eval_paths[h])))
        path=self.private/'jobs'/(uid+'.json');write(path,job)
        def done():
            if mode=='predict':return self.open_result(job['out'])
            result=Path(job['out'])/('run.json' if mode=='train' else 'eval.json')
            if mode=='train':self.checked.add(record_key(result))
            self.reload(record_key(result))
            if mode=='train':
                self.reveal_chart(0)
                self.focus_source(record_key(result))
                self.target_box.set(self.option(read(result)['candidate_sha256']))
                self.show('模型对比')
            else:
                self.history.selection_set(record_key(result));self.show('交叉复测')
            self.notice('完成 · 留出集 '+score(read(result)['candidate'])+'    记录已保存到本机')
        self.launch([self.home/'lab_engine.py',path],done)
        if self.busy:self.show('运行日志')
