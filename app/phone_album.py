"""Read-only phone index and original downloads for the desktop album."""
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path, PurePosixPath

from PIL import Image

from usb_source import AdbSource, EXTENSIONS, quote


SHARED_ROOTS = ('DCIM', 'Pictures', 'Download')
PHONE_PREFIX = '/sdcard/'
MEDIA_ROW = re.compile(r'^Row: \d+ _id=(\d+), datetaken=(\d+|NULL), date_modified=(\d+|NULL), '
                       r'_size=(\d+|NULL), width=(\d+|NULL), height=(\d+|NULL), _data=(.+)$')
FILENAME_DATE = re.compile(r'^(?:IMG|PXL|DSC|Screenshot)[_-](\d{8})[_-](\d{6})(?:\D|\d{3}(?:\D|$)|$)', re.I)


ORIGINS = ('全部来源', '实拍照片', '截图', '其他或未知')


def photo_origin(path, camera=''):
    """Use index hints first, with cached EXIF as additional camera evidence."""
    file = PurePosixPath(path.casefold())
    dirs = set(file.parent.parts)
    camera_dir = bool(dirs & {'camera', '相机', '相机胶卷', 'camera roll'})
    screen_dir = bool(dirs & {'screenshots', 'screenshot', 'screen shots', '截屏', '截图', '屏幕截图', '屏幕快照'})
    screen_name = re.match(r'^(?:screen[ _-]?(?:shot|capture)s?|截屏|截图|屏幕截图|屏幕快照)(?:[\W_0-9]|$)', file.name)
    camera_name = re.match(r'^(?:img|pxl|dsc|dscn|dscf|mvimg|mmexport_camera)[_-]?\d{4,}', file.name)
    if camera:
        return '实拍照片'
    if screen_dir or screen_name:
        return '其他或未知' if camera_dir or camera_name else '截图'
    if camera_dir or ('dcim' in dirs and camera_name):
        return '实拍照片'
    return '其他或未知'


@dataclass(frozen=True)
class PhonePhoto:
    path: str
    name: str
    album: str
    size: int
    width: int
    height: int
    taken_at: str
    modified_at: str
    date_source: str

    @property
    def display_date(self):
        return self.taken_at or self.modified_at


def safe_phone_path(path):
    path = path.replace('/storage/emulated/0/', PHONE_PREFIX, 1) if path.startswith('/storage/emulated/0/') else path
    parts = PurePosixPath(path).parts
    if (not path.startswith(PHONE_PREFIX) or len(parts) < 4 or parts[2] not in SHARED_ROOTS
            or any(part.startswith('.') for part in parts[3:]) or any(c in path for c in '\x00\r\n')):
        raise ValueError('路径不在支持的手机共享相册中')
    return path


def image_date_from_name(name):
    match = FILENAME_DATE.match(name)
    if match:
        try:
            return datetime.strptime(''.join(match.groups()), '%Y%m%d%H%M%S').isoformat(sep=' ')
        except ValueError:
            pass
    return ''


def seconds_date(value, divisor=1):
    if not value.isdigit() or int(value) <= 0:
        return ''
    try:
        return datetime.fromtimestamp(int(value) / divisor).isoformat(sep=' ', timespec='seconds')
    except (ValueError, OSError, OverflowError):
        return ''


def photo_entry(path, size, modified, taken='', width=0, height=0, album_date_only=False):
    try:
        path = safe_phone_path(path)
    except ValueError:
        return None
    file = PurePosixPath(path)
    if file.suffix.lower() not in EXTENSIONS:
        return None
    from_name = image_date_from_name(file.name)
    source = ('手机相册时间' if album_date_only else '手机拍摄时间') if taken else (
        '文件名时间' if from_name else '手机修改时间' if modified else '')
    return PhonePhoto(path, file.name, file.parent.relative_to(PHONE_PREFIX).as_posix(), size, width,
                      height, taken or from_name, modified, source)


def media_rows(output):
    for line in output.splitlines():
        match = MEDIA_ROW.fullmatch(line)
        if match is None:
            continue
        _, taken, modified, size, width, height, path = match.groups()
        size, width, height = (int(value) if value.isdigit() else 0 for value in (size, width, height))
        album_date_only = modified.isdigit() and taken.isdigit() and int(taken) == 1000 * int(modified)
        item = photo_entry(path, size, seconds_date(modified), seconds_date(taken, 1000), width, height, album_date_only)
        if item:
            yield item


def phone_source():
    for port in (5038, 5037):
        source = AdbSource(port=port)
        devices = source.devices()
        active = [item for item in devices if item['state'] == 'device']
        if len(active) == 1:
            source.serial = active[0]['serial']
            return source
        if len(active) > 1:
            raise RuntimeError('请只保留一部已授权的手机，再刷新相册。')
    raise RuntimeError('未找到已授权手机。请解锁手机、检查 USB 数据线和 USB 调试授权，再刷新。')


def phone_index(source):
    projection = '_id:datetaken:date_modified:_size:width:height:_data'
    try:
        data = source.run(['shell', f'content query --uri content://media/external/images/media --projection {projection}'], timeout=75)
        photos = list(media_rows(data.decode('utf-8', errors='replace')))
    except RuntimeError:
        photos = []
    if not photos:
        roots = ' '.join(quote(PHONE_PREFIX + name) for name in SHARED_ROOTS)
        script = f"for d in {roots}; do if [ -d \"$d\" ]; then find \"$d\" -type f -exec stat -c '%Y|%s|%n' {{}} +; fi; done"
        data = source.run(['shell', script], timeout=120).decode('utf-8', errors='replace')
        for line in data.splitlines():
            fields = line.split('|', 2)
            if len(fields) == 3 and all(value.isdigit() for value in fields[:2]):
                modified, size, path = fields
                item = photo_entry(path, int(size), seconds_date(modified))
                if item:
                    photos.append(item)
    unique = {photo.path: photo for photo in photos}
    return sorted(unique.values(), key=lambda photo: (photo.display_date, photo.path), reverse=True)


def filtered_photos(photos, album, start, end, capture_only):
    first = date.fromisoformat(start).isoformat() if start else ''
    last = date.fromisoformat(end).isoformat() if end else ''
    if first and last and first > last:
        raise ValueError('开始日期晚于结束日期')
    matches = []
    for item in photos:
        if album and album != item.album:
            continue
        if capture_only and item.date_source not in {'手机拍摄时间', 'EXIF 拍摄时间'}:
            continue
        key = item.display_date[:10]
        if (first and (not key or key < first)) or (last and (not key or key > last)):
            continue
        matches.append(item)
    return matches


def original_metadata(image):
    exif = image.getexif()
    detail = exif.get_ifd(34665)
    raw = detail.get(36867) or exif.get(36867) or ''
    taken = ''
    try:
        taken = datetime.strptime(raw.strip('\x00 '), '%Y:%m:%d %H:%M:%S').isoformat(sep=' ')
        offset = detail.get(36881) or exif.get(36881) or ''
        if re.fullmatch(r'[+-](?:0\d|1[0-4]):[0-5]\d', offset):
            taken += offset
    except (AttributeError, TypeError, ValueError):
        pass
    gps = exif.get_ifd(34853)
    location = ''
    if gps.get(1) in {'N', 'S'} and gps.get(3) in {'E', 'W'}:
        try:
            lat, lon = (sum(float(value) / (60 ** i) for i, value in enumerate(gps[key])) for key in (2, 4))
            if 0 <= lat <= 90 and 0 <= lon <= 180:
                location = f'{lat * (-1 if gps[1] == "S" else 1):.6f}, {lon * (-1 if gps[3] == "W" else 1):.6f}'
        except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError):
            pass
    camera = ' '.join(str(exif.get(key, '')).strip() for key in (271, 272)).strip()
    return taken, location, camera


def download_original(source, item, directory):
    path = safe_phone_path(item.path)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', item.name).strip(' .') or 'image'
    if re.fullmatch(r'(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', name, re.I):
        name = '_' + name
    name_path = Path(name)
    filename = name_path.stem[:160] + name_path.suffix
    target = directory / filename
    for index in range(2, 100000):
        if not target.exists():
            break
        target = directory / f'{name_path.stem[:160]} ({index}){name_path.suffix}'
    else:
        raise FileExistsError(filename)
    with tempfile.TemporaryDirectory(dir=directory, prefix='.transfer-') as temp:
        part = Path(temp) / filename
        source.run(['pull', '-a', path, str(part)], timeout=180)
        file_size = part.stat().st_size
        if not file_size or (item.size and item.size != file_size):
            raise OSError('传输大小与手机索引不同，请刷新后重试')
        part.rename(target)
    return target


def new_download_folder(parent):
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    return parent / f'手机相册-{stamp}'


def claim_download_directory(directory, batch_id):
    marker = directory / '.keeporclear-download'
    manifest = directory / 'manifest.csv'
    if marker.is_symlink():
        raise ValueError('下载批次记录路径异常，请选择另一个目录。')
    if not marker.exists() and manifest.exists():
        raise ValueError('目标目录已有清单，请选择另一个目录。')
    try:
        with marker.open('x', encoding='ascii') as stream:
            stream.write(batch_id)
    except FileExistsError:
        if marker.read_text(encoding='ascii') != batch_id:
            raise ValueError('目标目录已有其他下载批次，请选择另一个目录。')
    return marker


def download_selection(source, selection, parent, progress, *, destination=None, stop=None, predictions=None, batch_id=None):
    from album import FIELDS, read_manifest, save_manifest

    directory = destination or new_download_folder(parent)
    if directory.resolve().parent != parent.resolve():
        raise ValueError('下载批次目录不在选中的目标目录内。')
    directory.mkdir(exist_ok=destination is not None)
    marker = claim_download_directory(directory, batch_id) if batch_id else None
    files = directory / '原图'
    if files.resolve().parent != directory.resolve():
        raise ValueError('原图目录不在当前下载批次内。')
    files.mkdir(exist_ok=True)
    manifest = directory / 'manifest.csv'
    rows = {}
    if manifest.is_file():
        for row in read_manifest(manifest):
            path = Path(row['path'])
            if path.resolve().is_relative_to(files.resolve()) and path.is_file() and path.stat().st_size == int(row['bytes']):
                rows[row['id']] = row
    predictions = predictions or {}
    failures = 0
    try:
        for index, item in enumerate(selection, 1):
            if stop is not None and stop.is_set():
                break
            key = f'img_{index:06d}'
            if key in rows:
                progress(index, len(selection), failures)
                continue
            try:
                path = download_original(source, item, files)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                failures += 1
            else:
                with path.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                row = dict.fromkeys(FIELDS, '')
                row.update(id=key, path=str(path), bytes=path.stat().st_size, sha256=digest,
                           group=digest, status='未决定', taken_at=item.taken_at, modified_at=item.modified_at,
                           date_source=item.date_source, source_album=item.album, width=item.width or '', height=item.height or '')
                model = predictions.get(key, {})
                if model.get('manual_tags'):
                    row['tags'] = '；'.join(model['manual_tags'])
                if model.get('tag_prediction'):
                    row['tag_prediction'] = json.dumps(model['tag_prediction'],ensure_ascii=False)
                if 'category' in model:
                    row.update(prediction=model['category'], score=f'{model["score"]:.6f}',
                               prediction_model=model.get('model_version', ''))
                try:
                    with Image.open(path) as image:
                        taken, _, _ = original_metadata(image)
                        row.update(width=image.width,height=image.height)
                        if taken:
                            row.update(taken_at=taken, date_source='EXIF 拍摄时间')
                except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
                    row['error'] = str(error)
                rows[key] = row
                if len(rows) % 20 == 0:
                    save_manifest(manifest, [rows[key] for key in sorted(rows)])
            progress(index, len(selection), failures)
    finally:
        if rows:
            save_manifest(manifest, [rows[key] for key in sorted(rows)])
    if marker and len(rows) == len(selection):
        marker.unlink()
    return manifest, len(rows), failures
