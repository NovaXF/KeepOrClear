"""Local-only mode selector for the phone album."""
from tkinter import ttk, filedialog, messagebox
from tk_runtime import tk
from client_services import MODES, available_modes, load_json, write_json
from album_benchmark import benchmark

DETAIL = {
    'standard': '第四轮 · 每张看两个视图，优先速度',
    'smart': '第四轮分数低于 0.80 时，补算两个视图并交给第五轮',
    'precision': '第五轮 · 每张都用四个视图和纹理特征',
    'legacy': '早期模型 · 七分类',
}


def hardware():
    try:
        import torch
        if not torch.cuda.is_available():
            return 'CPU 模式 · 未检测到可用 CUDA 设备'
        free, total = torch.cuda.mem_get_info()
        return f'{torch.cuda.get_device_name()}    可用显存 {free/2**30:.1f} / {total/2**30:.1f} GB'
    except (ImportError, OSError, RuntimeError, AttributeError):
        return '无法读取设备信息'


def open_center(client, settings):
    if client.busy:
        messagebox.showinfo('AI 模型中心', '请等待当前任务完成。', parent=client.root)
        return
    win = tk.Toplevel(client.root)
    win.title('AI 模型中心')
    win.transient(client.root)
    win.grab_set()
    panel = ttk.Frame(win, padding=22)
    panel.pack(fill='both', expand=True)
    ttk.Label(panel, text='AI 模型中心', font=('Microsoft YaHei UI', 16, 'bold')).pack(anchor='w')
    device = ttk.Label(panel, text='正在读取设备信息…')
    device.pack(anchor='w', pady=(6, 14))
    future = client.thumbnails.submit(hardware)

    def refresh():
        if future.done():
            device.configure(text=future.result())
        else:
            win.after(150, refresh)
    refresh()
    options = available_modes()
    if not options:
        ttk.Label(panel, text='没有可用的本地模型，请检查模型目录和运行环境。').pack()
        return
    choice = tk.StringVar(win, client.mode if client.mode in options else options[0])
    results = {}
    summary = tk.StringVar(win)
    def update():
        summary.set(results.get(choice.get(), '选取最多 64 张本地图片测速。图片只在本机读取。'))
    for mode in options:
        ttk.Radiobutton(panel, text=f'{MODES[mode]}    {DETAIL[mode]}', variable=choice,
                        value=mode, command=update).pack(anchor='w', pady=5)
    ttk.Separator(panel).pack(fill='x', pady=12)
    update()
    ttk.Label(panel, textvariable=summary, width=67, wraplength=490, justify='left').pack(anchor='w')
    ttk.Label(panel, text='测速不含加载、预热和手机传输。应用后下次分析生效，已有结果保留。',
              foreground='#52685f').pack(anchor='w', pady=10)
    bar = ttk.Frame(panel)
    bar.pack(fill='x')

    def measure():
        if client.busy:
            return
        paths = filedialog.askopenfilenames(parent=win, title='选择本地测速样本（最多取前 64 张）',
                filetypes=[('图片', '*.jpg *.jpeg *.png *.webp *.bmp')])[:64]
        if not paths:
            return
        mode = choice.get()
        results[mode] = '正在测试' + MODES[mode] + '模式…'
        update()
        test.state(['disabled'])
        def work():
            try:
                return benchmark(mode, paths)[0]
            except Exception as error:
                return str(error)
        def done(r):
            if isinstance(r, str):
                text = '测速失败 · ' + r
            else:
                rate = r['per_minute']
                text = (f"{r['n']} 张 · 失败 {r['errors']} 张 · 每分钟约 {rate:.0f} 张 · 本地万张约 {10000/rate:.1f} 分钟"
                        + f"\n总耗时 {r['seconds']:.2f} 秒，其中推理 {r['inference']:.2f} 秒")
                if mode == 'smart':
                    text += f" · 追加计算 {r['precision']} 张"
                if r['peak_mib']:
                    text += f"\nPyTorch 峰值分配 {r['peak_mib']} MiB"
            client.status.configure(text=MODES[mode]+' · '+text.splitlines()[0])
            if win.winfo_exists():
                results[mode] = text
                test.state(['!disabled'])
                update()
        client.run(work, done, results[mode])

    def apply():
        data = load_json(settings)
        data['mode'] = choice.get()
        try:
            write_json(settings, data)
        except OSError as exc:
            messagebox.showerror('无法保存设置', str(exc), parent=win)
            return
        client.mode = choice.get()
        client.mode_button.configure(text='AI 模型中心 · '+MODES[client.mode])
        win.destroy()

    test = ttk.Button(bar, text='本地测速', command=measure)
    test.pack(side='left')
    ttk.Button(bar, text='应用', command=apply, style='Album.Primary.TButton').pack(side='right')
    ttk.Button(bar, text='关闭', command=win.destroy).pack(side='right', padx=8)
