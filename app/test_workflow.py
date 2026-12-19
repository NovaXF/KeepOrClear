import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from album import BASE_FIELDS,FIELDS,LABELS,read_manifest,save_manifest,split_manifest
from dataset_tools import audit,collect_sample

class DataTests(unittest.TestCase):
    def test_manifest_rejects_remote_paths_before_photo_lookup(self):
        import csv
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'manifest.csv'
            for photo in (r'\\host\share\a.jpg', '//host/share/a.jpg',
                          r'\/host/share/a.jpg', r'\\?\UNC\host\share\a.jpg',
                          r'\\.\device', '@dataset///host/share/a.jpg',
                          'file://host/share/a.jpg', 'C:relative.jpg'):
                with self.subTest(photo=photo):
                    with path.open('w', encoding='utf-8', newline='') as stream:
                        writer = csv.DictWriter(stream, fieldnames=BASE_FIELDS)
                        writer.writeheader()
                        writer.writerow({'path': photo})
                    with patch.object(Path, 'resolve', return_value=path) as resolve:
                        with self.assertRaisesRegex(ValueError, '本地路径'):
                            read_manifest(path)
                        resolve.assert_called_once()
                    with self.assertRaisesRegex(ValueError, '本地路径'):
                        save_manifest(path, [{'path': photo}])

    def test_mapped_drive_is_rejected(self):
        from album import check_photo_path
        with patch('album.sys.platform', 'win32'), patch('ctypes.windll', create=True) as api:
            api.kernel32.GetDriveTypeW.return_value = 4
            with self.assertRaisesRegex(ValueError, '网络驱动器'):
                check_photo_path('Z:/photos/sample.jpg')

    def test_legacy_manifest_and_ai_provenance_roundtrip(self):
        import csv
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'legacy.csv'
            with path.open('w',encoding='utf-8',newline='') as stream:
                writer=csv.DictWriter(stream,fieldnames=BASE_FIELDS);writer.writeheader();writer.writerow(dict.fromkeys(BASE_FIELDS,''))
            rows=read_manifest(path);self.assertEqual(rows[0]['label_source'],'')
            rows[0].update(label_source='ai_visual',label_review='pending',label_note='AI初标')
            save_manifest(path,rows);self.assertEqual(read_manifest(path)[0]['label_note'],'AI初标')

    def test_pilot_split_skips_undersampled_class_and_keeps_groups(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'manifest.csv';out=Path(folder)/'split.csv';rows=[]
            for i in range(7):
                row=dict.fromkeys(FIELDS,'');row.update(id=str(i),label=LABELS[0] if i<3 else LABELS[1] if i<6 else LABELS[2],sha256=str(i),group=str(i),label_source='ai_visual',label_review='pending');rows.append(row)
            save_manifest(source,rows);split_manifest(source,out,42,pilot=True);result=read_manifest(out)
            self.assertEqual(result[-1]['split'],'');self.assertEqual({r['split'] for r in result[:3]},{'train','val','test'})
            self.assertEqual(result[0]['label_source'],'ai_visual')

    def test_sample_is_stable_and_preserves_annotation(self):
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);source=folder/'cache';Image.new('RGB',(30,80),'red').save(source,format='PNG')
            manifest=collect_sample(source,folder/'library','phone','/sdcard/Pictures/截图.png')
            rows=read_manifest(manifest);rows[0]['label']=LABELS[0];save_manifest(manifest,rows)
            collect_sample(source,folder/'library','phone','/sdcard/Pictures/duplicate.png')
            source.unlink();rows=read_manifest(manifest)
            self.assertEqual(len(rows),1);self.assertEqual(rows[0]['label'],LABELS[0])
            self.assertTrue(Path(rows[0]['path']).is_file())
            self.assertEqual(len(json.loads((folder/'library/source-private.json').read_text(encoding='utf-8'))),2)

    def test_audit_leakage_conflicts_missing_and_dispute(self):
        rows=[]
        for i,part in enumerate(['train','test']):
            row=dict.fromkeys(FIELDS,'');row.update(id=str(i),path='missing',sha256='same',group='group',label=LABELS[i],split=part,disputed='否');rows.append(row)
        report=audit(rows)
        self.assertTrue(any('跨' in e for e in report['errors']))
        self.assertTrue(any('标签冲突' in e for e in report['errors']))
        self.assertTrue(any('不存在' in e for e in report['errors']))
        self.assertEqual(sum(report['label_counts'].values()),2)

class WorkflowTests(unittest.TestCase):
    def test_review_next_and_single_step_undo(self):
        import tkinter as tk
        from app import Organizer
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);image=folder/'image.png';Image.new('RGB',(60,90),'red').save(image)
            rows=[]
            for i in range(3):
                row=dict.fromkeys(FIELDS,'');row.update(id=str(i),path=str(image),label=LABELS[0],group=str(i),sha256=str(i),status='未决定',label_source='ai_visual',label_review='pending');rows.append(row)
            manifest=folder/'ai-pilot.csv';save_manifest(manifest,rows);root=tk.Tk();root.withdraw()
            try:
                app=Organizer(root,manifest);app.choose_inspection('待复核');app.label.set(LABELS[1]);app.review_next()
                saved=read_manifest(manifest)
                self.assertEqual(saved[0]['label'],LABELS[1]);self.assertEqual(saved[0]['label_review'],'confirmed');self.assertEqual(app.active,1)
                self.assertEqual(len(app.undo),1);app.undo_last()
                self.assertEqual(read_manifest(manifest)[0]['label'],LABELS[0]);self.assertEqual(read_manifest(manifest)[0]['label_review'],'pending')
                app.change_mode('整理相册');self.assertFalse(app.review_panel.winfo_manager())
                app.inspection.set('读取失败');app.apply_filters();self.assertIsNone(app.active)
            finally:root.destroy()

    def test_split_invalidates_and_undo_restores(self):
        import tkinter as tk
        from app import Organizer
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);image=folder/'a.png';Image.new('RGB',(30,80),'red').save(image)
            rows=[]
            for i in range(3):
                row=dict.fromkeys(FIELDS,'');row.update(id=str(i),path=str(image),label=LABELS[0],group='g',sha256='h',status='未决定',split=['train','val','test'][i]);rows.append(row)
            manifest=folder/'manifest.csv';save_manifest(manifest,rows)
            root=tk.Tk();root.withdraw()
            try:
                app=Organizer(root,manifest);app.show(0);app.label.set(LABELS[1]);app.save_active()
                self.assertTrue(all(not r['split'] for r in read_manifest(manifest)))
                app.undo_last();self.assertEqual([r['split'] for r in read_manifest(manifest)],['train','val','test'])
                app.rows[0]['prediction']=LABELS[2];app.class_source.set('模型预测');app.category.set(LABELS[2]);app.refresh()
                self.assertEqual(app.visible,[0])
            finally:root.destroy()

    def test_usb_preview_keeps_local_annotation_target(self):
        import tkinter as tk
        from app import Organizer
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);image=folder/'a.png';Image.new('RGB',(30,80),'red').save(image)
            row=dict.fromkeys(FIELDS,'');row.update(id='local',path=str(image),label=LABELS[0],group='g',sha256='h',status='保留')
            manifest=folder/'manifest.csv';save_manifest(manifest,[row]);root=tk.Tk();root.withdraw()
            try:
                app=Organizer(root,manifest);app.show(0);original_photo=app.canvas.photo
                app.usb_dialog();window=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel));window.withdraw()
                def descendants(widget):
                    for child in widget.winfo_children():
                        yield child
                        yield from descendants(child)
                buttons={w.cget('text'):w for w in descendants(window) if w.winfo_class()=='TButton'}
                with patch('usb_source.AdbSource.list_images',return_value=[{'device':'K70','remote_path':'/sdcard/DCIM/Camera/a.png'}]),patch('usb_source.Cache.fetch',return_value=image),patch('threading.Thread.start',lambda thread:thread.run()):
                    buttons['读取指定目录列表'].invoke();root.update()
                    buttons['预览所选图片'].invoke();root.update()
                self.assertIs(app.canvas.photo,original_photo)
                self.assertEqual(app.active,0);self.assertEqual(app.label.get(),'文档与记录')
                canvases=[w for w in descendants(window) if isinstance(w,tk.Canvas)]
                self.assertTrue(any(hasattr(w,'photo') for w in canvases))
            finally:root.destroy()

class PredictionTests(unittest.TestCase):
    def test_bad_image_does_not_abort_or_overwrite_human_decisions(self):
        from train import build,predict_rows
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);image=folder/'good.png';Image.new('RGB',(50,50),'white').save(image)
            rows=[]
            for i,path in enumerate([image,folder/'missing.png']):
                row=dict.fromkeys(FIELDS,'');row.update(id=str(i),path=str(path),label=LABELS[0],status='保留',prediction='stale',score='1');rows.append(row)
            predict_rows(build('cnn'),rows,'cpu')
            self.assertIn(rows[0]['prediction'],LABELS)
            self.assertEqual(rows[1]['prediction'],'');self.assertTrue(rows[1]['error'])
            self.assertTrue(all(r['label']==LABELS[0] and r['status']=='保留' for r in rows))

    def test_model_center_job_completion(self):
        import tkinter as tk
        from app import Organizer
        from model_center import ModelCenter
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);manifest=folder/'empty.csv';save_manifest(manifest,[])
            root=tk.Tk();root.withdraw()
            try:
                center=ModelCenter(root,manifest,lambda path:None);center.window.withdraw();done=[]
                center.launch(['-c',"print('worker finished')"],lambda:done.append(True))
                deadline=time.monotonic()+15
                while center.busy and time.monotonic()<deadline:root.update();time.sleep(.02)
                self.assertFalse(center.busy);self.assertEqual(done,[True]);center.close()
            finally:root.destroy()

if __name__=='__main__':unittest.main()
