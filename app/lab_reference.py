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


def check_import(path):
    import csv
    check_photo_path(str(path))
    with path.open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            check_photo_path(row.get('path') or '')


ROLES={'train':'训练集','val':'验证集','test':'测试集'}

def catalog(private,role='test'):
    result = {}
    root=private/'references'
    for file in sorted([*root.glob('*/计划.json'),*root.glob('*/'+role+'/计划.json')],reverse=True):
        try:
            info = read(file)
            if info['kind'] == 'reference' and info.get('role','test')==role and not (file.parent/'removed').exists():
                title = f"{ROLES[role]} · {info['name']} · {info['count']} 张 · {file.parent.parent.name if file.parent.name in ROLES else file.parent.name}"
                result[title] = file.parent
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def create(folder, name, rows,role='test',origin='本地选图',existing=False):
    if role not in ROLES:raise ValueError('数据集用途无效')
    from lab_dataset import status
    from PIL import Image
    name = name.strip()
    if not name or len(name)>24 or not name.isprintable():
        raise ValueError('请输入 1 至 24 个可显示字符')
    unique = {}
    for row in rows:
        if status(row) != '已确认':
            raise ValueError('数据集只接受已确认且有效的图片，请检查标注')
        h = row['sha256']
        if h in unique:
            if annotation_category(unique[h]['label']) != annotation_category(row['label']):
                raise ValueError('同图标签冲突，请先统一标注')
            continue
        if sha(row['path']) != h:
            raise ValueError('原图已变化，请刷新标注')
        with Image.open(row['path']) as image:
            image.verify()
        unique[h] = dict(row, split=role)
    if not unique:
        raise ValueError('请先选择已确认图片')
    counts = Counter(display_category(r['label']) for r in unique.values())
    folder.mkdir(parents=True,exist_ok=existing)
    snap = folder/'本轮数据划分.csv'
    save_manifest(snap, list(unique.values()))
    write(folder/'计划.json', dict(kind='reference',role=role,origin=origin,name=name, count=len(unique),
          categories=counts, members=sorted({r.get('source_member') for r in unique.values() if r.get('source_member')}),snapshot_sha256=sha(snap)))


def exclusion(path,role='test'):
    from team_learning import signatures
    folder = Path(path)
    info = read(folder/'计划.json')
    snap = folder/'本轮数据划分.csv'
    if (folder/'removed').exists() or sha(snap)!=info['snapshot_sha256']:
        raise ValueError('数据集已变化，请重新选择')
    if info.get('kind')=='reference':
        if info.get('role','test')!=role:raise ValueError('数据集用途不匹配')
    else:
        info=dict(info,count=info['split_counts'][role])
    rows=[r for r in read_manifest(snap) if r['split']==role]
    from lab_dataset import status
    if any(status(r)!='已确认' for r in rows):raise ValueError('数据集包含未经确认的图片')
    if not rows or any(sha(r['path']) != r['sha256'] for r in rows):
        raise ValueError('数据集原图已变化，请重新建立')
    if len(rows)!=info['count'] or len({r['sha256'] for r in rows})!=len(rows):
        raise ValueError('数据集数量异常或含重复图片，请重新建立')
    return dict(rows=rows,hashes=[r['sha256'] for r in rows],
                fingerprints=[signatures({'row':r}) for r in rows]), info




def dialog(picker,title,subtitle):
    w=tk.Toplevel(picker.page)
    w.title(title)
    w.transient(picker.lab.window)
    w.configure(bg='white',padx=20,pady=18)
    w.resizable(False,False)
    tk.Label(w,text=title,bg='white',fg='#0f172a',font=('Microsoft YaHei UI',14,'bold')).pack(anchor='w')
    tk.Label(w,text=subtitle,bg='white',fg='#526274',wraplength=540,justify='left').pack(anchor='w',pady=(4,14))
    w.bind('<Escape>',lambda e:w.destroy())
    w.grab_set()
    return w

def row(w,title):
    bar=tk.Frame(w,bg='white')
    bar.pack(fill='x',pady=5)
    tk.Label(bar,text=title,bg='white',fg='#0f172a',width=10,anchor='w').pack(side='left')
    return bar

def dropdown(bar,values):
    box=ttk.Combobox(bar,state='readonly',values=list(values),width=52)
    box.pack(side='left',fill='x',expand=True)
    box.bind('<MouseWheel>',lambda e:'break')
    box.current(0)
    return box

def actions(w,title,command):
    from ui_layout import button
    bar=tk.Frame(w,bg='white')
    bar.pack(fill='x',pady=(16,0))
    button(bar,title,command,True).pack(side='right')
    button(bar,'取消',w.destroy).pack(side='right',padx=8)
    return bar

def compose(picker):
    if not picker.lab.available():return
    if not picker.selected:return picker.lab.notice('请先勾选已确认的图片')
    from lab_dataset import ratios
    try:
        parts=ratios([f.get().strip().rstrip('%％') for f in picker.ratio_fields])
        title=picker.batch_name.get().strip() or datetime.now().strftime('%m%d-%H%M%S')
        if len(title)>24 or not title.isprintable():raise ValueError('批次名称最多 24 个可显示字符')
        from lab_groups import available_name
        if not available_name(picker.lab.private,title,picker.page):return
        skip=picker.exclude.get()
        path=None if skip=='不额外排除' else catalog(picker.lab.private).get(skip)
        if skip!='不额外排除' and not path:raise ValueError('排除清单已移除，请重新选择。')
        spec=dict(sources=picker.selection_sources(),ratios=parts,exclude_reference=str(path) if path else None)
        picker.submit_plan(title,spec)
    except (OSError,ValueError,KeyError) as exc:picker.lab.notice(str(exc))

def save_set(picker,source=None,role=None):
    lab=picker.lab
    if not lab.available():return
    if not source and (picker.saved or not picker.selected):return lab.notice('请先勾选图片')
    if role is None:
        if picker.purpose.get() not in ROLES.values():return
        role=list(ROLES)[picker.purpose.current()]
    name=picker.name.get().strip()
    if source:
        name=simpledialog.askstring('导入'+ROLES[role],'数据集名称',parent=picker.page,initialvalue=Path(source).stem[:24])
        if name is None:return
        name=name.strip()
    if not name or len(name)>24:
        picker.name.focus_set()
        return lab.notice('请填写 1 至 24 个字符的数据集名称')
    from lab_groups import available_name
    if not available_name(lab.private,name,picker.page):return
    uid=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    request=lab.private/'selections'/(uid+'.json')
    folder=lab.private/'references'/uid
    try:
        if source:check_import(Path(source))
        sources=[import_source(source)] if source else picker.selection_sources()
        write(request,dict(create_reference=True,role=role,name=name,sources=sources,member=lab.author.get() if not source and hasattr(lab,'author') else ''))
    except (OSError,ValueError) as exc:return lab.notice(str(exc))
    revision=picker.revision
    def done():
        lab.reload()
        if not picker.saved and revision==picker.revision and not source and picker.name.get().strip()==name and picker.purpose.get()==ROLES[role]:
            picker.name.delete(0,'end')
            picker.bulk_select('clear')
            picker.name.focus_set()
        lab.notice(f"已保存{ROLES[role]}「{name}」 · {read(folder/'计划.json')['count']} 张，可在「模型训练」中选择")
        if picker.after_save!='开始训练' and role=='test':
            target=picker.after_save
            picker.after_save='开始训练'
            lab.snap_box.set(next(k for k,v in lab.plans.items() if v==folder))
            if target=='同批复测':lab.checked_test()
            else:lab.show(target)
    lab.launch([lab.home/'lab_dataset.py',request,folder],done)


def library_rows(private):
    root=private/'references'
    paths=[*(private.parent/'training-plans').glob('*/计划.json'),*root.glob('*/计划.json')]
    for role in ROLES:paths.extend(root.glob('*/'+role+'/计划.json'))
    for file in paths:
        folder=file.parent
        try:
            data=read(file)
            plan=folder.parent==private.parent/'training-plans'
            batch=not plan and folder.parent.parent==root
            uid=folder.parent.name if batch else folder.name
            origin=data.get('origin')
            if plan:
                counts=data['split_counts']
                role='训练方案'
                n=sum(counts[k] for k in ROLES)
                if not origin:
                    origin='本地组合' if data.get('evaluation') else '本地划分' if data.get('ratios') else '本地历史'
                detail='    '.join(f'{title} {counts[k]} 张' for k,title in ROLES.items())
            else:
                if data.get('kind')!='reference':continue
                role=ROLES[data.get('role','test')]
                n=data['count']
                detail='    '.join(f'{k} {v} 张' for k,v in data['categories'].items())
                if not origin and batch:origin='本地划分'
                if not origin:
                    request=private/'selections'/(uid+'.json')
                    if request.is_file():
                        sources=read(request).get('sources',[])
                        if sources:origin='CSV 导入' if any('indices' not in x for x in sources) else '本地选图'
            try:date=datetime.strptime(uid,'%Y%m%d-%H%M%S-%f')
            except ValueError:date=datetime.fromtimestamp(file.stat().st_mtime)
            if data.get('members'):detail='来源成员 '+ '、'.join(data['members'])+'    '+detail
            yield dict(path=folder,role=role,name=data.get('name') or '未命名方案',count=n,
                       date=date,origin=origin or '来源未知',detail=detail,removed=(folder/'removed').exists())
        except (ValueError,KeyError,TypeError,OSError,AttributeError):continue

def export_csv(folder,target,collection=None):
    import csv
    from album import FIELDS
    if target.suffix.lower()!='.csv':raise ValueError('请使用 .csv 文件名')
    rows=[]
    for path in (folder if isinstance(folder,list) else [folder]):
        snapshot=path/'本轮数据划分.csv'
        if (path/'removed').exists() or sha(snapshot)!=read(path/'计划.json')['snapshot_sha256']:
            raise ValueError('原清单已变化，无法导出。')
        meta=read(path/'计划.json')
        for record in read_manifest(snapshot):
            if collection is not None:record['collection_name']=collection
            record['dataset_name']=meta.get('name','')
            rows.append(record)
    # Re-resolve any relative photo paths before writing to another directory.
    with target.open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=[*FIELDS,'dataset_name','collection_name'],extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)

def library(picker):
    import re
    from lab_groups import index,editor
    from lab_exchange import exchange,import_zip,reopen
    lab=picker.lab
    if not lab.available():return
    w=dialog(picker,'数据集库','跨电脑共享请选择 ZIP（含原图）。按住 Ctrl 多选同用途清单可以合并。')
    w.resizable(True,True)
    w.minsize(720,410)
    top=tk.Frame(w,bg='white')
    top.pack(fill='x',pady=(0,10))
    filters=['全部','组合','训练方案',*ROLES.values(),'已删除']
    mode=ttk.Combobox(top,state='readonly',width=14,values=filters)
    mode.current(0)
    mode.pack(side='left')
    mode.bind('<MouseWheel>',lambda e:'break')
    total=tk.Label(top,bg='white',fg='#526274')
    total.pack(side='left',padx=8)
    role=ttk.Combobox(top,state='readonly',width=12,values=['自动识别','导入为组合',*ROLES.values()])
    role.current(0)
    role.bind('<MouseWheel>',lambda e:'break')
    def load():
        source=filedialog.askopenfilename(parent=w,filetypes=[('数据包和清单','*.zip *.csv'),('原图数据包','*.zip'),('标注清单','*.csv')])
        if source and Path(source).suffix.lower()=='.zip':
            return import_zip(picker,w,Path(source))
        if source:
            if role.current()>=2:
                key=list(ROLES)[role.current()-2]
                try:
                    check_import(Path(source))
                    if contains_group(Path(source)) and not messagebox.askyesno('将合并为一份数据集',
                            '这份 CSV 含组合信息。继续将全部图片导入为'+ROLES[key]+'，原划分不会保留。要保留划分，请取消后选「自动识别」。',parent=w):return
                except (OSError,ValueError) as exc:return messagebox.showerror('无法读取 CSV',str(exc),parent=w)
                w.destroy()
                save_set(picker,source,key)
                return
            try:
                csv_preview(picker,w,Path(source),role.current()==1)
            except (OSError,ValueError,KeyError) as exc:
                messagebox.showerror('无法导入 CSV',str(exc),parent=w)
    ttk.Button(top,text='导入 ZIP / CSV',command=load).pack(side='right')
    role.pack(side='right',padx=6)
    tk.Label(top,text='CSV 用途',bg='white',fg='#526274').pack(side='right')
    bar=tk.Frame(w,bg='white')
    bar.pack(side='bottom',fill='x',pady=(10,0))
    info=tk.Label(w,bg='#f3f6fa',fg='#32455f',anchor='w',justify='left',padx=10,pady=8,wraplength=660)
    info.pack(side='bottom',fill='x',pady=(8,0))
    fields={'用途':86,'来源':105,'张数':66,'创建时间':166}
    tree=ttk.Treeview(w,show='tree headings',columns=list(fields),selectmode='extended',height=8,style='Lab.Treeview')
    tree.column('#0',width=265,minwidth=194,anchor='w')
    tree.heading('#0',text='名称',anchor='w')
    tree.tag_configure('group',foreground='#1d4ed8',background='#eff6ff')
    for key,width in fields.items():
        tree.heading(key,text=key,anchor='w' if key=='名称' else 'center')
        tree.column(key,width=width,minwidth=55,anchor='w' if key=='名称' else 'center',stretch=key=='名称')
    scroll=ttk.Scrollbar(w,command=tree.yview)
    scroll.pack(side='right',fill='y')
    tree.config(yscrollcommand=scroll.set)
    tree.pack(fill='both',expand=True)
    entries={}
    def selected():
        keys=tree.selection()
        return entries.get(keys[0]) if len(keys)==1 else None
    def chosen():
        return list({entries[k]['path']:entries[k] for k in tree.selection() if k in entries}.values())
    def detail(event=None):
        item=selected()
        deleted=mode.get()=='已删除'
        toggle.config(text='恢复所选' if deleted else '解散组合' if item and 'children' in item else '删除所选',state='normal' if item else 'disabled')
        export.config(text='导出组合 CSV' if item and 'children' in item else '导出 CSV',state='normal' if item and not deleted else 'disabled')
        rows=chosen()
        many=len(rows)>1
        if many:
            single.pack_forget()
            merge.pack(side='left')
        else:
            merge.pack_forget()
            single.pack(side='left',fill='x',expand=True)
        same=many and len({x['role'] for x in rows})==1 and rows[0]['role'] in ROLES.values() and not deleted
        merge.config(state='normal' if same else 'disabled')
        zip_button.config(state='normal' if item and not deleted else 'disabled')
        edit.config(state='normal' if item and not deleted else 'disabled')
        if many:
            info.config(text=f'已选 {len(rows)} 份 · 合并将按图片内容去重，保留各成员原标注。' if same else '请展开组合，只选择同一用途的子集进行合并。')
        elif item:
            info.config(text=item['name']+'   ·   '+item['detail'])
        else:
            info.config(text='暂无已删除的清单。' if deleted else '没有符合条件的清单。可切换筛选、导入 CSV 或从选图创建。')
    def refresh(event=None):
        kind=mode.get()
        tree.delete(*tree.get_children())
        entries.clear()
        rows,groups,_=index(lab.private)
        def insert(item,parent=''):
            values=(item['role'],item['origin'],item['count'],item['date'].strftime('%Y-%m-%d %H:%M:%S'))
            name=item.get('label',item['name'])
            if parent:name=item['role']+' · '+name
            node=tree.insert(parent,'end',text=name,values=values,tags=('group',) if 'children' in item else ())
            entries[node]=item
            return node
        grouped=set()
        if kind in ('全部','组合'):
            for group in groups:
                node=insert(group)
                for child in group['children'].values():
                    insert(child,node)
                    grouped.add(child['path'])
        for item in sorted(rows,key=lambda x:x['date'],reverse=True):
            if item['path'] in grouped:continue
            if item['removed']!=(kind=='已删除') or kind not in ('全部','已删除',item['role']):continue
            insert(item)
        total.config(text=f'{len(tree.get_children())} 项')
        if entries:tree.selection_set(next(iter(entries)))
        detail()
    def created(folder):
        lab.reload()
        mode.set('全部')
        refresh()
        for node,item in entries.items():
            if item['path']==folder:
                tree.item(node,open=True)
                tree.selection_set(node)
                tree.see(node)
                break
    ttk.Button(top,text='新建组合',command=lambda:editor(w,lab,created)).pack(side='left',padx=6)
    def change():
        item=selected()
        if not item:return
        marker=item['path']/'removed'
        try:
            if 'children' in item:
                if not messagebox.askyesno('解散组合','解散「'+item['label']+'」？所有数据集和其他组合都会保留。',parent=w):return
                (item['path']/'dissolved').touch(exist_ok=False)
            elif item['removed']:
                if marker.is_file():marker.unlink()
            else:
                title=item['role']+'「'+item['name']+'」'
                linked=sum(item['path'] in [c['path'] for c in g['children'].values()] for g in index(lab.private)[1])
                warning=f'这份清单被 {linked} 个组合引用，删除后组合将缺少此项。' if linked else ''
                if not messagebox.askyesno('删除所选',warning+'删除'+title+'？可在「已删除」中恢复。原图、模型及历史成绩会保留。',parent=w):return
                marker.touch(exist_ok=False)
            lab.reload()
            refresh()
        except OSError as exc:messagebox.showerror('操作失败',str(exc),parent=w)
    def save():
        item=selected()
        if not item or item['removed']:return
        default=lab.home/'private'/'exports'
        try:
            default.mkdir(exist_ok=True,parents=True)
            name=re.sub(r'[^一-鿿a-zA-Z0-9_.-]','_',item.get('label',item['name']))[:42]
            filename=item['role']+'-'+name+'-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'.csv'
            target=filedialog.asksaveasfilename(parent=w,title='导出 CSV（包含本机图片路径）',initialdir=str(default),
                    initialfile=filename,defaultextension='.csv',filetypes=[('CSV 清单','*.csv')],confirmoverwrite=False)
            if not target:return
            paths=[c['path'] for c in item['children'].values()] if 'children' in item else item['path']
            count=export_csv(paths,Path(target),item['name'] if 'children' in item else None)
            info.config(text=f'已导出 {count} 张图片的清单 · {target}')
        except FileExistsError:messagebox.showinfo('文件已存在','请另选文件名，已有文件不会被覆盖。',parent=w)
        except (ValueError,KeyError,OSError) as exc:messagebox.showerror('导出失败',str(exc),parent=w)
    single=tk.Frame(bar,bg='white')
    toggle=ttk.Button(single,text='删除所选',command=change)
    toggle.pack(side='left')
    ttk.Button(bar,text='完成',command=w.destroy).pack(side='right')
    export=ttk.Button(single,text='导出 CSV',command=save)
    export.pack(side='right',padx=8)
    zip_button=ttk.Button(single,text='导出 ZIP',style='Primary.TButton',command=lambda:exchange(picker,w,'export',chosen()))
    zip_button.pack(side='right',padx=3)
    merge=ttk.Button(bar,text='合并所选',style='Primary.TButton',command=lambda:exchange(picker,w,'merge',chosen()))
    edit=ttk.Button(single,text='转为标注批次',command=lambda:exchange(picker,w,'edit',chosen()))
    edit.pack(side='left',padx=6)
    if any((lab.private/'annotation-batches').glob('*/batch.json')):
        ttk.Button(single,text='已有批次',command=lambda:reopen(picker,w)).pack(side='left')
    tree.bind('<<TreeviewSelect>>',detail)
    mode.bind('<<ComboboxSelected>>',refresh)
    refresh()

def contains_group(source):
    import csv
    roles=set()
    with source.open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream):
            if row.get('collection_name'):return True
            if row.get('split') in ROLES:roles.add(row['split'])
            if len(roles)>1:return True
    return False

def inspect_csv(source,force_group=False):
    import csv
    from album import BASE_FIELDS
    check_import(source)
    counts=Counter()
    names={}
    collection=''
    with source.open(encoding='utf-8-sig',newline='') as stream:
        reader=csv.DictReader(stream)
        if not set(BASE_FIELDS).issubset(reader.fieldnames or []):
            raise ValueError('请使用本软件导出的标注或数据集 CSV。')
        if len(reader.fieldnames)!=len(set(reader.fieldnames)):
            raise ValueError('CSV 有重复列名，请检查。')
        for row in reader:
            part=row.get('split')
            if part not in ROLES:
                raise ValueError('无法识别用途。组合的 split 列需要填写 train、val 或 test。导入单份清单请在「导入为」指定用途。')
            title=(row.get('collection_name') or '').strip()
            if title and collection and collection!=title:raise ValueError('文件含多个组合，请分别导入。')
            if title:collection=title
            name=(row.get('dataset_name') or '').strip()
            if name and names.get(part) and names[part]!=name:raise ValueError('同一用途有多个子集名称，请检查 CSV。')
            if name:names[part]=name
            counts[part]+=1
    if not counts:raise ValueError('CSV 没有图片记录。')
    group=bool(force_group or collection or len(counts)>1)
    default=collection or source.stem[:24]
    return group,default,{k:names.get(k,default) for k in ROLES if counts[k]},counts

def csv_preview(picker,parent,source,force_group):
    from lab_groups import available_name
    lab=picker.lab
    group,default,names,counts=inspect_csv(source,force_group)
    digest=sha(source)
    w=tk.Toplevel(parent)
    w.transient(parent)
    w.title('导入组合' if group else '导入数据集')
    w.configure(bg='white',padx=18,pady=16)
    tk.Label(w,text=w.title(),bg='white',fg='#0f172a',font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w')
    tk.Label(w,text=f'{source.name[:45]}  ·  共 {sum(counts.values())} 张，导入时会核对本机原图。',bg='white',fg='#526274').pack(anchor='w',pady=(4,10))
    def entry(title,value):
        field=ttk.Entry(row(w,title),width=37)
        field.pack(side='left',fill='x',expand=True)
        field.insert(0,value)
        return field
    title=entry('组合名称',default) if group else None
    fields={k:entry(ROLES[k]+' '+str(counts[k])+' 张',v) for k,v in names.items()}
    def close():
        w.destroy()
        parent.grab_set()
    def submit():
        parts={k:f.get().strip() for k,f in fields.items()}
        name=title.get().strip() if group else next(iter(parts.values()))
        if any(not v or len(v)>24 or not v.isprintable() for v in [name,*parts.values()]):
            return messagebox.showwarning('请检查名称','每个名称需要 1 至 24 个可显示字符。',parent=w)
        if not available_name(lab.private,name,w):return
        uid=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        request=lab.private/'selections'/(uid+'.json')
        folder=lab.private/'references'/uid
        try:
            write(request,dict(create_reference=True,name=name,role=next(iter(parts)),
                               collection=parts if group else None,sources=[dict(path=str(source),sha256=digest)]))
        except OSError as exc:return messagebox.showerror('无法保存',str(exc),parent=w)
        parent.destroy()
        def done():
            lab.reload()
            lab.notice('已导入'+('组合' if group else '数据集')+'「'+name+'」')
            if not group and 'test' in parts and picker.after_save!='开始训练':
                target=picker.after_save
                picker.after_save='开始训练'
                lab.snap_box.set(next(k for k,v in lab.plans.items() if v==folder))
                if target=='同批复测':lab.checked_test()
                else:lab.show(target)
        lab.launch([lab.home/'lab_dataset.py',request,folder],done)
    bar=actions(w,'确认导入',submit)
    bar.winfo_children()[1].configure(command=close)
    w.protocol('WM_DELETE_WINDOW',close)
    w.bind('<Escape>',lambda e:close())
    w.grab_set()
