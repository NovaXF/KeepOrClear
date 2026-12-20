"""Full training history, independent of comparison filters."""
import tkinter as tk
from tkinter import ttk, font as tkfont
from typing import NamedTuple
from lab_store import review,memo_parts
from ui_polish import WHITE, INK, MUTED, LINE, ACCENT, GREEN, ALT, RED, Hint, help_icon

# Curated from the experiment reports. These edges describe comparisons, not checkpoint loads.
HISTORY = {
 'T01':(10,None,'十分类基线','',''),
 'T02':(10,'T01','难例重训','修订 24 张标签','未采用'),
 'T03':(10,'T01','纠错头','224 张复核样本',''),
 'T04':(12,'T01','十二类双视图','扩至十二类',''),
 'T05':(12,'T04','四视图','增加两个视图',''),
 'T06':(12,'T05','近邻融合','重训分类头 + 近邻','未采用'),
 'T07':(12,'T05','图文纠错','加入 OCR 特征','验证未通过'),
 'T08':(12,'T05','多编码器','融合局部视觉','未采用'),
 'T09':(13,'T05','十三类加权','扩至13类 + 加权',''),
 'T10':(13,'T09','图文融合','OCR + 多视图','候选'),
}


# Arrow cards describe the operation. Result cards use the original evaluation split.
STEPS = {
    'T02': [('标签修订','纠正 24 张训练图的标签，另外排除 2 张。'),
            ('重新训练','分别重训线性分类头和小网络。将小网络预测按 25% 的比例与原结果融合。')],
    'T03': [('复核样本','用前两轮已评估的 142 张图、46 张复核训练图和本轮新增的 36 张图，共 224 张。'),
            ('纠错方式','以 OCR 初判为起点，结合视觉分数、文字、版式和相册来源等 33 个特征，用线性层修正各类得分。')],
    'T04': [('新增 2 类','课程学习、社交动态。没有删除主类。'),
            ('名称调整','学习与笔记 → 手写文档\n游戏与娱乐 → 游戏\n文字与资讯 → 文字收藏\n应用界面 → 应用截图'),
            ('归类规则','课件和习题优先归课程学习。公开帖子与评论归社交动态，私聊仍归聊天记录。'),
            ('双视图','保留整图，长图再取顶部，普通图再取补边版。相似图分组后重新划分数据。')],
    'T05': [('保留','沿用 T04 的数据划分、整图和顶部或补边视图。'),
            ('新增','分别裁出图片首尾两个正方形区域，补充局部细节，再加入纹理和几何特征。'),
            ('训练','按相似图片分组做五折验证，用验证集校准分类分数。')],
    'T06': [('筛选','重算五折分类头，对比 9 种近邻融合、3 种按类校准和 4 种分类头重训方案。'),
            ('近邻融合','从训练库找出最相似的 32 张图，根据相似度汇总类别分数。'),
            ('最终配比','原分类头占 80%，近邻预测占 20%。')],
    'T07': [('触发条件','对前两名分差小于 0.25 的难图尝试文字纠错，未识别出文字时保留视觉判断。'),
            ('特征筛选','比较关键词、版面和字符组合，测试 24 组配置。最终候选只使用关键词。'),
            ('对照','以使用 T05 视觉权重的 S06 智能模式为对照。')],
    'T08': [('整图分支','用 ConvNeXt-Tiny 编码 224 × 224 的整图，补充 T05 的视觉特征。'),
            ('局部视图','取图片顶部和底部两条区域，各缩放到 224 × 112，上下拼接后交给 SigLIP。'),
            ('高清分支','另用 SigLIP 处理 336 × 336 的整图，保留更多小字和边缘细节。'),
            ('融合方式','22 组分类头分别试直接输出、与 T05 等权融合、仅替换低置信预测，共 66 种组合。')],
    'T09': [('新增 1 类','影视与视频。没有删除主类。'),
            ('改名或扩展','游戏 → 游戏和动漫\n手写文档 → 文档与记录\n电子与电路 → 工程与技术\n订单与交易 → 购物与交易\n文字收藏 → 文字与资讯'),
            ('归类规则','纯影视画面归影视与视频，带点赞评论区的动态仍归社交动态。语录改为跨类标签。'),
            ('训练权重','由等权改为人工标签 1，本轮 AI 标签 0.65，其他 AI 标签 0.4。只改变训练损失。')],
    'T10': [('图像','在原有单视图之外，加入高清整图、上下拼接和首尾方形裁剪等视图。'),
            ('文字','用 OCR 提取单字、双字、关键词和版面特征，与图像特征拼接，不保存识别正文。'),
            ('样本','修订 16 张图的主类，权重设为 0.65。另将 16 张图的权重降至 0.15。')]
}
# Macro F1 and paired outcomes reported in T01–T08. Do not infer flips from net changes.
ARCHIVE_SCORES = {
    'T01':('0.744','同批 OCR 基线 76/96','在 OCR 初判上融合双编码器小网络的预测。'),
    'T02':('0.610','同批上轮融合模型 30/45','修订训练标签并排除两张图片，再训练分类头。'),
    'T03':('0.741','相对上轮融合    改对 3 张，改错 0 张','用 224 张复核图训练文字与版式纠错头。'),
    'T04':('0.837','十二分类新基线','重新划分相似图片组，冻结 SigLIP，训练双视图分类头。'),
    'T05':('0.8722','相对 T04    改对 11 张，改错 2 张','新增首尾裁剪视图，融合局部、几何和纹理特征。'),
    'T06':('0.8621','相对 T05    改对 2 张，改错 4 张','将原分类头与 32 个近邻的预测按 8∶2 融合。'),
    'T07':('0.8773','相对 S06 智能模式    测试集多答对 2 张','对视觉分数接近的图片，用 OCR 关键词纠错。'),
    'T08':('0.87225','相对 T05    改对 0 张，改错 0 张','比较多编码器、局部条带和高清整图三种视觉分支。')
}
REASONS = {
    'T02': '在同一批测试图片上，比上轮融合少答对 1 张，保留原方案。',
    'T06': '验证集的提升没有延续到测试集。命中少了 2 张，宏 F1 从 0.8722 降到 0.8621。',
    'T07': '验证集要求至少多答对 1 张，实际从 311/350 降至 310/350，未达到升级条件。',
    'T08': '验证集命中从 311/350 降到 310/350，测试集预测与 T05 完全相同。66 种组合均未达标。'
}


class ChangeTip(NamedTuple):
    title: str
    rows: list



class TreeHint(Hint):
    """A light popover anchored inside the canvas even near screen edges."""
    def show(self,x,y):
        self.hide()
        c=self.widget
        if not c.winfo_ismapped():
            return
        card=self.window=tk.Frame(c,bg=WHITE,highlightbackground='#B9CCEA',
                                  highlightthickness=1,padx=16,pady=12)
        def row(s,color=INK,size=10,bold=False,pad=2):
            if s:
                tk.Label(card,text=s,anchor='w',justify='left',wraplength=346,
                         fg=color,bg=WHITE,font=('Microsoft YaHei UI',size,'bold' if bold else 'normal')
                         ).pack(fill='x',pady=pad)
        reason=''
        if isinstance(self.body,ChangeTip):
            row(self.body.title,INK,11,True)
            tk.Frame(card,bg=LINE,height=1).pack(fill='x',pady=7)
            grid=tk.Frame(card,bg=WHITE)
            grid.pack(fill='x')
            for i,(key,value) in enumerate(self.body.rows):
                tk.Label(grid,text=key,bg=WHITE,fg=ACCENT,font=('Microsoft YaHei UI',10,'bold')
                         ).grid(row=i,column=0,sticky='nw',padx=(0,12),pady=4)
                tk.Label(grid,text=value,justify='left',bg=WHITE,fg=INK,wraplength=302,
                         font=('Microsoft YaHei UI',10)).grid(row=i,column=1,sticky='nw',pady=4)
        elif isinstance(self.body,str):
            row(self.body)
        else:
            name,meta,counts,metrics,comparison,change,*extra=self.body
            reason=extra[0] if extra else ''
            row(name,INK,11,True)
            row(meta,MUTED,9)
            tk.Frame(card,bg=LINE,height=1).pack(fill='x',pady=7)
            row(counts,MUTED)
            row(metrics,INK,10,True)
            row(comparison,ACCENT,10,True)
            row(change,MUTED,10,pad=(6,2))
            if len(extra)>1:
                stamp,body=extra[1]
                tk.Frame(card,bg=LINE,height=1).pack(fill='x',pady=7)
                row('备注    '+stamp,ACCENT,9,True)
                row(' '.join(body.split())[:180],INK)
        if reason:
            tk.Frame(card,bg='#F5D9D6',height=1).pack(fill='x',pady=7)
            row(reason,RED)
        card.update_idletasks()
        if self.window is not card:
            return
        w,h=card.winfo_reqwidth(),card.winfo_reqheight()
        x-=c.winfo_rootx()
        y-=c.winfo_rooty()
        if x+w>c.winfo_width()-8:
            x-=w+28
        if y+h>c.winfo_height()-8:
            y-=h+36
        x=max(6,min(x,c.winfo_width()-w-6))
        y=max(6,min(y,c.winfo_height()-h-6))
        card.place(x=x,y=y)
        card.lift()


def rounded(c,x,y,w,h,r,fill,outline='',tags=()):
    a,b=x+w,y+h
    return c.create_polygon(x+r,y,a-r,y,a,y,a,y+r,a,b-r,a,b,a-r,b,
                            x+r,b,x,b,x,b-r,x,y+r,x,y,smooth=True,splinesteps=12,
                            fill=fill,outline=outline,tags=tags)



class TreeHover:
    def __init__(self, canvas, hint):
        self.canvas, self.hint = canvas, hint
        self.active = None
        self.nodes = {}
        canvas.bind('<Motion>', self.move, add='+')
        for event in ('<Leave>', '<MouseWheel>', '<Unmap>'):
            canvas.bind(event, self.leave, add='+')

    def leave(self, event=None):
        if self.active:
            if 'tree_node' in self.canvas.gettags(self.active):
                self.canvas.itemconfigure(self.active, width=1)
            self.active = None
            self.hint.hide()

    def clear(self):
        self.leave()
        self.nodes.clear()

    def move(self, event):
        c = self.canvas
        x, y = c.canvasx(event.x), c.canvasy(event.y)
        for item, text in self.nodes.items():
            left, top, right, bottom = c.bbox(item)
            if left <= x <= right and top <= y <= bottom:
                if item != self.active:
                    self.leave()
                    self.active = item
                    if 'tree_node' in c.gettags(item):
                        c.itemconfigure(item, width=2)
                    self.hint.defer(event.x_root+12, event.y_root+18, text)
                return
        self.leave()


def layout(parents):
    # Break malformed cycles before laying out subtrees in leaf order.
    done = set()
    for key in parents:
        path = set()
        while key is not None and key not in done:
            path.add(key)
            if parents[key] in path:
                parents[key] = None
            key = parents[key]
        done.update(path)
    children = {}
    for key, parent in parents.items():
        children.setdefault(parent, []).append(key)
    positions = {}
    row = 0
    stack = [(k, 0, False) for k in reversed(children.get(None, []))]
    while stack:
        k, depth, visited = stack.pop()
        branch = children.get(k, [])
        if not branch:
            positions[k] = depth, row
            row += 1
        elif visited:
            positions[k] = depth, (positions[branch[0]][1]+positions[branch[-1]][1])/2
        else:
            stack.append((k, depth, True))
            stack.extend((child, depth+1, False) for child in reversed(branch))
    return positions


def changes(lab, key, record):
    note = record.get('note')
    if key in lab.runs:
        if key not in lab.tree_notes:
            try:
                path = lab.note_path(key)
                note = review(path.read_text('utf-8-sig'), record) if path.is_file() else None
            except (ValueError, KeyError, TypeError, OSError):
                note = None
            lab.tree_notes[key] = note
        note = lab.tree_notes[key]
    if note:
        return '；'.join(note['changes'][:2])
    if key in lab.runs and not record['config'].get('reason') and record['config'].get('blocks'):
        from lab_batch import TITLES
        cfg=record['config']
        features=' + '.join(v for k,v in TITLES.items() if k in cfg['blocks'])
        return features+(' · 人工标注加权' if cfg.get('human_weight') else '')
    if key in lab.runs and record['config'].get('method'):return record['config']['method']
    return '目标 · '+record['config']['reason'] if record['config']['reason'] else '暂无改动说明'


def history(lab):
    groups = {}
    def add(group,key,parent,name,change,state,tip,comparison=True):
        groups.setdefault(group,{})[key]=(parent,name,change,state,tip,comparison)

    for key,a in sorted(lab.archive.items()):
        if key.startswith('pt-'):
            continue
        group,parent,name,change,state = HISTORY.get(key, (0,None,a['title'],'',''))
        tip=(key+'   '+a['title'],a['author']+'   ·   '+a['date'][:8],
             f"训练 {a['train']} 张",'原评测   '+a['result'],'',a['summary'][:160])
        if key in ARCHIVE_SCORES:
            f1,compare,description=ARCHIVE_SCORES[key]
            counts=tip[2]
            if group==12:
                counts='训练 2,286 张    验证 350 张    测试集 360 张'
            score=a['result'].split('/')
            metrics=tip[3]
            if len(score)==2 and all(t.isdigit() for t in score) and int(score[1]):
                metrics=f"准确率 {int(score[0])/int(score[1]):.2%}（{a['result']}）    宏 F1 {f1}"
            meta=tip[1]+('   ·   '+a['weights'][0][:10] if a['weights'] else '')
            tip=(key+'   '+name,meta,counts,metrics,compare,description)
        if key in lab.examples:
            r=lab.examples[key]
            tip=details(r,changes(lab,key,r),key)
        if key in REASONS:
            tip+= (REASONS[key],)
        add(group,key,parent,key+'  '+name,change,state,tip)

    runs = sorted(lab.runs.items(),key=lambda item:item[1][0]['date'])
    ids = {a['weights'][0]:k for k,a in lab.archive.items()
           if a.get('weights') and k in ('T09','T10')}
    from lab_batch import ARCH
    ids.update({h:tag for h,tag in ARCH.items() if tag in lab.archive})
    for k,(r,_) in runs:
        ids.setdefault(r['candidate_sha256'],k)
    for k,(r,_) in runs:
        base = r['baseline_sha256']
        parent = ids.get(base,base)
        if base and parent not in ids.values():
            add(13,parent,None,base[:10],'','','父记录未同步\n'+base)
        change = changes(lab,k,r)
        state = ''
        if base and all(r['candidate'][m]<r['baseline'][m] for m in ('accuracy','macro_f1')):
            state = '双降'
        name = r['config']['method'] or k[:10]
        description=('AI 复盘 · ' if lab.tree_notes.get(k) else '')+change
        if name.startswith(description+' · '):description=''
        add(13,k,parent,name,change.split('。')[0],state,details(r,description),False)
    return groups


def details(r,change,key=''):
    cfg,s=r['config'],r['candidate']
    n=cfg['split_counts']
    name=(key+'   '+HISTORY[key][2] if key in HISTORY else cfg['method'][:42])
    meta=f"{r['author'][:24]}   ·   {r['date'][:8]}   ·   {r['candidate_sha256'][:10]}"
    counts=f"训练 {n['train']:,} 张    验证 {n['val']:,} 张    测试集 {n['test']:,} 张"
    metrics=f"准确率 {s['accuracy']:.2%}（{s['correct']}/{s['n']}）    宏 F1 {s['macro_f1']:.4f}"
    if cfg.get('dimensions'):meta+=f"   ·   {cfg['dimensions']:,} 维"
    if r.get('known_overlap') and sum(r['known_overlap'][split] for split in ('train','val')):metrics+='  ·  回归'
    comparison=''
    if r.get('baseline'):
        base=r.get('comparison') or r['baseline_sha256'][:8]
        relation='相对' if key else '相对父模型'
        comparison=f"{relation} {base}    改对 {r['fixed']} 张，改错 {r['regressed']} 张"
    tip=(name,meta,counts,metrics,comparison,change[:96]+('…' if len(change)>96 else ''))
    memo=memo_parts(r)
    return tip+('',memo) if memo else tip



class Overview:
    def __init__(self,lab):
        self.lab = lab
        p = lab.page('模型迭代树','','')
        bar = tk.Frame(p,bg=WHITE)
        bar.pack(fill='x',pady=(0,12))
        tk.Label(bar,text='模型迭代树',font=('Microsoft YaHei UI',15,'bold'),bg=WHITE,fg=INK).pack(side='left')
        help_icon(bar,'滚轮或 Ctrl 加减号缩放，Ctrl+0 显示全图。蓝线表示分类方案演进，不代表沿用权重或跨类别比较分数。虚线表示实验对照，绿线表示续训。悬停箭头文字查看改动，悬停卡片或红色竖条查看结果。双降表示准确率与宏 F1 同时下降。').pack(side='left',padx=8)
        self.count = tk.Label(bar,bg=WHITE,fg=MUTED)
        self.count.pack(side='left')
        self.scale = 1
        zoom_group=tk.Frame(bar,bg=WHITE)
        zoom_group.pack(side='right')
        def divider():
            gap=tk.Frame(zoom_group,bg=WHITE,width=1)
            gap.pack(side='left',fill='y')
            for anchor in ('n','s'):
                tk.Frame(gap,bg='#BED0E9',width=1,height=1).place(
                    x=0,rely=0 if anchor=='n' else 1,anchor=anchor)
            tk.Frame(gap,bg='#CEDCF0',width=1).place(x=0,rely=.2,relheight=.6)
        ttk.Button(zoom_group,text='−',width=3,style='Left.TButton',
                   command=lambda:self.resize(-1)).pack(side='left')
        divider()
        self.zoom=ttk.Button(zoom_group,width=6,style='Middle.TButton',command=lambda:self.resize(0))
        self.zoom.pack(side='left')
        divider()
        ttk.Button(zoom_group,text='＋',width=3,style='Right.TButton',
                   command=lambda:self.resize(1)).pack(side='left')
        ttk.Button(bar,text='全图',style='Fit.TButton',width=6,command=self.fit).pack(side='right',padx=10)
        for label,color in [('续训',GREEN),('对照',MUTED),('演进',ACCENT)]:
            tk.Label(bar,text=('┄ ' if label=='对照' else '━ ')+label,bg=WHITE,fg=color).pack(side='right',padx=5)
        c = self.canvas = tk.Canvas(p,background='#F6F9FD',highlightthickness=1,highlightbackground=LINE,
                                    cursor='hand2',takefocus=True)
        c.pack(fill='both',expand=True)
        self.hover = TreeHover(c,TreeHint(c,''))
        self.nodes = {}
        self.auto = True
        c.bind('<Configure>',lambda e:self.draw())
        c.bind('<MouseWheel>',self.wheel)
        c.bind('<ButtonPress-1>',self.start_pan)
        c.bind('<B1-Motion>',self.pan)
        root = c.winfo_toplevel()
        bindings = []
        for key,step in [('plus',1),('equal',1),('KP_Add',1),('minus',-1),('KP_Subtract',-1),('0',0)]:
            seq = '<Control-'+key+'>'
            token = root.bind(seq,lambda e,s=step:self.shortcut(s),add='+')
            bindings.append((seq,token))
        def release(event):
            for seq,token in bindings:
                root.unbind(seq,token)
        c.bind('<Destroy>',release,add='+')

    def shortcut(self,step):
        if self.canvas.winfo_ismapped():
            self.resize(step) if step else self.fit()
            return 'break'

    def wheel(self,event):
        if event.delta:
            self.resize(1 if event.delta>0 else -1,event.x,event.y)
        return 'break'

    def start_pan(self,event):
        self.hover.leave()
        self.canvas.focus_set()
        self.canvas.scan_mark(event.x,event.y)

    def pan(self,event):
        self.auto=False
        self.hover.leave()
        self.canvas.scan_dragto(event.x,event.y,gain=1)

    def fit(self):
        self.auto=True
        self.draw()

    def resize(self,step,x=None,y=None):
        c=self.canvas
        if x is None:
            x,y=c.winfo_width()/2,c.winfo_height()/2
        factor=1.15**step
        old=self.scale
        self.auto=False
        self.scale=max(.2,min(4,old*factor)) if step else 1
        ratio=self.scale/old
        self.draw((c.canvasx(x)*ratio-x,c.canvasy(y)*ratio-y))

    def refresh(self):
        groups=history(self.lab)
        self.nodes={k:v for g in groups.values() for k,v in g.items()}
        total=len(self.lab.runs)+sum(not k.startswith('pt-') for k in self.lab.archive)
        self.count.configure(text=f'{total} 条训练记录')
        self.draw()

    def draw(self,origin=None):
        c=self.canvas
        vw,vh=c.winfo_width(),c.winfo_height()
        if vw<5 or vh<5:
            return
        self.hover.clear()
        c.delete('all')
        nodes=self.nodes
        if not nodes:
            c.create_text(vw/2,vh/2,text='暂无训练记录',fill=MUTED)
            return
        # Keep the original progression on the horizontal centerline.
        parents={k:v[0] if v[0] in nodes else None for k,v in nodes.items()}
        spine={'T01':(0,0),'T02':(1,-1.22),'T04':(1,0),'T03':(1,1.32),
               'T05':(2,0),'T06':(3,-1.22),'T09':(3,0),'T07':(3,1),
               'T08':(3,1.94),'T10':(4,0)}
        pos={k:p for k,p in spine.items() if k in nodes}
        extra={k:p if p not in spine else None for k,p in parents.items() if k not in spine}
        future=layout(extra)
        offset=5 if pos else 0
        for k,(depth,row) in future.items():
            if extra[k] is None and parents[k] not in spine:
                parents[k]=None
            pos[k]=(depth+offset,row)
        width,height=162,52
        dx,dy=322,150
        left=102
        top=68-min(row for _,row in pos.values())*dy
        world_w=max(d for d,_ in pos.values())*dx+2*left
        world_h=top+max(row for _,row in pos.values())*dy+82
        if self.auto:
            self.scale=max(.2,min(1.35,(vw-16)/world_w,(vh-16)/world_h))
            origin=((world_w*self.scale-vw)/2,(world_h*self.scale-vh)/2)
        z=self.scale
        self.zoom.configure(text=f'{z:.0%}')
        title=tkfont.Font(root=c,family='Microsoft YaHei UI',size=-max(4,round(16*z)),weight='bold')
        small=tkfont.Font(root=c,family='Microsoft YaHei UI',size=-max(4,round(14.5*z)))
        self.fonts=title,small
        def fit(value,font,limit):
            value=' '.join(value.split())
            if font.measure(value)<=limit:
                return value
            value=value[:60]
            while value and font.measure(value+'…')>limit:
                value=value[:-1]
            return value+'…'
        coords={k:((d*dx+left)*z,(top+row*dy)*z) for k,(d,row) in pos.items()}
        if not hasattr(self,'grid_tile'):
            self.grid_tile=tk.PhotoImage(master=c,width=480,height=480)
            for row in range(12,480,24):
                for col in range(12,480,24):
                    self.grid_tile.put('#DDE6F2',to=(col,row,col+2,row+2))
        for gy in range(-vh,int(world_h*z)+vh,480):
            for gx in range(-vw,int(world_w*z)+vw,480):
                c.create_image(gx,gy,image=self.grid_tile,anchor='nw')
        branches=set(parents.values())
        captions=[]
        for k,(x,y) in coords.items():
            parent=parents[k]
            if not parent:
                continue
            px,py=coords[parent]
            start=px+width*z/2
            end=x-width*z/2-2*z
            stage=k in ('T04','T09')
            compare=nodes[k][5] and not stage
            color=ACCENT if stage else '#8197B0' if compare else GREEN
            turn=start+17*z
            if parent=='T09' and x-px>dx*z*1.5:
                # Route around the T10 card when another branch shares its parent.
                bend=py-80*z
                route=(start,py,turn,py,turn,bend,end-144*z,bend,end-144*z,y,end,y)
            else:
                route=(start,py,turn,py,turn,y,end,y)
            c.create_line(*route,fill=color,width=max(1,(2.4 if stage else 1.7)*z),
                          arrow='last',dash=(5,4) if compare else (),
                          arrowshape=(8*z,10*z,4*z),tags='tree_edge')
            captions.append((end-(78 if py==y else 69)*z,y-18*z,k,ACCENT if stage else MUTED))
        for x,y,k,color in captions:
            change=nodes[k][2]
            text=c.create_text(x,y,font=small,text=fit(change,small,137*z),
                               fill=color,tags=('tree_change','change_'+k))
            parent=parents[k]
            if k in STEPS:
                heading=f'{parent} → {k}   ·   {change}'
                rows=STEPS[k]
            else:
                heading=nodes[k][1][:36]
                run=self.lab.runs.get(k)
                body=changes(self.lab,k,run[0]) if run else change
                if run and run[0]['config']['reason'] and not body.startswith('目标 · '):
                    body+='\n目标 · '+run[0]['config']['reason'][:80]
                rows=[('改动',body[:240])]
            self.hover.nodes[text]=ChangeTip(heading,rows)
        for k,(x,y) in coords.items():
            _,name,_,state,tip,_=nodes[k]
            if k in branches:
                state=''
            primary=k in ('T01','T04','T05','T09','T10') or k not in spine
            edge='#90B8F5' if primary else '#C8D6E7'
            box=rounded(c,x-width*z/2,y-height*z/2,width*z,height*z,10*z,WHITE,edge,
                        ('tree_node','node_'+k))
            self.hover.nodes[box]=tip
            badge=k if k in spine else k[:4]
            label=name[len(k):].strip() if k in spine else name
            if k in self.lab.runs and ' · ' in label:
                title_part,stamp=label.rsplit(' · ',1)
                if stamp==self.lab.runs[k][0]['date'][4:15]:label=title_part
            rounded(c,x-72*z,y-16*z,46*z,32*z,6*z,'#E7F0FF' if primary else '#EFF3F7')
            c.create_text(x-49*z,y,text=fit(badge,title,44*z),font=title,fill=ACCENT if primary else MUTED)
            c.create_text(x+23*z,y,text=fit(label,title,99*z),font=title,fill=INK)
            if state:
                color=ACCENT if state=='候选' else '#BE5349'
                left=x-width*z/2
                bar_width=max(2.5,3.5*z)
                marker=rounded(c,left,y+38*z,bar_width,14*z,min(bar_width*.42,5*z),
                               color,tags=('tree_bar','bar_'+k))
                caption=c.create_text(left+12*z,y+45*z,anchor='w',text=state,
                                      font=small,fill=color,tags=('tree_status','status_'+k))
                self.hover.nodes[marker]=self.hover.nodes[caption]=tip
        if origin is None:
            origin=(c.canvasx(0),c.canvasy(0))
        ww,wh=world_w*z+2*vw,world_h*z+2*vh
        c.configure(scrollregion=(-vw,-vh,ww-vw,wh-vh))
        c.xview_moveto((origin[0]+vw)/ww)
        c.yview_moveto((origin[1]+vh)/wh)
