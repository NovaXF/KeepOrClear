from pathlib import Path
import re
import tkinter as tk
from tkinter import ttk, messagebox
from lab_engine import read, sha
from lab_store import record_key, scan

BIN = 'removed/experiments'


def local_keys(lab, digest):
    return [key for key, (run, path) in lab.runs.items()
            if path.parent.parent == lab.private/'train' and run['candidate_sha256'] == digest]


def check_folder(private, folder, key, restoring):
    source, target = (BIN, 'train') if restoring else ('train', BIN)
    if folder.parent != private/source or not re.fullmatch(r'[0-9]{8}-[0-9]{6}-[0-9]{6}', folder.name):
        raise ValueError('仅支持本机训练目录')
    dest = private/target/folder.name
    for path in (folder, dest):
        if path.resolve() != private.resolve()/path.relative_to(private):
            raise ValueError('目录指向其他位置，已取消')
    if dest.exists() or dest.is_symlink():
        raise ValueError('目标目录已存在，无法覆盖')
    if any(not f.is_file() or f.is_symlink() for f in folder.iterdir()):
        raise ValueError('训练目录包含其他目录或链接，已取消')
    if record_key(folder/'run.json') != key:
        raise ValueError('训练记录已变化，请刷新')
    run = read(folder/'run.json')
    name = read(folder/'local.json')['file']
    weight = folder/name
    if weight.parent != folder or weight.suffix != '.pt' or weight.name != name:
        raise ValueError('权重文件名异常')
    if any(f.name not in ('run.json','local.json',name) for f in folder.iterdir()):
        raise ValueError('该目录包含额外文件，请先移出额外文件')
    if weight.exists() and sha(weight) != run['candidate_sha256']:
        raise ValueError('权重文件已变化，请先核对')
    return dest, run, weight.exists()


def move(lab, folder, key, restoring=False):
    if lab.busy or lab.weight_library.busy:
        raise ValueError('任务结束后再操作')
    dest, run, present = check_folder(lab.private, folder, key, restoring)
    if not restoring:
        h = run['candidate_sha256']
        if h in lab.weight_library.stars:
            raise ValueError('请先取消收藏，再删除实验')
        runs = scan(lab.home)[0]
        if any(r['baseline_sha256']==h and k!=key for k,(r,p) in runs.items()):
            raise ValueError('其他训练记录依赖这个模型，请先处理子模型')
    dest.parent.mkdir(parents=True, exist_ok=True)
    folder.rename(dest)
    return present


ERRORS = (OSError, ValueError, KeyError, TypeError, RuntimeError)


def delete(lab, key):
    if key not in lab.runs:
        return lab.notice('请重新选择本机训练记录')
    folder = lab.runs[key][1].parent
    try:
        _, run, present = check_folder(lab.private, folder, key, False)
        what = '训练记录、指标和本次权重' if present else '训练记录和指标（本次权重已移除）'
        msg = (f"{run['config']['method']}   ·   {run['author']}\n{folder.name}\n\n"
               f"将{what}移入实验回收站，可恢复。\n"
               "保留数据集、独立复测、其他副本和团队文件。已共享的记录仍会显示。")
        if not messagebox.askyesno('删除整个实验？',msg,icon='warning',default='no',parent=lab.window):
            return
        move(lab, folder, key)
    except ERRORS as exc:
        return messagebox.showerror('未删除实验',str(exc),parent=lab.window)
    lab.reload()
    lab.notice('本机实验已回收，团队记录仍保留' if key in lab.runs else '已移入实验回收站，可在「记录操作」中恢复')


def restore_dialog(lab):
    rows = {}
    for path in sorted((lab.private/BIN).glob('*/run.json'),reverse=True):
        try:
            key = record_key(path)
            run = read(path)
            title = f"{run['config']['method']}   ·   {run['author']}   ·   {path.parent.name}"
            rows[title] = (path.parent,key)
        except ERRORS:
            continue
    if not rows:
        return messagebox.showinfo('实验回收站','暂无可恢复的本机实验。',parent=lab.window)
    w = tk.Toplevel(lab.window,bg='white',padx=18,pady=16)
    w.title('实验回收站')
    w.transient(lab.window)
    w.grab_set()
    tk.Label(w,text='选择要恢复的本机实验',bg='white').pack(anchor='w')
    box = ttk.Combobox(w,values=list(rows),state='readonly',width=62)
    box.current(0)
    box.pack(fill='x',pady=12)
    def restore():
        folder,key = rows[box.get()]
        try:
            present = move(lab,folder,key,True)
        except ERRORS as exc:
            return messagebox.showerror('无法恢复',str(exc),parent=w)
        w.destroy()
        lab.checked.add(key)
        lab.reload(key)
        lab.notice('已恢复训练记录和权重' if present else '已恢复训练记录，先前单独移除的权重仍在原回收目录')
    ttk.Button(w,text='恢复实验',command=restore,style='Primary.TButton').pack(side='right')
    ttk.Button(w,text='取消',command=w.destroy).pack(side='right',padx=8)
