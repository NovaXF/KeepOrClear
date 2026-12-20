"""Navigation and workspace controls for the consumer album."""
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
from tk_runtime import tk
from album import ANNOTATION_TAGS, COMMON_TAGS, display_category
from album_colors import text_on
from album_style import ui_font
from album_archive import archive_files, load_head
from client_services import (PRIVATE, MODES, available_modes, load_json, write_json,
                             photo_key, analyse_tags)
from phone_album import ORIGINS

PAGES = ('手机相册','模型分类','分类结果','智能整理','设置')
ALL_TAGS = list(dict.fromkeys([*COMMON_TAGS,*(t for tags in ANNOTATION_TAGS.values() for t in tags)]))
CATEGORIES = list(map(display_category,ANNOTATION_TAGS))


class AlbumPages:
    def build_pages(self,body,settings_path):
        self.settings_path = settings_path
        self.active_page = 0
        self.nav = []
        self.icons = []
        self.rail = ttk.Frame(self.root,padding=(16,20,16,14),style='Rail.TFrame',width=228)
        self.rail.pack(side='left',fill='y',padx=(18,16),pady=18,before=body)
        self.rail.pack_propagate(False)
        self.logo = ttk.Label(self.rail,style='RailNote.TLabel')
        self.logo.pack()
        ttk.Label(self.rail,text='KeepOrClear',style='RailNote.TLabel',
                  font=('Microsoft YaHei UI',-22,'bold')).pack(pady=(4,0))
        ttk.Label(self.rail,text='- 留 删 之 间 -',style='RailNote.TLabel',
                  font=('Noto Sans SC',-13,'bold')).pack(pady=(3,15))
        for index,title in enumerate(PAGES):
            button = ttk.Button(self.rail,text=title,style='Nav.TButton',compound='left',
                                command=lambda i=index:self.switch_page(i))
            button.pack(side='bottom' if index==4 else 'top',fill='x',pady=4)
            self.nav.append(button)
        self.recycle = ttk.Button(self.rail,text='回收区',command=self.open_trash,style='Nav.TButton')
        self.recycle.pack(side='bottom',fill='x',pady=4)
        self.work = ttk.Frame(body,style='Canvas.TFrame')
        self.work.pack(fill='both',expand=True)
        self.top = ttk.Frame(self.work,style='Header.TFrame',padding=(21,15))
        self.top.pack(fill='x',pady=(0,12))
        self.mark = ttk.Frame(self.top,width=5,height=27,style='HeaderMark.TFrame')
        self.mark.pack(side='left',padx=(0,12))
        self.page_title = ttk.Label(self.top,text=PAGES[0],style='Heading.TLabel',font=ui_font(19))
        self.page_title.pack(side='left')
        self.reset_button = ttk.Button(self.top,style='Head.TButton',text='重置筛选',command=self.reset_filters)
        self.expanded = False
        self.expand_button = ttk.Button(self.top,style='Head.TButton',text='筛选照片',command=self.toggle_filters)
        self.section = self.label(self.top,'',size=10,bg='Header')
        self.section.pack(side='left',padx=18)
        self.summary = self.label(self.top,'',size=10,bg='Header')
        self.summary.pack(side='left',fill='x',expand=True)
        self.pages = [ttk.Frame(self.work,style='Surface.TFrame',padding=(14,10)) for _ in PAGES[:-1]]
        self.pages.append(ttk.Frame(self.work,style='Canvas.TFrame'))
        album,models,results,organize,viewport = self.pages
        self.settings_canvas = canvas = tk.Canvas(viewport,bg=self.colors.bg,highlightthickness=0,bd=0)
        scroll_settings = ttk.Scrollbar(viewport,command=canvas.yview)
        canvas.configure(yscrollcommand=scroll_settings.set,yscrollincrement=20)
        canvas.pack(side='left',fill='both',expand=True)
        settings = ttk.Frame(canvas,style='Canvas.TFrame')
        content = canvas.create_window(0,0,window=settings,anchor='nw')
        def fit_settings(event):
            width = canvas.winfo_width()
            if int(float(canvas.itemcget(content,'width'))) != width:
                canvas.itemconfigure(content,width=width)
            height = settings.winfo_reqheight()
            canvas.configure(scrollregion=(0,0,width,height))
            if height>canvas.winfo_height():
                if not scroll_settings.winfo_manager():
                    scroll_settings.pack(side='right',fill='y',before=canvas)
            else:
                scroll_settings.pack_forget()
                canvas.yview_moveto(0)
        canvas.bind('<Configure>',fit_settings)
        settings.bind('<Configure>',fit_settings)
        def scroll_page(event):
            if self.active_page==4 and not isinstance(event.widget,ttk.Combobox):
                if settings.winfo_reqheight()>canvas.winfo_height():
                    canvas.yview_scroll(-int(event.delta/120)*3,'units')
        self.root.bind('<MouseWheel>',scroll_page,add='+')
        line = ttk.Frame(album)
        line.pack(fill='x')
        self.origin = self.pick(line,ORIGINS,10)
        self.album = self.pick(line,['全部相册'],15)
        self.place = self.pick(line,['全部地点'],12)
        ttk.Button(line,text='添加地点',command=self.edit_place).pack(side='left')
        self.metadata_button = ttk.Button(line,text='读取时间与位置',command=self.read_metadata)
        self.metadata_button.pack(side='right')
        line = ttk.Frame(album)
        line.pack(fill='x',pady=(6,0))
        self.label(line,'日期',bg='Panel').pack(side='left',padx=(0,6))
        self.start = self.field(line)
        self.label(line,'至',bg='Panel').pack(side='left',padx=5)
        self.end = self.field(line)
        self.capture = tk.BooleanVar(master=self.root)
        ttk.Checkbutton(line,text='仅拍摄时间',style='Panel.TCheckbutton',variable=self.capture,
                        command=self.filter).pack(side='left',padx=8)
        ttk.Button(line,text='应用日期',command=self.filter).pack(side='left')
        self.date_hint = self.label(line,'YYYY-MM-DD',size=9,bg='Panel')
        self.date_hint.pack(side='left',padx=8)

        line = ttk.Frame(models)
        line.pack(fill='x')
        self.label(line,'分类权重',bg='Panel',bold=True).pack(side='left',padx=(0,8))
        self.weights = ttk.Combobox(line,state='readonly',width=25)
        self.weights.pack(side='left',padx=(0,6))
        self.weights.bind('<<ComboboxSelected>>',self.choose_weight)
        self.weight_files = archive_files(PRIVATE.parent.parent)
        self.standard_modes = {'内置 · '+MODES[k]:k for k in available_modes()}
        saved = load_json(settings_path).get('album_weight')
        self.custom = None
        if isinstance(saved,str) and Path(saved).is_absolute() and Path(saved).is_file():
            self.custom = Path(saved)
        self.populate_weights(self.custom)
        self.browse_button = ttk.Button(line,text='选择 .pt …',command=self.browse_weights)
        self.browse_button.pack(side='left')
        self.analysis_button = ttk.Button(line,text='开始分类',style='Album.Primary.TButton',command=self.analyse)
        self.analysis_button.pack(side='right')
        self.tag_button = ttk.Button(line,text='识别标签',command=self.run_tags)
        self.tag_button.pack(side='right',padx=6)
        self.weight_hint = self.label(models,'',size=9,bg='Panel')
        self.weight_hint.pack(fill='x',pady=(6,0))

        self.category = ttk.Combobox(results,state='readonly',values=['全部分类',*CATEGORIES])
        self.category.current(0)
        self.category_box = ttk.Frame(self.work,padding=12,style='Surface.TFrame')
        self.label(self.category_box,'十三分类',bold=True,bg='Panel').pack(fill='x',pady=(0,6))
        self.class_list = tk.Listbox(self.category_box,font=ui_font(),width=17,
                                     activestyle='none',highlightthickness=0,bd=0,exportselection=False)
        scroll = ttk.Scrollbar(self.category_box,command=self.class_list.yview)
        scroll.pack(side='right',fill='y')
        self.class_list.configure(yscrollcommand=scroll.set)
        self.class_list.pack(side='left',fill='both',expand=True)
        self.class_list.bind('<<ListboxSelect>>',self.pick_category)
        self.tag_filter = self.pick(results,['全部标签','有标签','无标签',*ALL_TAGS],13)
        self.review = self.pick(results,['全部状态','尚未分类','已有分类','模型分数低于 0.80','有位置信息'],17)
        self.version_filter = self.pick(results,['全部权重'],19)
        self.edit_tags_button = ttk.Button(results,text='为已选加标签',command=self.edit_tags)
        self.edit_tags_button.pack(side='right')
        for key,title,action in [('quality_button','找疑似废片',self.find_blurred),
                                 ('checkin_button','找打卡组',self.find_checkins),
                                 ('clip_button','找连续字幕',self.find_clips)]:
            button = ttk.Button(organize,text=title,command=action)
            button.pack(side='left',padx=(0,8))
            setattr(self,key,button)
        self.label(organize,'仅展示候选，不自动删除',size=9,bg='Panel').pack(side='left')

        from album_style import PALETTES
        from album_modes import open_center

        def setting(title,description):
            panel = ttk.Frame(settings,style='Surface.TFrame',padding=(22,12 if self.root.winfo_fpixels('1i')>120 else 18))
            panel.pack(fill='x',pady=(0,12))
            tools = ttk.Frame(panel)
            tools.pack(side='right',padx=(12,0))
            group = ttk.Frame(panel)
            group.pack(fill='both',expand=True)
            self.label(group,title,size=13,bold=True,bg='Panel').pack(anchor='w')
            hint = self.label(group,description,bg='Panel')
            hint.configure(justify='left',wraplength=420)
            hint.pack(anchor='w',pady=(5,0))
            group.bind('<Configure>',lambda e:hint.configure(wraplength=max(160,e.width-4)))
            return tools,group

        phone,device = setting('手机连接','通过 USB 连接安卓手机，在手机上允许 USB 调试。')
        self.connect_button = ttk.Button(phone,text='连接手机',style='Album.Primary.TButton',command=self.load)
        self.connect_button.pack()
        self.connection = ttk.Label(device,text='尚未连接',style='Status.TLabel',wraplength=460,justify='left')
        self.connection.pack(anchor='w',pady=(6,0))
        appearance,_ = setting('外观主题',f'预览和收藏 {len(PALETTES)} 套配色。')
        self.theme = tk.StringVar(self.root,value=self.theme_name)
        self.theme_button = ttk.Button(appearance,command=self.open_themes)
        self.theme_button.pack(side='left')
        self.paint_theme_button()
        model,_ = setting('内置模型','切换内置模式，测试本机推理速度。')
        self.mode_button = ttk.Button(model,text='AI 模型中心 · '+MODES.get(self.mode,'未安装'),
                                      command=lambda:open_center(self,settings_path))
        self.mode_button.pack()
        directory = ttk.Frame(settings,style='Surface.TFrame',padding=(22,16))
        directory.pack(fill='x')
        self.label(directory,'下载目录',size=13,bold=True,bg='Panel').pack(anchor='w',pady=(0,8))
        ttk.Button(directory,text='保存',command=self.save_folder).pack(side='right')
        ttk.Button(directory,text='选择文件夹',command=self.choose_download_directory).pack(side='right',padx=(10,8))
        self.destination_entry = ttk.Entry(directory,textvariable=self.download_directory)
        self.destination_entry.pack(fill='x',expand=True,side='left')
        self.destination_entry.bind('<FocusIn>',lambda e:canvas.yview_moveto(1))
        self.settings_feedback = ttk.Label(settings,style='CanvasNote.TLabel',wraplength=690)
        self.settings_feedback.pack(anchor='w',pady=(8,0))

        self.combos = (self.origin,self.album,self.place,self.review,self.weights,
                       self.version_filter,self.tag_filter,self.category)

        self.paint_navigation()

    def paint_navigation(self):
        from PIL import Image, ImageDraw, ImageTk
        p = self.colors
        from album_chrome import album_art
        self.settings_canvas.configure(bg=p.bg)
        album_art(self.logo,p,brand=True)
        self.class_list.configure(bg=p.panel,fg=p.ink,selectbackground=p.nav_active,selectforeground=text_on(p.nav_active))
        self.icons.clear()
        for i,button in enumerate(self.nav+[self.recycle]):
            active = i == self.active_page
            ink = text_on(p.nav_active) if active else p.nav_ink
            im = Image.new('RGBA',(84,60))
            d = ImageDraw.Draw(im)
            if i==0:
                d.rounded_rectangle((4,8,55,51),radius=7,outline=ink,width=5)
                d.ellipse((13,16,23,26),fill=ink)
                d.line([(6,44),(22,32),(30,38),(40,26),(54,42)],ink,5)
            elif i==1:
                for a,b in [(8,42),(30,12),(52,42)]:
                    d.line((a,b,30,31),ink,5)
                    d.ellipse((a-6,b-6,a+6,b+6),fill=ink)
                d.ellipse((22,23,38,39),fill=ink)
            elif i==2:
                for x in (5,33):
                    for y in (5,33):
                        d.rounded_rectangle((x,y,x+20,y+20),radius=4,outline=ink,width=5)
            elif i==3:
                d.polygon([(28,3),(35,23),(55,30),(35,37),(28,57),(21,37),(2,30),(21,23)],outline=ink,width=5)
                d.ellipse((45,4,55,14),fill=ink)
            elif i==4:
                for y,x in [(12,18),(30,40),(48,22)]:
                    d.line((4,y,54,y),ink,5)
                    d.ellipse((x-7,y-7,x+7,y+7),fill=ink)
            else:
                d.line([(10,17),(14,53),(46,53),(50,17)],ink,6)
                d.line((4,13,56,13),ink,6)
                d.line((20,5,40,5),ink,5)
                for x in (24,36):
                    d.line((x,24,x,43),ink,4)
            icon = ImageTk.PhotoImage(im.resize((32,23),Image.Resampling.LANCZOS),master=self.root)
            self.icons.append(icon)
            button.configure(image=icon,compound='left',style='Active.Nav.TButton' if active else 'Nav.TButton')

    def toggle_filters(self):
        self.expanded = not self.expanded
        self.arrange_workspace()

    def arrange_workspace(self):
        # The rail stays in place. Only the workspace owns the toolbars.
        settings = self.active_page==4
        connected = self.source is not None
        self.body.configure(padding=(0,18,18,0 if connected and not settings else 18))
        if connected and not settings:
            if not self.bottom.winfo_manager():
                self.bottom.pack(side='bottom',fill='x',before=self.body,padx=(0,18),pady=(10,18))
            self.reset_button.pack(side='right',before=self.summary)
            if not self.bar.winfo_manager():
                self.bar.pack(side='bottom',fill='x',pady=(7,0),before=self.grid)
        else:
            self.bottom.pack_forget()
            self.bar.pack_forget()
            self.reset_button.pack_forget()
        if self.active_page==0 and connected:
            self.expand_button.configure(text='收起筛选' if self.expanded else '筛选照片')
            self.expand_button.pack(side='right',padx=8,before=self.summary)
        else:
            self.expand_button.pack_forget()
        page = self.pages[self.active_page]
        if settings:
            page.pack(fill='both',expand=True)
        elif self.active_page or (connected and self.expanded):
            if not page.winfo_manager():
                page.pack(fill='x',pady=(0,10),before=self.category_box if self.active_page==2 else self.gallery)
        else:
            page.pack_forget()

    def switch_page(self,index):
        if index == self.active_page or self.busy:
            return
        if self.active_page == 3 and (self.groups or self.quality_hints):
            self.filter()
        self.pages[self.active_page].pack_forget()
        self.category_box.pack_forget()
        self.gallery.pack_forget()
        self.active_page = index
        self.settings_feedback.configure(text='')
        if index==4:
            self.settings_canvas.yview_moveto(0)
        self.page_title.configure(text=PAGES[index])
        if index != 4:
            if index==2:
                self.category_box.pack(side='left',fill='y',padx=(0,10))
            self.gallery.pack(side='left',fill='both',expand=True)
        if not self.custom:
            self.populate_weights(None)
        self.paint_navigation()
        if not self.visible:
            self.render()
        else:
            self.update_status()

    def pick(self,parent,values,width):
        box = ttk.Combobox(parent,values=values,width=width,state='readonly')
        box.current(0)
        box.pack(side='left',padx=(0,6))
        box.bind('<<ComboboxSelected>>',lambda e:self.filter())
        return box

    def pick_category(self,event):
        selected = self.class_list.curselection()
        if selected:
            self.category.current(selected[0])
            self.filter()

    def update_counts(self,counts):
        self.class_list.delete(0,'end')
        for key in self.category['values']:
            self.class_list.insert('end',f' {key}   {counts[key]:,}')
        index = max(0,self.category.current())
        self.class_list.selection_set(index)
        self.class_list.activate(index)
        if index:
            self.class_list.see(index)
        else:
            self.class_list.yview_moveto(0)

    def populate_weights(self,path):
        self.custom = path
        if path and path not in self.weight_files.values():
            self.weight_files['本地 · '+path.name] = path
        self.weights.configure(values=[*self.standard_modes,*self.weight_files])
        self.weights.set(next((key for key,val in self.weight_files.items() if val==path),
                              '内置 · '+MODES.get(self.mode,'未安装')))

    def choose_weight(self,event=None):
        self.custom = self.weight_files.get(self.weights.get())
        if not self.custom:
            self.mode = self.standard_modes[self.weights.get()]
            self.mode_button.configure(text='AI 模型中心 · '+MODES[self.mode])
        data = load_json(self.settings_path)
        data.update(mode=self.mode,album_weight=str(self.custom or ''))
        try:
            write_json(self.settings_path,data)
        except OSError:
            self.status.configure(text='本次选择有效，无法保存偏好。')
        self.update_status()

    def browse_weights(self):
        path = filedialog.askopenfilename(parent=self.root,title='选择可信的 T09 / T10 十三分类权重',
                        initialdir=PRIVATE.parent.parent/'训练迭代',filetypes=[('分类权重','*.pt')])
        if not path:
            return
        path = Path(path)
        def done(_):
            self.populate_weights(path)
            self.choose_weight()
        self.run(lambda:load_head(path),done,'正在验证分类名称和权重维度…')

    def run_tags(self):
        photos = self.selected_items() or self.visible
        items = [item for item in photos if self.result(item).get('category')]
        if not items:
            self.status.configure(text='请先对照片进行主分类，再识别标签。')
            return
        if not messagebox.askokcancel('识别标签',f'将为 {len(items)} 张已分类照片读取原图，用本机 SigLIP 识别所属类别的细标签。未分类或不支持的照片会跳过。',parent=self.root):
            return
        source,records = self.source,self.records
        def work():
            result = analyse_tags(source,items,records,lambda *args:self.progress('标签',*args))
            write_json(self.settings_path.parent/'analysis.json',result[0])
            return result
        def done(result):
            self.records,count,failed = result
            self.filter()
            self.switch_page(2)
            self.status.configure(text=f'新增标签分析 {count} 张 · 缓存或跳过 {len(photos)-count-failed} 张 · 失败 {failed} 张')
        self.run(work,done,'正在加载本机标签模型…')

    def edit_tags(self):
        items = self.selected_items()
        if not items or self.busy:
            return
        win = tk.Toplevel(self.root)
        win.title('批量管理手动标签')
        win.transient(self.root)
        win.grab_set()
        panel = ttk.Frame(win,padding=16)
        panel.pack(fill='both',expand=True)
        ttk.Label(panel,text=f'已选 {len(items)} 张 · 仅更改本机手动标签，保留模型建议').pack(anchor='w',pady=6)
        box = ttk.Combobox(panel,state='readonly',values=ALL_TAGS,width=26)
        box.current(0)
        box.pack(fill='x',pady=8)
        def save(remove):
            tag = box.get()
            records = dict(self.records)
            for item in items:
                key = photo_key(self.source.serial,item)
                meta = records.get(key,{})
                tags = set(meta.get('manual_tags',[]))
                (tags.discard if remove else tags.add)(tag)
                records[key] = dict(meta,manual_tags=sorted(tags))
            try:
                write_json(self.settings_path.parent/'analysis.json',records)
            except OSError as exc:
                messagebox.showerror('保存失败',str(exc),parent=win)
                return
            self.records = records
            win.destroy()
            self.filter()
            self.status.configure(text=f'已更新 {len(items)} 张照片的手动标签 · {tag}')
        ttk.Button(panel,text='移除此标签',command=lambda:save(True)).pack(side='left')
        ttk.Button(panel,text='添加此标签',command=lambda:save(False)).pack(side='right')
