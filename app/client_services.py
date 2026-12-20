"""Local analysis, places, thumbnails, and reversible phone-album operations."""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
from math import asin, cos, radians, sin, sqrt
from pathlib import Path, PurePosixPath
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

from PIL import Image, ImageOps

from phone_album import download_original, original_metadata, safe_phone_path
from usb_source import quote


PRIVATE = Path(__file__).resolve().parent / 'private'
TRASH = '/sdcard/DCIM/.KeepOrClearTrash'
IO_ERRORS = (OSError, RuntimeError, ValueError, SyntaxError, subprocess.SubprocessError)


def load_json(path):
    try:
        obj = json.loads(path.read_text(encoding='utf-8'))
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f'.{uuid4().hex}.tmp')
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def photo_key(serial, photo):
    version = '\0'.join((serial, photo.path, photo.modified_at, str(photo.size)))
    return sha256(version.encode('utf-8')).hexdigest()


def coordinates(text):
    try:
        lat, lon = (float(value.strip()) for value in text.replace('，', ',').split(','))
    except (ValueError, AttributeError) as exc:
        raise ValueError('坐标格式为纬度, 经度。') from exc
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError('纬度或经度超出范围。')
    return lat, lon


def within_radius(gps, place):
    if not gps:
        return False
    lat, lon = map(radians, coordinates(gps))
    center_lat, center_lon = map(radians, (place['lat'], place['lon']))
    a = sin((lat - center_lat)/2)**2 + cos(lat)*cos(center_lat)*sin((lon-center_lon)/2)**2
    return 12742 * asin(sqrt(min(a, 1))) <= place['km']


MODES = {'precision': '精准', 'smart': '智能', 'standard': '标准', 'legacy': '基础'}

def available_modes():
    app = PRIVATE.parent
    standard = (app/'models/round4/classifier.pt').is_file()
    precision = (app/'models/round5/classifier.pt').is_file() and (
        app.parent/'runtime/torch-cache/hub/checkpoints/resnet18-f37072fd.pth').is_file()
    if not (app.parent/'runtime/siglip-base-patch16-224').is_dir():
        standard = precision = False
    options = [k for k, ok in [('precision', precision), ('smart', precision and standard),
                               ('standard', standard)] if ok]
    if not options and (PRIVATE/'ai-pilot-20261202/runs/resnet18/best.pt').is_file():
        options.append('legacy')
    return options


class AlbumModel:
    def __init__(self, mode=None):
        import torch
        from album import LABELS, model_version
        self.current = None
        if isinstance(mode, Path):
            from album_archive import ArchiveModel
            self.mode = 'archive'
            self.current = ArchiveModel(PRIVATE.parent.parent,mode)
            self.version = self.current.version
            self.labels = self.current.labels
            self.batch_size = 4 if torch.cuda.is_available() else 1
            return
        options = available_modes()
        if not options or (mode and mode not in options):
            raise ValueError('模型文件不完整，请检查 AI 模型中心。')
        self.mode = mode or options[0]
        self.batch_size = 8 if torch.cuda.is_available() else 2
        root = PRIVATE.parent.parent
        path = PRIVATE.parent/'models/round5/classifier.pt'
        standard = PRIVATE.parent/'models/round4/classifier.pt'
        if self.mode == 'smart':
            from round5_model import Cascade
            self.current = Cascade(root, path, standard)
            self.version = (f'智能 v1 {self.current.threshold} ' + model_version('04', standard)
                            + model_version('05', path))
        elif self.mode == 'precision':
            from round5_model import Classifier
            self.current = Classifier(root, path)
            self.version = model_version('第05轮 · 四视图十二分类', path)
        elif self.mode == 'standard':
            from round4_model import Classifier
            self.current = Classifier(root, standard)
            self.version = model_version('第04轮 · SigLIP 十二分类', standard)
        if self.current:
            self.labels = self.current.labels
            return
        from train import build, transform, views

        self.torch = torch
        self.labels = LABELS
        self.transform = transform
        self.views = views
        checkpoint = PRIVATE / 'ai-pilot-20261202/runs/resnet18/best.pt'
        saved = torch.load(checkpoint, map_location='cpu', weights_only=True)
        if saved['labels'] != LABELS:
            raise ValueError('当前模型的分类版本与相册不兼容。')
        self.device = 'cuda' if torch.cuda.is_available() else 'cpu'
        self.model = build(saved['model']).to(self.device)
        self.model.load_state_dict(saved['state'])
        self.model.eval()
        self.version = model_version(saved['model'], checkpoint)

    def classify(self, image):
        if self.current:
            return self.current.classify(image)
        from album import annotation_category

        with self.torch.inference_mode():
            batch = self.torch.stack([self.transform(view) for view in self.views(image, 'tiles')]).to(self.device)
            scores = self.model(batch).softmax(dim=1).mean(dim=0).tolist()
        merged = {}
        for label, score in zip(self.labels, scores):
            category = annotation_category(label)
            merged[category] = merged.get(category, 0) + score
        top = max(merged, key=merged.get)
        return top, merged[top]


    def batch(self, images):
        if not self.current:
            return [(*self.classify(image), 'legacy') for image in images]
        if self.mode == 'archive':
            scores = self.current.predict(images)
            return [(self.labels[int(row.argmax())],float(row.max()),'archive') for row in scores]
        if self.mode == 'smart':
            scores, hard = self.current.route(images)
        else:
            scores = self.current.predict(images)
            hard = [self.mode == 'precision'] * len(images)
        return [(self.labels[int(row.argmax())], float(row.max()), 'precision' if extra else 'standard')
                for row, extra in zip(scores, hard, strict=True)]


def read_pixels(path):
    with Image.open(path) as image:
        original = original_metadata(image)
        image.draft('RGB', (448, 448))
        pixels = ImageOps.exif_transpose(image).convert('RGB')
        pixels.thumbnail((640, 960))
        return original, pixels


def analyse_selection(source, items, previous, progress, mode=None):
    model = AlbumModel(mode)
    reader = model.current.read if isinstance(mode,Path) else read_pixels
    records = dict(previous)
    checked = failures = 0
    pending = []
    for index, item in enumerate(items, 1):
        key = photo_key(source.serial, item)
        if records.get(key, {}).get('model_version') != model.version:
            try:
                with TemporaryDirectory(prefix='keeporclear-analysis-') as folder:
                    path = download_original(source, item, Path(folder))
                    pending.append((key, *reader(path)))
            except IO_ERRORS:
                failures += 1
        if pending and (len(pending) == model.batch_size or index == len(items)):
            results = model.batch([entry[2] for entry in pending])
            for (key, original, _), (category, score, stage) in zip(pending, results, strict=True):
                old = records.get(key,{})
                keep = {k:old[k] for k in ('manual_tags',) if k in old}
                if old.get('category') == category and 'tag_prediction' in old:
                    keep['tag_prediction'] = old['tag_prediction']
                records[key] = {**keep,'taken_at': original[0], 'gps': original[1], 'camera': original[2],
                                'category': category, 'score': score, 'model_version': model.version,
                                'stage': stage}
                checked += 1
            pending.clear()
        if index % 5 == 0 or index == len(items):
            progress(index, len(items), failures)
    return records, checked, failures


def thumbnail(source, item, cache):
    from PIL import ImageFile

    key = photo_key(source.serial, item)
    cache.mkdir(parents=True, exist_ok=True)
    stored = cache / f'{key}.jpg'
    if stored.is_file():
        with Image.open(stored) as image:
            return image.copy()
    # A bounded JPEG prefix often contains an embedded EXIF thumbnail.
    path = safe_phone_path(item.path)
    if PurePosixPath(path).suffix.lower() in {'.jpg', '.jpeg'}:
        data = source.run(['exec-out', f'head -c 131072 {quote(path)}'], timeout=20)
        start = data.find(b'\xff\xd8\xff', 3)
        end = data.find(b'\xff\xd9', start + 3) if start > 0 else -1
        if end > start and b'Exif\0\0' in data[:start]:
            try:
                with Image.open(BytesIO(data[start:end + 2])) as image:
                    result = image.convert('RGB')
                # Embedded thumbnails often lack their own orientation flag.
                parser = ImageFile.Parser()
                parser.feed(data)
                orientation = parser.image.getexif().get(274, 1) if parser.image else 1
                operation = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
                             4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
                             6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
                             8: Image.Transpose.ROTATE_90}.get(orientation)
                if operation is not None:
                    result = result.transpose(operation)
                return save_thumbnail(result, stored)
            except (OSError, ValueError, SyntaxError):
                pass
    with TemporaryDirectory(prefix='keeporclear-thumb-') as folder:
        original = download_original(source, item, Path(folder))
        with Image.open(original) as image:
            image.draft('RGB', (420, 300))
            result = ImageOps.exif_transpose(image).convert('RGB')
            return save_thumbnail(result, stored)


def save_thumbnail(image, path):
    image.thumbnail((340, 240))
    temp = path.with_suffix(f'.{uuid4().hex}.tmp')
    try:
        image.save(temp, 'JPEG', quality=83)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return image


@dataclass(frozen=True)
class TrashPhoto:
    stored: str
    original: str


def trash_entry(path):
    prefix = TRASH + '/'
    if not path.startswith(prefix):
        raise ValueError('路径不在 KeepOrClear 回收区内。')
    transaction, sep, relative = path[len(prefix):].partition('/')
    if not sep or len(transaction) != 32 or any(char not in '0123456789abcdef' for char in transaction):
        raise ValueError('无法识别回收记录。')
    original = safe_phone_path('/sdcard/' + relative)
    return TrashPhoto(path, original)


def list_trash(source):
    root = quote(TRASH)
    raw = source.run(['shell', f'if [ -d {root} ] && [ ! -L {root} ]; then find {root} -type f -print0; fi'])
    records = []
    for part in raw.decode('utf-8', errors='replace').split('\0'):
        if part:
            try:
                records.append(trash_entry(part))
            except ValueError:
                continue
    return records


def check_unchanged(item, source):
    path = quote(safe_phone_path(item.path))
    cmd = f"test -f {path} && test ! -L {path} && stat -c '%s:%Y' {path}"
    size, timestamp = source.run(['shell', cmd]).decode('utf-8').strip().split(':')
    modified = datetime.fromtimestamp(int(timestamp)).isoformat(sep=' ', timespec='seconds')
    if not item.size or not item.modified_at or int(size) != item.size or modified != item.modified_at:
        raise ValueError('手机文件自读取后已变化，请刷新后重试。')


def move_to_trash(source, items):
    token = uuid4().hex
    moved, failures = [], []
    for item in items:
        path = safe_phone_path(item.path)
        record = trash_entry(f'{TRASH}/{token}/{path.removeprefix("/sdcard/")}')
        try:
            check_unchanged(item, source)
            move_phone_file(source, record.original, record.stored)
            moved.append(record)
        except IO_ERRORS:
            failures.append(path)
    return moved, failures


def move_phone_file(source, original, target):
    origin = quote(original)
    dest = quote(target)
    directory = quote(str(PurePosixPath(target).parent))
    root = quote(TRASH)
    cmd = (f'test ! -L {root} && test -f {origin} && test ! -L {origin} && test ! -e {dest} '
           f'&& mkdir -p {directory} && mv -n {origin} {dest} && test -f {dest} && test ! -e {origin}')
    source.run(['shell', cmd], timeout=30)


def change_trash(source, items, *, permanently=False):
    succeeded, failed = [], []
    for item in items:
        try:
            record = trash_entry(item.stored)
            if permanently:
                path = quote(record.stored)
                root = quote(TRASH)
                source.run(['shell', f'test ! -L {root} && test -f {path} && test ! -L {path} && rm -- {path} && test ! -e {path}'])
            else:
                move_phone_file(source, record.stored, record.original)
            succeeded.append(item)
        except IO_ERRORS:
            failed.append(item)
    return succeeded, failed

def photo_tags(meta):
    prediction = meta.get('tag_prediction',{})
    tags = [tag for tag,score in prediction.get('scores',{}).items()
            if score >= prediction.get('threshold',.1)]
    return list(dict.fromkeys([*meta.get('manual_tags',[]),*tags]))


def analyse_tags(source, items, previous, progress):
    from album import ANNOTATION_TAGS, annotation_category
    from predict_tags import TagScorer, DEFAULT_THRESHOLD
    scorer = TagScorer(PRIVATE.parent.parent/'runtime/siglip-base-patch16-224')
    records = dict(previous)
    count = failures = 0
    for index,item in enumerate(items,1):
        key = photo_key(source.serial,item)
        meta = previous.get(key,{})
        category = annotation_category(meta.get('category'))
        tags = [t for t in ANNOTATION_TAGS.get(category,()) if t in scorer.supported]
        prediction = meta.get('tag_prediction',{})
        if tags and (prediction.get('model_version') != scorer.model_version
                     or prediction.get('category') != category):
            try:
                with TemporaryDirectory(prefix='keeporclear-tags-') as folder:
                    path = download_original(source,item,Path(folder))
                    _,pixels = read_pixels(path)
                scores = scorer.score([pixels],tags)
                records[key] = dict(meta,tag_prediction=dict(model=scorer.model_name,
                    category=category,model_version=scorer.model_version,
                    threshold=DEFAULT_THRESHOLD,scores=scores))
                count += 1
            except IO_ERRORS:
                failures += 1
        progress(index,len(items),failures)
    return records,count,failures
