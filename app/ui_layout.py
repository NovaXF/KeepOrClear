"""Visual layout for the desktop organizer. Domain operations stay in app.py."""
from collections import OrderedDict,Counter
from pathlib import Path
import tkinter as tk
from tkinter import ttk
from PIL import Image,ImageOps,ImageTk
from album import (COMMON_TAGS, ANNOTATION_TAGS, CATEGORY_NOTES, CATEGORY_TITLES, annotation_category, annotation_comparison, compact_model_version, display_category as category_title,
                   split_tags, tag_comparison, tag_model_version)
from ui_media import ThumbnailLoader,bind_scroll,wheel_router

from ui_polish import BG,WHITE,INK,MUTED,LINE,ACCENT,TINT,HOVER,help_icon,heading,style_desktop


def set_tag(app, tag, selected):
    tags = split_tags(app.tags.get())
    if selected and tag not in tags:
        tags.append(tag)
    elif not selected and tag in tags:
        tags.remove(tag)
    app.tags.set('；'.join(tags))


def refresh_tag_choices(app):
    category = annotation_category(app.label.get())
    previous = getattr(app,'tag_category',None)
    app.tag_category = category
    if previous and previous != category:
        retired = set(ANNOTATION_TAGS.get(previous,())) - set(ANNOTATION_TAGS.get(category,()))
        tags = split_tags(app.tags.get())
        if retired.intersection(tags):
            app.tags.set('；'.join(t for t in tags if t not in retired))
    app.category_note.config(text=CATEGORY_NOTES.get(category,'选择主分类后，这里会显示分类说明。'))
    for widget in app.tag_choices.winfo_children():
        widget.destroy()
    app.tag_vars.clear()
    if app.active is None:
        for check in app.common_checks.values():check.state(['disabled'])
        app.tag_entry.state(['disabled'])
        app.predicted_tags.config(text='')
        return
    for check in app.common_checks.values():check.state(['!disabled'])
    app.tag_entry.state(['!disabled'])
    selected = split_tags(app.tags.get())
    for index, tag in enumerate(ANNOTATION_TAGS.get(category, ())):
        var = tk.BooleanVar(master=app.root, value=tag in selected)
        choice = ttk.Checkbutton(app.tag_choices, text=tag, variable=var,
                                 style='Compact.TCheckbutton',
                                 command=lambda name=tag, flag=var: set_tag(app, name, flag.get()))
        columns = 2 if category in ('社交动态','聊天记录','影视与视频','学习与笔记','电子与电路','文字与资讯') else 3
        choice.grid(row=index // columns, column=index % columns, sticky='w', padx=(0, 7))
        app.tag_vars[tag] = var
    update_tag_comparison(app)


def edit_local_tags(app, *_):
    if app.loading_tags:
        return
    value = app.local_tags.get()
    for tag,var in app.common_vars.items():
        if var.get() and tag not in split_tags(value):
            value = (value + '；' if value else '') + tag
    app.tags.set(value)


def sync_tag_choices(app):
    selected = split_tags(app.tags.get())
    for tag,var in app.common_vars.items():var.set(tag in selected)
    # Preserve separators and cursor position during free typing.
    local = [t for t in selected if t not in COMMON_TAGS]
    if split_tags(app.local_tags.get()) != local:
        app.loading_tags = True
        try:
            app.local_tags.set('；'.join(local))
        finally:
            app.loading_tags = False
    for tag, var in app.tag_vars.items():
        var.set(tag in selected)
    update_tag_comparison(app)


def update_tag_comparison(app):
    if app.active is None:
        app.predicted_tags.config(text='')
        return
    row = app.rows[app.active]
    category = annotation_category(app.label.get() or row['prediction'])
    comparison = tag_comparison(row, category, app.tags.get())
    if comparison is None:
        app.predicted_tags.config(text='暂无标签预测')
        return
    predicted, missing, extra, tentative = comparison
    lines = ['模型标签：' + ('、'.join(predicted) or '无候选标签达到阈值')]
    if tentative:
        lines.append('待核候选：' + '、'.join(tentative))
    if missing:
        lines.append('模型漏标：' + '、'.join(missing))
    if extra:
        lines.append('模型多标：' + '、'.join(extra))
    if tag_model_version(row):
        lines.append('标签模型 ' + compact_model_version(tag_model_version(row)))
    app.predicted_tags.config(text='\n'.join(lines), fg='#B65A32' if missing or extra else MUTED)

def text(parent,value='',size=10,bold=False,color=INK,bg=WHITE,**kwargs):
    return tk.Label(parent,text=value,font=('Microsoft YaHei UI',size,'bold' if bold else 'normal'),fg=color,bg=bg,anchor='w',**kwargs)

def button(parent,title,command,primary=False):
    return ttk.Button(parent,text=title,command=command,style='Primary.TButton' if primary else 'TButton')

def build(app):
    root=app.root
    annotation = app.workspace == 'annotation'
    client = app.workspace == 'client'
    title = '数据集标注端' if annotation else '相册整理客户端' if client else '留删之间'
    root.title(f'KeepOrClear · {title}')
    width=min(1480,max(1120,root.winfo_screenwidth()-100));height=min(930,max(740,root.winfo_screenheight()-110))
    root.geometry(f'{width}x{height}');root.minsize(1100,720);root.configure(bg=BG)
    root.option_add('*Font',('Microsoft YaHei UI',10))
    style=ttk.Style(root);style.theme_use('clam')
    style.configure('.',font=('Microsoft YaHei UI',10),background=WHITE,foreground=INK)
    style.configure('TFrame',background=WHITE)
    style.configure('TCombobox',padding=6,fieldbackground=WHITE,background=WHITE,bordercolor=LINE,arrowsize=13)
    style.map('TCombobox',fieldbackground=[('readonly',WHITE)],foreground=[('readonly',INK)],selectbackground=[('readonly',WHITE)],selectforeground=[('readonly',INK)])
    style.configure('TEntry',padding=6,fieldbackground=WHITE,bordercolor=LINE)
    style.configure('TCheckbutton',background=WHITE,focuscolor=WHITE)
    style.configure('Vertical.TScrollbar',background='#DDE2EC',troughcolor=BG,borderwidth=0,arrowsize=11)
    from ui_controls import install
    app.control_images=install(style,root)
    style_desktop(style)
    from ui_dropdown import install as install_dropdowns
    install_dropdowns(root)
    app.thumb_cache=OrderedDict();app.nav_buttons={};app.card_widgets={}
    review = annotation or (not client and 'ai-pilot' in str(app.initial_manifest or ''))
    app.mode=tk.StringVar(value='复核标注' if review else '整理相册')
    app.category=tk.StringVar(value='全部');app.state=tk.StringVar(value='全部状态');app.search=tk.StringVar();app.class_source=tk.StringVar(value='人工类别')
    app.tag_filter=tk.StringVar()
    app.dataset=tk.StringVar(value='全部批次')
    app.manual_basis=False
    app.applied_order='默认'
    app.sort_order=tk.StringVar(value=app.applied_order)
    app.start_date=tk.StringVar();app.end_date=tk.StringVar();app.date_range=('', '')
    app.capture_only=tk.BooleanVar()
    app.inspection=tk.StringVar(value='全部检查')
    checks=['标注与预测不同','标签不一致','待复核','有争议','完全重复','尚未标注','读取失败']
    if annotation:checks=['优先复核','标注与预测不同','标签不一致','完全重复']
    app.check_vars={name:tk.BooleanVar() for name in checks}
    app.state_vars={name:tk.BooleanVar() for name in ['未决定','保留','待清理']}
    app._view_generation=0
    app.thumb_loader=ThumbnailLoader(root,Path(__file__).parent/'private/thumbnails')
    root.bind('<Destroy>',lambda e:app.thumb_loader.close() if e.widget is root else None,add='+')
    root.bind('<MouseWheel>',lambda e:wheel_router(app,e),add='+')
    app.label=tk.StringVar();app.status=tk.StringVar(value='未决定');app.group=tk.StringVar();app.tags=tk.StringVar();app.disputed=tk.BooleanVar()
    header=tk.Frame(root,bg=WHITE,height=66);header.pack(fill='x');header.pack_propagate(False)
    logo=text(header,'K',17,True,WHITE,ACCENT,padx=10,pady=5);logo.pack(side='left',padx=(16,10))
    identity=tk.Frame(header,bg=WHITE);identity.pack(side='left')
    text(identity,'KeepOrClear',15,True).pack(anchor='w')
    if not annotation:text(identity,title,9,color=MUTED).pack(anchor='w')
    app.mode_buttons={}
    if not app.workspace:
        modes=tk.Frame(header,bg=BG,padx=4,pady=4);modes.pack(side='left',padx=36)
        for title in ['整理相册','复核标注']:
            b=tk.Button(modes,text=title,font=('Microsoft YaHei UI',10),bd=0,padx=16,pady=7,cursor='hand2',command=lambda value=title:app.change_mode(value))
            b.pack(side='left');app.mode_buttons[title]=b
    if annotation:
        app.section='标注'
        app.sections={}
        app.centers={}
        nav_bar=tk.Frame(header,bg=BG,padx=4,pady=4)
        nav_bar.pack(side='left',padx=15)
        for key,title in [('标注','图片标注'),('团队','模型训练')]:
            item=tk.Button(nav_bar,text=title,bd=0,cursor='hand2',padx=12,pady=8,
                           command=lambda k=key:app.switch_section(k),
                           bg=ACCENT if key=='标注' else BG,fg=WHITE if key=='标注' else INK)
            item.pack(side='left')
            app.sections[key]=item
        app.import_tools=tk.Frame(header,bg=WHITE)
        app.import_tools.pack(side='right')
        header=app.import_tools
    button(header,'导入图片',app.import_folder,True).pack(side='right',padx=(8,16))
    button(header,'手机相册' if client else '连接手机',app.usb_dialog).pack(side='right')
    tools=ttk.Menubutton(header,text='更多');tools.pack(side='right',padx=8)
    menu=tk.Menu(tools,tearoff=False,font=('Microsoft YaHei UI',10));tools['menu']=menu
    menu.add_command(label='打开训练集清单' if annotation else '打开已有清单',command=app.open_dialog)
    if annotation:menu.add_command(label='追加训练集清单',command=lambda:app.open_dialog(append=True))
    if not annotation:menu.add_command(label='导出待处理清单',command=app.export)
    if client:menu.add_command(label='另存当前筛选清单',command=app.export_cohort)
    menu.add_command(label='分类统计',command=app.statistics)
    if annotation:
        menu.add_command(label='旧版七分类工具',command=app.models)
        from round4_history import show_history
        menu.add_command(label='训练与方案记录',command=lambda:show_history(root))
        button(header,'选择训练图片',lambda:app.switch_section('团队',prepare=True)).pack(side='right')
    if not client and not annotation:
        menu.add_separator()
        menu.add_command(label='旧版七分类工具',command=app.models)
    content=tk.Frame(root,bg=BG);content.pack(fill='both',expand=True,padx=20,pady=(18,10))
    app.content=content
    content.columnconfigure(1,weight=1);content.rowconfigure(0,weight=1)
    sidebar_shell=tk.Frame(content,bg=WHITE,width=216,highlightthickness=1,highlightbackground=LINE,highlightcolor=LINE)
    sidebar_shell.grid(row=0,column=0,sticky='ns',padx=(0,16));sidebar_shell.grid_propagate(False)
    side_canvas=tk.Canvas(sidebar_shell,bg=WHITE,highlightthickness=0,borderwidth=0,width=200)
    side_scroll=ttk.Scrollbar(sidebar_shell,orient='vertical',command=side_canvas.yview);side_scroll.pack(side='right',fill='y')
    side_canvas.configure(yscrollcommand=side_scroll.set);side_canvas.pack(fill='both',expand=True)
    sidebar=tk.Frame(side_canvas,bg=WHITE);side_window=side_canvas.create_window((0,0),window=sidebar,anchor='nw')
    sidebar.bind('<Configure>',lambda e:side_canvas.configure(scrollregion=side_canvas.bbox('all')))
    side_canvas.bind('<Configure>',lambda e:side_canvas.itemconfigure(side_window,width=e.width))
    bind_scroll(app,sidebar,side_canvas);bind_scroll(app,side_canvas,side_canvas)
    sidebar.columnconfigure(0,weight=1)
    def nav(value,title,row,parent=sidebar,command=app.choose_category,items=app.nav_buttons):
        frame=tk.Frame(parent,bg=WHITE);frame.grid(row=row,column=0,sticky='ew',padx=7)
        b=tk.Button(frame,text=title,anchor='w',bg=WHITE,fg=MUTED,activebackground=TINT,activeforeground=ACCENT,highlightthickness=0,relief='flat',bd=0,padx=9,pady=5,font=('Microsoft YaHei UI',9),cursor='hand2',command=lambda:command(value))
        count=text(frame,'',9,color=MUTED,padx=8,cursor='hand2');count.pack(side='right')
        b.pack(side='left',fill='x',expand=True)
        count.bind('<Button-1>',lambda e:b.invoke())
        items[value]=(frame,b,count)
    if annotation:
        panel=tk.Frame(sidebar,bg=WHITE)
        panel.grid(row=0,column=0,sticky='ew',pady=(12,0))
        panel.columnconfigure(0,weight=1)
        button(panel,'继续上次标注',app.resume_annotation_queue,True).grid(row=0,column=0,sticky='ew',padx=12)
        text(panel,'标注状态',11,True).grid(row=1,column=0,sticky='w',padx=14,pady=(12,4))
        app.annotation_buttons={}
        for row,(key,title) in enumerate(app.annotation_states.items(),2):
            nav(key,title,row,panel,app.start_annotation_queue,app.annotation_buttons)
        tk.Frame(panel,bg=LINE,height=1).grid(row=8,column=0,sticky='ew',padx=14,pady=(10,0))
    heading(sidebar,'检查条件','可勾选多个条件，只显示同时满足所有条件的图片。',11).grid(row=1 if annotation else 0,column=0,sticky='w',padx=14,pady=(12,6))
    for n,(name,var) in enumerate(app.check_vars.items(),2 if annotation else 1):
        ttk.Checkbutton(sidebar,text=name,variable=var,command=app.checkbox_changed).grid(row=n,column=0,sticky='w',padx=14,pady=2)
    tk.Frame(sidebar,bg=LINE,height=1).grid(row=9,column=0,sticky='ew',padx=14,pady=10)
    if not annotation:
        text(sidebar,'处理状态',11,True).grid(row=10,column=0,sticky='w',padx=14,pady=(4,6))
        state_choices=tk.Frame(sidebar,bg=WHITE);state_choices.grid(row=11,column=0,sticky='w',padx=12,pady=3)
        for name,var in app.state_vars.items():
            ttk.Checkbutton(state_choices,text=name,variable=var,style='Compact.TCheckbutton',command=app.checkbox_changed).pack(side='left',padx=(0,2))
        tk.Frame(sidebar,bg=LINE,height=1).grid(row=13,column=0,sticky='ew',padx=14,pady=12)
    text(sidebar,'内容分类',11,True).grid(row=14,column=0,sticky='w',padx=14,pady=(2,4))
    app.library_summary=text(sidebar,'',8,color=MUTED);app.library_summary.grid(row=15,column=0,sticky='w',padx=14,pady=(0,6))
    basis=tk.Frame(sidebar,bg='#F2F4F9',padx=3,pady=3);basis.grid(row=16,column=0,sticky='ew',padx=12,pady=(0,10))
    for column,(title,value) in enumerate([('按标注','人工类别'),('按预测','模型预测')]):
        basis.columnconfigure(column,weight=1,uniform='basis')
        ttk.Radiobutton(basis,text=title,variable=app.class_source,value=value,style='Segment.TRadiobutton',command=app.change_basis).grid(row=0,column=column,sticky='ew')
    nav('全部','全部分类' if annotation else '全部照片',17)
    for n,label in enumerate(ANNOTATION_TAGS,18):nav(label,category_title(label),n)
    button(sidebar,'重置全部筛选',app.reset_filters).grid(row=18+len(ANNOTATION_TAGS),column=0,sticky='ew',padx=12,pady=(12,14))
    center=tk.Frame(content,bg=BG);center.grid(row=0,column=1,sticky='nsew',padx=(0,16))
    center.rowconfigure(4,weight=1);center.columnconfigure(0,weight=1)
    titlebar=tk.Frame(center,bg=BG);titlebar.grid(row=0,column=0,sticky='ew',pady=(0,10))
    if annotation:
        counts=tk.Frame(titlebar,bg=BG);counts.pack(fill='x')
        app.tile_size=tk.StringVar(value='标准')
        app.page_limit=tk.StringVar(value='自动')
        for caption,var,choices in [('每页',app.page_limit,('自动','6','12','24','36','48')),
                                    ('缩略图',app.tile_size,('紧凑','标准','大图','特大'))]:
            picker=ttk.Combobox(counts,textvariable=var,values=choices,state='readonly',width=5)
            picker.pack(side='right')
            picker.bind('<<ComboboxSelected>>',lambda e:reflow(app))
            text(counts,caption,9,color=MUTED,bg=BG).pack(side='right',padx=(12,4))
    else:
        counts=titlebar
    app.section_title=text(counts,'全部照片',12 if annotation else 20,True,bg=BG);app.section_title.pack(side='left')
    app.section_count=text(counts,'',10,color=MUTED,bg=BG);app.section_count.pack(side='left',padx=12)
    search_panel=tk.Frame(center,bg=BG);search_panel.grid(row=1,column=0,sticky='ew',pady=(0,12))
    searchbar=tk.Frame(search_panel,bg=BG);searchbar.pack(fill='x')
    text(searchbar,'文件名或标签',9,color=MUTED,bg=BG).pack(side='left',padx=(0,7))
    search=ttk.Entry(searchbar,textvariable=app.search,width=16);search.pack(side='left',fill='x',expand=True);search.bind('<Return>',lambda e:app.apply_filters())
    button(searchbar,'搜索',app.apply_filters).pack(side='left',padx=(6,12))
    app.tag_picker=ttk.Combobox(searchbar,textvariable=app.tag_filter,state='readonly',width=12)
    dataset_bar=tk.Frame(search_panel,bg=BG)
    app.dataset_picker=ttk.Combobox(dataset_bar,textvariable=app.dataset,values=['全部批次'],state='readonly',width=34)
    if annotation:
        text(searchbar,'按标签',9,color=MUTED,bg=BG).pack(side='left',padx=(0,6))
        app.tag_picker.pack(side='left')
        app.tag_picker.bind('<<ComboboxSelected>>',lambda e:app.apply_filters())
        dataset_bar.pack(fill='x',pady=(6,0))
        text(dataset_bar,'标注批次',9,color=MUTED,bg=BG).pack(side='left',padx=(0,7))
        app.dataset_picker.pack(side='left',fill='x',expand=True)
        app.dataset_picker.bind('<<ComboboxSelected>>',lambda e:app.annotation_batch_changed())
        button(dataset_bar,'追加批次',lambda:app.open_dialog(append=True)).pack(side='right',padx=(6,0))
        button(dataset_bar,'训练记录',lambda:show_history(root)).pack(side='right',padx=(6,0))
        app.dataset_picker.configure(width=10)
        for bar in (searchbar,dataset_bar):
            for control in bar.winfo_children():
                if isinstance(control,ttk.Button):control.configure(width=-1)
    if client:
        dates=tk.Frame(search_panel,bg=BG);dates.pack(fill='x',pady=(6,0))
        text(dates,'日期 YYYY-MM-DD',9,color=MUTED,bg=BG).pack(side='left',padx=(0,7))
        for index,var in enumerate((app.start_date,app.end_date)):
            if index:text(dates,'到',9,color=MUTED,bg=BG).pack(side='left',padx=6)
            date_input=ttk.Entry(dates,textvariable=var,width=12);date_input.pack(side='left')
            date_input.bind('<Return>',lambda e:app.apply_filters())
        button(dates,'筛选日期',app.apply_filters).pack(side='left',padx=6)
        ttk.Checkbutton(dates,text='只用拍摄时间',variable=app.capture_only,
                        command=app.apply_filters).pack(side='left')
    scope_bar=tk.Frame(center,bg=BG)
    scope_bar.grid(row=2,column=0,sticky='ew',pady=(0,8))
    if annotation:
        app.sort_picker=ttk.Combobox(scope_bar,textvariable=app.sort_order,state='readonly',width=14,
            values=('默认','最后操作时间','照片从新到旧','照片从旧到新','文件名','预测分从低到高'))
        app.sort_picker.pack(side='right')
        app.sort_picker.bind('<<ComboboxSelected>>',lambda e:app.change_sort())
        text(scope_bar,'排序',9,color=MUTED,bg=BG).pack(side='right',padx=(6,5))
    app.filter_summary=text(scope_bar,'',9,color=MUTED,bg=BG,width=1 if annotation else 0)
    app.filter_summary.pack(side='left',fill='x',expand=True)
    app.batch_bar=tk.Frame(center,bg=TINT,padx=10,pady=6);app.batch_bar.grid(row=3,column=0,sticky='ew',pady=(0,10))
    app.selection_label=text(app.batch_bar,'',10,True,ACCENT,TINT);app.selection_label.pack(side='left',padx=(0,10))
    for state in ['保留','待清理','未决定']:button(app.batch_bar,state,lambda value=state:app.batch_status(value)).pack(side='left',padx=2)
    button(app.batch_bar,'取消选择',app.clear_selection).pack(side='right')
    area=tk.Frame(center,bg=BG);area.grid(row=4,column=0,sticky='nsew')
    app.grid_canvas=tk.Canvas(area,bg=BG,highlightthickness=0)
    scroll=ttk.Scrollbar(area,orient='vertical',command=app.grid_canvas.yview);scroll.pack(side='right',fill='y')
    app.grid_canvas.configure(yscrollcommand=scroll.set);app.grid_canvas.pack(fill='both',expand=True)
    app.grid=tk.Frame(app.grid_canvas,bg=BG)
    grid_window=app.grid_canvas.create_window((0,0),window=app.grid,anchor='nw')
    app.grid.bind('<Configure>',lambda e:app.grid_canvas.configure(scrollregion=app.grid_canvas.bbox('all')))
    app.grid_canvas.bind('<Configure>',lambda e:app.grid_canvas.itemconfigure(grid_window,width=e.width))
    bind_scroll(app,app.grid,app.grid_canvas);bind_scroll(app,app.grid_canvas,app.grid_canvas)
    footer=tk.Frame(center,bg=BG);footer.grid(row=5,column=0,sticky='ew',pady=(12,0))
    if not annotation:button(footer,'选择本页',app.select_page).pack(side='left',padx=(0,6))
    app.undo_button=button(footer,'撤销  Ctrl+Z' if annotation else '撤销',app.undo_last)
    app.undo_button.pack(side='left',padx=(0,6))
    if annotation:
        app.undo_button.configure(width=-1,padding=(8,7))
        app.redo_button=button(footer,'重做  Ctrl+Y',app.redo_last)
        app.redo_button.pack(side='left',padx=(0,6))
        for key in 'zZyY':
            root.bind(f'<Control-{key}>',app.keyboard_history)
        button(footer,'最近操作',app.recent_annotations).pack(side='left')
    app.next_page=button(footer,'下一页 →',lambda:app.turn(1))
    app.next_page.pack(side='right')
    app.pages=text(footer,'',9,color=MUTED,bg=BG)
    app.pages.pack(side='right',padx=10)
    app.prev_page=button(footer,'← 上一页',lambda:app.turn(-1))
    app.prev_page.pack(side='right')
    if annotation:
        for item in footer.winfo_children():
            if isinstance(item,ttk.Button):item.configure(width=-1,padding=(6,7))
        app.pages.pack_configure(padx=4)
        def fit_actions(event):
            compact=event.width<650
            app.undo_button.configure(text='撤销' if compact else '撤销  Ctrl+Z')
            app.redo_button.configure(text='重做' if compact else '重做  Ctrl+Y')
        footer.bind('<Configure>',fit_actions,add='+')
    inspector_shell = tk.Frame(content, bg=WHITE, width=370, highlightbackground=LINE, highlightthickness=1)
    inspector_shell.grid(row=0, column=2, sticky='ns')
    inspector_shell.pack_propagate(False)
    inspector_canvas = tk.Canvas(inspector_shell, bg=WHITE, highlightthickness=0)
    inspector_scroll = ttk.Scrollbar(inspector_shell, orient='vertical', command=inspector_canvas.yview)
    inspector_scroll.pack(side='right', fill='y')
    inspector_canvas.configure(yscrollcommand=inspector_scroll.set)
    inspector_canvas.pack(fill='both', expand=True)
    inspector = tk.Frame(inspector_canvas, bg=WHITE)
    inspector_window = inspector_canvas.create_window((0, 0), window=inspector, anchor='nw')

    def size_inspector(_event=None):
        width = inspector_canvas.winfo_width()
        height = max(inspector_canvas.winfo_height(), inspector.winfo_reqheight())
        inspector_canvas.itemconfigure(inspector_window, width=width, height=height)
        inspector_canvas.configure(scrollregion=(0, 0, width, height))

    inspector_canvas.bind('<Configure>', size_inspector)
    inspector.bind('<Configure>', size_inspector)
    bind_scroll(app, inspector, inspector_canvas)
    bind_scroll(app, inspector_canvas, inspector_canvas)
    inspector.columnconfigure(0,weight=1);inspector.rowconfigure(3,weight=1,minsize=155)
    head=tk.Frame(inspector,bg=WHITE);head.grid(row=0,column=0,sticky='ew',padx=16,pady=(16,4))
    app.info=text(head,'选择一张照片',12,True);app.info.pack(side='left')
    button(head,'→',lambda:app.navigate(1)).pack(side='right');button(head,'←',lambda:app.navigate(-1)).pack(side='right',padx=3)
    if annotation:
        button(head,'查看原图  F11',lambda:open_original(app)).pack(side='right',padx=3)
        for control in head.winfo_children():
            if isinstance(control,ttk.Button):control.configure(width=-1,padding=(7,6))
    app.inspector_caption=text(inspector,'',9,color=MUTED,wraplength=325);app.inspector_caption.grid(row=1,column=0,sticky='w',padx=16,pady=(0,12))
    compare=tk.Frame(inspector,bg='#F9FBFE',highlightbackground=LINE,highlightcolor=LINE,highlightthickness=1,padx=10,pady=10)
    compare.grid(row=2,column=0,sticky='ew',padx=14,pady=(0,10))
    text(compare,'标注 ↔ 模型预测',11,True,bg='#F9FBFE').pack(fill='x',pady=(0,9))
    app.comparison_body=tk.Frame(compare,bg='#F9FBFE',height=96);app.comparison_body.pack(fill='x');app.comparison_body.pack_propagate(False)
    app.comparison_left=tk.Frame(app.comparison_body,bg='#F9FBFE');app.comparison_left.place(relx=0,rely=0,relwidth=.5,relheight=1)
    app.comparison_right=tk.Frame(app.comparison_body,bg='#F9FBFE');app.comparison_right.place(relx=.5,rely=0,relwidth=.5,relheight=1)
    tk.Frame(app.comparison_body,bg=LINE).place(relx=.5,x=-1,rely=.03,relheight=.9,width=1)
    app.reference_caption=text(app.comparison_left,'参考标注',8,color=MUTED,bg='#F9FBFE',width=1);app.reference_caption.pack(fill='x',padx=(0,10))
    text(app.comparison_right,'模型预测',8,color=MUTED,bg='#F9FBFE',width=1).pack(fill='x',padx=(12,0))
    app.reference_label=text(app.comparison_left,'—',10,True,bg='#F9FBFE',width=1);app.reference_label.pack(fill='x',padx=(0,10),pady=(5,4))
    app.model_label=text(app.comparison_right,'—',10,True,ACCENT,'#F9FBFE',width=1);app.model_label.pack(fill='x',padx=(12,0),pady=(5,4))
    app.comparison_badge=text(app.comparison_left,'',9,color=MUTED,bg='#F9FBFE',width=1);app.comparison_badge.pack(fill='x',padx=(0,10))
    app.prediction_score=text(app.comparison_right,'',8,color=MUTED,bg='#F9FBFE',width=1);app.prediction_score.pack(fill='x',padx=(12,0))
    app.prediction_version=text(app.comparison_right,'',8,color=MUTED,bg='#F9FBFE',width=1);app.prediction_version.pack(fill='x',padx=(12,0))
    preview=tk.Frame(inspector,bg='#EDF0F6');preview.grid(row=3,column=0,sticky='nsew',padx=14,pady=(0,12))
    app.canvas=tk.Canvas(preview,bg='#EDF0F6',height=140,width=320,highlightthickness=0)
    scroll=ttk.Scrollbar(preview,orient='vertical',command=app.canvas.yview);scroll.pack(side='right',fill='y')
    app.canvas.configure(yscrollcommand=scroll.set);app.canvas.pack(fill='both',expand=True)
    bind_scroll(app,app.canvas,app.canvas)
    if annotation:
        install_resize(app,content,sidebar_shell,inspector_shell)
        app.canvas.configure(cursor='hand2')
        app.canvas.bind('<Button-1>',lambda e:open_original(app))
        root.bind('<F11>',lambda e:open_original(app) if app.section=='标注' else None)
    bottom=tk.Frame(inspector,bg=WHITE);bottom.grid(row=4,column=0,sticky='ew',padx=16,pady=(0,16))
    bottom.bind('<Configure>', size_inspector)
    statuses=tk.Frame(bottom,bg=WHITE);app.status_buttons={}
    if not annotation:statuses.pack(fill='x',pady=(0,12))
    for value in ['保留','待清理','未决定']:
        b=button(statuses,value,lambda s=value:app.set_current_status(s));b.pack(side='left',expand=True,fill='x',padx=2);app.status_buttons[value]=b
    app.review_panel=tk.Frame(bottom,bg=WHITE);app.review_panel.pack(fill='x')
    line=tk.Frame(app.review_panel,bg=WHITE);line.pack(fill='x')
    text(line,'主分类' if annotation else '修正参考类别',10,True).pack(side='left');app.review_badge=text(line,'',9,color='#A7731E');app.review_badge.pack(side='right')
    app.category_picker=ttk.Combobox(app.review_panel,textvariable=app.label,values=['', *map(category_title,ANNOTATION_TAGS)],state='readonly')
    app.category_picker.pack(fill='x',pady=(7,5))
    app.category_note=text(app.review_panel,'',9,color=MUTED,wraplength=280,justify='left')
    if annotation:help_icon(line,lambda:app.category_note.cget('text')).pack(side='left',padx=6)
    else:app.category_note.pack(fill='x',pady=(0,7))
    app.category_note.bind('<Configure>',lambda e:app.category_note.configure(wraplength=max(120,e.width-8)))
    heading(app.review_panel,'分类标签','可多选。自己填写多个标签时，用分号隔开。',9).pack(fill='x',pady=(3,2))
    app.tag_choices=tk.Frame(app.review_panel,bg=WHITE)
    app.tag_choices.pack(fill='x')
    app.loading_tags=False
    app.local_tags=tk.StringVar(master=app.root)
    app.tag_entry=ttk.Entry(app.review_panel,textvariable=app.local_tags)
    app.tag_entry.pack(fill='x',pady=(4,6))
    app.predicted_tags=text(app.review_panel,'',9,color=MUTED,wraplength=315,justify='left')
    app.predicted_tags.pack(fill='x',pady=(0,5))
    ttk.Separator(app.review_panel).pack(fill='x',pady=(0,4))
    common=tk.Frame(app.review_panel,bg=WHITE)
    common.pack(fill='x',pady=(0,5))
    text(common,'通用标签',9,True,color=ACCENT).grid(row=0,column=0,rowspan=2,padx=(0,10))
    app.common_vars={}
    app.common_checks={}
    for index,tag in enumerate(COMMON_TAGS):
        flag=tk.BooleanVar(master=app.root)
        check=ttk.Checkbutton(common,text=tag,variable=flag,style='Compact.TCheckbutton',
                              command=lambda t=tag,v=flag:set_tag(app,t,v.get()))
        check.grid(row=index//2,column=1+index%2,sticky='w',padx=(0,5))
        app.common_vars[tag]=flag
        app.common_checks[tag]=check
    app.quote_tag=app.common_vars['语录']
    app.quote_check=app.common_checks['语录']
    app.local_tags.trace_add('write',lambda *_:edit_local_tags(app))
    app.tag_vars={}
    app.label.trace_add('write',lambda *_:refresh_tag_choices(app))
    app.tags.trace_add('write',lambda *_:sync_tag_choices(app))
    refresh_tag_choices(app)
    app.reason_label=text(app.review_panel,'',9,color=MUTED,wraplength=318,justify='left');app.reason_label.pack(fill='x',pady=(0,7))
    if annotation:
        app.review_next_button=button(app.review_panel,'确认并下一张  →',app.review_next,True)
        app.review_next_button.pack(fill='x')
        app.dispute_next_button=button(app.review_panel,'标为争议并下一张',lambda:app.review_next(dispute=True))
        app.dispute_next_button.pack(fill='x',pady=(5,8))
    else:
        ttk.Checkbutton(app.review_panel,text='有争议，留待讨论',variable=app.disputed).pack(anchor='w',pady=(0,8))
        app.review_next_button=button(app.review_panel,'保存并查看下一张  →',app.review_next,True)
        app.review_next_button.pack(fill='x')
        controls=tk.Frame(app.review_panel,bg=WHITE);controls.pack(fill='x',pady=(6,8))
        button(controls,'只保存修改',app.save_active).pack(side='left',fill='x',expand=True)
        button(controls,'确认当前分类',app.confirm_label).pack(side='left',fill='x',expand=True,padx=(6,0))
    app.technical_toggle=button(bottom,'更多信息  ▾',app.toggle_details);app.technical_toggle.pack(fill='x',pady=(4,0))
    app.technical_panel=tk.Frame(bottom,bg=WHITE)
    if annotation:
        button(app.technical_panel,'只保存修改',app.save_active).pack(anchor='w')
    app.technical_info=text(app.technical_panel,'',8,color=MUTED,wraplength=318,justify='left');app.technical_info.pack(fill='x',pady=(8,5))
    text(app.technical_panel,'近似组 ID',9,color=MUTED).pack(anchor='w')
    ttk.Entry(app.technical_panel,textvariable=app.group).pack(fill='x',pady=(2,5))
    app.summary=text(root,'',9,color=MUTED,bg=BG);app.summary.pack(fill='x',padx=22,pady=(0,10))
    root.bind('<Control-s>',lambda e:app.save_active() if getattr(app,'section','标注')=='标注' else None)
    root.bind('<Left>',lambda e:app.keyboard_navigate(-1) if getattr(app,'section','标注')=='标注' else None)
    root.bind('<Right>',lambda e:app.keyboard_navigate(1) if getattr(app,'section','标注')=='标注' else None)
    root.protocol('WM_DELETE_WINDOW',app.close)

def grid_specs(app):
    canvas=app.grid_canvas
    width=canvas.winfo_width()
    if width<100:width=720
    target={'紧凑':220,'标准':310,'大图':460,'特大':680}[app.tile_size.get()]
    columns=max(1,min(12,(width+target//2)//target,width//210))
    if app.tile_size.get()=='特大' and width<1100:columns=1
    # Round down to reuse cached tiles across small sash movements.
    w=max(144,min(960,(width//columns-32)//16*16))
    h=min(640,round(w*.75))
    limit=app.page_limit.get()
    rows=max(2,(canvas.winfo_height()+h+179)//(h+180))
    size=min(48,columns*rows) if limit=='自动' else int(limit)
    return columns,w,h,size


def reveal_card(app,index):
    card=app.card_widgets.get(index)
    if card is None:return
    canvas=app.grid_canvas
    y=card.winfo_y()-5
    top=canvas.canvasy(0)
    height=canvas.winfo_height()
    bottom=y+min(height,card.winfo_height()+10)
    if y<top or bottom>top+height:
        canvas._pixel_scroller.close()
        canvas.yview_moveto((y if y<top else bottom-height)/max(1,app.grid.winfo_height()))


def reflow(app):
    specs=grid_specs(app)
    if specs==getattr(app,'grid_specs',None):return
    start=app.page*app.page_size
    anchor=app.active if app.active in app.card_widgets else next(iter(app.card_widgets),None)
    if anchor in app.visible:start=app.visible.index(anchor)
    app.page=start//specs[-1]
    render(app)
    if getattr(app,'reveal_timer',None):
        app.root.after_cancel(app.reveal_timer)
    app.reveal_timer=app.root.after_idle(lambda:reveal_card(app,anchor))


def install_resize(app,content,left,right):
    left.pack_propagate(False)
    left.configure(width=210)
    # Leave room for search and paging controls when restoring a maximized window.
    def constrain(event=None):
        available=max(500,content.winfo_width()-512)
        lw=min(int(left['width']),available-330)
        left.configure(width=lw)
        right.configure(width=min(int(right['width']),available-lw))
    content.bind('<Configure>',constrain,add='+')
    def cancel_reveal(event):
        if getattr(app,'reveal_timer',None):
            app.root.after_cancel(app.reveal_timer)
    content.bind('<Destroy>',cancel_reveal,add='+')
    for column,pane,minimum,sign,default in [(0,left,170,1,210),(1,right,330,-1,370)]:
        grip=tk.Frame(content,width=16,bg=BG,cursor='sb_h_double_arrow')
        grip.grid(row=0,column=column,sticky='nse')
        line=tk.Frame(grip,bg='#B8C2D8',cursor='sb_h_double_arrow')
        line.place(relx=.5,rely=.5,width=4,height=70,anchor='center')
        def start(e,p=pane):
            p.drag_origin=e.x_root,p.winfo_width()
        def move(e,p=pane,low=minimum,direction=sign):
            x,initial=p.drag_origin
            other=right if p is left else left
            maximum=content.winfo_width()-512-other.winfo_width()
            p.configure(width=max(low,min(maximum,initial+direction*(e.x_root-x))))
        def reset(e,p=pane,w=default):
            p.configure(width=w)
            constrain()
            p.drag_origin=e.x_root,int(p['width'])
        for widget in (grip,line):
            widget.bind('<Button-1>',start)
            widget.bind('<B1-Motion>',move)
            widget.bind('<Double-Button-1>',reset)
            widget.bind('<Enter>',lambda e,l=line:l.configure(bg=ACCENT))
            widget.bind('<Leave>',lambda e,l=line:l.configure(bg='#B8C2D8'))
    def debounce(widget,callback):
        timer=None
        def schedule(event):
            nonlocal timer
            if timer:widget.after_cancel(timer)
            timer=widget.after(160,callback)
        def cancel(event):
            if timer:widget.after_cancel(timer)
        widget.bind('<Destroy>',cancel,add='+')
        widget.bind('<Configure>',schedule,add='+')
    debounce(app.grid_canvas,lambda:reflow(app))
    debounce(app.canvas,lambda:app.preview(app.rows[app.active]['path']) if app.active is not None else None)


def open_original(app):
    from tkinter import messagebox
    if app.active is None:
        messagebox.showinfo('查看原图','请先选择一张照片。',parent=app.root)
        return
    try:
        with Image.open(app.rows[app.active]['path']) as source:
            photo=ImageOps.exif_transpose(source).convert('RGB')
    except Exception as exc:
        messagebox.showerror('无法打开原图',str(exc),parent=app.root)
        return
    win=tk.Toplevel(app.root)
    win.title(f'照片 {app.active+1:03d} · 原图  {photo.width} × {photo.height}')
    win.geometry('1000x700')
    win.state('zoomed')
    bar=tk.Frame(win,bg=WHITE,padx=12,pady=8)
    bar.pack(fill='x')
    view=tk.Canvas(win,bg='#171B25',highlightthickness=0,cursor='fleur')
    view.pack(fill='both',expand=True)
    status=text(bar,'',10,True)
    status.pack(side='left',padx=12)
    scale=1
    fit=True
    cx,cy=photo.width/2,photo.height/2

    def draw(event=None):
        nonlocal scale,cx,cy
        w,h=view.winfo_width(),view.winfo_height()
        if fit:scale=min(1,w/photo.width,h/photo.height)
        # Render only the visible rectangle, even at high magnification.
        sw,sh=min(photo.width,w/scale),min(photo.height,h/scale)
        cx=max(sw/2,min(photo.width-sw/2,cx))
        cy=max(sh/2,min(photo.height-sh/2,cy))
        box=(max(0,cx-sw/2),max(0,cy-sh/2),min(photo.width,cx+sw/2),min(photo.height,cy+sh/2))
        size=max(1,round(sw*scale)),max(1,round(sh*scale))
        tile=photo.resize(size,Image.Resampling.NEAREST if scale>=1 else Image.Resampling.BILINEAR,box)
        view.photo=ImageTk.PhotoImage(tile,master=win)
        view.delete('all')
        view.create_image(w//2,h//2,image=view.photo)
        status.configure(text=f'{scale:.1%}')

    def zoom(value,event=None):
        nonlocal scale,fit,cx,cy
        fit=value is None
        if not fit:
            new=min(8,max(min(.05,view.winfo_width()/photo.width,view.winfo_height()/photo.height),value))
            if event:
                cx+=(event.x-view.winfo_width()/2)*(1/scale-1/new)
                cy+=(event.y-view.winfo_height()/2)*(1/scale-1/new)
            scale=new
        draw()

    def pan(e):
        nonlocal cx,cy
        x,y=view.origin
        cx-=(e.x-x)/scale
        cy-=(e.y-y)/scale
        view.origin=e.x,e.y
        draw()

    for title,action in [('适应窗口',lambda:zoom(None)),('100%',lambda:zoom(1)),
                         ('−',lambda:zoom(scale/1.25)),('＋',lambda:zoom(scale*1.25))]:
        button(bar,title,action).pack(side='left',padx=2)
    button(bar,'关闭  Esc',win.destroy).pack(side='right')
    help_icon(bar,'滚动鼠标滚轮缩放，按住鼠标拖动查看细节。').pack(side='left',padx=8)
    view.bind('<Configure>',draw)
    view.bind('<MouseWheel>',lambda e:zoom(scale*(1.25 if e.delta>0 else .8),e))
    view.bind('<Button-1>',lambda e:setattr(view,'origin',(e.x,e.y)))
    view.bind('<B1-Motion>',pan)
    win.bind('<Escape>',lambda e:win.destroy())
    win.bind('<F11>',lambda e:win.destroy())
    win.grab_set()
    view.focus_set()


def render(app):
    counts=Counter(r['sha256'] for r in app.rows if r['sha256'])
    annotation = app.workspace == 'annotation'
    if annotation:
        app.undo_button.configure(state='normal' if app.undo else 'disabled')
        app.redo_button.configure(state='normal' if app.redo else 'disabled')
        tags = {tag for row in app.rows for tag in split_tags(row['tags'])}
        app.tag_picker.configure(values=['',*COMMON_TAGS, *(['疑似打卡组'] if any(r.get('checkin_group') for r in app.rows) else []), *(['连续字幕组'] if any(r.get('clip_sequence') for r in app.rows) else []), *sorted(tags-set(COMMON_TAGS))])
    app._view_generation+=1
    for w in app.grid.winfo_children():w.destroy()
    app.photos.clear();app.card_widgets.clear()
    width=app.grid_canvas.winfo_width();width=width if width>100 else 720
    if annotation:
        app.grid_specs=grid_specs(app)
        columns,thumb_width,thumb_height,app.page_size=app.grid_specs
    else:
        columns=max(2,min(4,width//225));thumb_width=max(140,min(240,width//columns-24));thumb_height=150
    size=app.page_size
    total=max(1,(len(app.visible)+size-1)//size)
    app.page=min(app.page,total-1)
    compact=annotation and width<620
    app.pages.config(text=f'{app.page+1}/{total} 页'+(f' · {size} 张/页' if annotation and not compact else ''))
    if annotation:
        app.prev_page.config(text='←' if compact else '← 上一页')
        app.next_page.config(text='→' if compact else '下一页 →')
    placeholder=ImageTk.PhotoImage(Image.new('RGB',(thumb_width,thumb_height),'#F0F2F7'),master=app.root)
    app.photos.append(placeholder)
    for slot,i in enumerate(app.visible[app.page*size:(app.page+1)*size]):
        row=app.rows[i];active=i==app.active
        card=tk.Frame(app.grid,bg=WHITE,highlightthickness=2 if active else 1,highlightbackground=ACCENT if active else LINE,padx=8,pady=8)
        card.grid(row=slot//columns,column=slot%columns,sticky='nsew',padx=4,pady=5);app.card_widgets[i]=card
        top=tk.Frame(card,bg=WHITE);top.pack(fill='x',pady=(0,6))
        if annotation:
            number=text(top,f'照片 {i+1:03d}',9,True);number.pack(side='left')
            number.bind('<Button-1>',lambda e,n=i:app.show(n))
        else:
            flag=tk.BooleanVar(value=i in app.selected)
            ttk.Checkbutton(top,text=f'照片 {i+1:03d}',variable=flag,command=lambda n=i,v=flag:app.toggle(n,v.get())).pack(side='left')
        if annotation:
            state=app.annotation_state(row)
            color={'confirmed':'#23815F','disputed':'#BD5327','error':'#C43F45','review':'#A7731E'}.get(state,MUTED)
            text(top,app.annotation_states[state],8,color=color).pack(side='right')
        elif app.mode.get()=='复核标注' and row.get('label_source','').startswith('ai') and row.get('label_review')!='confirmed':
            text(top,'待复核',8,color='#A7731E').pack(side='right')
        image=tk.Label(card,image=placeholder,bg=WHITE,cursor='hand2');image.pack(fill='x')
        if annotation:
            image.bind('<Button-1>',lambda e,n=i:app.show(n) if app.active!=n else None)
            image.bind('<Double-Button-1>',lambda e,n=i:open_original(app) if app.active==n else None)
        else:
            image.bind('<Button-1>',lambda e,n=i:app.show(n))
        generation=app._view_generation
        def loaded(key,tile,widget=image,version=generation):
            if version!=app._view_generation:return
            try:
                if not widget.winfo_exists():return
                if tile is None:widget.configure(text='无法读取图片',image='');return
                if key not in app.thumb_cache:
                    app.thumb_cache[key]=ImageTk.PhotoImage(tile,master=app.root)
                    if len(app.thumb_cache)>96:app.thumb_cache.popitem(last=False)
                photo=app.thumb_cache[key];widget.configure(image=photo);widget.photo=photo
            except tk.TclError:pass
        try:
            path=Path(row['path']);stat=path.stat();key=(str(path),stat.st_mtime_ns,stat.st_size,thumb_width,thumb_height)
            if key in app.thumb_cache:image.configure(image=app.thumb_cache[key]);image.photo=app.thumb_cache[key]
            else:app.thumb_loader.request(path,thumb_width,thumb_height,loaded)
        except OSError:image.configure(text='无法读取图片',image='')
        mismatch=annotation_comparison(row['label'], row['prediction'], row.get('prediction_model','')) == 'different'
        for caption,field,color in [('标注','label',INK),('预测','prediction','#B65A32' if mismatch else ACCENT)]:
            line=tk.Frame(card,bg=WHITE);line.pack(fill='x',pady=(6 if field=='label' else 2,0))
            text(line,caption,8,color=MUTED).pack(side='left',padx=(0,7))
            value=text(line,category_title(row[field]) or '—',10,True,color);value.pack(side='left');value.bind('<Button-1>',lambda e,n=i:app.show(n))
        if mismatch:text(card,'标注与预测不同',8,color='#B65A32').pack(anchor='w',pady=(3,0))
        if annotation:
            tag_text=' · '.join(filter(None,[row.get('checkin_group'),row.get('clip_sequence'),*split_tags(row['tags'])]))
            label=text(card,tag_text or '暂无标签',8,color=ACCENT if tag_text else MUTED,wraplength=thumb_width)
            label.pack(fill='x',pady=(3,0))
            label.bind('<Button-1>',lambda e,n=i:app.show(n))
        meta=f"{int(row['bytes'] or 0)/1024**2:.1f} MB"
        if app.workspace == 'client' and (row['taken_at'] or row['modified_at']):
            meta=f"{(row['taken_at'] or row['modified_at'])[:10]}  ·  {meta}"
        if annotation and len(app.manifest_ranges)>1:
            meta=f'{app.row_sources[i].parent.name}  ·  {meta}'
        if int(row['height'] or 0)>int(row['width'] or 1)*2.7:meta+='  ·  长图'
        if not annotation and row['status']!='未决定':meta+='  ·  '+row['status']
        if row['sha256'] and counts[row['sha256']]>1:meta+='  ·  重复'
        if annotation and app.applied_order=='最后操作时间':
            stamp=row.get('annotated_at','')
            meta='操作于 '+stamp[:19] if stamp else '暂无操作记录'
        text(card,meta,8,color=MUTED).pack(fill='x')
    for c in range(max(columns,app.grid.grid_size()[0])):
        app.grid.columnconfigure(c,weight=int(c<columns),uniform='cards' if c<columns else '')
    category = category_title(app.category.get()) if app.category.get() != '全部' else '全部照片'
    app.section_title.config(text=app.annotation_states[app.annotation_queue] if annotation else category)
    app.section_count.config(text=f'{len(app.visible)} 张')
    scope=[category, ' + '.join(app.active_checks()) or '全部检查']
    if annotation:
        if app.tag_filter.get():scope.append('标签 '+app.tag_filter.get())
        if app.dataset.get()!='全部批次':scope.append(app.dataset.get())
    else:
        scope.append(' / '.join(app.active_states()) or '全部状态')
        if any(app.date_range):scope.append(' 至 '.join(value or '不限' for value in app.date_range))
        if app.workspace=='client' and app.capture_only.get():scope.append('仅拍摄时间')
    app.filter_summary.config(text=('  ·  '.join(scope) if annotation else '当前范围：'+'  ·  '.join(scope)))
    if not app.rows:app.section_count.config(text='暂无图片')
    elif not app.visible:app.section_count.config(text='暂无照片')
    category_field = 'prediction' if app.class_source.get() == '模型预测' else 'label'
    rows=app.category_scope if annotation else app.rows
    nav_counts=Counter(annotation_category(r[category_field]) for r in rows)
    nav_counts['全部']=len(rows)
    if annotation:
        for key,(frame,b,label) in app.annotation_buttons.items():
            active=key==app.annotation_queue
            bg=TINT if active else WHITE
            count=sum(app.batch_counts.values()) if key is None else app.batch_counts[key]
            fg=ACCENT if active else INK if count else MUTED
            frame.configure(bg=bg)
            b.configure(bg=bg,fg=fg)
            label.configure(text=str(count),bg=bg,fg=fg)
    for value,(frame,b,label) in app.nav_buttons.items():
        selected=value==app.category.get();bg=TINT if selected else WHITE;fg=ACCENT if selected else MUTED
        frame.configure(bg=bg);b.configure(bg=bg,fg=fg);label.configure(text=str(nav_counts[value]),bg=bg,fg=fg)
        frame.grid()
    app.library_summary.config(text=f'当前范围共 {len(rows)} 张' if annotation else f'全库共 {len(rows)} 张')
    app.selection_label.config(text=f'已选 {len(app.selected)} 张')
    if app.selected:app.batch_bar.grid()
    else:app.batch_bar.grid_remove()
    for value,b in app.mode_buttons.items():b.configure(bg=WHITE if value==app.mode.get() else BG,fg=ACCENT if value==app.mode.get() else MUTED)
    if app.mode.get()=='复核标注':app.review_panel.pack(fill='x',before=app.technical_toggle)
    else:app.review_panel.pack_forget()

def inspector(app,row):
    if app.workspace=='annotation':
        app.review_next_button.config(state='normal')
        app.dispute_next_button.config(state='normal')
    index=app.active+1
    app.info.config(text=f'照片 {index:03d}')
    size=int(row['bytes'] or 0)/1024**2
    caption=f"{row['width']} × {row['height']}  ·  {size:.1f} MB"
    if app.workspace=='client' and (row['taken_at'] or row['modified_at']):
        caption+=f"\n{row['taken_at'] or row['modified_at']} · {row['date_source']}"
    if app.workspace=='annotation':
        caption+=f'\n{app.row_sources[app.active].parent.name}'
        if row.get('annotated_at'):
            caption+='\n最后操作  '+row['annotated_at'][:19]
    if app.workspace=='annotation' and row.get('source_member'):
        caption+='\n来源成员  '+row['source_member'][:60]
    app.inspector_caption.config(text=caption)
    reviewed=row.get('label_review')=='confirmed'
    ai=row.get('label_source','').startswith('ai')
    app.reference_caption.config(text='AI初标 · 未复核' if ai and not reviewed else '人工复核标注' if reviewed else '参考标注 · 未复核')
    app.reference_label.config(text=category_title(row['label']) or '未标注')
    app.model_label.config(text=category_title(row['prediction']) or '未预测')
    comparison = annotation_comparison(row['label'], row['prediction'], row.get('prediction_model',''))
    badge = {'different': ('标注与预测不同', '#B65A32'), 'same': ('主分类一致', '#328768'),
             'uncovered': ('旧模型无此类别', MUTED), '': ('等待标注 / 预测', MUTED)}
    caption, color = badge[comparison]
    app.comparison_badge.config(text=caption, fg=color)
    try:app.prediction_score.config(text=f"模型分数 {float(row['score']):.0%}")
    except ValueError:app.prediction_score.config(text='')
    app.prediction_version.config(text=(compact_model_version(row['prediction_model']) or '版本未记录') if row['prediction'] else '')
    from dataset_tools import is_disputed
    review_state='有争议' if is_disputed(row) else '已人工确认' if reviewed else '待确认'
    app.review_badge.config(text=review_state,fg='#328768' if review_state=='已人工确认' else '#A7731E')
    note=row.get('label_note','').replace('手写与文档',category_title('学习与笔记'))
    for key,title in CATEGORY_TITLES.items():
        note=note.replace(key,category_title(key))
    if row.get('origin_records'):
        import json
        try:
            origins=json.loads(row['origin_records'])
            prior=list(dict.fromkeys(x['member']+' · '+category_title(x['label']) for x in origins))
            note=('原标注  '+' / '.join(prior)+'\n'+note).strip()
        except (ValueError,TypeError,KeyError):pass
    app.reason_label.config(text=note or '')
    for value,b in app.status_buttons.items():b.configure(style='Primary.TButton' if row['status']==value else 'TButton')
    details=f"文件：{Path(row['path']).name}\n来源：{row.get('label_source') or '未记录'}\n{row['error']}"
    if app.workspace=='annotation':
        details+=f'\n清单：{app.row_sources[app.active]}'
    if row['prediction_model']:details+=f"\n主分类模型：{row['prediction_model']}"
    if tag_model_version(row):details+=f'\n标签模型：{tag_model_version(row)}'
    if app.workspace=='client' and row['source_album']:
        details+=f"\n相册：{row['source_album']}"
    app.technical_info.config(text=details)
