"""Desktop phone album. The index loads independently of original images."""
from pathlib import Path
from queue import Empty, Queue
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import tkinter as tk
from tkinter import filedialog, ttk

from PIL import Image, ImageOps, ImageTk

from phone_album import download_original, download_selection, filtered_photos, original_metadata, phone_index, phone_source


class PhoneGallery:
    PAGE_SIZE = 100

    def __init__(self, parent, open_manifest):
        self.open_manifest = open_manifest
        self.window = tk.Toplevel(parent)
        self.window.title('KeepOrClear · 手机相册')
        self.window.geometry('1180x760')
        self.window.minsize(850, 580)
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        self.events = Queue()
        self.source = None
        self.photos = []
        self.visible = []
        self.selected = set()
        self.page = 0
        self.page_items = {}
        self.busy = False
        self.preview_image = None

        toolbar = ttk.Frame(self.window, padding=(14, 12, 14, 6))
        toolbar.pack(fill='x')
        ttk.Button(toolbar, text='刷新手机相册', command=self.load).pack(side='left', padx=(0, 12))
        self.album = ttk.Combobox(toolbar, state='readonly', values=['全部相册'], width=29)
        self.album.set('全部相册')
        self.album.pack(side='left', padx=(0, 10))
        self.album.bind('<<ComboboxSelected>>', lambda _event: self.apply())
        self.start = self.date_field(toolbar, '从')
        self.end = self.date_field(toolbar, '到')
        ttk.Button(toolbar, text='筛选日期', command=self.apply).pack(side='left', padx=6)

        options = ttk.Frame(self.window, padding=(14, 0, 14, 6))
        options.pack(fill='x')
        self.capture_only = tk.BooleanVar(master=self.window)
        ttk.Checkbutton(options, text='只用拍摄时间筛选', variable=self.capture_only, command=self.apply).pack(side='left')
        ttk.Label(options, text='日期格式 YYYY-MM-DD，起止当天都包含').pack(side='left', padx=12)
        self.download_button = ttk.Button(options, text='下载已选原图', command=self.download, state='disabled')
        self.download_button.pack(side='right')
        self.open_button = ttk.Button(options, text='打开下载清单', state='disabled')
        self.open_button.pack(side='right', padx=6)

        content = ttk.Frame(self.window, padding=(14, 0, 14, 0))
        content.pack(fill='both', expand=True)
        left = ttk.Frame(content)
        left.pack(side='left', fill='both', expand=True)
        preview = ttk.Frame(content, width=390, padding=(12, 0, 0, 0))
        preview.pack(side='right', fill='both')
        preview.pack_propagate(False)
        columns = ('time', 'source', 'album')
        self.tree = ttk.Treeview(left, columns=columns, selectmode='extended')
        for col, caption, width in (('#0', '日期 / 文件名', 245), ('time', '时间', 76),
                                    ('source', '时间来源', 102), ('album', '相册', 140)):
            self.tree.heading(col, text=caption)
            self.tree.column(col, width=width, minwidth=52, stretch=(col in {'#0', 'album'}))
        scroll = ttk.Scrollbar(left, orient='vertical', command=self.tree.yview)
        scroll.pack(side='right', fill='y')
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(fill='both', expand=True)
        self.tree.bind('<<TreeviewSelect>>', self.on_selection)
        self.tree.bind('<Double-1>', lambda _event: self.preview())
        self.info = ttk.Label(preview, text='选择照片查看索引信息，双击打开原图预览。', wraplength=360, justify='left')
        self.info.pack(fill='x', pady=(0, 8))
        ttk.Button(preview, text='预览原图 / 读取 EXIF', command=self.preview).pack(anchor='w', pady=(0, 8))
        self.canvas = tk.Canvas(preview, background='#eef1f6', highlightthickness=0, width=360)
        self.canvas.pack(fill='both', expand=True)

        footer = ttk.Frame(self.window, padding=(14, 6, 14, 10))
        footer.pack(fill='x')
        ttk.Button(footer, text='选中筛选结果', command=self.select_all).pack(side='left')
        ttk.Button(footer, text='清空选择', command=self.clear_selection).pack(side='left', padx=6)
        ttk.Button(footer, text='下一页', command=lambda: self.turn(1)).pack(side='right')
        ttk.Button(footer, text='上一页', command=lambda: self.turn(-1)).pack(side='right', padx=5)
        self.status = ttk.Label(footer)
        self.status.pack(side='left', padx=(6, 0))
        self.poll_id = self.window.after(70, self.poll)
        self.window.bind('<Destroy>', self.stop_polling, add='+')
        self.load()

    def date_field(self, parent, caption):
        ttk.Label(parent, text=caption).pack(side='left', padx=4)
        field = ttk.Entry(parent, width=12)
        field.pack(side='left')
        field.bind('<Return>', lambda _event: self.apply())
        return field

    def background(self, action, done, message):
        if self.busy:
            return
        self.busy = True
        self.download_button.state(['disabled'])
        self.status.config(text=message)

        def worker():
            try:
                self.events.put(('done', done, action()))
            except (OSError, RuntimeError, ValueError, SyntaxError, subprocess.SubprocessError) as exc:
                self.events.put(('error', None, str(exc)))

        Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            while True:
                kind, callback, data = self.events.get_nowait()
                if kind == 'status':
                    self.status.config(text=data)
                    continue
                self.busy = False
                self.update_status()
                if kind == 'error':
                    self.status.config(text=data)
                else:
                    callback(data)
        except Empty:
            pass
        self.poll_id = self.window.after(70, self.poll)

    def close(self):
        if self.busy:
            self.status.config(text='请等当前读取或下载结束再关闭手机相册。')
            return
        self.window.destroy()

    def stop_polling(self, event):
        if event.widget is self.window and self.poll_id:
            self.window.after_cancel(self.poll_id)
            self.poll_id = None

    def load(self):
        def fetch():
            source = phone_source()
            return source, phone_index(source)

        def done(result):
            self.source, self.photos = result
            albums = sorted({item.album for item in self.photos})
            self.album.configure(values=['全部相册', *albums])
            if self.album.get() not in albums:
                self.album.set('全部相册')
            self.apply()

        self.background(fetch, done, '正在读取手机索引…')

    def apply(self):
        try:
            self.visible = filtered_photos(self.photos, self.album.get() if self.album.get() != '全部相册' else '',
                                           self.start.get().strip(), self.end.get().strip(), self.capture_only.get())
        except ValueError:
            self.status.config(text='请输入有效的 YYYY-MM-DD 日期，开始日期须早于或等于结束日期。')
            return
        self.selected.clear()
        self.page = 0
        self.render()
        self.info.config(text='选择照片查看索引信息，双击打开原图预览。')
        self.canvas.delete('all')

    def render(self):
        self.tree.delete(*self.tree.get_children())
        self.page_items.clear()
        start = self.page * self.PAGE_SIZE
        last_day = None
        for index, item in enumerate(self.visible[start:start + self.PAGE_SIZE]):
            day = item.display_date[:10] or '日期未知'
            if day != last_day:
                parent = self.tree.insert('', 'end', text=day, open=True)
                last_day = day
            key = f'file-{index}'
            self.tree.insert(parent, 'end', iid=key, text=item.name,
                             values=(item.display_date[11:19], item.date_source, item.album))
            self.page_items[key] = item
        self.tree.selection_set([key for key, item in self.page_items.items() if item.path in self.selected])
        self.update_status()

    def on_selection(self, _event):
        keys = self.tree.selection()
        self.selected.difference_update(item.path for item in self.page_items.values())
        self.selected.update(self.page_items[key].path for key in keys if key in self.page_items)
        item = self.current_photo()
        if item:
            if item != getattr(self, 'shown_photo', None):
                self.canvas.delete('all')
            self.shown_photo = item
            self.show_info(item)
        self.update_status()

    def show_info(self, item, original=None):
        time = f'{item.display_date or "未知"}（{item.date_source or "无日期"}）'
        details = [item.name, item.album, time, f'{item.width or "?"} × {item.height or "?"} · {item.size/1024**2:.1f} MB']
        if original:
            taken, gps, camera = original
            details.extend([f'EXIF 拍摄时间 {taken or "未记录"}', f'位置 {gps or "未记录"}'])
            if camera:
                details.append(camera)
        self.info.config(text='\n'.join(details))

    def current_photo(self):
        selected = self.tree.selection()
        focus = self.tree.focus()
        if focus in selected and focus in self.page_items:
            return self.page_items[focus]
        return next((self.page_items[key] for key in selected if key in self.page_items), None)

    def update_status(self):
        pages = max(1, (len(self.visible) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        if not self.busy:
            self.status.config(text=f'当前 {len(self.visible)} 张 · 已选 {len(self.selected)} 张 · {self.page + 1}/{pages} 页')
        self.download_button.state(['!disabled'] if self.selected and not self.busy else ['disabled'])

    def turn(self, delta):
        last = max(0, (len(self.visible) - 1) // self.PAGE_SIZE)
        self.page = min(last, max(0, self.page + delta))
        self.render()

    def select_all(self):
        self.selected = {item.path for item in self.visible}
        self.render()

    def clear_selection(self):
        self.selected.clear()
        self.render()

    def preview(self):
        item = self.current_photo()
        if not item or self.busy:
            return
        source = self.source
        dimensions = (max(320, self.canvas.winfo_width()), max(260, self.canvas.winfo_height()))

        def fetch():
            with TemporaryDirectory(prefix='keeporclear-preview-') as temp:
                path = download_original(source, item, Path(temp))
                with Image.open(path) as image:
                    metadata = original_metadata(image)
                    image.draft('RGB', dimensions)
                    preview = ImageOps.exif_transpose(image).convert('RGB')
                    preview.thumbnail(dimensions)
                    return preview, metadata

        def done(result):
            if self.current_photo() != item:
                return
            preview, metadata = result
            self.show_info(item, metadata)
            self.canvas.delete('all')
            self.preview_image = ImageTk.PhotoImage(preview, master=self.window)
            self.canvas.create_image(self.canvas.winfo_width() // 2, self.canvas.winfo_height() // 2, image=self.preview_image)

        self.background(fetch, done, '正在读取所选原图…')

    def download(self):
        if self.busy or not self.selected:
            return
        selection = [item for item in self.visible if item.path in self.selected]
        parent = filedialog.askdirectory(parent=self.window, title='选择下载目录，将为所选照片建立独立批次')
        if not parent:
            return
        source = self.source

        def progress(index, total, failures):
            if index == total or index % 5 == 0:
                self.events.put(('status', None, f'下载 {index}/{total} · 失败 {failures}'))

        def done(result):
            manifest, count, failures = result
            self.status.config(text=f'已下载 {count} 张 · 失败 {failures}')
            if count:
                self.open_button.configure(state='normal', command=lambda: self.open_manifest(manifest))

        self.background(lambda: download_selection(source, selection, Path(parent), progress), done, f'开始下载 {len(selection)} 张…')
