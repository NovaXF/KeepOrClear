"""Local evaluation snapshots, separate from trainable plans."""
from collections import Counter
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
from album import check_photo_path, annotation_category, display_category, save_manifest, read_manifest
from lab_engine import read, write, sha

RESERVED = ('十三分类标准集', '易混淆图片集', '陌生用户测试集')


def import_source(path):
    check_photo_path(str(path))
    return dict(path=str(path), sha256=sha(path))


def catalog(private):
    result = {}
    for file in sorted((private/'references').glob('*/计划.json')):
        try:
            info = read(file)
            if info['kind'] == 'reference' and not (file.parent/'removed').exists():
                title = f"对照集 · {info['name']} · {info['count']} 张 · {file.parent.name}"
                result[title] = file.parent
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def create(folder, name, rows):
    from lab_dataset import status
    from PIL import Image
    name = name.strip()
    if not name or len(name)>24 or not name.isprintable():
        raise ValueError('请输入 1 至 24 个可显示字符')
    unique = {}
    for row in rows:
        if status(row) != '已确认':
            raise ValueError('对照集只接受已确认且有效的图片，请检查标注')
        h = row['sha256']
        if h in unique:
            if annotation_category(unique[h]['label']) != annotation_category(row['label']):
                raise ValueError('同图标签冲突，请先统一标注')
            continue
        if sha(row['path']) != h:
            raise ValueError('原图已变化，请刷新标注')
        with Image.open(row['path']) as image:
            image.verify()
        unique[h] = dict(row, split='test')
    if not unique:
        raise ValueError('请先选择已确认图片')
    counts = Counter(display_category(r['label']) for r in unique.values())
    folder.mkdir(parents=True, exist_ok=False)
    snap = folder/'本轮数据划分.csv'
    save_manifest(snap, list(unique.values()))
    write(folder/'计划.json', dict(kind='reference', name=name, count=len(unique),
          categories=counts, snapshot_sha256=sha(snap)))


def exclusion(path):
    from team_learning import signatures
    folder = Path(path)
    info = read(folder/'计划.json')
    snap = folder/'本轮数据划分.csv'
    if (info.get('kind') != 'reference' or (folder/'removed').exists()
            or sha(snap) != info['snapshot_sha256']):
        raise ValueError('对照集已变化，请重新选择')
    rows = read_manifest(snap)
    if not rows or any(sha(r['path']) != r['sha256'] for r in rows):
        raise ValueError('对照集原图已变化，请重新建立')
    return dict(hashes=[r['sha256'] for r in rows],
                fingerprints=[signatures({'row':r}) for r in rows]), info


def manage(picker):
    lab = picker.lab
    if not lab.available():
        return
    w = tk.Toplevel(picker.page)
    w.title('对照集管理')
    w.transient(lab.window)
    frame = ttk.Frame(w, padding=18)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text='我的对照集', font=('Microsoft YaHei UI',12,'bold')).pack(anchor='w')
    ttk.Label(frame, text='仅在本机保存清单，请保留原图。复测时可单独选择，结果不代表独立盲测。').pack(anchor='w',pady=6)
    items = catalog(lab.private)
    box = tk.Listbox(frame, width=76, height=5, exportselection=False)
    box.pack(fill='x')
    detail = ttk.Label(frame, wraplength=530, justify='left')
    detail.pack(anchor='w',pady=8)
    def selected():
        return items.get(box.get(box.curselection()[0])) if box.curselection() else None
    def show(event=None):
        folder = selected()
        if not folder:
            detail.config(text='暂无对照集，可从当前选图创建，或导入本软件的标注 CSV。')
            return
        counts = read(folder/'计划.json')['categories']
        detail.config(text='    '.join(f'{k} {v} 张' for k,v in counts.items()))
    box.bind('<<ListboxSelect>>', show)
    def add(import_csv=False):
        source = None
        if import_csv:
            source = filedialog.askopenfilename(parent=w, filetypes=[('标注清单','*.csv')])
            if not source:return
        elif picker.saved or not picker.selected:
            return messagebox.showinfo('创建对照集','请先在自定义选图中勾选已确认图片。',parent=w)
        name = simpledialog.askstring('创建对照集','名称（最多 24 字）',parent=w)
        if not name:return
        uid = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        request = lab.private/'selections'/(uid+'.json')
        folder = lab.private/'references'/uid
        try:
            sources = [import_source(source)] if source else picker.selection_sources()
            write(request, dict(create_reference=True,name=name,sources=sources))
        except (OSError,ValueError) as exc:
            return messagebox.showerror('无法创建',str(exc),parent=w)
        w.destroy()
        def done():
            lab.reload()
            lab.notice('对照集已建立。若要在划分时排除重合图片，请在对照集管理中选择。')
        lab.launch([lab.home/'lab_dataset.py',request,folder],done)
    def remove():
        folder = selected()
        if folder and messagebox.askyesno('移除对照集','从列表移除所选对照集？原图和历史结果会保留。',parent=w):
            (folder/'removed').touch()
            if picker.reference == folder:picker.set_reference(None)
            w.destroy()
            lab.reload()
    bar = ttk.Frame(frame)
    bar.pack(fill='x')
    for title,cmd in [('从当前选图创建',add),('导入标注 CSV',lambda:add(True)),('移除所选',remove)]:
        ttk.Button(bar,text=title,command=cmd).pack(side='left',padx=3)
    ttk.Separator(frame).pack(fill='x',pady=14)
    ttk.Label(frame,text='划分时排除相同和高度相似的图片（仅影响新方案）').pack(anchor='w')
    pick = ttk.Combobox(frame,state='readonly',values=['不排除',*items],width=70)
    pick.current(next((i for i,p in enumerate(items.values(),1) if p==picker.reference),0))
    pick.pack(fill='x',pady=6)
    def apply():
        picker.set_reference(items.get(pick.get()))
        w.destroy()
    ttk.Label(frame,text='待建立  ·  '+'  /  '.join(RESERVED),foreground='#64748b').pack(anchor='w',pady=10)
    ttk.Button(frame,text='应用',command=apply).pack(anchor='e')
    for title in items:box.insert('end',title)
    if items:box.selection_set(0)
    show()
    w.grab_set()
