"""Read-only history. Numbered training experiments and project changes are independent."""
from pathlib import Path
import re
import tkinter as tk
from tkinter import ttk

ARCHIVE=Path(__file__).resolve().parents[1]/'训练迭代'
TRACKS=(('模型训练','T'),('方案变更','S'))

def reports_for(archive,title,prefix):
    paths=[p for p in (archive/title).glob(prefix+'*.md') if re.fullmatch(prefix+r'\d+',p.stem)]
    paths.sort(key=lambda p:int(p.stem[1:]),reverse=True)
    if prefix=='T':
        for p in sorted((archive/'团队训练').glob('*/训练报告.md'),reverse=True):
            if (p.parent/'候选模型.pt').is_file() and (p.parent/'对比结果.json').is_file():
                paths.append(p)
    return paths

def show_history(root):
    window=tk.Toplevel(root)
    window.title('训练与方案记录')
    window.geometry('990x690')
    window.minsize(740,450)
    top=ttk.Frame(window,padding=(14,10))
    top.pack(fill='x')
    book=ttk.Notebook(window)
    book.pack(fill='both',expand=True,padx=12,pady=(0,12))

    def page(parent,files):
        bar=ttk.Frame(parent,padding=8)
        bar.pack(fill='x')
        def caption(p):
            if p.name=='训练报告.md':return '团队训练 · '+p.parent.name
            try:return p.read_text('utf-8-sig').splitlines()[0].lstrip('# ')
            except (OSError,UnicodeError,IndexError):return p.stem
        choice=ttk.Combobox(bar,state='readonly',values=[caption(p) for p in files])
        choice.pack(side='left',fill='x',expand=True)
        back=ttk.Button(bar,text='返回本轮',command=lambda:select())
        back.pack(side='right',padx=6)
        doc=tk.Text(parent,wrap='word',font=('Microsoft YaHei UI',11),padx=22,pady=15,
                    spacing3=6,relief='flat',background='white',foreground='#182949')
        scroll=ttk.Scrollbar(parent,command=doc.yview)
        scroll.pack(side='right',fill='y')
        doc.configure(yscrollcommand=scroll.set)
        doc.pack(fill='both',expand=True)
        doc.tag_configure('heading',font=('Microsoft YaHei UI',14,'bold'),foreground='#4242b8',spacing1=8)
        doc.tag_configure('link',foreground='#4148cb',underline=True)
        def display(p,detail=False):
            back.configure(state='normal' if detail else 'disabled')
            doc.configure(state='normal')
            for tag in doc.tag_names():
                if tag.startswith('jump'):doc.tag_delete(tag)
            doc.delete('1.0','end')
            try:body=p.read_text('utf-8-sig') if p else '暂无记录。'
            except (OSError,UnicodeError) as exc:body=f'无法打开报告。{exc}'
            def addlink(label,target):
                tag='jump'+str(len(doc.tag_names()))
                doc.insert('end',label,('link',tag))
                doc.tag_bind(tag,'<Button-1>',lambda e:display(target,True))
                doc.tag_bind(tag,'<Enter>',lambda e:doc.configure(cursor='hand2'))
                doc.tag_bind(tag,'<Leave>',lambda e:doc.configure(cursor=''))
            for line in body.splitlines():
                if line.startswith('#'):
                    doc.insert('end',line.lstrip('# ')+'\n','heading')
                    continue
                pos=0
                for m in re.finditer(r'\[([^\]]+)\]\(<?([^<>\)]+\.md)>?\)',line):
                    if not p:continue
                    target=(p.parent/m[2]).resolve()
                    if not target.is_relative_to(ARCHIVE.resolve()):continue
                    doc.insert('end',line[pos:m.start()])
                    addlink(m[1],target)
                    pos=m.end()
                doc.insert('end',line[pos:]+'\n')
            doc.configure(state='disabled',cursor='')
            doc.yview_moveto(0)
        def select(event=None):
            display(files[choice.current()] if files else None)
        choice.bind('<<ComboboxSelected>>',select)
        if files:choice.current(0)
        select()
        return display

    pages=[]
    for title,prefix in TRACKS:
        files=reports_for(ARCHIVE,title,prefix)
        frame=ttk.Frame(book)
        book.add(frame,text=f'  {title}  ·  {len(files)}  ')
        pages.append(page(frame,files))
    def show_file(name):
        pages[book.index('current')](ARCHIVE/name,True)
    ttk.Label(top,text='训练看同批对照，方案看改动和影响').pack(side='left')
    for name in ('报告要求','现行分类','迭代总览'):
        ttk.Button(top,text=name,command=lambda n=name:show_file(n+'.md')).pack(side='right',padx=3)
    return window
