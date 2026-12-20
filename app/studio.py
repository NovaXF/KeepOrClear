"""Embedded training workspaces for the annotation desktop."""
import json
import os
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from ui_layout import BG, INK, WHITE, ACCENT, TINT, LINE, text, button
from team_board import board, advice, publish

from ui_polish import MUTED as GRAY,heading
GREEN = '#107359'


def box(parent, **kw):
    frame=tk.Frame(parent,bg=WHITE,**kw)
    frame.pack(fill='x',pady=(0,10))
    return frame


def line(parent, label, size=10, bold=False, color=INK, **kw):
    widget=text(parent,label,size,bold,color,parent['bg'],**kw)
    widget.pack(anchor='w',pady=3)
    return widget


def action(parent,title,fn,primary=False):
    widget=button(parent,title,fn,primary)
    widget.pack(side='left',padx=(0,8))
    return widget


class Studio:
    def build_studio(self,team):
        self.team=team
        self.pages={}
        self.links={}
        shell=tk.Frame(self.host,bg=BG)
        shell.pack(fill='both',expand=True,padx=16,pady=14)
        rail=tk.Frame(shell,bg=WHITE,width=162,padx=10,pady=12)
        rail.pack(side='left',fill='y',padx=(0,12))
        rail.pack_propagate(False)
        self.body=tk.Frame(shell,bg=WHITE,padx=16,pady=10)
        self.body.pack(fill='both',expand=True)
        line(rail,'工作台' if team else '旧版七分类',11,True,color=GRAY,padx=10)
        self.rail=rail
        footer=tk.Frame(self.body,bg=WHITE)
        footer.pack(side='bottom',fill='x')
        tk.Frame(footer,bg=LINE,height=1).pack(fill='x',pady=6)
        self.stop_button=button(footer,'停止任务',self.stop)
        self.stop_button.pack(side='right')
        self.stop_button.config(state='disabled')
        self.status=line(footer,'就绪',10,color=GRAY,wraplength=650)
        if team:
            self.build_lab()
        elif self.manifest:
            self.local_pages()
        else:
            p=self.page('准备数据','还没有打开清单','在图片标注页导入图片，或从「更多」打开训练集清单。')
            button(p,'返回图片标注',self.back,True).pack(anchor='w')
        p=self.page('运行日志','运行日志','查看当前工作区的检查详情、训练进度和错误信息。')
        self.log=tk.Text(p,wrap='word',state='disabled',relief='flat',bg=BG,fg=INK,padx=14,pady=12)
        self.log.pack(fill='both',expand=True)
        if team:self.reload()
        self.show('模型训练' if team else next(iter(self.pages)))
        if not team and self.manifest:
            self.check()
        self.timer=self.host.after(100,self.poll)

    def page(self,name,title,tip):
        link=tk.Button(self.rail,text=name,anchor='w',relief='flat',activebackground=TINT,activeforeground=ACCENT,bd=0,padx=12,pady=9,
                       cursor='hand2',command=lambda:self.show(name))
        link.pack(fill='x',pady=3)
        self.links[name]=link
        p=tk.Frame(self.body,bg=WHITE)
        self.pages[name]=p
        if title:heading(p,title,tip,15).pack(fill='x',pady=5)
        tk.Frame(p,bg=WHITE,height=9).pack()
        return p

    def show(self,name):
        for key,page in self.pages.items():
            page.pack_forget()
            self.links[key].config(bg=TINT if key==name else WHITE,fg=ACCENT if key==name else INK)
        self.pages[name].pack(fill='both',expand=True)
        if name=='团队看板':
            self.refresh_board()

    def local_pages(self):
        p=self.page('1   准备数据','检查当前批次','此页保留早期七分类工具。当前 13 类模型请使用顶部「模型训练」。')
        self.source=line(p,'',11,True,wraplength=760)
        self.pilot=tk.BooleanVar()
        self.demo=tk.BooleanVar()
        self.audit_text=tk.Text(p,height=8,wrap='word',bg=BG,fg=INK,relief='flat',padx=14,pady=10)
        self.audit_text.pack(fill='x',pady=8)
        ttk.Checkbutton(p,text='试跑未复核的 AI 初标（只看一致率）',variable=self.pilot,command=self.check).pack(anchor='w')
        ttk.Checkbutton(p,text='合成图片演示（不计入正式实验）',variable=self.demo).pack(anchor='w')
        bar=box(p)
        action(bar,'重新检查',self.check)
        action(bar,'另存训练 / 验证 / 测试划分',self.split,True)
        self.local_train='2   训练模型'
        p=self.page(self.local_train,'训练七分类模型','先在准备数据页完成划分。每次训练都会单独保存快照和最佳权重。')
        self.train_source=line(p,'',11,True,wraplength=760)
        self.model=tk.StringVar(value='resnet18')
        self.epochs=tk.StringVar(value='10')
        self.batch=tk.StringVar(value='16')
        self.views=tk.StringVar(value='whole')
        for name,var in [('网络结构',self.model),('训练轮数',self.epochs),('每批图片数',self.batch)]:
            bar=box(p)
            text(bar,name,width=13).pack(side='left')
            if var is self.model:
                ttk.Combobox(bar,textvariable=var,values=['cnn','resnet18'],state='readonly').pack(side='left')
            else:
                ttk.Entry(bar,textvariable=var,width=10).pack(side='left')
        self.pretrained=tk.BooleanVar(value=True)
        ttk.Checkbutton(p,text='ResNet18 使用官方预训练权重（首次可能下载）',variable=self.pretrained).pack(anchor='w',pady=8)
        button(p,'开始训练',self.train,True).pack(anchor='w')
        self.last_run=line(p,'',color=GREEN,wraplength=740)
        p=self.page('3   评估与报告','比较模型效果','先用验证集选方案，确定后再做最终测试。导出图表时选择训练历史和评估结果。')
        self.view_choice(p)
        bar=box(p)
        action(bar,'评价验证集',lambda:self.evaluate('val'),True)
        action(bar,'最终测试',lambda:self.evaluate('test'))
        action(bar,'导出实验图表',self.report)
        p=self.page('批量预测','给图片生成建议','预测另存到新清单，保留人工标注。13 类预测在「模型训练」中。')
        self.view_choice(p)
        bar=box(p)
        action(bar,'选择七分类权重并预测',self.predict,True)
        line(p,'辅助标签',12,True)
        bar=box(p)
        action(bar,'预测辅助标签',self.predict_tags)
        self.tag_result_button=action(bar,'打开标签结果',lambda:None)
        self.tag_result_button.config(state='disabled')

    def view_choice(self,p):
        bar=box(p)
        text(bar,'长图处理').pack(side='left',padx=(0,10))
        for label,value in [('整张','whole'),('分块','tiles')]:
            ttk.Radiobutton(bar,text=label,value=value,variable=self.views).pack(side='left',padx=6)

    def build_team(self):
        self.team_run=self.team_base=self.team_plan=None
        self.planned_sources=()
        p=self.page('发起训练','选择标注批次','默认使用全部批次。点击批次可取消或重新选中，未确认、争议和重复图片会自动跳过。')
        bar=box(p)
        self.batch_list=tk.Listbox(bar,selectmode='multiple',exportselection=False,height=5,activestyle='none',
                                   selectbackground=TINT,selectforeground=ACCENT,bd=0,highlightthickness=1,highlightbackground=LINE)
        scroll=ttk.Scrollbar(bar,command=self.batch_list.yview)
        scroll.pack(side='right',fill='y')
        self.batch_list.config(yscrollcommand=scroll.set)
        self.batch_list.pack(fill='x')
        for name,_ in self.batches:
            self.batch_list.insert('end',name)
        self.batch_list.selection_set(0,'end')
        bar=box(p)
        action(bar,'检查并划分',self.prepare_team_data,True)
        self.plan_button=action(bar,'查看逐图划分',self.open_plan)
        self.plan_summary=line(p,'',color=GRAY,wraplength=750,justify='left')
        self.next_step=button(p,'下一步 · 记录改动',lambda:self.show('记录与训练'),True)
        self.next_step.pack(anchor='w',pady=10)
        p=self.page('记录与训练','记录这次改动','训练在本机运行。结束后自动回到看板，选中本轮即可查看变化或生成共享记录。')
        self.base_label=line(p,'基线 · 第三轮团队模型',11,True)
        bar=box(p)
        action(bar,'选择本地权重',self.choose_team_base)
        action(bar,'恢复默认',self.reset_base)
        self.author=tk.StringVar()
        profile=self.home/'private/member.txt'
        if profile.exists():
            self.author.set(profile.read_text(encoding='utf8'))
        self.method=tk.StringVar(value='用人工纠错样本微调视觉与 OCR 模型')
        self.reason=tk.StringVar()
        for title,var in [('成员昵称',self.author),('改进方法',self.method),('采用原因 · 例如应用界面经常被分到文字与资讯',self.reason)]:
            line(p,title,color=GRAY)
            ttk.Entry(p,textvariable=var).pack(fill='x',pady=(0,4))
        self.team_train_button=button(p,'训练并比较',self.team_train,True)
        self.team_train_button.pack(anchor='w',pady=6)
        self.ready=line(p,'',color=GRAY)
        self.batch_list.bind('<<ListboxSelect>>',self.invalidate_plan)
        self.invalidate_plan()
        p=self.page('批量预测','用十分类模型预测','结果将另存为新清单，人工标注会保留。这里与训练共用同一个基线模型。')
        line(p,str(self.manifest),wraplength=750)
        self.predict_base=line(p,'',11,True)
        self.reset_base()
        bar=box(p)
        action(bar,'选择本地权重',self.choose_team_base)
        action(bar,'恢复默认',self.reset_base)
        button(p,'批量预测并另存',self.team_predict,True).pack(anchor='w')

    def reset_base(self):
        self.team_base=None
        for widget in (self.base_label,self.predict_base):
            widget.config(text='基线 · 第三轮团队模型')


    def build_board(self):
        p=self.page('团队看板','团队看板','按固定参考集准确率排序，同分看宏 F1。个人测试集只与自己的起点比较。')
        bar=box(p)
        action(bar,'刷新记录',self.refresh_board)
        action(bar,'如何同步到 GitHub',self.help_share)
        if self.manifest:
            action(bar,'发起训练',lambda:self.show('发起训练'),True)
        cards=box(p)
        self.metrics=[]
        for i,key in enumerate(('当前领先','准确率','宏 F1','对比第三轮')):
            cards.columnconfigure(i,weight=1,uniform='metric')
            card=tk.Frame(cards,bg=BG,padx=12,pady=6)
            card.grid(row=0,column=i,sticky='ew',padx=(0,6))
            line(card,key,9,color=GRAY)
            self.metrics.append(line(card,'',14,True,ACCENT))
        self.suggestion=line(p,'',10,color=GREEN,wraplength=765,justify='left')
        self.count=line(p,'',9,color=GRAY)
        bar=tk.Frame(p,bg=WHITE)
        cols=['成员','日期','准确率','宏 F1','变化(百分点)','来源','权重版本']
        ttk.Style().configure('Board.Treeview',rowheight=34,background=WHITE,fieldbackground=WHITE)
        self.table=ttk.Treeview(bar,columns=cols,show='headings',selectmode='browse',height=2,style='Board.Treeview')
        for col,width in zip(cols,[120,96,85,75,90,80,110]):
            self.table.heading(col,text=col)
            self.table.column(col,width=width,anchor='center')
        scroll=ttk.Scrollbar(bar,command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.table.pack(fill='both',expand=True)
        self.table.bind('<<TreeviewSelect>>',self.select_row)
        self.table.bind('<Double-1>',lambda _:self.details())
        actions=tk.Frame(p,bg=WHITE)
        actions.pack(side='bottom',fill='x')
        self.description=line(actions,'',color=GRAY,wraplength=755)
        bar.pack(fill='both',expand=True,pady=4)
        bar=box(actions)
        action(bar,'查看详情',self.details,True)
        self.share_btn=action(bar,'生成共享记录',self.share)
        self.report_btn=action(bar,'本地报告',self.team_report)
        self.package_btn=action(bar,'导出模型包',self.team_package)

    def refresh_board(self,focus=None):
        self.rows,skipped=board(self.home)
        top=self.rows[0]
        score=top['team']['candidate']
        ref=next(row for row in self.rows if 'personal' not in row)['team']['candidate']
        delta=100*(score['accuracy']-ref['accuracy'])
        for widget,value in zip(self.metrics,[top['author'][:8],f"{score['accuracy']:.1%}  ·  {score['correct']}/{score['n']}",
                                      f"{score['macro_f1']:.3f}",f'{delta:+.1f} 个百分点']):
            widget.config(text=value)
        self.suggestion.config(text='领先模型建议   '+advice(top))
        count=f'{len(self.rows)-1} 轮实验  ·  1 个基线'
        if skipped:
            count+=f'    已跳过 {len(skipped)} 条损坏或不同版本记录'
        self.count.config(text=count)
        self.table.delete(*self.table.get_children())
        selected='0'
        for i,row in enumerate(self.rows):
            team=row['team']
            s=team['candidate']
            diff=f"{100*(s['accuracy']-team['baseline']['accuracy']):+.1f}" if 'baseline' in team else '—'
            source='本机' if 'local' in row else '仓库' if 'personal' in row else '内置'
            if row.get('shared') and 'local' in row:
                source='已生成'
            d=row['date']
            self.table.insert('','end',iid=str(i),values=(row['author'][:12],f'{d[:4]}-{d[4:6]}-{d[6:8]}',
                              f"{s['accuracy']:.1%}",f"{s['macro_f1']:.3f}",diff,source,row['candidate_sha256'][:10]))
            if focus and row.get('local')==focus:
                selected=str(i)
        self.table.selection_set(selected)
        self.table.see(selected)
        self.select_row()

    def select_row(self,event=None):
        selected=self.table.selection()
        if not selected:return
        row=self.rows[int(selected[0])]
        self.selected_run=row
        self.team_run=row.get('local')
        for btn in (self.report_btn,self.share_btn):
            btn.config(state='normal' if self.team_run else 'disabled')
        self.package_btn.config(state='normal' if self.team_run and row['recommended'] else 'disabled')
        decision=('建议复评' if row['recommended'] else '暂不建议提交权重') if 'personal' in row else '供各成员对照'
        self.description.config(text=decision+'   ·   '+row['config']['method'].replace('\n',' ')[:38])

    def details(self):
        row=self.selected_run
        cfg=row['config']
        win=tk.Toplevel(self.window)
        win.title('实验详情 · '+row['author'][:40])
        win.geometry('820x580')
        tabs=ttk.Notebook(win)
        tabs.pack(fill='both',expand=True,padx=15,pady=15)
        def tab(title,body):
            pane=ttk.Frame(tabs)
            tabs.add(pane,text='  '+title+'  ')
            area=tk.Text(pane,bg=WHITE,fg=INK,wrap='word',relief='flat',padx=18,pady=12,spacing3=6)
            scroll=ttk.Scrollbar(pane,command=area.yview)
            scroll.pack(side='right',fill='y')
            area.config(yscrollcommand=scroll.set)
            area.pack(fill='both',expand=True)
            area.insert('end',body)
            area.config(state='disabled')
        lines=[row['author']+'   ·   '+cfg['method'],cfg.get('reason',''),advice(row)]
        for key,title in [('team','团队参考'),('personal','个人测试集')]:
            if key not in row:continue
            group=row[key]
            lines.append('\n'+title)
            for side,name in [('baseline','训练前'),('candidate','当前')]:
                if side in group:
                    s=group[side]
                    lines.append(f"{name}     {s['correct']}/{s['n']}     准确率 {s['accuracy']:.2%}     宏 F1 {s['macro_f1']:.3f}")
            if 'fixed' in group:
                lines.append(f"改对 {group['fixed']} 张    改错 {group.get('regressed','—')} 张")
        lines.append('\n发布前请用独立人工测试集复评。共享分数来自成员记录，未在本机重新验证。')
        tab('效果对比','\n'.join(lines))
        for key,title in [('team','团队分类表现'),('personal','个人分类表现')]:
            if key not in row:continue
            group=row[key]
            before=group.get('baseline',{}).get('per_class',{})
            lines=[]
            for k,v in group['candidate']['per_class'].items():
                old=f"{before[k]['f1']:.3f} → " if k in before else ''
                detail=f"命中 {v['correct']}/{v['support']}     F1  {old}{v['f1']:.3f}" if v['support'] else '无参考样本'
                lines.append(f'{k}      {detail}')
            tab(title,'\n'.join(lines))
        counts=cfg.get('split_counts',{})
        params=[f"训练 / 验证 / 测试集     {counts.get('train','—')} / {counts.get('val','—')} / {counts.get('test','—')}",
                f"学习率   {cfg.get('learning_rate','—')}       正则化   {cfg.get('regularization','—')}       最佳步   {row.get('best_step','—')}",
                '权重 SHA-256    '+row['candidate_sha256'],'',json.dumps(cfg,ensure_ascii=False,indent=2)]
        tab('训练参数','\n'.join(params))
        if 'curve' in row:
            tab('训练曲线数据',json.dumps(row['curve'],ensure_ascii=False,indent=2))

    def help_share(self):
        messagebox.showinfo('与队友同步',
            '1. 在团队页完成训练，选中自己的记录，点「生成共享记录」。\n\n'
            '2. 检查预览中的昵称、方法、原因和指标。只提交 app/team-results 下生成的 JSON 文件到 GitHub。\n\n'
            '3. 队友拉取合并后的代码，再点「刷新记录」。生成文件不会自动上传。\n\n'
            '需要接着训练时，请另行交换通过复评条件的模型包，解压后选择可信的候选模型.pt。',parent=self.window)

    def share(self):
        row=self.selected_run.copy()
        run=row.pop('local')
        row.pop('shared',None)
        if row['author']=='未署名':
            author=simpledialog.askstring('署名','填写团队昵称',parent=self.window)
            if not author or not author.strip():return
            row['author']=author.strip()
        win=tk.Toplevel(self.window)
        win.title('检查共享内容')
        win.geometry('720x540')
        ttk.Label(win,text='确认昵称、方法和原因没有隐私信息。文件只写入本地仓库。').pack(pady=10)
        def save():
            try:
                path=publish(row,self.home)
            except OSError as exc:
                messagebox.showerror('保存失败',str(exc),parent=win)
                return
            win.destroy()
            self.refresh_board(run)
            messagebox.showinfo('已生成，请用 Git 提交该文件',str(path),parent=self.window)
            os.startfile(path.parent)
        button(win,'生成 JSON 文件',save,True).pack(side='bottom',pady=10)
        area=tk.Text(win,wrap='word')
        area.pack(fill='both',expand=True,padx=12)
        area.insert('end',json.dumps(row,ensure_ascii=False,indent=2))
        area.config(state='disabled')
