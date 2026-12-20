"""Desktop entry points for reproducible training, evaluation and prediction."""
import json
import os
import queue
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from album import read_manifest, save_manifest, split_manifest
from dataset_tools import audit, format_audit

from studio import Studio
from lab_ui import Lab


class ModelCenter(Lab,Studio):
    def __init__(self,parent,manifest,open_result,team=False,batches=None,back=None):
        self.embedded=back is not None
        self.window=parent if self.embedded else tk.Toplevel(parent)
        self.host=tk.Frame(self.window,bg='#F4F6FA')
        self.back=back or self.close
        if not self.embedded:
            self.window.title('KeepOrClear · '+('团队训练与对比' if team else '训练与实验工具'))
            self.window.geometry('1120x760')
            self.host.pack(fill='both',expand=True)
            self.window.protocol('WM_DELETE_WINDOW',self.close)
        self.manifest=Path(manifest) if manifest else None
        self.open_result=open_result
        self.process=None
        self.events=queue.Queue()
        self.busy=False
        self.home=Path(__file__).resolve().parent
        self.pending=None
        self.batches=tuple((batches or ({self.manifest.name:self.manifest} if manifest else {})).items())
        self.team=team
        self.build_studio(team)
        self.host.bind('<Destroy>',self.cancel_poll,add='+')

    def cancel_poll(self,event):
        if event.widget is self.host and getattr(self,'timer',None):
            self.host.after_cancel(self.timer)
            self.timer=None

    def team_sources(self):
        if hasattr(self,"picker_data"):return tuple(path for _,path in self.batches)
        return tuple(self.batches[i][1] for i in self.batch_list.curselection())

    def invalidate_plan(self,event=None):
        self.next_step.config(state='disabled')
        self.ready.config(text='请先在「发起训练」中检查并划分数据。')
        self.team_plan=None
        self.planned_sources=()
        self.team_train_button.config(state='disabled')
        self.plan_button.config(state='disabled')
        self.plan_summary.config(text='点击「检查并划分」查看所选批次的实际用图。')

    def prepare_team_data(self):
        if not self.available():return
        sources=self.team_sources()
        self.invalidate_plan()
        if not sources:
            self.plan_summary.config(text='请至少选中一个标注批次。')
            return
        folder=self.home/'private/training-plans'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')

        def show_plan():
            if sources!=self.team_sources():
                return
            plan=json.loads((folder/'计划.json').read_text(encoding='utf-8'))
            counts=plan['split_counts']
            used=sum(counts.values())
            excluded=plan['excluded_counts']
            reasons=[f'{label} {excluded[key]}' for key,label in
                     [('unconfirmed','未确认或争议'),('unreadable','读取失败'),
                      ('duplicate','重复'),('benchmark_overlap','与团队参考重合')]
                     if excluded.get(key)]
            self.team_plan=folder
            self.planned_sources=sources
            summary=f"{len(sources)} 个批次 · 纳入 {used}/{plan['input_count']} 张。\n"
            summary+=f"训练 {counts['train']} · 验证 {counts['val']} · 个人测试集 {counts['test']}。"
            if reasons:
                summary+='\n本轮略过：'+'、'.join(reasons)+'。'
            self.plan_summary.config(text=summary)
            self.show('发起训练')
            self.next_step.config(state='normal')
            self.ready.config(text=summary.split('\n')[1])
            self.team_train_button.config(state='normal')
            self.plan_button.config(state='normal')

        self.launch([self.home/'team_learning.py','prepare',folder,*sources],show_plan)

    def open_plan(self):
        folder=self.picker_data.saved if hasattr(self,'picker_data') else self.team_plan
        if not folder:return
        window=tk.Toplevel(self.window)
        window.title('本轮逐图划分')
        window.geometry('800x470')
        rows=read_manifest(folder/'本轮数据划分.csv')
        tabs=ttk.Notebook(window)
        tabs.pack(fill='both',expand=True,padx=10,pady=10)
        for split,title in [('train','训练'),('val','验证'),('test','个人测试集')]:
            group=[row for row in rows if row['split']==split]
            frame=ttk.Frame(tabs)
            tabs.add(frame,text=f'{title} {len(group)} 张')
            table=ttk.Treeview(frame,columns=('label','photo'),show='headings')
            table.heading('label',text='主分类')
            table.heading('photo',text='图片文件')
            table.column('label',width=120,stretch=False)
            scrollbar=ttk.Scrollbar(frame,orient='vertical',command=table.yview)
            table.configure(yscrollcommand=scrollbar.set)
            scrollbar.pack(side='right',fill='y')
            table.pack(side='left',fill='both',expand=True)
            for row in group:
                table.insert('','end',values=(row['label'],row['path']))

    def choose_team_base(self):
        path=self.checkpoint()
        if path:
            self.team_base=Path(path)
            for widget in (self.base_label,self.predict_base):
                widget.config(text=f'基线 · {self.team_base.name}')

    def team_predict(self):
        if not self.available():return
        out=filedialog.asksaveasfilename(parent=self.window,initialdir=self.manifest.parent,
                                       title='另存预测清单',defaultextension='.csv',initialfile='团队预测.csv')
        if out:
            args=[self.home/'team_learning.py','predict',self.manifest,out]
            if self.team_base:args.extend(['--baseline',self.team_base])
            self.launch(args,lambda:self.open_result(out))

    def team_train(self):
        if not self.available():return
        if self.team_plan is None or self.planned_sources!=self.team_sources():
            messagebox.showinfo('先检查数据','请先检查所选批次并确认划分。',parent=self.window);return
        method,reason=self.method.get().strip(),self.reason.get().strip()
        if not method or not reason:
            messagebox.showinfo('填写训练记录','写一句这次要改什么，以及为什么改。',parent=self.window);return
        author=self.author.get().strip()
        if not author:
            messagebox.showinfo('成员昵称','请填写队友能认出的昵称。',parent=self.window)
            return
        (self.home/'private/member.txt').write_text(author,encoding='utf8')
        root=self.home.parent/'训练迭代/团队训练'
        run=root/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        args=[self.home/'team_learning.py','train',self.team_plan,run,
              '--prepared','--method',method,'--reason',reason,'--author',author]
        if self.team_base:args.extend(['--baseline',self.team_base])
        def finished():
            self.show('团队看板')
            self.refresh_board(run)
        self.launch(args,finished)

    def team_report(self):
        run=self.team_run
        if run is not None:
            for report in (run/'训练报告.html',run/'训练报告.md'):
                if report.is_file():
                    os.startfile(report)
                    break

    def team_package(self):
        if not self.available():return
        run=self.team_run
        if run is None:return
        out=filedialog.asksaveasfilename(parent=self.window,initialdir=run,
                                       title='保存模型包',defaultextension='.zip',
                                       initialfile=f'KeepOrClear-{run.name}.zip')
        if out:self.launch([self.home/'team_learning.py','package',run,out])

    def append(self,text):
        self.log.config(state='normal');self.log.insert('end',text+'\n');self.log.see('end');self.log.config(state='disabled')

    def available(self):
        if self.busy:messagebox.showinfo('任务进行中','请等待当前任务结束或先停止。',parent=self.window);return False
        return True

    def check(self):
        try:
            for widget in (self.source,self.train_source):
                widget.config(text=str(self.manifest))
            result=audit(read_manifest(self.manifest),pilot=self.pilot.get())
            info=format_audit(result)
            self.audit_text.config(state='normal')
            self.audit_text.delete('1.0','end')
            issues=result['errors'] or result['warnings'] or ['可以继续划分或训练']
            self.audit_text.insert('end',f"共 {result['total']} 张    ·    训练 {result['splits'].get('train',0)}    验证 {result['splits'].get('val',0)}    测试 {result['splits'].get('test',0)}\n\n"+'\n'.join(issues[:3])+'\n\n完整检查结果见「运行日志」。')
            self.audit_text.config(state='disabled')
            self.append(info)
        except Exception as exc:messagebox.showerror('检查失败',str(exc),parent=self.window)

    def split(self):
        if not self.available():return
        out=filedialog.asksaveasfilename(parent=self.window,defaultextension='.csv',initialfile='split.csv',title='另存分组划分，不覆盖原标注')
        if not out:return
        try:
            report=audit(read_manifest(self.manifest),pilot=self.pilot.get())
            if report['errors']:raise ValueError('请先解决数据检查中的问题')
            split_manifest(self.manifest,out,42,self.pilot.get());self.manifest=Path(out)
            self.append('已生成分组划分：'+out);self.check();self.show(self.local_train)
        except Exception as exc:messagebox.showerror('未能划分',str(exc),parent=self.window)

    def launch(self,args,on_success=None):
        if not self.available():return
        env=os.environ.copy();env['PYTHONUTF8']='1';env['PYTHONUNBUFFERED']='1'
        logs=self.home/'private/jobs';logs.mkdir(parents=True,exist_ok=True)
        logpath=logs/(datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.log')
        try:
            self.process=subprocess.Popen([sys.executable,*map(str,args)],cwd=self.home,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except Exception as exc:messagebox.showerror('任务无法启动',str(exc),parent=self.window);return
        self.stop_button.config(state='normal')
        self.busy=True;self.pending=on_success;self.status.config(text='任务运行中；窗口保持响应。');self.append('任务日志：'+str(logpath))
        process=self.process
        def worker():
            try:
                with logpath.open('w',encoding='utf-8') as stream,process.stdout:
                    for line in process.stdout:
                        stream.write(line);stream.flush();self.events.put(('line',line.rstrip()))
                self.events.put(('done',process.wait()))
            except Exception as exc:self.events.put(('failure',str(exc)))
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        monitor=getattr(self,'monitor',None)
        changed=False
        try:
            for _ in range(100):
                kind,value=self.events.get_nowait()
                if kind=='github-login':
                    self.apply_login(value)
                    continue
                if kind=='line':
                    if monitor and monitor.active:
                        changed=True
                        if value.startswith('@progress '):
                            monitor.event(json.loads(value[10:]))
                            continue
                        monitor.line(value)
                    try:
                        record=json.loads(value)
                        if 'epoch' in record:value=f"第 {record['epoch']} 轮：训练损失 {record['train_loss']:.4f}，验证准确率 {record['val']['accuracy']:.3f}，宏F1 {record['val']['macro_f1']:.3f}"
                    except (ValueError,KeyError,TypeError):pass
                    self.append(value)
                    if value.startswith(('已处理','第 ')):
                        self.status.config(text=value[:65])
                else:
                    self.stop_button.config(state='disabled')
                    self.busy=False;callback=self.pending;self.pending=None
                    success=kind=='done' and value==0
                    self.status.config(text='任务完成' if success else '任务未完成，请查看日志；中断目录不会当作完整实验')
                    if success and callback:
                        try:callback()
                        except Exception as exc:
                            self.append(str(exc))
                            self.status.config(text='读取结果失败，请查看运行日志')
                    if monitor and monitor.active:
                        if kind=='failure':monitor.append(value)
                        monitor.finish()
                        self.show('训练进度')
                    elif not success:self.show('运行日志')
                    if kind=='failure':self.append(value)
        except queue.Empty:pass
        if changed and monitor.active:monitor.draw()
        if self.host.winfo_exists():self.timer=self.host.after(65 if monitor and monitor.active else 100,self.poll)

    def train(self):
        if not self.available():return
        try:
            rows=read_manifest(self.manifest);result=audit(rows,pilot=self.pilot.get())
            if result['errors']:raise ValueError('数据检查未通过，请先修正')
            if not all(result['splits'].get(s) for s in ['train','val','test']):raise ValueError('请先生成训练/验证/测试划分')
            if result['synthetic'] and not self.demo.get():raise ValueError('含合成图片；仅可勾选合成测试运行，不得作为课程实验')
            if result['ai_pending'] and not self.pilot.get():raise ValueError('含未复核AI初标，请勾选AI初标流程试跑或先人工复核')
            epochs=int(self.epochs.get());batch=int(self.batch.get())
            if epochs<1 or batch<1:raise ValueError('轮数和批量必须为正整数')
        except Exception as exc:messagebox.showerror('暂不能训练',str(exc),parent=self.window);return
        base=self.home/'private/runs'/datetime.now().strftime('%Y%m%d_%H%M%S_%f');base.mkdir(parents=True)
        snapshot=base/'dataset.csv';save_manifest(snapshot,rows)
        (base/'purpose.json').write_text(json.dumps({'synthetic_demo':self.demo.get(),'ai_pilot':self.pilot.get(),'source_manifest':str(self.manifest)},ensure_ascii=False,indent=2),encoding='utf-8')
        args=[self.home/'train.py','train',snapshot,base/'model','--model',self.model.get(),'--epochs',epochs,'--batch',batch]
        if self.model.get()=='resnet18' and self.pretrained.get():args+=['--pretrained']
        if self.pilot.get():args+=['--pilot']
        self.launch(args,lambda:self.last_run.config(text='最佳权重已保存到 '+str(base/'model/best.pt')))

    def checkpoint(self):return filedialog.askopenfilename(parent=self.window,title='选择自己训练的可信权重',filetypes=[('PyTorch权重','*.pt')])

    def predict(self):
        if not self.available():return
        ck=self.checkpoint()
        if not ck:return
        out=filedialog.asksaveasfilename(parent=self.window,title='另存预测清单（不改人工标签）',defaultextension='.csv',initialfile='predicted.csv')
        if not out:return
        self.launch([self.home/'train.py','predict',self.manifest,out,'--checkpoint',ck,'--views',self.views.get()],lambda:self.open_result(out))

    def predict_tags(self):
        if not self.available():return
        out=filedialog.asksaveasfilename(parent=self.window,title='另存标签预测清单',
                                       defaultextension='.csv',initialfile='tag-predicted.csv')
        if not out:return
        def ready():
            self.append('标签预测已保存：'+out)
            self.tag_result_button.configure(state='normal',command=lambda:self.open_result(out))
        self.launch([self.home/'predict_tags.py',self.manifest,out,'--views','tiles'],ready)

    def evaluate(self,subset):
        if not self.available():return
        if subset=='test' and not messagebox.askokcancel('最终测试','请先用验证集确定模型和长图方案。测试结果不应用来反复调参，继续？',parent=self.window):return
        ck=self.checkpoint()
        if not ck:return
        out=filedialog.asksaveasfilename(parent=self.window,title='保存评价结果',defaultextension='.json',initialfile=subset+'.json')
        if out:self.launch([self.home/'train.py','evaluate',self.manifest,out,'--checkpoint',ck,'--subset',subset,'--views',self.views.get()]+(['--pilot'] if self.pilot.get() else []))

    def report(self):
        if not self.available():return
        history=filedialog.askopenfilename(parent=self.window,title='选择训练history.json',filetypes=[('JSON','*.json')])
        if not history:return
        evaluation=filedialog.askopenfilename(parent=self.window,title='选择评价结果JSON',filetypes=[('JSON','*.json')])
        if not evaluation:return
        base=filedialog.askdirectory(parent=self.window,title='选择报告保存的父目录')
        if not base:return
        out=Path(base)/('report_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
        args=[self.home/'report.py',history,evaluation,out]+(['--synthetic'] if self.demo.get() else [])
        self.launch(args,lambda:self.append('报告已保存：'+str(out/'index.html')))

    def stop(self):
        if self.busy and self.process:
            if getattr(self,'monitor',None) and self.monitor.active:
                self.monitor.stopping=True
                self.monitor.append('已请求停止训练')
            self.pending=None;self.process.terminate();self.append('已请求停止；请保留日志，未完成的目录不可当作完整实验。')

    def close(self):
        if self.busy:
            messagebox.showinfo('任务进行中','请先停止任务或等待结束，再关闭此窗口。',parent=self.window);return
        self.host.after_cancel(self.timer)
        self.timer=None
        if self.embedded:self.host.destroy()
        else:self.window.destroy()
