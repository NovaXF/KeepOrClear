"""Consumer phone album. Dataset annotation has its own launcher and window."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Event, Thread
from uuid import uuid4
from time import perf_counter
from client_services import MODES, available_modes
from tk_runtime import tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageOps, ImageTk

from album import compact_model_version, display_category as category_title
from album_pages import AlbumPages
from client_services import (
    IO_ERRORS, PRIVATE, analyse_selection, change_trash, coordinates, list_trash,
    load_json, move_to_trash, photo_key, photo_tags, thumbnail, within_radius, write_json,
)
from phone_album import (PhonePhoto, download_original, download_selection, filtered_photos,
                         original_metadata, phone_index, phone_source, photo_origin, ORIGINS)


from album_style import PALETTES, apply_palette, ui_font


def origin_summary(origins):
    return ' · '.join(f'{kind} {origins.count(kind)} 张' for kind in ORIGINS[1:] if kind in origins)
DATA = PRIVATE / 'album-client'


@dataclass
class DownloadJob:
    serial: str
    items: tuple[PhonePhoto, ...]
    destination: Path
    predictions: dict
    stop: Event = field(default_factory=Event)
    batch_id: str = field(default_factory=lambda: uuid4().hex)


class AlbumClient(AlbumPages):
    PER_PAGE = 9

    def __init__(self, root):
        self.root = root
        self.source = None
        self.items = []
        self.visible = []
        self.selection = set()
        self.trash = []
        self.page = self.generation = 0
        self.busy = False
        self.closed = False
        self.pending_download = None
        self.current_download = None
        self.records = load_json(DATA / 'analysis.json')
        self.places = load_json(DATA / 'places.json')
        self.removed = load_json(DATA / 'removed.json')
        settings = load_json(DATA / 'settings.json')
        self.theme_name = str(settings.get('theme',''))
        if self.theme_name not in PALETTES:
            self.theme_name = '海军蓝金'
        self.colors = PALETTES[self.theme_name]
        self.scan_stop = Event()
        self.groups = {}
        remembered = settings.get('download_directory', '')
        options = available_modes()
        self.mode = settings.get('mode')
        if self.mode not in options:
            self.mode = 'smart' if 'smart' in options else next(iter(options), None)
        self.download_directory = tk.StringVar(master=root, value=remembered)
        self.events = Queue()
        self.thumbnails = ThreadPoolExecutor(max_workers=2, thread_name_prefix='album-thumbnail')
        self.futures = []
        self.clip_positions = {}
        self.checkin_positions = {}
        self.quality_hints = {}
        self.clip_text = {}
        self.tiles = {}
        self.build()
        self.poll_id = root.after(75, self.poll)
        root.protocol('WM_DELETE_WINDOW', self.close)

    def label(self, parent, value, *, size=11, bold=False, bg='Canvas'):
        role = 'Title' if bold else 'Note'
        return ttk.Label(parent, text=value, style=f'{bg}{role}.TLabel', anchor='w',
                         font=ui_font(max(size,10)))

    def open_themes(self):
        from theme_chooser import ThemeChooser
        if self.chooser is None:
            self.chooser = ThemeChooser(self)
        self.chooser.window.lift()
        self.chooser.canvas.focus_set()

    def paint_theme_button(self):
        from PIL import ImageDraw
        p = self.colors
        swatch = Image.new('RGB',(32,16),p.rail)
        draw = ImageDraw.Draw(swatch)
        draw.rectangle((11,0,21,15),fill=p.accent)
        draw.rectangle((22,0,31,15),fill=p.highlight)
        self.theme_icon = ImageTk.PhotoImage(swatch,master=self.root)
        self.theme_button.configure(text=f'  {self.theme_name}    ›',image=self.theme_icon,compound='left')

    def change_theme(self, event=None, *, save=True):
        name = self.theme.get()
        self.theme_name = name
        self.colors = PALETTES[name]
        apply_palette(self.root, self.colors)
        self.paint_navigation()
        self.paint_theme_button()
        if hasattr(self,'empty_phone') and self.empty_phone.winfo_exists():
            self.draw_phone()
        for path, tile in self.tiles.items():
            tile.configure(bg=self.colors.stage, fg=self.colors.muted)
            self.paint_card(tile.master, path in self.selection)
        # Tk keeps an existing combobox popup alive with its old listbox colors.
        for field in self.combos:
            popup = str(field)+'.popdown'
            if self.root.tk.call('winfo','exists',popup):
                self.root.tk.call('destroy', popup)
        if not save:
            return
        settings = load_json(DATA/'settings.json')
        settings['theme'] = name
        try:
            write_json(DATA/'settings.json', settings)
        except OSError:
            self.status.configure(text='主题已切换，无法保存偏好。')

    def build(self):
        root = self.root
        root.title('KeepOrClear · 手机相册')
        root.geometry(f'{min(1310,root.winfo_screenwidth()-40)}x{min(840,root.winfo_screenheight()-84)}')
        root.minsize(1020, 660)
        apply_palette(root, self.colors)
        self.chooser = None
        self.connecting = False
        bottom = ttk.Frame(root,padding=(15,10),style='Surface.TFrame')
        self.download_button = ttk.Button(bottom,text='下载已选',command=lambda:self.request_download(self.download),style='Album.Primary.TButton')
        self.download_button.pack(side='right')
        self.trash_button = ttk.Button(bottom,text='移入回收区',command=self.trash_selected,style='Album.Danger.TButton')
        self.trash_button.pack(side='right',padx=8)
        self.pause_button = ttk.Button(bottom,text='暂停下载',command=self.pause_download)
        self.resume_button = ttk.Button(bottom,text='继续下载',command=self.resume_download)
        self.stop_button = ttk.Button(bottom,text='停止读取',command=self.stop_metadata)
        self.path_button = ttk.Button(bottom,text='下载目录…',command=self.choose_download_directory)
        self.path_button.pack(side='right',padx=(4,2))
        self.status = self.label(bottom,'',bg='Panel')
        self.status.pack(side='left',fill='x',expand=True)
        body = ttk.Frame(root,style='Canvas.TFrame',padding=(0,18,18,0))
        body.pack(fill='both',expand=True)
        self.body,self.bottom = body,bottom
        self.build_pages(body,DATA/'settings.json')
        self.gallery = gallery = ttk.Frame(self.work,style='Canvas.TFrame')
        gallery.pack(side='left',fill='both',expand=True)
        self.bar = bar = ttk.Frame(gallery,style='Canvas.TFrame')
        bar.pack(side='bottom',fill='x',pady=(5,0))
        self.prev = ttk.Button(bar,style='Bar.TButton',text='上一页',command=lambda:self.turn(-1))
        self.prev.pack(side='left')
        self.page_label = self.label(bar,'')
        self.page_label.pack(side='left',padx=8)
        self.next = ttk.Button(bar,style='Bar.TButton',text='下一页',command=lambda:self.turn(1))
        self.next.pack(side='left')
        self.download_all_button = ttk.Button(bar,style='Bar.TButton',text='下载全部结果',command=lambda:self.request_download(self.download_all))
        self.download_all_button.pack(side='right')
        self.clear_button = ttk.Button(bar,style='Bar.TButton',text='清空选择',command=self.clear)
        self.clear_button.pack(side='right',padx=6)
        self.page_button = ttk.Button(bar,style='Bar.TButton',text='选中本页',command=self.select_page)
        self.page_button.pack(side='right')
        def fit_bar(event):
            compact = event.width < 690
            narrow = event.width < 570
            self.page_button.configure(text='本页全选' if not narrow else '选本页')
            self.clear_button.configure(text='清空选择' if not narrow else '清空')
            self.download_all_button.configure(text='下载全部结果' if not narrow else '下载全部')
            for button in (self.prev,self.next,self.page_button,self.clear_button,self.download_all_button):
                button.configure(padding=(4 if compact else 10,5))
            self.prev.configure(text='上页' if compact else '上一页')
            self.next.configure(text='下页' if compact else '下一页')
        bar.bind('<Configure>',fit_bar)
        self.grid = ttk.Frame(gallery,style='Canvas.TFrame')
        self.grid.pack(fill='both',expand=True)
        self.grid_rows = self.grid_columns = 3
        self.grid.bind('<Configure>',self.fit_gallery)
        self.grid.bind('<Map>',self.fit_gallery)
        for i in range(3):
            self.grid.columnconfigure(i,weight=1,uniform='columns')
            self.grid.rowconfigure(i,weight=1,uniform='rows')
        self.update_counts(Counter())
        self.render()
        def resize(event):
            if event.widget is not self.root:
                return
            width = 228 if event.width>=1190 else 194
            compact = event.width < 1200 and root.winfo_fpixels('1i')>118
            if getattr(self,'compact',None)!=compact:
                self.compact = compact
                for field,wide,small in ((self.origin,10,8),(self.album,15,10),(self.place,12,9),
                        (self.weights,25,17),(self.tag_filter,13,10),(self.review,17,15),(self.version_filter,19,12)):
                    field.configure(width=small if compact else wide)
                self.date_hint.configure(text='' if compact else 'YYYY-MM-DD')
            if self.rail.winfo_reqwidth()!=width:
                self.rail.configure(width=width)
        root.bind('<Configure>',resize,add='+')

    def fit_gallery(self,event=None):
        if not self.visible or not self.grid.winfo_ismapped():
            return
        scale = self.root.winfo_fpixels('1i')/96
        cols = 2 if self.grid.winfo_width()<max(540,450*scale) else 3
        rows = 2 if self.grid.winfo_height()<max(325,290*scale) else 3
        if (rows,cols)==(self.grid_rows,self.grid_columns):
            return
        first = self.page*self.PER_PAGE
        self.grid_rows,self.grid_columns = rows,cols
        self.PER_PAGE = rows*cols
        self.page = first//self.PER_PAGE
        for i in range(3):
            self.grid.columnconfigure(i,weight=int(i<cols),uniform='columns' if i<cols else '')
            self.grid.rowconfigure(i,weight=int(i<rows),uniform='rows' if i<rows else '')
        self.render()

    def field(self,parent):
        field = ttk.Entry(parent,width=10)
        field.pack(side='left')
        field.bind('<Return>',lambda e:self.filter())
        return field

    def stop_metadata(self):
        self.scan_stop.set()
        self.stop_button.state(['disabled'])
        self.status.configure(text='正在停止，等待当前照片读取完成…')

    def read_metadata(self):
        photos = self.selected_items() or self.visible
        if self.busy or not photos:
            return
        source = self.source
        pending = [item for item in photos if not {'taken_at','gps','camera'} <= self.result(item).keys()]
        if not pending:
            self.status.configure(text='当前范围的照片信息已缓存，可直接筛选。')
            return
        if not messagebox.askokcancel('读取时间与位置',
                f'将从手机临时读取 {len(pending):,} 张原图，跳过已缓存的 {len(photos)-len(pending):,} 张。'
                '拍摄时间、GPS 和相机信息会保存在本机相册缓存中。可随时停止，不运行模型。',parent=self.root):
            return
        self.scan_stop.clear()
        self.stop_button.state(['!disabled'])
        self.stop_button.pack(side='right',before=self.status,padx=4)

        def work():
            records = dict(self.records)
            count = failed = 0
            for index,item in enumerate(pending,1):
                if self.scan_stop.is_set():
                    break
                try:
                    with TemporaryDirectory(prefix='keeporclear-info-') as folder:
                        path = download_original(source,item,Path(folder))
                        with Image.open(path) as image:
                            taken,gps,camera = original_metadata(image)
                    key = photo_key(source.serial,item)
                    records[key] = dict(records.get(key,{}),taken_at=taken,gps=gps,camera=camera)
                    count += 1
                except IO_ERRORS:
                    failed += 1
                self.progress('读取信息',index,len(pending),failed)
            write_json(DATA/'analysis.json',records)
            return records,count,failed

        def done(result):
            self.records,count,failed = result
            self.filter()
            state = '已停止' if self.scan_stop.is_set() else '读取完成'
            self.status.configure(text=f'{state} · 新增 {count} 张 · 失败 {failed} 张 · 未处理 {len(pending)-count-failed} 张')

        self.run(work,done,'正在读取时间与位置…')

    def select_group(self,item):
        members = self.groups.get(item.path,())
        self.selection.update(members)
        self.render()

    def paint_card(self,frame,selected):
        p = self.colors
        bg = 'Selected' if selected else 'Panel'
        frame.configure(bg=p.selected if selected else p.panel,
                        highlightbackground=p.outline if selected else p.border)
        # Do not retain child references on the frame after Tk destroys it.
        for child in frame.winfo_children():
            if isinstance(child,ttk.Checkbutton):
                child.configure(style=bg+'.TCheckbutton')
            elif isinstance(child,ttk.Label):
                child.configure(style=bg+'Note.TLabel')

    def fit_image(self,tile):
        if not hasattr(tile,'original'):
            return
        size = (tile.winfo_width(),tile.winfo_height())
        if min(size)<2 or getattr(tile,'last_size',None)==size:
            return
        tile.last_size = size
        pixels = tile.original.copy()
        pixels.thumbnail(size)
        tile.image = ImageTk.PhotoImage(pixels,master=self.root)
        tile.configure(image=tile.image,text='')

    def close(self):
        if self.busy:
            self.status.configure(text='当前操作完成后可以关闭相册。')
            return
        self.closed = True
        self.root.after_cancel(self.poll_id)
        self.thumbnails.shutdown(wait=False, cancel_futures=True)
        if self.chooser:
            self.chooser.finish()
        self.tiles.clear()
        self.icons.clear()
        self.root.album_images.clear()
        self.root.destroy()
        # Release retired Tcl references on the UI thread before another session starts.
        import gc
        gc.collect()

    def run(self, action, done, message):
        if self.busy or self.closed:
            return
        self.busy = True
        self.update_status()
        self.status.configure(text=message)
        if self.active_page==4:
            self.settings_feedback.configure(text='' if self.connecting else message)

        def worker():
            try:
                self.events.put(('done', done, action()))
            except Exception as error:
                self.events.put(('error', None, str(error)))

        Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            while True:
                action, callback, data = self.events.get_nowait()
                if action == 'tile':
                    generation, path, image = data
                    if generation == self.generation and path in self.tiles:
                        label = self.tiles[path]
                        if image is None:
                            label.configure(text='预览失败 · 点击查看原图')
                            continue
                        label.original = image
                        self.fit_image(label)
                elif action == 'progress':
                    self.status.configure(text=data)
                else:
                    self.stop_button.pack_forget()
                    was_connecting = self.connecting
                    self.connecting = False
                    self.busy = False
                    self.update_status()
                    if action == 'done':
                        callback(data)
                    else:
                        self.current_download = None
                        self.update_status()
                        self.status.configure(text=data)
                        if was_connecting:
                            self.connection.configure(text='连接失败 · '+data)
                        elif self.active_page==4:
                            self.settings_feedback.configure(text=data)
        except Empty:
            pass
        self.poll_id = self.root.after(75, self.poll)

    def load(self):
        if self.busy:
            return
        self.connecting = True
        self.connection.configure(text='正在读取手机相册…')

        def fetch():
            source = phone_source()
            return source, phone_index(source), list_trash(source)

        def done(data):
            self.selection.clear()
            self.source, self.items, self.trash = data
            self.album.configure(values=['全部相册', *sorted({p.album for p in self.items})])
            if self.album.get() not in self.album['values']:
                self.album.set('全部相册')
            self.connecting = False
            self.connect_button.configure(text='刷新手机')
            self.connection.configure(text=f'手机已连接 · {len(self.items):,} 张')
            self.filter()
            if self.active_page==4:
                self.switch_page(0)

        self.run(fetch, done, '正在读取手机相册…')

    def date_scope(self):
        album = self.album.get()
        origin = self.origin.get()
        trash = {item.original for item in self.trash}
        candidates = []
        for item in self.items:
            if item.path in trash or photo_key(self.source.serial, item) in self.removed:
                continue
            meta = self.result(item)
            if origin != ORIGINS[0] and photo_origin(item.path, meta.get('camera')) != origin:
                continue
            taken = meta.get('taken_at')
            candidates.append(replace(item, taken_at=taken, date_source='EXIF 拍摄时间') if taken else item)
        visible = filtered_photos(candidates, '' if album=='全部相册' else album, self.start.get().strip(),
                                  self.end.get().strip(), self.capture.get())
        return sorted(visible, key=lambda item:item.display_date, reverse=True)

    def result(self, item):
        return self.records.get(photo_key(self.source.serial, item), {}) if self.source else {}

    def find_blurred(self):
        if self.busy or not self.source:return
        if self.quality_hints:
            self.filter()
            return
        from photo_quality import quality_hint
        source=self.source
        photos=list(self.selected_items() or self.visible)
        if not photos:return
        if not messagebox.askokcancel('疑似废片',f'将检查 {len(photos)} 张缩略图的清晰度和空白画面。缺少缓存时会读取手机照片。结果仅供核对，不会自动删除或修改分类。',parent=self.root):return
        def work():
            hints={}
            failed=0
            for item in photos:
                try:
                    hint=quality_hint(thumbnail(source,item,DATA/'thumbnails'))
                    if hint:hints[item.path]=hint
                except IO_ERRORS:
                    failed+=1
            return hints,failed
        def done(result):
            hints,failed=result
            if hints:
                self.quality_hints=hints
                self.visible=[p for p in photos if p.path in hints]
                self.selection.clear()
                self.page=0
                self.quality_button.configure(text='返回相册')
                self.render()
            self.status.configure(text=f'疑似废片 {len(hints)} 张 · 读取失败 {failed} 张 · 请查看原图确认')
        self.run(work,done,'正在检查照片清晰度…')

    def find_checkins(self):
        if self.busy or not self.source:return
        if self.checkin_positions:
            self.filter()
            return
        source=self.source
        photos={p.path:p for p in (self.selected_items() or self.visible)
                if photo_origin(p.path,self.result(p).get('camera'))=='实拍照片'}
        entries=[(p.path,p.display_date,self.result(p).get('gps')) for p in photos.values()]
        if len({str(t)[:10] for _,t,_ in entries if t})<3:
            self.status.configure(text='至少需要三个不同日期的实拍照片。')
            return
        if not messagebox.askokcancel('找打卡组',f'本地比较 {len(entries)} 张实拍照的时间、画面和已有位置。缺少缩略图时会从手机读取照片。仅展示候选组，不改原图。',parent=self.root):return
        def work():
            from recurring import scan_photos
            def read(key):
                try:return thumbnail(source,photos[key],DATA/'thumbnails')
                except IO_ERRORS:return None
            try:return scan_photos(entries,read)
            except Exception as exc:raise RuntimeError(f'打卡组识别失败 · {exc}') from exc
        def done(result):
            groups,failed=result
            if groups:
                self.groups = {k:group for group,_ in groups for k in group}
                self.checkin_positions={k:f'疑似打卡 {n}组 · 跨{days}天' for n,(group,days) in enumerate(groups,1) for k in group}
                self.visible=[photos[k] for k in self.checkin_positions]
                self.selection.clear()
                self.page=0
                self.checkin_button.configure(text='返回相册')
                self.render()
            self.status.configure(text=f'疑似打卡 {len(groups)} 组 · 读取失败 {failed} 张 · 请核对拍摄目的')
        self.run(work,done,'正在本地比较跨日期的相似场景…')

    def find_clips(self):
        if self.busy or not self.source:
            return
        if self.clip_positions:
            self.filter()
            return
        from clip_groups import candidates, groups
        source = self.source
        scope = self.selected_items() or self.visible
        photos = {p.path:p for p in scope if photo_origin(p.path,self.result(p).get('camera'))=='截图'}
        edges = list(candidates((p.path,p.display_date,p.album,p.width,p.height) for p in photos.values()))
        count = len({key for pair in edges for key in pair})
        if not count:
            self.status.configure(text='未找到相隔 75 秒内的同尺寸横屏截图，请检查范围和图片尺寸。')
            return
        if not messagebox.askokcancel('找连续字幕',f'将临时读取 {count} 张候选截图，在电脑本地比较画面并识别字幕。不会修改分类或原图。',parent=self.root):
            return

        def work():
            failed = 0
            def read(key):
                nonlocal failed
                try:
                    with TemporaryDirectory(prefix='keeporclear-clip-') as folder:
                        path = download_original(source, photos[key], Path(folder))
                        with Image.open(path) as image:
                            return ImageOps.exif_transpose(image).convert('RGB')
                except IO_ERRORS:
                    failed += 1
                    return None
            try:
                return groups(edges,read,with_lines=True),failed
            except Exception as exc:
                raise RuntimeError(f'连续字幕识别失败 · {exc}') from exc

        def done(result):
            (chains, lines), failed = result
            if chains:
                self.groups = {k:chain for chain in chains for k in chain}
                self.clip_positions = {key:f'第{i}组 · {j}/{len(chain)}' for i,chain in enumerate(chains,1)
                                       for j,key in enumerate(chain,1)}
                for chain in chains:
                    passage = ' … '.join(lines[k] for k in chain)
                    self.clip_text.update(dict.fromkeys(chain,passage))
                self.visible = [photos[k] for k in self.clip_positions]
                self.selection.clear()
                self.page = 0
                self.clip_button.configure(text='返回相册')
                self.render()
            self.status.configure(text=f'找到 {len(chains)} 组疑似连续字幕 · 读取失败 {failed} 张 · 请逐组核对')
        self.run(work,done,'正在比较截图和识别底部字幕…')

    def filter(self):
        self.groups.clear()
        self.quality_hints.clear()
        self.quality_button.configure(text='找疑似废片')
        self.checkin_positions.clear()
        self.checkin_button.configure(text='找打卡组')
        self.clip_positions.clear()
        self.clip_text.clear()
        self.clip_button.configure(text='找连续字幕')
        try:
            scope = self.date_scope()
        except ValueError:
            self.visible = []
            self.update_counts(Counter())
            self.selection.clear()
            self.page = 0
            self.render()
            self.status.configure(text='请输入有效日期，开始日期须早于或等于结束日期。')
            return
        place = self.places.get(self.place.get())
        category = self.category.get()
        review = self.review.get()
        tag = self.tag_filter.get()
        versions = sorted({compact_model_version(self.result(p).get('model_version',''))
                           for p in self.items if self.result(p).get('model_version')})
        self.version_filter.configure(values=['全部权重',*versions])
        if self.version_filter.get() not in self.version_filter['values']:
            self.version_filter.current(0)
        version = self.version_filter.get()
        counts = Counter()
        self.visible = []
        for item in scope:
            meta = self.result(item)
            if place and not within_radius(meta.get('gps'), place):
                continue
            if version != '全部权重' and compact_model_version(meta.get('model_version','')) != version:
                continue
            tags = photo_tags(meta)
            if tag != '全部标签' and not (tag in tags or (tag=='有标签' and tags) or (tag=='无标签' and not tags)):
                continue
            if review == '尚未分类' and meta.get('category'):
                continue
            if review == '已有分类' and not meta.get('category'):
                continue
            if review == '模型分数低于 0.80' and not (isinstance(meta.get('score'),(int,float)) and meta['score'] < .8):
                continue
            if review == '有位置信息' and not meta.get('gps'):
                continue
            counts['全部分类'] += 1
            title = category_title(meta.get('category'))
            if title:
                counts[title] += 1
            if category == '全部分类' or title == category_title(category):
                self.visible.append(item)
        self.update_counts(counts)
        self.selection.intersection_update(item.path for item in self.visible)
        self.page = 0
        self.render()
        if (place or category != '全部分类') and not self.visible and scope:
            self.status.configure(text='当前无匹配结果。可先重置筛选，再读取位置信息或进行模型分类。')

    def reset_filters(self):
        for control in (self.origin, self.album, self.place, self.category, self.review, self.tag_filter, self.version_filter):
            control.current(0)
        for date_field in (self.start, self.end):
            date_field.delete(0, 'end')
        self.capture.set(False)
        self.filter()

    def page_items(self):
        start = self.page*self.PER_PAGE
        return self.visible[start:start+self.PER_PAGE]

    def render(self):
        for future in self.futures:
            future.cancel()
        self.futures.clear()
        self.generation += 1
        self.tiles.clear()
        for child in self.grid.winfo_children():
            child.destroy()
        self.grid.configure(style='Canvas.TFrame' if self.visible else 'Photo.TFrame')
        if self.visible and self.grid.winfo_ismapped():
            self.grid.after_idle(self.fit_gallery)
        if not self.visible:
            message = '连接手机后即可浏览照片' if self.source is None else '当前筛选没有照片'
            if self.source is None and self.active_page == 1:
                message = '选择权重后，连接手机开始分类'
            empty = ttk.Frame(self.grid,style="Gallery.TFrame")
            empty.grid(row=0,column=0,columnspan=3,rowspan=3)
            if self.active_page == 0 and self.source is None:
                self.empty_phone = ttk.Label(empty,style="GalleryNote.TLabel")
                self.empty_phone.pack(pady=(0,10))
                self.draw_phone()
            self.label(empty,message,size=16,bold=True,bg='Gallery').pack()
            help_text = ('在设置中连接安卓手机，即可按时间、相册和地点整理照片。' if self.source is None
                         else '请检查日期范围，或重置筛选后读取位置、分析分类。')
            self.label(empty,help_text,bg='Gallery',size=11).pack(pady=(7,18))
            if self.source is None:
                ttk.Button(empty,text='前往设置',command=lambda:self.switch_page(4),
                           style='Gallery.Album.Primary.TButton',padding=(22,9)).pack()
            else:
                ttk.Button(empty,style='Gallery.TButton',text='清除筛选',command=self.reset_filters).pack()
        for index, item in enumerate(self.page_items()):
            self.card(index, item)
        self.update_status()

    def draw_phone(self):
        from album_chrome import album_art
        album_art(self.empty_phone,self.colors)

    def card(self, index, item):
        selected = item.path in self.selection
        frame = tk.Frame(self.grid,padx=6,pady=3,highlightthickness=1)
        frame.grid(row=index//self.grid_columns,column=index%self.grid_columns,padx=3,pady=3,sticky='nsew')
        frame.pack_propagate(False)
        flag = tk.BooleanVar(master=self.root,value=selected)
        if item.path in self.groups:
            ttk.Button(frame,text='选整组',padding=2,command=lambda:self.select_group(item)).pack(anchor='e',side='right')
        caption = item.display_date[:10] or '日期未知'
        if item.path not in self.groups:
            caption += '   '+item.name
        tick = ttk.Checkbutton(frame,text=caption,variable=flag,
                                     command=lambda:self.set_selected(item,flag.get(),frame))
        tick.pack(fill='x')
        meta = self.result(item)
        origin = photo_origin(item.path,meta.get('camera'))
        category = category_title(meta.get('category')) or item.album
        subtitle = f'{origin} · {category}' + (' · GPS' if meta.get('gps') else '')
        tags = photo_tags(meta)
        if tags:
            subtitle = category+' · '+' / '.join(tags)
        if item.path in self.quality_hints:
            subtitle = '疑似废片 · '+self.quality_hints[item.path]
        elif item.path in self.checkin_positions:
            subtitle = self.checkin_positions[item.path]
        elif item.path in self.clip_positions:
            subtitle = self.clip_positions[item.path]+' · 连续字幕'
        note = self.label(frame,subtitle,size=10)
        note.pack(side='bottom',fill='x')
        def fit_caption(event):
            # Leave room for the checkbox and elide long names on compact tiles.
            measure = lambda text: int(note.tk.call('font','measure',note['font'],text))
            def shorten(text,width):
                if measure(text)<=width:
                    return text
                low,high = 0,len(text)
                while low<high:
                    mid = (low+high+1)//2
                    if measure(text[:mid]+'…')<=width:
                        low = mid
                    else:
                        high = mid-1
                return text[:low]+'…'
            note.configure(text=shorten(subtitle,event.width-4))
            tick.configure(text=shorten(caption,event.width-26))
        note.bind('<Configure>',fit_caption)
        self.paint_card(frame,selected)
        tile = tk.Label(frame,font=ui_font(),text='读取中…',bg=self.colors.stage,fg=self.colors.muted,cursor='hand2',bd=0,padx=0,pady=0)
        tile.pack(fill='both',expand=True,pady=2)
        tile.bind('<Configure>',lambda e:self.fit_image(tile))
        tile.bind('<Button-1>',lambda e:self.preview(item))
        tile.bind('<Enter>',lambda e:frame.configure(highlightbackground=self.colors.outline))
        tile.bind('<Leave>',lambda e:self.paint_card(frame,flag.get()))
        self.tiles[item.path] = tile
        generation, source, events = self.generation, self.source, self.events

        def load_image():
            try:
                image = thumbnail(source, item, DATA/'thumbnails')
                image.thumbnail((480, 320))
                events.put(('tile', None, (generation, item.path, image)))
            except IO_ERRORS:
                events.put(('tile',None,(generation,item.path,None)))

        self.futures.append(self.thumbnails.submit(load_image))

    def set_selected(self, item, selected, frame):
        if selected:
            self.selection.add(item.path)
        else:
            self.selection.discard(item.path)
        self.paint_card(frame,selected)
        self.update_status()

    def clear(self):
        self.selection.clear()
        self.render()

    def select_page(self):
        self.selection.update(item.path for item in self.page_items())
        self.render()

    def turn(self, offset):
        last = max(0, (len(self.visible)-1)//self.PER_PAGE)
        target = min(last, max(0, self.page+offset))
        if target != self.page:
            self.page = target
            self.render()

    def selected_items(self):
        return [item for item in self.visible if item.path in self.selection]

    def update_status(self):
        self.arrange_workspace()
        pages = max(1,(len(self.visible)+self.PER_PAGE-1)//self.PER_PAGE)
        self.page_label.configure(text=f'{self.page+1} / {pages}')
        label = ('连续字幕' if self.clip_positions else '打卡组' if self.checkin_positions
                 else '疑似废片' if self.quality_hints else self.origin.get())
        section = f'{label} · {len(self.visible):,} 张' if self.source else '未连接手机'
        self.section.configure(text='' if self.active_page==4 else section)
        filters = [box.get() for box in (self.album,self.place,self.category,self.review,self.tag_filter,self.version_filter)
                   if box.current()!=0]
        if self.start.get() or self.end.get():
            filters.append((self.start.get() or '不限')+' 至 '+(self.end.get() or '不限'))
        if self.capture.get():
            filters.append('仅拍摄时间')
        self.summary.configure(text='' if self.active_page==4 else '  /  '.join(filters))
        scope = f'已选 {len(self.selection)} 张' if self.selection else f'当前范围 {len(self.visible)} 张'
        detail = ('十三分类 · 实验权重 · '+self.custom.name) if self.custom else ('七分类' if self.mode=='legacy' else '十二分类')
        self.weight_hint.configure(text=f'{detail}    |    {scope}    |    先分类，再按主类识别细标签')
        self.edit_tags_button.state(['!disabled'] if self.selection and not self.busy else ['disabled'])
        self.tag_button.state(['!disabled'] if self.visible and not self.busy else ['disabled'])
        for button in self.nav:
            button.state(['disabled'] if self.busy else ['!disabled'])
        enabled = bool(self.selection and not self.busy)
        for button in (self.download_button, self.trash_button):
            button.state(['!disabled'] if enabled else ['disabled'])
        self.prev.state(['!disabled'] if self.page else ['disabled'])
        self.next.state(['!disabled'] if self.page+1 < pages else ['disabled'])
        self.clear_button.state(['!disabled'] if self.selection else ['disabled'])
        self.connect_button.state(['disabled'] if self.busy else ['!disabled'])
        self.path_button.state(['disabled'] if self.busy else ['!disabled'])
        self.weights.state(['disabled'] if self.busy else ['!disabled'])
        self.browse_button.state(['disabled'] if self.busy else ['!disabled'])
        self.recycle.state(['!disabled'] if self.source and not self.busy else ['disabled'])
        ready = bool(self.visible and not self.busy)
        for button in (self.metadata_button,self.analysis_button,self.download_all_button,self.page_button):
            button.state(['!disabled'] if ready else ['disabled'])
        for button,active in ((self.clip_button,self.clip_positions),(self.checkin_button,self.checkin_positions),
                              (self.quality_button,self.quality_hints)):
            button.state(['!disabled'] if ready and (active or not (self.groups or self.quality_hints)) else ['disabled'])
        if self.current_download:
            self.resume_button.pack_forget()
            self.pause_button.pack(side='right', before=self.status, padx=5)
            self.pause_button.state(['disabled'] if self.current_download.stop.is_set() else ['!disabled'])
        else:
            self.pause_button.pack_forget()
            if self.pending_download:
                self.resume_button.pack(side='right', before=self.status, padx=5)
                self.resume_button.state(['disabled'] if self.busy else ['!disabled'])
            else:
                self.resume_button.pack_forget()
        if not self.busy:
            size = sum(item.size for item in self.selected_items()) if self.selection else 0
            self.status.configure(text=f'已选 {len(self.selection):,} 张' + (f' · 约 {size/2**20:.1f} MB' if size else ''))

    def progress(self, verb, index, total, failures):
        if index % 5 == 0 or index == total:
            self.events.put(('progress', None, f'{verb} {index}/{total} 张 · 失败 {failures} 张'))

    def analyse(self):
        if self.busy or not self.source:
            return
        items = self.selected_items() or self.visible
        if not items:
            return
        mode = self.custom or self.mode
        if not messagebox.askokcancel('分析手机照片', f'{self.weights.get()} · 将读取 {len(items):,} 张照片，在本机识别分类和 GPS。会更新这些照片的旧分类，主类改变时清除旧标签建议，保留手动标签。', parent=self.root):
            return
        source, previous = self.source, self.records
        start = perf_counter()

        def work():
            result = analyse_selection(source, items, previous, lambda *values: self.progress('分析', *values), mode=mode)
            write_json(DATA/'analysis.json', result[0])
            return result

        def done(result):
            self.records, count, failures = result
            if self.review.get() == '尚未分类' and count:
                self.review.current(0)
            self.filter()
            self.switch_page(2)
            elapsed = max(perf_counter()-start, .001)
            cached = len(items)-count-failures
            speed = f' · 含传输 {60*count/elapsed:.0f} 张/分钟' if count else ''
            self.status.configure(text=f'分析 {count} 张 · 缓存 {cached} 张 · 失败 {failures} 张{speed}')

        self.run(work, done, '正在准备本机模型…')

    def request_download(self,action):
        if not self.download_directory.get().strip():
            self.choose_download_directory()
        if self.download_directory.get().strip():
            action()

    def download(self):
        self.start_download(self.selected_items())

    def download_all(self):
        self.start_download(tuple(self.visible))

    def choose_download_directory(self):
        text = self.download_directory.get().strip().strip('"')
        path = Path(text) if text else None
        options = {'initialdir':str(path)} if path and path.is_dir() else {}
        directory = filedialog.askdirectory(parent=self.root, title='选择原图和清单的保存目录', **options)
        if directory:
            self.download_directory.set(directory)
            self.save_folder()

    def save_folder(self):
        value = self.download_directory.get().strip().strip('"')
        folder = Path(value)
        if value and (not folder.is_absolute() or not folder.parent.is_dir()
                      or (folder.exists() and not folder.is_dir())):
            self.settings_feedback.configure(text='请选择可用的下载文件夹。')
            return
        settings = load_json(DATA/'settings.json')
        settings['download_directory'] = value
        try:
            write_json(DATA/'settings.json',settings)
        except OSError as error:
            self.settings_feedback.configure(text=f'无法保存目录 · {error}')
            return
        self.settings_feedback.configure(text='已保存下载目录。' if value else '已清除默认下载目录。')
        if self.active_page!=4:
            self.status.configure(text=f'下载目录 · {value}')

    def start_download(self, selection):
        items = tuple(selection)
        if self.busy or not items:
            return
        value = self.download_directory.get().strip().strip('"')
        directory = Path(value)
        if not value or not directory.is_absolute():
            self.switch_page(4)
            self.destination_entry.focus_set()
            self.status.configure(text='请填写下载目录的完整路径，或点击“浏览”。')
            self.settings_feedback.configure(text='请填写下载目录的完整路径，或点击「选择文件夹」。')
            return
        if not directory.parent.is_dir() or (directory.exists() and not directory.is_dir()):
            self.switch_page(4)
            self.destination_entry.focus_set()
            self.status.configure(text='下载目录不可用。请浏览选择目录，或填写已有目录下的新文件夹。')
            self.settings_feedback.configure(text='下载目录不可用，请选择已有目录或其下的新文件夹。')
            return
        if any((directory / name).exists() for name in ('manifest.csv', '.keeporclear-download')):
            self.status.configure(text='目录里已有清单或下载批次。请选择另一目录，或继续当前批次。')
            return
        size = sum(item.size for item in items)
        estimate = f'，已知大小约 {size / 1024**3:.2f} GB' if size else ''
        if not messagebox.askokcancel('确认下载目录', f'将 {len(items):,} 张原图{estimate}保存到：\n\n{directory}', parent=self.root):
            return
        self.download_directory.set(str(directory))
        settings = load_json(DATA / 'settings.json')
        settings['download_directory'] = str(directory)
        try:
            write_json(DATA / 'settings.json', settings)
        except OSError:
            pass
        self.pending_download = DownloadJob(self.source.serial, items, directory,
                                            {f'img_{index:06d}': self.result(item) for index, item in enumerate(items, 1)})
        self.resume_download()

    def pause_download(self):
        if self.current_download:
            self.current_download.stop.set()
            self.pause_button.state(['disabled'])
            self.status.configure(text='正在暂停，等当前图片传输结束…')

    def resume_download(self):
        job = self.pending_download
        if not job or self.busy:
            return
        if not self.source or self.source.serial != job.serial:
            self.status.configure(text='请连接下载时使用的手机，再继续下载。')
            return
        source = self.source
        job.stop.clear()
        self.current_download = job

        def work():
            return download_selection(source, job.items, job.destination.parent,
                                      lambda *values:self.progress('下载', *values), destination=job.destination,
                                      stop=job.stop, predictions=job.predictions, batch_id=job.batch_id)

        def done(result):
            manifest, count, failures = result
            self.current_download = None
            if count == len(job.items):
                self.pending_download = None
                self.update_status()
                self.status.configure(text=f'已下载全部 {count:,} 张')
                messagebox.showinfo('下载完成', f'{count} 张已保存到\n{manifest.parent}', parent=self.root)
            else:
                self.update_status()
                state = '已暂停' if job.stop.is_set() else '部分图片未下载'
                self.status.configure(text=f'{state} · 已保存 {count:,}/{len(job.items):,} 张 · 本次失败 {failures:,} 张')

        self.run(work, done, f'正在下载 {len(job.items):,} 张原图…')

    def edit_place(self, initial=''):
        values = simpledialog.askstring('添加地点', '输入纬度, 经度。也可以从一张有 GPS 的照片设为地点。',
                                        initialvalue=initial, parent=self.root)
        if values is None:
            return
        try:
            lat, lon = coordinates(values)
        except ValueError as error:
            messagebox.showerror('地点坐标', str(error), parent=self.root)
            return
        name = simpledialog.askstring('地点名称', '给这个地址或地点起个名字。', parent=self.root)
        if not name or not name.strip() or name.strip()=='全部地点':
            return
        km = simpledialog.askfloat('地点范围', '筛选该地点周围多少公里？', initialvalue=1, minvalue=0.01, parent=self.root)
        if km is None:
            return
        if name.strip() in self.places and not messagebox.askokcancel(
                '更新地点', f'将替换“{name.strip()}”的坐标和范围。原设置会被覆盖。',default='cancel',parent=self.root):
            return
        self.places[name.strip()] = {'lat':lat,'lon':lon,'km':km}
        write_json(DATA/'places.json', self.places)
        self.place.configure(values=['全部地点', *sorted(self.places)])
        self.place.set(name.strip());self.filter()

    def preview(self, item):
        if self.busy:
            return
        source = self.source
        preview_size = (790, max(220,self.root.winfo_screenheight()-385))

        def work():
            with TemporaryDirectory(prefix='keeporclear-view-') as folder:
                path = download_original(source, item, Path(folder))
                with Image.open(path) as photo:
                    meta = original_metadata(photo)
                    photo.draft('RGB', (790, 590))
                    pixels = ImageOps.exif_transpose(photo).convert('RGB')
                    pixels.thumbnail(preview_size)
                    return pixels, meta

        def done(result):
            pixels, (taken, gps, camera) = result
            passage = self.clip_text.get(item.path)
            key = photo_key(source.serial, item)
            meta = self.records.setdefault(key, {})
            previous = photo_origin(item.path, meta.get('camera'))
            changed = taken != meta.get('taken_at','') or gps != meta.get('gps','')
            meta.update(taken_at=taken, gps=gps, camera=camera)
            try:
                write_json(DATA/'analysis.json', self.records)
            except OSError:
                self.status.configure(text='无法保存照片信息，本次仍可预览。')
            origin = photo_origin(item.path, camera)
            if origin != previous or (changed and not (self.groups or self.quality_hints)):
                page = self.page
                self.filter()
                self.turn(page)
            window=tk.Toplevel(self.root)
            window.title(f'{origin} · {item.name}')
            window.minsize(430,200)
            window.configure(bg=self.colors.panel)
            if passage:
                def copy():
                    window.clipboard_clear()
                    window.clipboard_append(passage)
                    copy_button.configure(text='已复制')
                copy_button = ttk.Button(window,text='复制整组字幕',command=copy)
                copy_button.pack(side='bottom',pady=4)
                lines = tk.Text(window,width=65,height=3,wrap='char',bg=self.colors.field,fg=self.colors.ink)
                lines.insert('1.0',passage)
                lines.configure(state='disabled')
                lines.pack(side='bottom',fill='x',padx=12)
            score = meta.get('score')
            detail = category_title(meta.get('category')) or '尚未分类'
            if isinstance(score,(int,float)):
                detail += f' · 模型分数 {score:.3f}'
            if meta.get('model_version'):
                detail += ' · '+compact_model_version(meta['model_version'])
            manual = meta.get('manual_tags',[])
            suggestions = photo_tags({'tag_prediction':meta.get('tag_prediction',{})})
            if manual:
                detail += '\n手动标签 · '+' / '.join(manual)
            if suggestions:
                detail += '\n建议标签 · '+' / '.join(suggestions)
            ttk.Label(window,text=detail,wraplength=650).pack(side='bottom',padx=12,pady=4)
            ttk.Label(window,text=f'{item.album} · {item.width} × {item.height} · {item.size/2**20:.2f} MB').pack(side='bottom')
            picture=ImageTk.PhotoImage(pixels, master=window)
            label=ttk.Label(window, image=picture);label.image=picture;label.pack(padx=12,pady=12)
            time_source = 'EXIF 拍摄时间' if taken else item.date_source
            ttk.Label(window, text=f'{time_source} · {taken or item.display_date or "时间未知"} · {camera or item.album}',wraplength=630).pack(pady=3)
            ttk.Label(window, text=f'位置 {gps or "未记录"}').pack(pady=3)
            if gps:
                ttk.Button(window, text='把照片位置保存为地点', command=lambda:self.edit_place(gps)).pack(pady=8)

        self.run(work, done, '正在读取已选原图…')

    def trash_selected(self):
        items = self.selected_items()
        if self.busy or not items:
            return
        files = '\n'.join(PurePosixPath(item.path).name for item in items[:6])
        if len(items)>6:
            files += f'\n及其余 {len(items)-6} 张'
        origins = [photo_origin(item.path, self.result(item).get('camera')) for item in items]
        summary = origin_summary(origins)
        prompt = f'将从手机相册移入 KeepOrClear 回收区，共 {len(items):,} 张。\n{summary}\n\n{files}'
        if any(kind != '截图' for kind in origins):
            phrase = simpledialog.askstring('保护手机原图', prompt + '\n\n包含实拍或来源不明的图片，请核对后输入“确认移入”。', parent=self.root)
            if phrase != '确认移入':
                return
        elif not messagebox.askokcancel('确认移入回收区', prompt + '\n\n截图为推断结果，请核对所选图片。', default='cancel', parent=self.root):
            return
        source = self.source

        def done(result):
            moved, failed = result
            self.trash.extend(moved)
            self.selection.difference_update(record.original for record in moved)
            self.filter()
            self.status.configure(text=f'移入回收区 {len(moved)} 张 · 失败 {len(failed)} 张')

        self.run(lambda:move_to_trash(source, items), done, '正在移动选中的照片…')

    def open_trash(self):
        if self.busy or not self.source:
            return
        source = self.source

        def done(items):
            self.trash = items
            self.show_trash(items)

        self.run(lambda:list_trash(source), done, '正在读取 KeepOrClear 回收区…')

    def show_trash(self, items):
        window = tk.Toplevel(self.root)
        window.title('KeepOrClear 回收区')
        window.geometry('770x420')
        window.configure(bg=self.colors.panel)
        tree = ttk.Treeview(window, columns=('origin','album'), selectmode='extended')
        tree.heading('origin', text='推测来源')
        tree.column('origin',width=110,stretch=False)
        tree.heading('#0', text='照片');tree.heading('album', text='原相册')
        tree.pack(fill='both', expand=True, padx=12, pady=12)
        lookup = {}
        source = self.source
        cameras = {photo.path:self.result(photo).get('camera') for photo in self.items}
        origins = {}
        for item in items:
            path = PurePosixPath(item.original)
            origins[item.stored] = photo_origin(item.original,cameras.get(item.original))
            lookup[tree.insert('', 'end', text=path.name, values=(origins[item.stored],str(path.parent)))] = item
        tools = ttk.Frame(window);tools.pack(fill='x', padx=12, pady=(0,12))

        def update(permanent):
            items = [lookup[key] for key in tree.selection()]
            if not items or self.busy:
                return
            if self.source is not source:
                messagebox.showinfo('手机连接已更新','请重新打开回收区。',parent=window)
                return
            if permanent:
                summary = origin_summary([origins[item.stored] for item in items])
                phrase = simpledialog.askstring('确认永久删除', f'将永久删除回收区中选中的 {len(items)} 张。\n{summary}\n此操作无法撤销。要继续，请输入“永久删除”。', parent=window)
                if phrase != '永久删除':
                    return

            def done(result):
                succeeded, failed = result
                self.trash = [item for item in self.trash if item not in succeeded]
                if permanent and succeeded:
                    original = {item.original for item in succeeded}
                    self.removed.update({photo_key(source.serial, item):True for item in self.items if item.path in original})
                    write_json(DATA/'removed.json', self.removed)
                if window.winfo_exists():
                    window.destroy()
                self.filter()
                self.status.configure(text=f'已完成 {len(succeeded)} 张 · 失败 {len(failed)} 张')

            self.run(lambda:change_trash(source, items, permanently=permanent), done,
                     '正在永久删除回收区的选中照片…' if permanent else '正在恢复选中的照片…')

        ttk.Button(tools,text='恢复所选', command=lambda:update(False)).pack(side='left')
        ttk.Button(tools,text='永久删除所选', style='Album.Danger.TButton', command=lambda:update(True)).pack(side='right')


if __name__ == '__main__':
    # Opt into system DPI before creating the first Tk window on Windows.
    import sys
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    app = tk.Tk()
    AlbumClient(app)
    app.mainloop()
