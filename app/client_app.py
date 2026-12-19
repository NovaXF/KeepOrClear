"""Consumer phone album. Dataset annotation has its own launcher and window."""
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

from album import ANNOTATION_TAGS, display_category as category_title
from client_services import (
    IO_ERRORS, PRIVATE, analyse_selection, change_trash, coordinates, list_trash,
    load_json, move_to_trash, photo_key, thumbnail, within_radius, write_json,
)
from phone_album import (PhonePhoto, download_original, download_selection, filtered_photos,
                         original_metadata, phone_index, phone_source, photo_origin, ORIGINS)


BG = '#f2f5f2'
INK = '#162a24'
MUTED = '#52685f'
PANEL = '#ffffff'
GREEN = '#236747'
GREEN_LIGHT = '#e3f2e8'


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


class AlbumClient:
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

    def label(self, parent, value, *, size=10, bold=False, bg=BG):
        return tk.Label(parent, text=value, bg=bg, fg=INK if bold else MUTED, anchor='w',
                        font=('Microsoft YaHei UI', size, 'bold' if bold else 'normal'))

    def build(self):
        self.root.title('KeepOrClear · 手机相册')
        self.root.geometry('1310x840')
        self.root.minsize(1020, 690)
        self.root.configure(bg=BG)
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('.', font=('Microsoft YaHei UI', 10))
        style.configure('TButton', padding=(10, 7), background=PANEL, foreground=INK)
        style.configure('Album.Primary.TButton', background=GREEN, foreground=PANEL)
        style.map('Album.Primary.TButton', background=[('disabled', '#a6b9ae'), ('active', '#2a7654')])
        style.configure('Album.Danger.TButton', foreground='#9d3530')

        header = tk.Frame(self.root, bg=PANEL, padx=24, pady=17)
        header.pack(fill='x')
        self.label(header, 'KeepOrClear', size=11, bold=True, bg=PANEL).pack(side='left')
        self.label(header, '手机相册', size=19, bold=True, bg=PANEL).pack(side='left', padx=(18, 0))
        self.label(header, '图片来源', bold=True, bg=PANEL).pack(side='left', padx=(24, 6))
        self.origin = ttk.Combobox(header, values=ORIGINS, state='readonly', width=12)
        self.origin.current(0)
        self.origin.pack(side='left')
        self.origin.bind('<<ComboboxSelected>>', lambda event: self.filter())
        ttk.Button(header, text='回收区', command=self.open_trash).pack(side='right', padx=(8, 0))
        ttk.Button(header, text='连接 / 刷新手机', style='Album.Primary.TButton', command=self.load).pack(side='right')
        from album_modes import open_center
        self.mode_button = ttk.Button(header, text='AI 模型中心 · '+MODES.get(self.mode, '未安装'),
                                      command=lambda: open_center(self, DATA/'settings.json'))
        self.mode_button.pack(side='right', padx=(0, 8))
        self.connection = self.label(header, '尚未连接手机', bg=PANEL)
        self.connection.pack(side='right', padx=14)

        body = tk.Frame(self.root, bg=BG, padx=18, pady=16)
        body.pack(fill='both', expand=True)
        controls = tk.Frame(body, bg=PANEL, padx=15, pady=15, width=223)
        controls.pack(side='left', fill='y', padx=(0, 16))
        self.label(controls, '查找照片', size=15, bold=True, bg=PANEL).pack(fill='x', pady=(0, 12))
        self.album = self.combo(controls, '相册', ['全部相册'])
        self.start = self.field(controls, '开始日期 YYYY-MM-DD')
        self.end = self.field(controls, '结束日期 YYYY-MM-DD')
        self.capture = tk.BooleanVar(master=self.root)
        ttk.Checkbutton(controls, text='仅拍摄时间', variable=self.capture, command=self.filter).pack(anchor='w', pady=4)
        self.place = self.combo(controls, '地点', ['全部地点', *sorted(self.places)])
        ttk.Button(controls, text='添加地点', command=self.edit_place).pack(fill='x', pady=(3, 2))
        self.category = self.combo(controls, '模型分类', ['全部分类', *map(category_title, ANNOTATION_TAGS)])
        filter_buttons = tk.Frame(controls, bg=PANEL)
        filter_buttons.pack(fill='x', pady=(12, 4))
        ttk.Button(filter_buttons, text='应用筛选', command=self.filter).pack(side='left', fill='x', expand=True)
        ttk.Button(filter_buttons, text='清除', command=self.reset_filters).pack(side='left', padx=(4, 0))
        self.analysis_button = ttk.Button(controls, text='分析所选或当前范围', command=self.analyse)
        self.analysis_button.pack(fill='x', pady=(1, 4))
        self.quality_button=ttk.Button(controls,text='筛选疑似废片',command=self.find_blurred)
        self.quality_button.pack(fill='x',pady=(1,3))
        hint = self.label(controls, '来源由相册、文件名和已有相机信息推断。地点与分类需先分析。', bg=PANEL)
        hint.configure(wraplength=177, justify='left');hint.pack(fill='x', pady=(6, 0))

        gallery = tk.Frame(body, bg=BG)
        gallery.pack(side='left', fill='both', expand=True)
        heading = tk.Frame(gallery, bg=BG)
        heading.pack(fill='x', pady=(0, 8))
        self.section = self.label(heading, '照片', size=18, bold=True)
        self.section.pack(side='left')
        self.download_all_button = ttk.Button(heading, text='下载当前筛选全部', command=self.download_all,
                                              style='Album.Primary.TButton')
        self.download_all_button.pack(side='right')
        ttk.Button(heading, text='清空选择', command=self.clear).pack(side='right')
        ttk.Button(heading, text='选中本页', command=self.select_page).pack(side='right', padx=6)
        self.clip_button = ttk.Button(heading, text='找连续字幕', width=11, command=self.find_clips)
        self.clip_button.pack(side='right', padx=4)
        self.checkin_button=ttk.Button(heading,text='找打卡组',width=10,command=self.find_checkins)
        self.checkin_button.pack(side='right')
        self.grid = tk.Frame(gallery, bg=BG)
        self.grid.pack(fill='both', expand=True)
        for i in range(3):
            self.grid.columnconfigure(i, weight=1, uniform='columns')
            self.grid.rowconfigure(i, weight=1, uniform='rows')

        bottom = tk.Frame(self.root, bg=PANEL, padx=20, pady=10)
        bottom.pack(fill='x', before=body)
        self.status = self.label(bottom, '', bg=PANEL)
        self.status.pack(side='left')
        self.download_button = ttk.Button(bottom, text='下载已选', command=self.download, style='Album.Primary.TButton')
        self.download_button.pack(side='right')
        self.trash_button = ttk.Button(bottom, text='移入回收区', command=self.trash_selected, style='Album.Danger.TButton')
        self.trash_button.pack(side='right', padx=8)
        ttk.Button(bottom, text='下一页', command=lambda: self.turn(1)).pack(side='right')
        self.page_label = self.label(bottom, '', bg=PANEL)
        self.page_label.pack(side='right', padx=8)
        ttk.Button(bottom, text='上一页', command=lambda: self.turn(-1)).pack(side='right')
        self.pause_button = ttk.Button(bottom, text='暂停下载', command=self.pause_download)
        self.resume_button = ttk.Button(bottom, text='继续下载', command=self.resume_download)

        destination = tk.Frame(self.root, bg=PANEL, padx=20, pady=4)
        destination.pack(fill='x', before=body)
        self.label(destination, '下载目录', bold=True, bg=PANEL).pack(side='left', padx=(0, 8))
        self.destination_entry = ttk.Entry(destination, textvariable=self.download_directory)
        self.destination_entry.pack(side='left', fill='x', expand=True)
        ttk.Button(destination, text='浏览…', command=self.choose_download_directory).pack(side='left', padx=(8, 0))
        self.render()

    def combo(self, parent, caption, options):
        self.label(parent, caption, bg=PANEL).pack(fill='x', pady=(7, 3))
        field = ttk.Combobox(parent, values=options, state='readonly', width=18)
        field.set(options[0]);field.pack(fill='x')
        field.bind('<<ComboboxSelected>>', lambda _event: self.filter())
        return field

    def field(self, parent, caption):
        self.label(parent, caption, bg=PANEL).pack(fill='x', pady=(7, 3))
        field = ttk.Entry(parent, width=18)
        field.pack(fill='x')
        field.bind('<Return>', lambda _event: self.filter())
        return field

    def close(self):
        if self.busy:
            self.status.configure(text='当前操作完成后可以关闭相册。')
            return
        self.closed = True
        self.root.after_cancel(self.poll_id)
        self.thumbnails.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()

    def run(self, action, done, message):
        if self.busy or self.closed:
            return
        self.busy = True
        self.update_status()
        self.status.configure(text=message)

        def worker():
            try:
                self.events.put(('done', done, action()))
            except IO_ERRORS + (ImportError,) as error:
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
                        picture = ImageTk.PhotoImage(image, master=self.root)
                        label.image = picture
                        label.configure(image=picture, text='')
                elif action == 'progress':
                    self.status.configure(text=data)
                else:
                    self.busy = False
                    self.update_status()
                    if action == 'done':
                        callback(data)
                    else:
                        self.current_download = None
                        self.update_status()
                        self.status.configure(text=data)
        except Empty:
            pass
        self.poll_id = self.root.after(75, self.poll)

    def load(self):
        def fetch():
            source = phone_source()
            return source, phone_index(source), list_trash(source)

        def done(data):
            self.selection.clear()
            self.source, self.items, self.trash = data
            self.album.configure(values=['全部相册', *sorted({p.album for p in self.items})])
            if self.album.get() not in self.album['values']:
                self.album.set('全部相册')
            self.connection.configure(text=f'手机已连接 · {len(self.items):,} 张')
            self.filter()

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
        self.quality_hints.clear()
        self.quality_button.configure(text='筛选疑似废片')
        self.checkin_positions.clear()
        self.checkin_button.configure(text='找打卡组')
        self.clip_positions.clear()
        self.clip_text.clear()
        self.clip_button.configure(text='找连续字幕')
        try:
            scope = self.date_scope()
        except ValueError:
            self.visible = []
            self.selection.clear()
            self.page = 0
            self.render()
            self.status.configure(text='请输入有效日期，开始日期须早于或等于结束日期。')
            return
        place = self.places.get(self.place.get())
        category = self.category.get()
        self.visible = []
        for item in scope:
            meta = self.result(item)
            if place and not within_radius(meta.get('gps'), place):
                continue
            if category != '全部分类' and category_title(meta.get('category')) != category_title(category):
                continue
            self.visible.append(item)
        self.selection.intersection_update(item.path for item in self.visible)
        self.page = 0
        self.render()
        if (place or category != '全部分类') and not self.visible and scope:
            self.status.configure(text='当前无匹配结果。可以先分析照片，再按地点或模型分类筛选。')

    def reset_filters(self):
        for control in (self.origin, self.album, self.place, self.category):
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
        if not self.visible:
            message = '连接手机后即可浏览照片' if self.source is None else '当前筛选没有照片'
            self.label(self.grid, message, size=14, bold=True).grid(row=0, column=0, columnspan=3, pady=35)
        for index, item in enumerate(self.page_items()):
            self.card(index, item)
        self.update_status()

    def card(self, index, item):
        selected = item.path in self.selection
        bg = GREEN_LIGHT if selected else PANEL
        frame = tk.Frame(self.grid, bg=bg, padx=8, pady=6, highlightthickness=1,
                         highlightbackground=GREEN if selected else '#d9e4dc')
        frame.grid(row=index//3, column=index%3, padx=4, pady=4, sticky='nsew')
        flag = tk.BooleanVar(master=self.root, value=selected)
        tick = ttk.Checkbutton(frame, text=item.display_date[:10] or '日期未知', variable=flag,
                               command=lambda: self.set_selected(item, flag.get(), frame))
        tick.pack(anchor='w', fill='x')
        tile = tk.Label(frame, text='预览', background='#dce7df', foreground=MUTED, cursor='hand2')
        tile.pack(fill='both', expand=True, pady=4)
        tile.bind('<Button-1>', lambda _event:self.preview(item))
        self.tiles[item.path] = tile
        meta = self.result(item)
        name = item.name if len(item.name)<=31 else item.name[:28]+'…'
        self.label(frame, name, size=9, bold=True, bg=bg).pack(fill='x')
        subtitle = photo_origin(item.path, meta.get('camera')) + ' · ' + (category_title(meta.get('category')) or item.album)
        if meta.get('stage') in MODES:
            subtitle += ' · ' + MODES[meta['stage']]
        if meta.get('gps'):
            subtitle += ' · 有位置'
        if item.path in self.quality_hints:
            subtitle='疑似废片 · '+self.quality_hints[item.path]
        elif item.path in self.checkin_positions:
            subtitle=self.checkin_positions[item.path]
        elif item.path in self.clip_positions:
            subtitle = self.clip_positions[item.path]+' · 疑似连续字幕'
        self.label(frame, subtitle, size=8, bg=bg).pack(fill='x')
        generation, source = self.generation, self.source

        def load_image():
            try:
                image = thumbnail(source, item, DATA/'thumbnails')
                image.thumbnail((235, 132))
                self.events.put(('tile', None, (generation, item.path, image)))
            except IO_ERRORS:
                pass

        self.futures.append(self.thumbnails.submit(load_image))

    def set_selected(self, item, selected, frame):
        if selected:
            self.selection.add(item.path)
        else:
            self.selection.discard(item.path)
        frame.configure(highlightbackground=GREEN if selected else '#d9e4dc')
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
        pages = max(1,(len(self.visible)+self.PER_PAGE-1)//self.PER_PAGE)
        self.page_label.configure(text=f'{self.page+1} / {pages}')
        self.section.configure(text=f'{self.origin.get()} · {len(self.visible):,}')
        enabled = bool(self.selection and not self.busy)
        for button in (self.download_button, self.trash_button):
            button.state(['!disabled'] if enabled else ['disabled'])
        self.analysis_button.state(['!disabled'] if self.items and not self.busy else ['disabled'])
        self.download_all_button.state(['!disabled'] if self.visible and not self.busy else ['disabled'])
        if self.current_download:
            self.resume_button.pack_forget()
            self.pause_button.pack(side='right', padx=5)
            self.pause_button.state(['disabled'] if self.current_download.stop.is_set() else ['!disabled'])
        else:
            self.pause_button.pack_forget()
            if self.pending_download:
                self.resume_button.pack(side='right', padx=5)
                self.resume_button.state(['disabled'] if self.busy else ['!disabled'])
            else:
                self.resume_button.pack_forget()
        if not self.busy:
            self.status.configure(text=f'已选 {len(self.selection):,} 张')

    def progress(self, verb, index, total, failures):
        if index % 5 == 0 or index == total:
            self.events.put(('progress', None, f'{verb} {index}/{total} 张 · 失败 {failures} 张'))

    def analyse(self):
        if self.busy or not self.source:
            return
        try:
            items = self.selected_items() or (self.visible if self.quality_hints or self.clip_positions or self.checkin_positions else self.date_scope())
        except ValueError:
            self.filter()
            return
        if not items:
            return
        mode = self.mode
        if not messagebox.askokcancel('分析手机照片', f'{MODES.get(mode, "默认")}模式 · 将读取 {len(items):,} 张照片，在电脑上识别模型分类和 GPS。', parent=self.root):
            return
        source, previous = self.source, self.records
        start = perf_counter()

        def work():
            result = analyse_selection(source, items, previous, lambda *values: self.progress('分析', *values), mode=mode)
            write_json(DATA/'analysis.json', result[0])
            return result

        def done(result):
            self.records, count, failures = result
            self.filter()
            elapsed = max(perf_counter()-start, .001)
            cached = len(items)-count-failures
            speed = f' · 含传输 {60*count/elapsed:.0f} 张/分钟' if count else ''
            self.status.configure(text=f'分析 {count} 张 · 缓存 {cached} 张 · 失败 {failures} 张{speed}')

        self.run(work, done, '正在准备本机模型…')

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

    def start_download(self, selection):
        items = tuple(selection)
        if self.busy or not items:
            return
        value = self.download_directory.get().strip().strip('"')
        directory = Path(value)
        if not value or not directory.is_absolute():
            self.destination_entry.focus_set()
            self.status.configure(text='请填写下载目录的完整路径，或点击“浏览”。')
            return
        if not directory.parent.is_dir() or (directory.exists() and not directory.is_dir()):
            self.destination_entry.focus_set()
            self.status.configure(text='下载目录不可用。请浏览选择目录，或填写已有目录下的新文件夹。')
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
        self.places[name.strip()] = {'lat':lat,'lon':lon,'km':km}
        write_json(DATA/'places.json', self.places)
        self.place.configure(values=['全部地点', *sorted(self.places)])
        self.place.set(name.strip());self.filter()

    def preview(self, item):
        if self.busy:
            return
        source = self.source

        def work():
            with TemporaryDirectory(prefix='keeporclear-view-') as folder:
                path = download_original(source, item, Path(folder))
                with Image.open(path) as photo:
                    meta = original_metadata(photo)
                    photo.draft('RGB', (790, 590))
                    pixels = ImageOps.exif_transpose(photo).convert('RGB')
                    pixels.thumbnail((790, 560))
                    return pixels, meta

        def done(result):
            pixels, (taken, gps, camera) = result
            key = photo_key(source.serial, item)
            meta = self.records.setdefault(key, {})
            previous = photo_origin(item.path, meta.get('camera'))
            meta.update(taken_at=taken, gps=gps, camera=camera)
            write_json(DATA/'analysis.json', self.records)
            origin = photo_origin(item.path, camera)
            if origin != previous:
                self.filter()
            window=tk.Toplevel(self.root)
            window.title(f'{origin} · {item.name}')
            if item.path in self.clip_text:
                ttk.Label(window,text='本组字幕（自动识别）  '+self.clip_text[item.path],wraplength=730).pack(padx=12,pady=6)
            picture=ImageTk.PhotoImage(pixels, master=window)
            label=ttk.Label(window, image=picture);label.image=picture;label.pack(padx=12,pady=12)
            ttk.Label(window, text=f'{taken or item.display_date or "时间未知"} · {camera or item.album}').pack(pady=3)
            ttk.Label(window, text=f'位置 {gps or "未记录"}').pack(pady=3)
            if meta.get('category'):
                ttk.Label(window, text=f'模型建议 {category_title(meta["category"])} · {meta["score"]:.0%}').pack(pady=3)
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
    app = tk.Tk()
    AlbumClient(app)
    app.mainloop()
