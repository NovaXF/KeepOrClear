"""Read-only ADB adapter. No shell mutation commands or whole-album copy."""
import argparse
import hashlib
import json
import shutil
import subprocess
import time
import threading
import os
from pathlib import Path, PurePosixPath

EXTENSIONS = {'.jpg','.jpeg','.png','.webp','.heic','.heif','.bmp'}
_CACHE_LOCK=threading.Lock()

def default_adb():
    bundled=Path(__file__).resolve().parent.parent/'runtime/platform-tools/adb.exe'
    return str(bundled) if bundled.is_file() else 'adb'

def adb_environment():
    env=os.environ.copy()
    home=Path(__file__).resolve().parent/'private/adb-user'
    home.mkdir(parents=True,exist_ok=True)
    env['ANDROID_USER_HOME']=str(home)
    return env

def allowed_path(value):
    p = PurePosixPath(value)
    if '..' in p.parts or any(c in value for c in '\x00\r\n'):
        raise ValueError('无效手机路径')
    if not any(p == PurePosixPath(base) or PurePosixPath(base) in p.parents for base in ['/sdcard/DCIM','/sdcard/Pictures']):
        raise ValueError('仅允许用户指定的/sdcard/DCIM或/sdcard/Pictures目录')
    return str(p)

def quote(value):
    return "'" + value.replace("'", "'\\''") + "'"

class AdbSource:
    def __init__(self, adb=None, serial=None, runner=None, port=5038):
        self.adb=adb or default_adb(); self.serial=serial;self.port=int(port)
        if not 1<=self.port<=65535:raise ValueError('ADB端口无效')
        self.runner=runner or subprocess.run

    def run(self, args, timeout=30, **kwargs):
        prefix=[self.adb,'-P',str(self.port)]+(['-s',self.serial] if self.serial else [])
        result=self.runner(prefix+args, capture_output=True, timeout=timeout,env=adb_environment(),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0), **kwargs)
        if result.returncode:
            raise RuntimeError(result.stderr.decode('utf-8',errors='replace').strip() or 'ADB失败，请检查连接与手机授权')
        return result.stdout

    def devices(self):
        lines=self.run(['devices','-l']).decode('utf-8',errors='replace').splitlines()[1:]
        return [{'serial':parts[0],'state':parts[1],'details':' '.join(parts[2:])} for line in lines if len(parts:=line.split())>=2]

    def require_device(self):
        devices=self.devices()
        if self.serial:
            matches=[d for d in devices if d['serial']==self.serial]
        else:
            matches=[d for d in devices if d['state']=='device']
        if len(matches)!=1 or matches[0]['state']!='device':
            raise RuntimeError('需要唯一已授权设备；unauthorized请在手机确认，offline请重连，多设备请用--serial')
        self.serial=matches[0]['serial']

    def list_images(self, folder):
        folder=allowed_path(folder)
        self.require_device()
        # Only find, never follow symlinks. NUL separators preserve spaces/unicode.
        raw=self.run(['shell',f'find {quote(folder)} -type f -print0'],timeout=120)
        result=[]
        for item in raw.split(b'\0'):
            if not item: continue
            path=item.decode('utf-8',errors='strict')
            allowed_path(path)
            if not (PurePosixPath(path)==PurePosixPath(folder) or PurePosixPath(folder) in PurePosixPath(path).parents):
                raise ValueError('设备返回范围外路径')
            if PurePosixPath(path).suffix.lower() in EXTENSIONS:
                result.append({'device':self.serial,'remote_path':path})
        return sorted(result,key=lambda r:r['remote_path'])

class Cache:
    def __init__(self, folder, limit_bytes=512*1024**2):
        self.folder=Path(folder).resolve(); self.folder.mkdir(parents=True,exist_ok=True)
        self.limit=limit_bytes
        if limit_bytes<=0: raise ValueError('缓存上限必须为正数')

    def trim(self, incoming=0):
        files=sorted(self.folder.glob('*.cache'),key=lambda p:p.stat().st_mtime)
        total=sum(p.stat().st_size for p in files)
        for p in files:
            if total+incoming<=self.limit: break
            size=p.stat().st_size; p.unlink(); total-=size

    def fetch(self, source, remote):
        with _CACHE_LOCK:
            return self._fetch(source,remote)

    def _fetch(self, source, remote):
        remote=allowed_path(remote)
        source.require_device()
        # Size and mtime are rechecked on each access, preventing stale-path reuse.
        metadata=source.run(['shell',f'stat -c %s:%Y {quote(remote)}']).decode().strip()
        size_text,mtime=metadata.split(':'); size=int(size_text)
        if size<0 or size>self.limit: raise ValueError('单图超过缓存上限，请调整上限或跳过')
        key=hashlib.sha256(f'{source.serial}\0{remote}\0{size}\0{mtime}'.encode()).hexdigest()
        destination=self.folder/(key+'.cache')
        if destination.exists() and destination.stat().st_size==size:
            destination.touch(); return destination
        self.trim(size)
        if shutil.disk_usage(self.folder).free<size+64*1024**2: raise OSError('缓存磁盘空间不足')
        temp=self.folder/(key+'.partial')
        try:
            # exec-out streams raw bytes, with bounded writes and no in-memory full album.
            command=[source.adb,'-P',str(getattr(source,'port',5038)),'-s',source.serial,'exec-out',f'cat {quote(remote)}']
            with temp.open('wb') as output:
                proc=subprocess.Popen(command,stdout=output,stderr=subprocess.PIPE,env=adb_environment(),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                started=time.monotonic()
                while proc.poll() is None:
                    if temp.stat().st_size>size or time.monotonic()-started>120:
                        proc.kill(); proc.communicate(); raise RuntimeError('传输超限或超时')
                    time.sleep(.05)
                _,err=proc.communicate()
                if proc.returncode: raise RuntimeError(err.decode(errors='replace'))
            if temp.stat().st_size!=size: raise RuntimeError('传输中断或图片变化，请重试')
            after=source.run(['shell',f'stat -c %s:%Y {quote(remote)}']).decode().strip()
            if after!=metadata: raise RuntimeError('读取时图片变化，请重试')
            temp.replace(destination)
            return destination
        finally:
            temp.unlink(missing_ok=True)

def main():
    p=argparse.ArgumentParser(description='ADB只读接入：不会删除或移动手机文件')
    p.add_argument('--adb',default=default_adb()); p.add_argument('--serial');p.add_argument('--port',type=int,default=5038)
    sub=p.add_subparsers(dest='action',required=True)
    sub.add_parser('devices')
    listing=sub.add_parser('list'); listing.add_argument('folder'); listing.add_argument('output')
    fetch=sub.add_parser('fetch'); fetch.add_argument('remote'); fetch.add_argument('--cache',default='private/usb-cache'); fetch.add_argument('--limit-mb',type=int,default=512)
    a=p.parse_args(); source=AdbSource(a.adb,a.serial,port=a.port)
    if a.action=='devices': print(json.dumps(source.devices(),ensure_ascii=False,indent=2))
    elif a.action=='list':
        out=Path(a.output)
        if out.exists(): raise ValueError('输出已存在')
        rows=source.list_images(a.folder); out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8'); print(f'{len(rows)} images')
    else: print(Cache(a.cache,a.limit_mb*1024**2).fetch(source,a.remote))

if __name__=='__main__': main()
