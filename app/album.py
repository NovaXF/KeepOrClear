"""Local album inventory and annotation. Originals are never modified."""
import argparse
import csv
import json
import re
import hashlib
import random
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile
import sys

_codecs = Path(__file__).resolve().parents[1]/'runtime/heif'
if _codecs.is_dir():
    sys.path.append(str(_codecs))
try:
    import pillow_heif
except ImportError:
    pass
else:
    pillow_heif.register_heif_opener()

LABELS = ['手写作业与笔记', '题目与学习材料', '聊天记录', '订单与交易记录', '娱乐图片', '语句与观点收藏', '生活照片与其他']

# Annotation categories can evolve independently of the legacy checkpoint labels.
COMMON_TAGS = ('语录','敏感信息','重要凭证','模糊误拍')
DISPLAY_NAMES = {'游戏与娱乐':'游戏和动漫','学习与笔记':'文档与记录','电子与电路':'工程与技术',
                 '文字与资讯':'文字与资讯','订单与交易':'购物与交易'}
ANNOTATION_TAGS = {
    '课程学习': ('学习资料', '习题'),
    '学习与笔记': ('草稿字条', '表格', '通知与说明', '个人记录'),
    '电子与电路': ('电路硬件', '技术图纸', '代码', '仪器设备'),
    '聊天记录': ('私聊', '群聊', 'AI聊天', '通知消息'),
    '订单与交易': ('商品信息', '交易记录'),
    '二维码与条形码': ('二维码', '条形码'),
    '游戏与娱乐': ('游戏', '漫画', '动画', '插画'),
    '表情包': (),
    '社交动态': ('日常生活', '游戏与娱乐', '热点时事', '知识经验', '评论'),
    '文字与资讯': ('文章', '知识资讯', '观点段子'),
    '影视与视频': ('电影电视剧', '综艺访谈', '其他视频'),
    '应用界面': ('系统设置', '操作教程', '异常报错', '其他界面'),
    '生活与其他': ('风景和环境', '美食', '人像', '动物', '植物', '物品', '活动与现场', '运动', '桌面与空间'),
}

CATEGORY_NOTES = {
    '课程学习': '教材、课件（含电路图）、板书、笔记、知识总结和看不出具体题目的推导选「学习资料」。能辨认出具体问题的例题、作业、试题及解析选「习题」。同时有独立知识讲解和习题可双选。按画面内容判断，无需猜测来源。',
    '学习与笔记': '私人字条选「草稿字条」。成绩、绩点、测试结果、便签和个人查询结果选「个人记录」。整张课表选「表格」，比赛规则、通知和集训要求选「通知与说明」。',
    '电子与电路': '硬件、工程图纸、项目代码和仪器。赛道设计选技术图纸，实拍场地全景归生活与其他，课件习题归课程学习。',
    '聊天记录': '好友或加群申请选「通知消息」。AI 助手问答选「AI聊天」，剧情长文选「文字与资讯 → 文章」。',
    '订单与交易': '浏览商品、规格或评价选商品信息。订单、付款、小票、物流和售后选交易记录。独立工程图按图纸归类。',
    '二维码与条形码': '主要用来扫码的图片，如取件码、入场码。订单里附带的条码随订单归类。',
    '游戏与娱乐': '游戏界面、战绩和攻略选游戏。分格或气泡对白选漫画，连续镜头或动画字幕选动画，单幅角色画选插画。横竖屏仅作参考。',
    '表情包': '主要用来表达情绪或回复别人的梗图、贴纸。完整对话选「聊天记录」。',
    '社交动态': '公开帖子、带点赞评论栏的短视频。帖子下的回复可加「评论」。只有水印和字幕的真人视频选「影视与视频」。',
    '影视与视频': '电影、剧集、访谈等视频画面。水印和播放条不影响分类。动画、游戏、课程按内容归类。保存金句可另勾「语录」。',
    '文字与资讯': '小说和剧情长文选文章，科普新闻选知识资讯。办事要求归文档与记录，明确的游戏百科归游戏和动漫。',
    '应用界面': '设置、教程、报错及难归类的应用页面。购物、聊天、课程等具体内容优先归入对应类别。',
    '生活与其他': '自然景色、建筑外观、门面和街道选「风景和环境」。桌搭、室内布置选「桌面与空间」。集训、聚会、演出和赛事选「活动与现场」。可多选。',
}

CATEGORY_TITLES = {'学习与笔记':'手写文档', '游戏与娱乐':'游戏','文字与资讯':'文字收藏','应用界面':'应用截图'}
TITLE_IDS = {title:key for key,title in CATEGORY_TITLES.items()}
TITLE_IDS['游戏和动漫'] = '游戏与娱乐'
TITLE_IDS.update({v:k for k,v in DISPLAY_NAMES.items()})
TITLE_IDS['手写与文档'] = '学习与笔记'

LEGACY_CATEGORY = {
    '手写作业与笔记': '学习与笔记',
    '题目与学习材料': '学习与笔记',
    '聊天记录': '聊天记录',
    '订单与交易记录': '订单与交易',
    '娱乐图片': '游戏与娱乐',
    '语句与观点收藏': '文字与资讯',
    '生活照片与其他': '生活与其他',
}

# These legacy IDs still have a one-to-one equivalent in the annotation UI.
STORED_CATEGORY = {
    category: label for label, category in LEGACY_CATEGORY.items() if category != '学习与笔记'
}


def category_title(label):
    """Keep the category ID used by manifests, tag predictions and checkpoints."""
    category = annotation_category(label)
    return CATEGORY_TITLES.get(category, category)


def display_category(label):
    # Keep the historic training label vocabulary stable for archived evaluations.
    return DISPLAY_NAMES.get(annotation_category(label), category_title(label))


def annotation_category(label):
    return TITLE_IDS.get(label, LEGACY_CATEGORY.get(label, label))


def annotation_label(category, previous):
    category = TITLE_IDS.get(category, category)
    if category == annotation_category(previous):
        return previous
    return STORED_CATEGORY.get(category, category)


def annotation_comparison(label, prediction, version=''):
    if not label or not prediction:
        return ''
    category = annotation_category(label)
    if category == annotation_category(prediction):
        return 'same'
    if category=='影视与视频' and '十二分类' in version:
        return 'uncovered'
    if prediction in LEGACY_CATEGORY and category not in LEGACY_CATEGORY.values():
        return 'uncovered'
    return 'different'


TAG_ALIASES = {'备忘记录':'个人记录','课件讲义':'教材与课件','资料和说明':'通知与说明','风景':'风景和环境','现场和演出':'活动与现场','桌面与环境':'桌面与空间','宠物':'动物', '电影演出':'活动与现场', '资料说明':'通知与说明'}
TAG_PARTS = re.compile(r'([；;，,\n]+)')


COURSE_ALIASES = {'课件讲义': '学习资料', '教材与课件': '学习资料', '笔记': '学习资料', '题目': '习题'}


def course_tags(label, value):
    if annotation_category(label) != '课程学习' or not value:
        return value
    parts = re.split(r'[；;，,\n]+', value)
    if not any(t.strip() in COURSE_ALIASES for t in parts):
        return value
    return '；'.join(dict.fromkeys(COURSE_ALIASES.get(t.strip(), t.strip()) for t in parts if t.strip()))


def backup_legacy_course_tags(path):
    # Back up the original bytes once, only when replacing a legacy manifest.
    backup = path.with_name(path.name + '.before-course-tags.bak')
    if not path.is_file() or backup.exists():
        return
    # Avoid parsing large, already migrated CSVs on every autosave.
    data = path.read_bytes()
    if '课程学习'.encode() not in data or not any(t.encode() in data for t in COURSE_ALIASES):
        return
    with path.open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            value = row.get('tags', '')
            if course_tags(row.get('label'), value) != value:
                with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                    temp_backup = Path(tmp.name)
                try:
                    temp_backup.write_bytes(data)
                    temp_backup.rename(backup)
                finally:
                    temp_backup.unlink(missing_ok=True)
                break


def annotation_tag_text(value):
    # Keep separators, whitespace and free-form phrases intact.
    def canonical(part):
        tag = part.strip()
        return part.replace(tag, TAG_ALIASES[tag]) if tag in TAG_ALIASES else part
    return ''.join(map(canonical, TAG_PARTS.split(value)))


def split_tags(value):
    return list(dict.fromkeys(tag.strip() for tag in re.split(r'[；;，,\n]+', annotation_tag_text(value)) if tag.strip()))


def unusable_for_training(row):
    return '模糊误拍' in split_tags(row.get('tags') or '')


def tag_comparison(row, category=None, tags=None):
    """Return candidates and differences only within the model's scored vocabulary."""
    scope = annotation_category(row['label'] or row['prediction']) if category is None else category
    try:
        result = json.loads(row.get('tag_prediction', ''))
        if annotation_category(result['category']) != scope:
            return None
        scores = {TAG_ALIASES.get(tag,tag):score for tag,score in result['scores'].items()}
        if scope == '课程学习':
            # Any legacy source above its own threshold counts as a match.
            scores = {}
            matched = set()
            for raw, score in result['scores'].items():
                tag = COURSE_ALIASES.get(raw, raw)
                scores[tag] = max(scores.get(tag, score), score)
                if score >= result.get('thresholds', {}).get(raw, result['threshold']):
                    matched.add(tag)
        if scope == '社交动态':
            rename = {'日常':'日常生活', '热点':'热点时事'}
            scores = {rename.get(tag,tag):value for tag,value in scores.items()}
        if scope in ANNOTATION_TAGS:
            scores = {tag:score for tag,score in scores.items() if tag in ANNOTATION_TAGS[scope]}
        if not scores:
            return None
        threshold = result['threshold']
        predicted = tuple(tag for tag, score in scores.items() if score >= threshold)
        if scope == '课程学习':
            predicted = tuple(tag for tag in scores if tag in matched)
        if scope == '游戏与娱乐' and len(predicted)>1:
            # Keep manual combinations possible. Suggest a single form, or abstain on close calls.
            ranking = sorted(predicted, key=scores.get, reverse=True)
            predicted = (ranking[0],) if scores[ranking[0]]-scores[ranking[1]]>=.05 else ()
        human = tuple(tag for tag in split_tags(course_tags(scope, row['tags'] if tags is None else tags)) if tag in scores)
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    missing = tuple(tag for tag in human if tag not in predicted)
    extra = tuple(tag for tag in predicted if tag not in human) if human else ()
    tentative = () if predicted else tuple(sorted(scores, key=scores.get, reverse=True)[:2])
    return predicted, missing, extra, tentative


BASE_FIELDS = ['id', 'path', 'bytes', 'sha256', 'width', 'height', 'error', 'label', 'tags', 'disputed', 'group', 'split', 'status', 'prediction', 'score']
PHOTO_FIELDS = ['taken_at','modified_at','date_source','source_album']
FIELDS = BASE_FIELDS + ['label_source','label_review','label_note','tag_prediction','prediction_model'] + PHOTO_FIELDS + ['annotated_at','clip_sequence','checkin_group','source_member','origin_records']


def model_version(name, weights):
    with Path(weights).open('rb') as stream:
        return f'{name} · sha256:{hashlib.file_digest(stream, "sha256").hexdigest()}'


def compact_model_version(value):
    return re.sub(r'(sha256:|revision:)([0-9a-f]{12})[0-9a-f]+', r'\1\2', value)


def tag_model_version(row):
    try:
        result = json.loads(row['tag_prediction'])
        return result.get('model_version') or result.get('model') or ''
    except (KeyError, AttributeError, TypeError, ValueError):
        return ''

def iteration_project(manifest):
    """Find the common image root for manifests under the training history."""
    return next((folder.parent for folder in manifest.parents
                 if folder.name == '训练迭代'), None)


def archived_image(manifest, reference):
    project = iteration_project(manifest)
    relative = Path(reference)
    if (project is None or relative.anchor or len(relative.parts) < 2
            or not re.fullmatch(r'训练集\d+.*', relative.parts[0])):
        raise ValueError('迭代清单的照片路径必须指向工程内的训练集')
    dataset = (project / relative.parts[0]).resolve()
    image = (dataset / Path(*relative.parts[1:])).resolve()
    if dataset.parent != project or not image.is_relative_to(dataset):
        raise ValueError('迭代清单的照片路径超出了训练集目录')
    return str(image)


def check_photo_path(value):
    # Reject UNC and device namespaces before resolve() or any file probe.
    reference = value.removeprefix('@dataset/')
    windows = PureWindowsPath(reference)
    if (reference.replace('\\', '/').startswith('//')
            or (windows.drive and not re.fullmatch(r'[a-zA-Z]:', windows.drive))
            or (windows.drive and not windows.root)
            or (sys.platform == 'win32' and windows.root and not windows.drive)
            or ':' in reference[len(windows.drive):]
            or '\0' in reference):
        raise ValueError('清单中的照片必须使用本地路径，不支持网络共享或设备路径')
    if sys.platform == 'win32' and windows.drive:
        from ctypes import windll
        if windll.kernel32.GetDriveTypeW(windows.anchor) == 4:  # DRIVE_REMOTE
            raise ValueError('清单中的照片不能位于映射的网络驱动器')


def read_manifest(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        reader=csv.DictReader(f)
        if not set(BASE_FIELDS).issubset(reader.fieldnames or []):raise ValueError('清单缺少必要字段')
        rows = [{field:row.get(field,'') or '' for field in FIELDS} for row in reader]
    manifest = Path(path).resolve()
    for row in rows:
        row['tags'] = course_tags(row['label'], row['tags'])
        check_photo_path(row['path'])
        if row['path'].startswith('@dataset/'):
            row['path'] = archived_image(manifest, row['path'][len('@dataset/'):])
        elif row['path'] and not Path(row['path']).is_absolute():
            image = (manifest.parent / row['path']).resolve()
            if not image.is_relative_to(manifest.parent):
                raise ValueError('清单中的相对照片路径超出了训练集目录')
            row['path'] = str(image)
    sidecar = manifest.with_name(f'{manifest.stem}-photo-metadata.json')
    if sidecar.is_file():
        metadata = json.loads(sidecar.read_text(encoding='utf-8'))
        for row in rows:
            entry = metadata.get(row['sha256'], {})
            for key in PHOTO_FIELDS:
                if not row[key]:
                    row[key] = entry.get(key, '')
    return rows

def save_manifest(path, rows):
    path = Path(path).resolve()
    project = iteration_project(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(mode='w', dir=path.parent, prefix=f'.{path.stem}-', suffix='.tmp',
                                encoding='utf-8-sig', newline='', delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            for row in rows:
                saved = row.copy()
                saved['tags'] = course_tags(row.get('label'), row.get('tags', ''))
                if row['path']:
                    check_photo_path(row['path'])
                    image = Path(row['path']).resolve()
                    if image.is_relative_to(path.parent):
                        saved['path'] = image.relative_to(path.parent).as_posix()
                    elif project is not None and image.is_relative_to(project):
                        reference = image.relative_to(project)
                        if len(reference.parts) >= 2 and re.fullmatch(r'训练集\d+.*', reference.parts[0]):
                            saved['path'] = '@dataset/' + reference.as_posix()
                writer.writerow(saved)
        backup_legacy_course_tags(path)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)

def inventory(folder, output):
    from PIL import Image, ImageOps
    from datetime import datetime
    from phone_album import image_date_from_name, original_metadata
    root = Path(folder).resolve(strict=True)
    if not root.is_dir():
        raise ValueError('输入必须是照片副本文件夹')
    if Path(output).exists():
        raise ValueError('清单已存在，请使用新文件名，避免覆盖标注')
    rows = []
    for path in sorted(root.rglob('*')):
        if not path.is_file() or path.is_symlink():
            continue
        if not path.resolve().is_relative_to(root):
            continue
        if path.suffix.lower() not in {'.jpg', '.jpeg', '.png', '.bmp', '.webp', '.heic', '.heif', '.tif', '.tiff'}:
            continue
        row = dict.fromkeys(FIELDS, '')
        row.update(id=f'img_{len(rows)+1:06d}', path=str(path.resolve()), status='未决定',
                   source_album=path.parent.relative_to(root).as_posix())
        try:
            stat = path.stat()
            row['bytes'] = stat.st_size
            row['modified_at'] = datetime.fromtimestamp(stat.st_mtime).isoformat(sep=' ', timespec='seconds')
            row['taken_at'] = image_date_from_name(path.name)
            row['date_source'] = '文件名时间' if row['taken_at'] else '本机修改时间'
            with path.open('rb') as f:
                row['sha256'] = hashlib.file_digest(f, 'sha256').hexdigest()
            row['group'] = row['sha256']
            with Image.open(path) as im:
                taken, _, _ = original_metadata(im)
                if taken:
                    row.update(taken_at=taken, date_source='EXIF 拍摄时间')
                im = ImageOps.exif_transpose(im)
                im.load()
                row['width'], row['height'] = im.size
        except Exception as exc:
            row['error'] = str(exc)
        rows.append(row)
    save_manifest(output, rows)
    print(json.dumps({'files': len(rows), 'errors': sum(bool(r['error']) for r in rows)}, ensure_ascii=False))

def split_manifest(path, output, seed, pilot=False):
    rows = read_manifest(path)
    groups = {}
    hashes = {}
    for r in rows:
        if unusable_for_training(r) or r['error'] or not r['label'] or r['disputed'].strip().lower() not in {'', '0', 'false', '否'}:
            r['split'] = ''
            continue
        if r['label'] not in LABELS or not r['group'] or not r['sha256']:
            raise ValueError('标签、分组或哈希缺失/无效')
        if r['sha256'] in hashes and hashes[r['sha256']] != r['group']:
            raise ValueError('同一哈希被放入不同组，请合并近似组')
        hashes[r['sha256']] = r['group']
        groups.setdefault(r['group'], []).append(r)
    rng = random.Random(seed)
    for label in LABELS:
        keys = [k for k, rs in groups.items() if rs[0]['label'] == label]
        for k in keys:
            if len({r['label'] for r in groups[k]}) != 1:
                raise ValueError('同组标签冲突，请复核')
        if len(keys) < 3 and pilot:
            for k in keys:
                for r in groups[k]:r['split']=''
            continue
        if len(keys) < 3:
            raise ValueError(f'{label}: 至少需要3个独立组才能划分；当前{len(keys)}')
        rng.shuffle(keys)
        nv = max(1, round(len(keys)*.15))
        nt = max(1, round(len(keys)*.15))
        for i, key in enumerate(keys):
            for r in groups[key]:
                r['split'] = 'val' if i < nv else 'test' if i < nv+nt else 'train'
    if Path(output).exists():
        raise ValueError('输出已存在')
    save_manifest(output, rows)

def annotate(manifest):
    import tkinter as tk
    from tkinter import ttk, filedialog
    from PIL import Image, ImageTk, ImageOps
    rows = read_manifest(manifest)
    root = tk.Tk()
    root.title('相册整理 · 本地标注（不删除原图）')
    root.geometry('1100x850')
    current = [None]
    visible = []
    toolbar = ttk.Frame(root); toolbar.pack(fill='x')
    filter_var = tk.StringVar(value='全部')
    box = ttk.Combobox(toolbar, textvariable=filter_var, values=['全部', '未标注', '完全重复']+LABELS, state='readonly')
    box.pack(side='left')
    summary = ttk.Label(toolbar); summary.pack(side='left')
    listing = tk.Listbox(root, width=34); listing.pack(side='left', fill='y')
    pane = ttk.Frame(root); pane.pack(side='right', fill='both', expand=True)
    info = ttk.Label(pane, wraplength=760); info.pack(fill='x')
    controls = ttk.Frame(pane); controls.pack(fill='x')
    label = tk.StringVar(); status = tk.StringVar(); group = tk.StringVar(); tags = tk.StringVar(); disputed = tk.StringVar()
    for var, values in [(label, ['']+LABELS), (status, ['未决定', '保留', '待清理']), (disputed, ['', '是'])]:
        ttk.Combobox(controls, textvariable=var, values=values, state='readonly', width=22).pack(side='left')
    details = ttk.Frame(pane); details.pack(fill='x')
    ttk.Label(details, text='近似组ID').pack(side='left'); ttk.Entry(details, textvariable=group, width=30).pack(side='left')
    ttk.Label(details, text='辅助标签').pack(side='left'); ttk.Entry(details, textvariable=tags).pack(side='left')
    canvas = tk.Canvas(pane, background='#dedede')
    scroll = ttk.Scrollbar(pane, orient='vertical', command=canvas.yview); scroll.pack(side='right', fill='y')
    canvas.configure(yscrollcommand=scroll.set); canvas.pack(fill='both', expand=True)
    def persist():
        if current[0] is not None:
            r = rows[current[0]]
            if label.get()!=r['label']:
                r['label_source']='human_corrected_ai' if r.get('label_source','').startswith('ai') else 'human'
                r['label_review']='confirmed' if label.get() and not disputed.get() else 'pending'
            r.update(label=label.get(), status=status.get(), group=group.get(), tags=tags.get(), disputed=disputed.get())
            if unusable_for_training(r):r['split']=''
            save_manifest(manifest, rows)
    def refresh(*_):
        persist(); current[0] = None
        listing.delete(0, 'end'); visible.clear()
        counts = {}
        for r in rows:
            counts[r['sha256']] = counts.get(r['sha256'], 0)+1
        for i, r in enumerate(rows):
            mode = filter_var.get()
            if mode == '未标注' and r['label']: continue
            if mode == '完全重复' and (not r['sha256'] or counts[r['sha256']] < 2): continue
            if mode in LABELS and r['label'] != mode: continue
            visible.append(i); listing.insert('end', f"{r['id']} {r['label'] or '未标注'}")
        pending = sum(int(r['bytes'] or 0) for r in rows if r['status']=='待清理')
        summary.config(text=f'显示 {len(visible)}/{len(rows)}；待处理 {pending/1024**2:.1f} MB（未释放）')
    def select(_):
        if not listing.curselection(): return
        persist(); current[0] = visible[listing.curselection()[0]]
        r = rows[current[0]]
        label.set(r['label']); status.set(r['status']); group.set(r['group']); tags.set(r['tags']); disputed.set(r['disputed'])
        info.config(text=f"{r['path']}\n{r['width']} × {r['height']} | {r['bytes']} 字节 | 预测 {r['prediction']} {r['score']} | {r['error']}")
        canvas.delete('all')
        try:
            with Image.open(r['path']) as source:
                im = ImageOps.exif_transpose(source).convert('RGB')
                # Width-preserving preview: long images scroll rather than being squashed.
                scale = min(1, 740/im.width, 20000/im.height)
                im = im.resize((max(1, int(im.width*scale)), max(1, int(im.height*scale))))
            canvas.preview = ImageTk.PhotoImage(im)
            canvas.create_image(0, 0, anchor='nw', image=canvas.preview)
            canvas.configure(scrollregion=canvas.bbox('all')); canvas.yview_moveto(0)
        except Exception as exc:
            canvas.create_text(20, 30, anchor='nw', text=str(exc))
    def export():
        persist()
        destination = filedialog.asksaveasfilename(defaultextension='.csv', initialfile='待处理清单.csv')
        if destination and Path(destination).resolve() != Path(manifest).resolve():
            save_manifest(destination, [r for r in rows if r['status']=='待清理'])
    ttk.Button(toolbar, text='保存并刷新', command=refresh).pack(side='right')
    ttk.Button(toolbar, text='导出待处理清单', command=export).pack(side='right')
    box.bind('<<ComboboxSelected>>', refresh); listing.bind('<<ListboxSelect>>', select)
    root.protocol('WM_DELETE_WINDOW', lambda: (persist(), root.destroy()))
    refresh(); root.mainloop()

def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='command', required=True)
    scan = sub.add_parser('scan'); scan.add_argument('folder'); scan.add_argument('output')
    ui = sub.add_parser('annotate'); ui.add_argument('manifest')
    split = sub.add_parser('split'); split.add_argument('manifest'); split.add_argument('output'); split.add_argument('--seed', type=int, default=42);split.add_argument('--pilot',action='store_true',help='流程试跑：暂不划分独立组不足的类别')
    a = p.parse_args()
    if a.command=='scan': inventory(a.folder, a.output)
    elif a.command=='annotate': annotate(a.manifest)
    else: split_manifest(a.manifest, a.output, a.seed,a.pilot)

if __name__ == '__main__': main()
