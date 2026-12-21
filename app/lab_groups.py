"""Local groups reference the original dataset folders, never the photos."""
from collections import Counter
from datetime import datetime
import unicodedata
from lab_engine import read,write
from lab_reference import ROLES,library_rows

def normalized(name):
    return unicodedata.normalize('NFKC',name.strip()).casefold()

def index(private):
    rows=sorted(library_rows(private),key=lambda item:item['date'],reverse=True)
    root=private/'references'
    choices={role:{} for role in ROLES}
    lookup={}
    batches={}
    roles={title:k for k,title in ROLES.items()}
    for item in rows:
        role=roles.get(item['role'])
        if not role:continue
        path=item['path']
        relative=path.relative_to(root).as_posix()
        if path.parent.parent==root and not (path.parent/'dissolved').exists():
            batches.setdefault(path.parent,{})[role]=relative
        if item['removed']:continue
        lookup[relative]=item
        label=f"{item['name']} · {item['count']} 张 · {item['date']:%m%d %H:%M:%S}"
        options=choices[role]
        if label in options:label+=f" · {item['date']:%f}"
        options[label]=path
    groups=[]
    def add(folder,name,date,refs,origin):
        if (folder/'dissolved').exists():return
        children={}
        for role,title in ROLES.items():
            child=lookup.get(refs.get(role))
            if child and child['role']==title:children[role]=child
        if not children:return
        summary='    '.join(f"{title} {children[k]['count']} 张" if k in children else title+' 未选'
                            for k,title in ROLES.items())
        groups.append(dict(path=folder,name=name,date=date,role='组合',origin=origin,children=children,
                           count=sum(c['count'] for c in children.values()),detail=summary,removed=False))
    for folder,refs in batches.items():
        first=next((lookup[k] for k in refs.values() if k in lookup),None)
        if not first:continue
        meta=folder/'collection.json'
        if meta.is_file():
            try:
                info=read(meta)
                add(folder,info['name'],first['date'],refs,info.get('origin','CSV 导入'))
            except (OSError,ValueError,KeyError,TypeError):continue
        else:add(folder,first['name'],first['date'],refs,'按比例创建')
    for file in (private/'groups').glob('*/group.json'):
        try:
            data=read(file)
            add(file.parent,data['name'],datetime.strptime(file.parent.name,'%Y%m%d-%H%M%S-%f'),data['refs'],'手动组合')
        except (ValueError,OSError,KeyError,TypeError,AttributeError):continue
    groups.sort(key=lambda g:g['date'],reverse=True)
    counts=Counter(normalized(g['name']) for g in groups)
    labels=set()
    for g in groups:
        label=g['name']
        if counts[normalized(label)]>1:label+=f" · {g['date']:%m%d %H:%M:%S}"
        if label in labels:label+=f" · {g['date']:%f}"
        labels.add(label)
        g['label']=label
    return rows,groups,choices

def available_name(private,name,parent):
    from tkinter import messagebox
    rows,groups,_=index(private)
    if any(normalized(name)==normalized(item['name']) for item in rows+groups if not item['removed']):
        messagebox.showwarning('名称重复',f'「{name}」已存在。请换一个名称，已有数据不会被覆盖。',parent=parent)
        return False
    return True

def create_group(private,name,paths,parent):
    if not name or len(name)>24 or not name.isprintable():raise ValueError('请填写 1 至 24 个字符的组合名称')
    if not available_name(private,name,parent):return None
    if not paths:raise ValueError('请至少选择一份数据集。')
    _,_,choices=index(private)
    refs={}
    for role,path in paths.items():
        if path not in choices[role].values():raise ValueError('数据集已变化，请重新选择。')
        refs[role]=path.relative_to(private/'references').as_posix()
    folder=private/'groups'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    folder.mkdir(parents=True,exist_ok=False)
    write(folder/'group.json',dict(name=name,refs=refs))
    return folder

def editor(parent,lab,done):
    import tkinter as tk
    from tkinter import messagebox,ttk
    from lab_reference import row,dropdown,actions
    _,_,choices=index(lab.private)
    w=tk.Toplevel(parent)
    w.transient(parent)
    w.title('新建组合')
    w.configure(bg='white',padx=18,pady=16)
    tk.Label(w,text='新建组合',bg='white',fg='#0f172a',font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w')
    tk.Label(w,text='至少选择一项。清单可重复使用，空缺项可在模型训练页补齐。',bg='white',fg='#526274').pack(anchor='w',pady=(4,10))
    name=ttk.Entry(row(w,'组合名称'))
    name.pack(fill='x',expand=True)
    boxes={k:dropdown(row(w,title),['暂不选择',*choices[k]]) for k,title in ROLES.items()}
    def close():
        w.destroy()
        parent.grab_set()
    def save():
        paths={k:choices[k][b.get()] for k,b in boxes.items() if b.current()>0}
        try:folder=create_group(lab.private,name.get().strip(),paths,w)
        except (ValueError,OSError) as exc:return messagebox.showerror('无法创建组合',str(exc),parent=w)
        if folder:
            close()
            done(folder)
    bar=actions(w,'创建组合',save)
    bar.winfo_children()[1].configure(command=close)
    w.protocol('WM_DELETE_WINDOW',close)
    w.bind('<Escape>',lambda e:close())
    w.grab_set()
    name.focus_set()
