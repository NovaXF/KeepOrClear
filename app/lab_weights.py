"""Opt-in weight exchange. The user's Git checkout and index are never used for publishing."""
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog
from lab_batch import ARCH
from lab_discovery import digest
from lab_engine import read,write,sha
from ui_layout import button
from ui_polish import ACCENT,INK,MUTED,WHITE,TINT,LINE,help_icon

DEFAULT_REPO='NovaXF/KeepOrClear'
LIMIT=10_000_000

def size(n):
    for unit in ('B','KB','MB','GB'):
        if n<1024 or unit=='GB':return f'{n:,.1f} {unit}' if unit!='B' else f'{n} B'
        n/=1024

def valid_repo(name):
    return bool(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,99}',name))

def transfer(repo,cache,known,upload=None):
    if not valid_repo(repo):raise ValueError('仓库格式应为 用户名/仓库名')
    exe=shutil.which('git')
    if not exe:raise ValueError('请先安装 Git 并登录 GitHub')
    remote='https://github.com/'+repo+'.git'
    with tempfile.TemporaryDirectory(prefix='koc-weights-') as tmp:
        def git(*args,data=None):
            p=subprocess.run([exe,*args],input=data or b'',cwd=tmp,stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,timeout=150,env=dict(os.environ,GIT_TERMINAL_PROMPT='0'),
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if p.returncode:
                err=p.stderr.decode('utf8','replace')
                if 'non-fast-forward' in err or 'fetch first' in err:raise ValueError('团队刚更新了权重库，请先同步再共享')
                if 'resolve host' in err:raise ValueError('无法连接 GitHub，请检查网络')
                raise ValueError('GitHub 操作失败，请检查账号、仓库 main 分支及读写权限')
            return p.stdout
        git('init','--bare','-q')
        git('fetch','-q','--no-tags','--depth=1',remote,'refs/heads/main')
        listing=git('ls-tree','-l','-z','FETCH_HEAD','--','team-weights/')
        files={}
        for line in listing.split(b'\0'):
            if not line:continue
            desc,_,name=line.partition(b'\t')
            mode,kind,oid,length=desc.split()
            match=re.fullmatch(rb'team-weights/([a-f0-9]{64})\.(pt|json)',name)
            if match and mode==b'100644' and kind==b'blob':
                files[match[1].decode(),match[2].decode()]=(oid.decode(),int(length))
        def blob(key,ext,limit):
            oid,n=files[key,ext]
            if n>=limit:raise ValueError('共享文件超出大小限制')
            return git('cat-file','blob',oid)
        if upload:
            key,path,info=upload
            raw=path.read_bytes()
            if len(raw)>=LIMIT or hashlib.sha256(raw).hexdigest()!=key:raise ValueError('权重已变化，请刷新')
            if (key,'pt') in files:
                if blob(key,'pt',LIMIT)!=raw:raise ValueError('远端同名文件校验失败')
                return '该权重已在仓库中', {key:info}
            git('read-tree','FETCH_HEAD')
            for ext,data in [('pt',raw),('json',json.dumps(info,ensure_ascii=False,indent=2).encode())]:
                oid=git('hash-object','-w','--stdin',data=data).strip().decode()
                git('update-index','--add','--cacheinfo','100644',oid,'team-weights/'+key+'.'+ext)
            tree=git('write-tree').strip().decode()
            commit=git('-c','user.name=KeepOrClear','-c','user.email=keeporclear@users.noreply.github.com',
                'commit-tree',tree,'-p','FETCH_HEAD','-m','Share weight '+key[:12]).strip().decode()
            git('push',remote,commit+':refs/heads/main')
            return '权重已共享到 '+repo,{key:info}
        result={};added=0
        cache.mkdir(parents=True,exist_ok=True)
        for key,ext in files:
            if ext!='pt':continue
            raw=blob(key,'pt',LIMIT)
            if hashlib.sha256(raw).hexdigest()!=key:raise ValueError('共享权重校验失败 '+key[:12])
            info={}
            if (key,'json') in files:
                meta=json.loads(blob(key,'json',8192))
                if isinstance(meta,dict):
                    info={k:' '.join(meta[k].split())[:80] for k in ('author','name','date') if isinstance(meta.get(k),str)}
            result[key]=info
            if key not in known:
                dest=cache/(key+'.pt')
                if dest.exists():
                    if sha(dest)!=key:raise ValueError('本地有同名异常文件，请检查 '+dest.name)
                    continue
                with tempfile.NamedTemporaryFile(dir=cache,delete=False) as f:f.write(raw)
                Path(f.name).rename(dest)
                added+=1
        return f'团队库 {len(result)} 份，本机新增 {added} 份',result

def storage(home):
    root=home.parent
    folders=[('基础模型',root/'runtime/siglip-base-patch16-224'),('OCR 模型',root/'runtime/team-base/ocr'),
             ('缩略图缓存',home/'private/thumbnails'),('USB 导入缓存',home/'private/usb-cache')]
    totals=[(label,sum(p.stat().st_size for p in folder.rglob('*') if p.is_file())) for label,folder in folders]
    features={'views.pt','features.pt','features.npy','spatial.pt','aux.pt','logits.pt','tuned_logits.pt','revised_logits.pt'}
    totals.append(('历史特征及预测缓存',sum(p.stat().st_size for p in (root/'训练迭代').rglob('*') if p.name in features and p.is_file())))
    return totals

def quarantine(home,path,key):
    private=(home/'private/lab').resolve()
    if path.is_symlink() or not path.resolve().is_relative_to(private) or path.suffix!='.pt' or sha(path)!=key:
        raise ValueError('只允许移除校验通过的本机训练或导入副本')
    target=private/'removed'/path.relative_to(private)
    if not target.resolve().is_relative_to(private/'removed') or target.exists():raise ValueError('回收目录已有同名文件或不可用')
    target.parent.mkdir(parents=True,exist_ok=True)
    path.rename(target)
    return target


class WeightLibrary:
    def __init__(self,lab):
        self.lab=lab
        self.state=lab.private/'weight-library.json'
        try:self.info=read(self.state)
        except (OSError,ValueError):self.info={}
        self.repo=self.info.get('repo',DEFAULT_REPO)
        self.stars=set(self.info.get('stars',[]))
        self.cloud=self.info.get('cloud',{})
        self.busy=False
        self.rows={}
        p=self.page=lab.page('权重管理','','')
        def bar():
            w=tk.Frame(p,bg=WHITE);w.pack(fill='x',pady=5)
            return w
        def label(parent,title,color=INK,size=10,bold=False):
            w=tk.Label(parent,text=title,anchor='w',bg=parent['bg'],fg=color,font=('Microsoft YaHei UI',size,'bold' if bold else 'normal'))
            w.pack(side='left')
            return w
        def act(parent,title,fn,primary=False,right=False):
            w=button(parent,title,fn,primary)
            w.pack(side='right' if right else 'left',padx=3)
            return w
        top=bar()
        label(top,'权重管理',size=15,bold=True)
        help_icon(top,'文件指纹相同的副本合并显示。仅同步可信仓库。公开仓库的权重所有人都能下载，图片和训练记录不会随权重自动上传。').pack(side='left',padx=6)
        self.sync=act(top,'同步团队权重',lambda:self.send(None),True,True)
        act(top,'仓库设置',self.settings,right=True)
        self.address=label(top,self.repo,MUTED)
        tools=bar()
        self.summary=label(tools,'',ACCENT)
        act(tools,'空间占用',self.space,right=True)
        act(tools,'重新扫描',lab.reload,right=True)
        self.import_button=act(tools,'导入权重',lab.import_pt,right=True)
        self.only=tk.BooleanVar()
        ttk.Checkbutton(tools,text='只看收藏',variable=self.only,command=self.refresh).pack(side='right',padx=9)
        foot=bar()
        foot.pack_configure(side='bottom')
        self.train=act(foot,'继承训练',lambda:self.use('train'),True)
        self.compare=act(foot,'加入对比',self.add_compare)
        self.evaluate=act(foot,'复测',lambda:self.use('eval'))
        self.star=act(foot,'收藏',self.favorite)
        self.locate=act(foot,'定位文件',self.reveal)
        self.share=act(foot,'共享到 GitHub',self.publish)
        from lab_run_bin import delete, local_keys, restore_dialog
        self.remove=ttk.Menubutton(foot,text='移除')
        self.remove.pack(side='right',padx=3)
        def choices():
            menu.delete(0,'end')
            menu.add_command(label='仅移除本机副本…',command=self.discard)
            keys=local_keys(lab,self.key())
            if len(keys)==1:
                menu.add_command(label='删除整个实验…',command=lambda:delete(lab,keys[0]))
            elif keys:
                menu.add_command(label='多条训练记录，请到模型对比中选择',state='disabled')
        menu=tk.Menu(self.remove,tearoff=False,postcommand=choices)
        self.remove.configure(menu=menu)
        trash=ttk.Menubutton(foot,text='回收站')
        trash.pack(side='right',padx=3)
        options=tk.Menu(trash,tearoff=False)
        options.add_command(label='实验回收站',command=lambda:restore_dialog(lab))
        options.add_command(label='打开回收目录',command=self.trash)
        trash.configure(menu=options)
        self.detail=tk.Label(p,bg=TINT,fg=INK,padx=12,pady=10,anchor='w',justify='left',wraplength=740)
        self.detail.pack(side='bottom',fill='x',pady=6)
        frame=bar();frame.pack_configure(fill='both',expand=True)
        cols={'模型':186,'作者':105,'日期':100,'大小':86,'副本':47,'子模型':60,'来源':105,'权重 ID':110}
        t=self.tree=ttk.Treeview(frame,columns=list(cols),show='headings',selectmode='browse',height=5,style='Lab.Treeview')
        for k,w in cols.items():
            t.heading(k,text=k);t.column(k,width=w,minwidth=44,anchor='w' if k=='模型' else 'center')
        scroll=ttk.Scrollbar(frame,orient='vertical',command=t.yview)
        scroll.pack(side='right',fill='y');t.config(yscrollcommand=scroll.set)
        t.pack(fill='both',expand=True)
        t.tag_configure('star',foreground=ACCENT)
        t.bind('<<TreeviewSelect>>',self.selected)
        t.bind('<Double-1>',lambda e:self.reveal())
        self.selected()

    def persist(self):
        write(self.state,dict(stars=sorted(self.stars),repo=self.repo,cloud=self.cloud))

    def settings(self):
        if self.busy:return
        name=simpledialog.askstring('仓库设置','GitHub 仓库（所有者/仓库名），使用 main 分支',initialvalue=self.repo,parent=self.page)
        if not name or name==self.repo:return
        if not valid_repo(name):return self.lab.notice('仓库格式应为 用户名/仓库名')
        self.repo=name;self.cloud={};self.persist()
        self.address.config(text=name);self.refresh()

    def key(self):
        return next(iter(self.tree.selection()),None)

    def metadata(self,h):
        if h in self.cloud:return self.cloud[h]
        folder=self.lab.home.parent/'team-weights'
        path=folder/(h+'.json')
        try:
            if path.is_file() and path.stat().st_size<8192 and (folder/(h+'.pt')).is_file():
                meta=read(path)
                if isinstance(meta,dict):
                    return {k:' '.join(meta[k].split())[:80] for k in ('author','name','date') if isinstance(meta.get(k),str)}
        except (ValueError,OSError):pass
        return {}

    def refresh(self):
        lab=self.lab
        keep=self.key()
        self.rows={}
        paths={}
        meta={};children={}
        for tag,a in lab.archive.items():
            if tag.startswith('pt-'):continue
            for h in a['weights']:
                meta[h]=dict(name=tag+' · '+a['title'],author=a['author'],date=a['date'][:8])
        for r,p in lab.runs.values():
            h=r['candidate_sha256']
            meta[h]=dict(name=r['config']['method'],author=r['author'],date=r['date'][:8])
            children.setdefault(r['baseline_sha256'],set()).add(h)
        recognized=set(meta)|set(lab.eval_paths)|set(ARCH)
        total=0
        candidates={p for a in lab.archive.values() for p in a['local']}|set(lab.eval_paths.values())
        for p,(n,_) in lab.inventory.items():
            if p.suffix.lower()!='.pt' or n>128_000_000:continue
            if p not in candidates and n>=LIMIT:continue
            try:h=digest(p)
            except OSError:continue
            if h not in recognized:continue
            paths.setdefault(h,[]).append(p)
            total+=n
        self.tree.delete(*self.tree.get_children())
        for h in sorted(paths,key=lambda k:(k in self.stars,meta.get(k,{}).get('date',''),k),reverse=True):
            files=sorted(paths[h],key=lambda f:not f.is_relative_to(lab.private))
            info=meta.get(h,{}) or self.metadata(h)
            title=info.get('name') or ARCH.get(h) or files[0].stem
            author=info.get('author') or '—';date=info.get('date','')[:8]
            if len(date)==8 and date.isdigit():date=date[:4]+'-'+date[4:6]+'-'+date[6:]
            source='团队库' if h in self.cloud or any('team-weights' in f.parts for f in files) else '历史档案' if h in meta and h not in lab.paths else '本机'
            child=children.get(h,set())-{h}
            self.rows[h]=(files,child,title,author,date)
            if self.only.get() and h not in self.stars:continue
            self.tree.insert('','end',iid=h,values=(('★  ' if h in self.stars else '   ')+title,author,date or '—',size(lab.inventory[files[0]][0]),len(files),len(child),source,h[:10]),tags=('star',) if h in self.stars else ())
        self.summary.config(text=f'{len(paths)} 份权重    ·    {size(total)}    ·    {sum(len(fs)-1 for fs in paths.values())} 份重复副本')
        ids=self.tree.get_children()
        if ids:self.tree.selection_set(keep if keep in ids else ids[0])
        self.selected()

    def select_weight(self,h):
        if h not in self.stars:self.only.set(False)
        self.lab.show('权重管理')
        if not self.tree.exists(h):
            self.tree.selection_set(())
            self.selected()
            return self.lab.notice('未找到此权重，请重新扫描或同步团队权重')
        self.tree.selection_set(h)
        self.tree.focus(h)
        self.tree.see(h)
        self.selected()

    def comparison_record(self,h):
        # The training list is ordered newest first. Keep the current record on a round trip.
        matches=[k for k,r in self.lab.records.items() if r['candidate_sha256']==h]
        current=next(iter(self.lab.library.selection()),None)
        return current if current in matches else next(iter(matches),None)

    def add_compare(self):
        tag=self.comparison_record(self.key())
        if tag is not None:self.lab.compare_archive(tag)

    def selected(self,event=None):
        h=self.key();row=self.rows.get(h)
        allowed=bool(row and not self.busy)
        comparable=bool(row and self.comparison_record(h) is not None)
        self.compare.config(state='normal' if allowed and comparable else 'disabled')
        self.import_button.config(state='disabled' if self.busy else 'normal')
        for w in (self.star,self.locate,self.share,self.remove):w.config(state='normal' if allowed else 'disabled')
        for w in (self.train,self.evaluate):w.config(state='normal' if allowed and h in self.lab.eval_paths else 'disabled')
        self.star.config(text='取消收藏' if h in self.stars else '收藏')
        if not row:
            empty='暂无收藏' if self.only.get() else '没有找到权重，可点击「同步团队权重」。'
            self.detail.config(text='请选择一份权重' if self.tree.get_children() else empty)
            return
        files,child,*_=row
        why=''
        if h in self.stars:why='已收藏，禁止移除'
        elif child:why='后续模型  '+'、'.join(k[:8] for k in sorted(child)[:4])+'，禁止移除'
        elif not files[0].is_relative_to(self.lab.private):why='原始档案或仓库文件，仅供查看'
        if why:self.remove.config(state='disabled')
        if h in self.cloud or h not in ARCH and not any(r['candidate_sha256']==h and p.is_relative_to(self.lab.private/'train') for r,p in self.lab.runs.values()):
            self.share.config(state='disabled')
        hints=[why,'双击查看所有副本' if len(files)>1 else '']
        if not comparable:hints.append('缺少可对比的训练摘要'+('，可单独复测' if h in self.lab.eval_paths else ''))
        self.detail.config(text=str(files[0])+'\n'+'  ·  '.join(filter(None,hints)))

    def use(self,mode):
        h=self.key()
        if h not in self.lab.eval_paths:return
        if hasattr(self.lab,'open_model'):return self.lab.open_model(h,mode)
        title=next(t for t,k in self.lab.eval_options.items() if k==h)
        if mode=='train':
            self.lab.parent_box.set(title)
            self.lab.show('开始训练')
        else:
            self.lab.target_box.set(title)
            self.lab.base_box.current(0)
            self.lab.show('交叉复测')

    def favorite(self):
        if self.key():
            self.stars.symmetric_difference_update([self.key()])
            self.persist();self.refresh()

    def reveal(self):
        if self.key() not in self.rows:return
        files=self.rows[self.key()][0]
        from lab_ui import reveal,view
        if len(files)==1:return reveal(files[0])
        view(self.lab.window,'相同权重的本机副本','\n\n'.join(map(str,files)),[('定位 '+str(i+1),lambda p=p:reveal(p)) for i,p in enumerate(files[:6])])

    def trash(self):
        folder=self.lab.private/'removed'
        folder.mkdir(parents=True,exist_ok=True)
        os.startfile(folder)

    def discard(self):
        if self.busy or self.lab.busy:return self.lab.notice('任务结束后可移除权重')
        h=self.key()
        self.lab.reload()
        if h!=self.key() or not h or self.remove.instate(['disabled']):return
        p=self.rows[h][0][0]
        if not messagebox.askyesno('移除本机副本',f'{p}\n\n移入本机回收目录？保留训练记录和线上文件。确认无用后，可自行清空回收目录释放空间。',parent=self.page):return
        try:quarantine(self.lab.home,p,h)
        except (OSError,ValueError) as exc:return self.lab.notice(str(exc))
        self.lab.reload()
        self.lab.notice('已移入回收目录，保留模型记录')

    def publish(self):
        h=self.key()
        if not h or self.share.instate(['disabled']):return
        files,_,title,author,date=self.rows[h]
        info=dict(name=title[:80],author=author[:80],date=date.replace('-',''))
        if messagebox.askyesno('确认共享到 GitHub',f'目标仓库  {self.repo}\n{title}    {author}    {date}\n{files[0].name}    {h[:12]}\n\n将提交权重、模型名、作者和日期到 main。公开仓库允许任何人下载，删除后仍可能留在 Git 历史中。确认共享？',parent=self.page):
            self.send((h,files[0],info))

    def send(self,upload):
        repo=self.repo
        if not valid_repo(repo):return self.lab.notice('请先设置仓库')
        known={k for k,(paths,*_) in self.rows.items() if any(p.is_file() for p in paths)}
        cache=self.lab.private/'weights'/'online'
        def done(data):
            text,items=data
            if upload:self.cloud.update(items)
            else:self.cloud=items
            self.persist();self.lab.reload();self.lab.notice(text)
        self.run(lambda:transfer(repo,cache,known,upload),done,'正在连接 GitHub…')

    def space(self):
        def done(data):
            from lab_ui import view
            n=sum(self.lab.inventory[p][0] for files,*_ in self.rows.values() for p in files)
            dup=sum(self.lab.inventory[p][0] for files,*_ in self.rows.values() for p in files[1:])
            view(self.lab.window,'空间占用','已识别权重    '+size(n)+'    其中重复副本    '+size(dup)+'\n\n'+'\n'.join(f'{k}    {size(v)}' for k,v in data)+'\n\n仅统计常用目录。不会自动删除模型、照片或缓存。')
            self.lab.notice('空间统计完成')
        self.run(lambda:storage(self.lab.home),done,'正在统计空间…')

    def run(self,fn,done,status):
        if self.busy:return
        self.busy=True;self.sync.config(state='disabled');self.selected()
        self.lab.notice(status)
        q=queue.SimpleQueue()
        def worker():
            try:q.put((True,fn()))
            except Exception as exc:q.put((False,str(exc)))
        def poll():
            if q.empty():return self.page.after(150,poll)
            self.busy=False;self.sync.config(state='normal');self.selected()
            ok,data=q.get()
            if not ok:return self.lab.notice(data[:130])
            try:done(data)
            except OSError as exc:self.lab.notice(str(exc))
        threading.Thread(target=worker,daemon=True).start()
        self.page.after(150,poll)
