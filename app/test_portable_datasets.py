import csv
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from PIL import Image

from album import FIELDS, read_manifest, save_manifest
from app import Organizer


class PortableDatasetsTests(unittest.TestCase):
    def test_relocated_datasets_open_edit_and_undo_independently(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            manifests = []
            for name in ('训练集0', '训练集1'):
                dataset = home/name
                images = dataset/'images'
                images.mkdir(parents=True)
                photo = images/'sample.jpg'
                Image.new('RGB',(50,40),'white').save(photo)
                row = dict.fromkeys(FIELDS,'')
                row.update(id='same-local-id',path=str(photo),label='聊天记录',tags='群聊',split='train',
                           prediction='聊天记录',score='0.8',prediction_model=f'resnet18 · sha256:{"b"*64}')
                manifest = dataset/'manifest.csv'
                save_manifest(manifest,[row])
                with manifest.open(encoding='utf-8-sig', newline='') as stream:
                    self.assertEqual(next(csv.DictReader(stream))['path'],'images/sample.jpg')
                manifests.append(manifest)
            relocated = home/'另一个文件夹'
            manifests[0].parent.rename(relocated)
            first, second = relocated/'manifest.csv', manifests[1]
            initial_first = first.read_bytes()
            self.assertTrue(Path(read_manifest(first)[0]['path']).is_file())

            root = tk.Tk()
            root.withdraw()
            try:
                app = Organizer(root,[first,second],workspace='annotation')
                self.assertEqual(app.visible,[0,1])
                app.dataset.set('训练集1')
                app.apply_filters()
                self.assertEqual(app.visible,[1])
                self.assertEqual(app.prediction_version.cget('text'),'resnet18 · sha256:bbbbbbbbbbbb')
                self.assertEqual(app.row_sources[1],second)
                app.label.set('生活与其他')
                app.tags.set('风景')
                self.assertTrue(app.save_active())
                self.assertEqual(first.read_bytes(),initial_first)
                self.assertEqual(read_manifest(second)[0]['split'],'')
                self.assertEqual(read_manifest(second)[0]['tags'],'风景和环境')
                app.undo_last()
                self.assertEqual(read_manifest(second)[0]['tags'],'群聊')
                self.assertEqual(read_manifest(second)[0]['split'],'train')
            finally:
                root.destroy()
