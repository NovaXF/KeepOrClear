"""Framework integration checks; fixtures contain no personal images."""
import csv
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from album import FIELDS, LABELS, save_manifest, read_manifest
from usb_source import AdbSource, Cache, allowed_path

class UsbTests(unittest.TestCase):
    def test_scoped_unicode_listing_and_authorization(self):
        calls=[]
        def runner(args,**kwargs):
            calls.append(args)
            if 'devices' in args:return subprocess.CompletedProcess(args,0,b'List of devices attached\nK70 device product:test\n',b'')
            return subprocess.CompletedProcess(args,0,'/sdcard/Pictures/截图 a.png\0/sdcard/Pictures/video.mp4\0'.encode(),b'')
        source=AdbSource(runner=runner)
        rows=source.list_images('/sdcard/Pictures')
        self.assertEqual(rows,[{'device':'K70','remote_path':'/sdcard/Pictures/截图 a.png'}])
        self.assertIn('find',calls[-1][-1])
        for value in ['/sdcard/Pictures/../secret','/data/data/a','/sdcard/PicturesExtra/a','/sdcard/Pictures/a\nrm']:
            with self.assertRaises(ValueError):allowed_path(value)
        bad=AdbSource(runner=lambda args,**kwargs:subprocess.CompletedProcess(args,0,b'List of devices attached\nK70 unauthorized\n',b''))
        with self.assertRaises(RuntimeError):bad.require_device()

    def test_cache_quota_reuse_and_interruption(self):
        class Source:
            serial='K70';adb='fake-adb'
            def require_device(self):pass
            def run(self,args):return b'4:100\n'
        class Process:
            returncode=0
            def __init__(self,args,stdout,**kwargs):stdout.write(b'abcd');stdout.flush()
            def poll(self):return 0
            def communicate(self):return None,b''
        with tempfile.TemporaryDirectory() as temp:
            cache=Cache(temp,8);source=Source()
            with patch('usb_source.subprocess.Popen',Process):
                first=cache.fetch(source,'/sdcard/Pictures/a.png')
                self.assertEqual(first.read_bytes(),b'abcd')
                second=cache.fetch(source,'/sdcard/Pictures/b.png')
                third=cache.fetch(source,'/sdcard/Pictures/c.png')
                self.assertFalse(first.exists());self.assertTrue(second.exists());self.assertTrue(third.exists())
            with patch('usb_source.subprocess.Popen',side_effect=AssertionError('cache miss')):
                self.assertEqual(cache.fetch(source,'/sdcard/Pictures/c.png'),third)
            class Broken(Process):
                returncode=1
                def __init__(self,args,stdout,**kwargs):stdout.write(b'a');stdout.flush()
            with patch('usb_source.subprocess.Popen',Broken):
                with self.assertRaises(RuntimeError):cache.fetch(source,'/sdcard/Pictures/d.png')
            self.assertEqual(list(Path(temp).glob('*.partial')),[])

class UiTests(unittest.TestCase):
    def test_grid_batch_undo_and_persistence(self):
        import tkinter as tk
        from app import Organizer
        with tempfile.TemporaryDirectory() as temp:
            temp=Path(temp); image=temp/'long.png';Image.new('RGB',(100,600),'white').save(image)
            rows=[]
            for i in range(14):
                r=dict.fromkeys(FIELDS,'');r.update(id=f'img_{i}',path=str(image),bytes='500',width='100',height='600',status='未决定',sha256='same',group='same');rows.append(r)
            manifest=temp/'manifest.csv';save_manifest(manifest,rows)
            root=tk.Tk();root.withdraw()
            try:
                app=Organizer(root,manifest);root.update_idletasks()
                self.assertEqual(len(app.grid.winfo_children()),12)
                app.select_page();app.batch_status('保留')
                self.assertEqual(sum(r['status']=='保留' for r in read_manifest(manifest)),12)
                app.undo_last();self.assertTrue(all(r['status']=='未决定' for r in read_manifest(manifest)))
                app.show(0);app.label.set(LABELS[0]);app.save_active()
                self.assertEqual(read_manifest(manifest)[0]['label'],LABELS[0])
                app.turn(1);self.assertEqual(len(app.grid.winfo_children()),2)
                app.inspection.set('完全重复');app.refresh(reset=True);self.assertEqual(len(app.visible),14)
            finally:root.destroy()

if __name__=='__main__':unittest.main()
