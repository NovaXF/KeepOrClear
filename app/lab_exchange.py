"""Context actions for the local dataset library."""
from datetime import datetime
from pathlib import Path
import re,tkinter as tk,zipfile
from tkinter import filedialog,messagebox,ttk,simpledialog
from lab_engine import read,write
from lab_groups import available_name
from lab_reference import ROLES,row,dropdown,actions
from lab_portable import inspect_zip

def launch(picker,parent,job):
    lab=picker.lab
    if not lab.available():return
    uid=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    req=lab.private/'selections'/(uid+'.json')
    job.update(private=str(lab.private),uid=uid)
    try:write(req,job)
    except OSError as exc:return messagebox.showerror('无法准备任务',str(exc),parent=parent)
    parent.destroy()
    def done():
        report=read(req.with_suffix('.result.json'))
        if job['action']=='export':
            lab.notice(f"已打包 {report['count']} 张原图 · {job['target']}")
            return
        lab.reload()
        msg=f"「{job['name']}」 · {report['count']} 张"
        if 'duplicates' in report:msg+=f" · 去重 {report['duplicates']} 张"
        if report.get('overlap'):
            msg+=f" · {report['overlap']} 张曾用于本机训练或验证"
        if report.get('conflicts'):
            messagebox.showinfo('有标签冲突，已转为复核批次',msg+'。其中 '+str(report['conflicts'])+' 张分类不一致，已标为有争议。请复核后再保存为数据集。',parent=lab.window)
        if report.get('draft') or job.get('edit'):
            open_batch(lab,Path(report.get('batch',report['path']))/'manifest.csv')
        lab.notice(msg)
    lab.launch([lab.home/'lab_portable.py',req],done)

def open_batch(lab,path):
    if hasattr(lab,'open_batch'):lab.open_batch(path)
    else:messagebox.showinfo('已保存标注批次','请在图片标注中打开清单。\n'+str(path),parent=lab.window)

def panel(parent,title):
    w=tk.Toplevel(parent)
    w.title(title)
    w.transient(parent)
    w.configure(bg='white',padx=18,pady=16)
    tk.Label(w,text=title,bg='white',fg='#0f172a',font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w',pady=(0,8))
    def close():
        w.destroy()
        parent.grab_set()
    w.protocol('WM_DELETE_WINDOW',close)
    w.bind('<Escape>',lambda e:close())
    w.grab_set()
    return w,close

def reopen(picker,parent):
    lab=picker.lab
    batch={}
    for p in sorted((lab.private/'annotation-batches').glob('*/batch.json'),reverse=True):
        if (p.parent/'manifest.csv').exists():
            batch[read(p)['name']+' · '+p.parent.name]=p.parent/'manifest.csv'
    if not batch:return
    w,close=panel(parent,'打开标注批次')
    box=dropdown(row(w,'选择批次'),batch)
    def use():
        path=batch[box.get()]
        parent.destroy()
        open_batch(lab,path)
    actions(w,'打开标注',use).winfo_children()[1].config(command=close)

def import_zip(picker,parent,path):
    lab=picker.lab
    try:info=inspect_zip(path)
    except (OSError,ValueError,zipfile.BadZipFile,RuntimeError,KeyError,TypeError) as exc:
        return messagebox.showerror('无法打开数据包',str(exc),parent=parent)
    w,close=panel(parent,'导入 ZIP 数据包')
    summary='    '.join(f'{title} {info["counts"][key]} 张' for key,title in ROLES.items() if key in info['counts'])
    tk.Label(w,text='打包成员  '+info['member']+'\n'+summary,bg='white',fg='#526274',justify='left',wraplength=450).pack(anchor='w',pady=(2,8))
    name=ttk.Entry(row(w,'组合名称' if info['group'] else '数据集名称'),width=37)
    name.insert(0,info['name'][:24])
    name.pack(side='left',expand=True,fill='x')
    edit=tk.BooleanVar(master=w)
    ttk.Checkbutton(w,text='同时创建可编辑的标注批次并打开',variable=edit).pack(anchor='w',pady=6)
    def submit():
        value=name.get().strip()
        if not value or len(value)>24 or not value.isprintable():
            return messagebox.showinfo('名称无效','请填写 1 至 24 个字符。',parent=w)
        if not available_name(lab.private,value,w):return
        launch(picker,parent,dict(action='import',source=str(path),name=value,preview=info,edit=edit.get()))
    actions(w,'导入本机',submit).winfo_children()[1].config(command=close)

def exchange(picker,parent,action,items):
    if not items:return
    lab=picker.lab
    if not lab.available() or not lab.ensure_member():return
    member=lab.author.get()
    first=items[0]
    paths=[]
    for item in items:
        children=item.get('children')
        paths.extend(str(c['path']) for c in children.values()) if children else paths.append(str(item['path']))
    job=dict(action=action,member=member,name=first['name'],items=paths,group='children' in first or first['role']=='训练方案')
    if action=='merge':
        if len(items)<2 or len({x['role'] for x in items})!=1 or first['role'] not in ROLES.values():return
        role=next(k for k,v in ROLES.items() if v==first['role'])
        name=simpledialog.askstring('合并'+first['role'],f'合并 {len(items)} 份清单，按原图内容去重。标签冲突会转为复核批次。\n新数据集名称',parent=parent)
        if name is None:return
        name=name.strip()
        if not name or len(name)>24 or not name.isprintable():return messagebox.showinfo('名称无效','请填写 1 至 24 个字符。',parent=parent)
        if not available_name(lab.private,name,parent):return
        job.update(name=name,role=role)
    elif action=='export':
        if not messagebox.askyesno('导出含原图的数据包',f"「{first['name']}」共 {first['count']} 条记录。\n包含原始照片及其元数据、标注和来源成员。旧本地图片未记名时以 {member} 为提供者。请确认照片适合共享。\n文件只保存在本机，不会上传。",parent=parent):return
        default=lab.home/'private'/'exports'
        default.mkdir(exist_ok=True,parents=True)
        name=re.sub(r'[^一-鿿a-zA-Z0-9_.-]','_',first.get('label',first['name']))[:42]
        out=filedialog.asksaveasfilename(parent=parent,title='保存原图数据包',initialdir=str(default),initialfile='KeepOrClear-'+name+'.zip',defaultextension='.zip',filetypes=[('ZIP 数据包','*.zip')],confirmoverwrite=False)
        if not out:return
        if Path(out).exists():return messagebox.showinfo('文件已存在','请使用新文件名，原文件不会被覆盖。',parent=parent)
        job['target']=out
    launch(picker,parent,job)
