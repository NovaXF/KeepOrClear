from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image
from album import LABELS, annotation_label, category_title
from client_app import AlbumClient, tk
from client_services import photo_key, TrashPhoto
from phone_album import photo_entry, photo_origin


class OriginTests(unittest.TestCase):
    def test_source_hints(self):
        for path,expected in [
            ('DCIM/Camera/a.jpg','实拍照片'),('DCIM/100MEDIA/DSC_1234.JPG','实拍照片'),
            ('Pictures/Screenshots/a.jpg','截图'),('DCIM/截屏/a.png','截图'),
            ('Download/Screenshot_20260101.png','截图'),('Download/IMG_1234.jpg','其他或未知'),
            ('Pictures/Camera/Screenshot_20250101.png','其他或未知'),
            ('Pictures/Screenshots/IMG_20260101.jpg','其他或未知')]:
            self.assertEqual(photo_origin('/sdcard/'+path),expected)
        self.assertEqual(photo_origin('/sdcard/Pictures/Screenshots/a.jpg','Xiaomi'),'实拍照片')

    def test_old_labels(self):
        for label in [*LABELS[:2],'学习与笔记','手写文档']:
            self.assertEqual(category_title(label),'手写文档')
            self.assertEqual(annotation_label('手写文档',label),label)

    def test_source_filter_and_protection(self):
        with TemporaryDirectory() as folder,patch('client_app.DATA', Path(folder)),patch(
                'client_app.thumbnail', return_value=Image.new('RGB',(30,30))):
            root=tk.Tk()
            root.withdraw()
            client=AlbumClient(root)
            try:
                phone=SimpleNamespace(serial='mock')
                items=[photo_entry('/sdcard/'+path,123,'2025-01-01 12:00:00') for path in
                       ['DCIM/Camera/a.jpg','Pictures/Screenshots/b.png','Download/c.png']]
                client.origin.set('截图')
                with patch.object(client,'run',side_effect=lambda work,done,msg:done((phone,items,[]))):
                    client.load()
                self.assertEqual(client.visible,[items[1]])
                self.assertEqual(client.date_scope(),[items[1]])
                client.select_page()
                with patch.object(client,'run') as run,patch('client_app.messagebox.askokcancel',return_value=False) as confirm:
                    client.trash_selected()
                    confirm.assert_called_once()
                    run.assert_not_called()
                client.origin.set('实拍照片')
                client.records[photo_key(phone.serial,items[0])]={'category':'学习与笔记'}
                client.category.set('手写文档')
                client.filter()
                self.assertEqual(client.visible,[items[0]])
                self.assertFalse(client.selection)
                client.reset_filters()
                client.select_page()
                with patch.object(client,'run') as run,patch('client_app.simpledialog.askstring',side_effect=[None,'错误','确认移入']):
                    client.trash_selected()
                    client.trash_selected()
                    run.assert_not_called()
                    client.trash_selected()
                    run.assert_called_once()
                client.start.insert(0,'bad date')
                client.filter()
                self.assertFalse(client.selection)
                self.assertFalse(client.visible)
                records=[TrashPhoto(str(i),item.path) for i,item in enumerate(items)]
                client.show_trash(records)
                win=root.winfo_children()[-1]
                tree,bar=win.winfo_children()
                tree.selection_set(*tree.get_children())
                delete=next(b for b in bar.winfo_children() if b.cget('text')=='永久删除所选')
                with patch.object(client,'run') as run,patch('client_app.simpledialog.askstring',return_value=None) as ask:
                    delete.invoke()
                    self.assertIn('实拍照片 1 张',ask.call_args.args[1])
                    self.assertIn('其他或未知 1 张',ask.call_args.args[1])
                    run.assert_not_called()
            finally:
                client.close()
