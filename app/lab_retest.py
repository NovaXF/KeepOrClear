"""Run selected models on a single immutable holdout and present paired results."""
import tkinter as tk
from tkinter import ttk,messagebox
from datetime import datetime
from pathlib import Path
from lab_engine import read,write
from lab_store import record_key
from lab_batch import ARCH,T09
from ui_layout import WHITE,INK,ACCENT,button,text
from ui_polish import MUTED as GRAY,heading
HISTORY='历史人工回归 · 86 张（已用于 T09 / T10）'

def dataset_label(kind):
    # Keep the stored value compatible with older team records.
    return '个人测试集' if kind=='个人留出' else kind

class Retest:
    def eval_choices(self,old_paths):
        from lab_reference import catalog
        self.plans.update(catalog(self.private))
        self.eval_paths=dict(self.paths)
        self.eval_options=dict(self.options)
        for key,tag in ARCH.items():
            if key in old_paths:
                self.eval_paths[key]=old_paths[key]
                self.eval_options[tag+' · '+('单视图加权' if key==T09 else '文字与多视图融合')]=key
        archive=next((self.home.parent/'训练迭代').glob('第19轮*/训练快照.csv'),None)
        if archive and any((archive.parent/'标注结果').glob('训练集*.csv')):
            self.plans[HISTORY]=archive.parent

    def checked_test(self):
        if not self.available():return
        chosen={}
        missing=[]
        for k,r in self.records.items():
            if k not in self.checked:continue
            h=r['candidate_sha256']
            if h not in self.eval_paths:
                missing.append(k[:10]+' · '+r['config']['method'][:18]);continue
            chosen[h]=ARCH.get(h,h[:10])+'   '+r['config']['method'][:23]
        if missing:
            return messagebox.showinfo('无法开始同批复测','以下记录缺少本机权重或不支持推理，请导入权重或取消勾选。\n\n'+'\n'.join(missing),parent=self.window)
        if not chosen:return self.notice('请先勾选要复测的训练记录')
        w=tk.Toplevel(self.window);w.title('同批复测');w.configure(bg=WHITE,padx=24,pady=18)
        w.transient(self.window)
        def caption(s,color=INK,size=10):
            text(w,s,size,True,color,wraplength=580,justify='left').pack(anchor='w',pady=5)
        heading(w,f'同批复测 · {len(chosen)} 个权重','只读取测试集图片，不训练、不修改原图。含 OCR 的模型需要逐图识别文字，耗时较长。',14).pack(fill='x',pady=5)
        listing=tk.Listbox(w,height=min(5,len(chosen)),width=65,bd=0,highlightthickness=0,bg='#F4F6FA',fg=INK)
        for name in chosen.values():listing.insert('end',name)
        listing.pack(fill='x',pady=6)
        heading(w,'测试集','历史回归仅供复现。参与过训练或验证的图片不能作为独立测试。').pack(fill='x',pady=6)
        pick=ttk.Combobox(w,state='readonly',values=list(self.plans),width=62)
        pick.pack(fill='x')
        if self.plans:pick.set(self.snap_box.get() if self.snap_box.get() in self.plans else next(iter(self.plans)))

        ref=None
        if len(chosen)>1:
            heading(w,'对照权重','用来统计其他模型改对和改错的张数。').pack(fill='x',pady=6)
            ref=ttk.Combobox(w,state='readonly',values=list(chosen.values()))
            ref.pack(fill='x');ref.set(chosen.get(T09,next(iter(chosen.values()))))
        bar=tk.Frame(w,bg=WHITE);bar.pack(fill='x',pady=14)
        def start():
            name=pick.get()
            if name not in self.plans:return
            baseline=list(chosen)[ref.current()] if ref else None
            w.destroy()
            self.snap_box.set(name)
            self.launch_batch(list(chosen),baseline,name)
        def prepare():
            w.destroy()
            self.picker_data.for_retest('同批复测')
            self.notice('保存并划分后将返回同批复测')
        go=button(bar,'开始同批复测',start,True)
        go.pack(side='left')
        if not self.plans:go.config(state='disabled')
        button(bar,'新建个人测试集',prepare).pack(side='left',padx=8)
        button(bar,'取消',w.destroy).pack(side='right')
        w.grab_set()

    def launch_batch(self,keys,reference,name):
        if not self.available():return
        if not self.ensure_member():return
        if name not in self.plans:return self.notice('请先选择一份可用的测试集快照')
        uid=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        dest=self.private/'batches'/uid
        weights=[dict(key=h,path=str(self.eval_paths[h])) for h in keys]
        job=dict(weights=weights,reference=reference,author=self.author.get(),plan=str(self.plans[name]),
                 historical=name==HISTORY,out=str(dest))
        path=self.private/'jobs'/(uid+'.json')
        write(path,job)
        def done():
            self.history_filter=None
            self.reload()
            records=[record_key(p) for p in sorted(dest.glob('*.json'))]
            self.show('交叉复测')
            self.history.selection_set(records[0]);self.history.see(records[0])
            self.notice(f'同批复测完成 · {len(records)} 个权重 · 已保存本地结果')
            self.batch_results((uid,job['author'],read(next(dest.glob('*.json')))['test_version']))
        self.launch([self.home/'lab_batch.py',path],done)
        if self.busy:self.show('运行日志')

    def batch_results(self,uid):
        rows=[r for r,p in self.tests.values() if (r.get('batch_id'),r['author'],r['test_version'])==uid]
        if not rows:return self.notice('未找到这批复测记录')
        rows.sort(key=lambda r:bool(r['baseline_sha256']))
        first=rows[0]
        name=lambda r:ARCH.get(r['candidate_sha256'],r['candidate_sha256'][:10])
        w=tk.Toplevel(self.window);w.title('同批复测结果');w.geometry('875x560');w.configure(bg=WHITE,padx=18,pady=14)
        text(w,f"{first.get('reference_name') or dataset_label(first['dataset_kind'])}   ·   {first['candidate']['n']} 张    /    {first['author']}    /    {first['test_version'][:10]}",13,True).pack(anchor='w')

        hints=[]
        for r in rows:
            if r['candidate_sha256'] not in ARCH and r.get('ancestor') not in ARCH and r['dataset_kind']!='自定义对照集':continue
            a=r.get('known_overlap')
            hints.append(name(r)+(' · '+ARCH[r['ancestor']]+' 来源' if not r.get('local_overlap') and r.get('ancestor') in ARCH and r['candidate_sha256'] not in ARCH else '')+('  无可核实的原始划分，重合数未知' if not a else f"  与原训练重合 {a['train']} 张，验证 {a['val']} 张，测试 {a['test']} 张"))
        if hints:
            text(w,'\n'.join(hints)+'\n仅核对可用快照中的相同图片，不覆盖近似图或完整继承链。参与训练或验证的图片不能作为独立测试。',9,color='#985020',justify='left').pack(anchor='w',pady=3)
        cols=['权重','正确数','准确率','宏 F1','相对对照','改对','改错']
        t=ttk.Treeview(w,columns=cols,show='headings',height=min(5,len(rows)),style='Lab.Treeview')
        for col in cols:t.heading(col,text=col);t.column(col,width=100,anchor='center')
        t.pack(fill='x')
        for r in rows:
            s=r['candidate'];b=r.get('baseline')
            change=f"{100*(s['accuracy']-b['accuracy']):+.2f} pp" if b else ('对照' if len(rows)>1 else '—')
            t.insert('','end',iid=r['candidate_sha256'],values=(name(r),f"{s['correct']}/{s['n']}",f"{s['accuracy']:.2%}",f"{s['macro_f1']:.4f}",change,r.get('fixed','—'),r.get('regressed','—')))
        def detail(event):
            for k,(r,p) in self.tests.items():
                if r.get('batch_id')==uid and r['candidate_sha256']==t.identify_row(event.y):
                    self.history.selection_set(k);self.test_detail();break
        t.bind('<Double-1>',detail)
        from album import display_category
        frame=tk.Frame(w,bg=WHITE);frame.pack(fill='both',expand=True,pady=8)
        grid=ttk.Treeview(frame,columns=['分类']+list(range(len(rows))),show='headings',height=6,style='Lab.Treeview')
        grid.heading('分类',text='真实类别');grid.column('分类',width=150)
        for i,r in enumerate(rows):
            grid.heading(i,text=name(r));grid.column(i,width=140,anchor='center')
        for j,label in enumerate(first['labels']):
            counts=[r['candidate']['matrix'][j] for r in rows]
            if sum(counts[0]):grid.insert('','end',values=[display_category(label)]+[f'{m[j]} / {sum(m)}' for m in counts])
        for axis,side in [('x','bottom'),('y','right')]:
            scroll=ttk.Scrollbar(frame,orient='horizontal' if axis=='x' else 'vertical',command=getattr(grid,axis+'view'))
            scroll.pack(side=side,fill=axis);grid.configure(**{axis+'scrollcommand':scroll.set})
        grid.pack(fill='both',expand=True)
