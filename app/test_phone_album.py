import shutil
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from PIL import Image

from album import inventory, read_manifest
from app import Organizer
from phone_album import download_selection, filtered_photos, media_rows, new_download_folder, original_metadata, photo_entry
from phone_gallery import PhoneGallery


INDEX = """Row: 0 _id=293, datetaken=1735776000000, date_modified=1735780000, _size=NULL, width=40, height=30, _data=/storage/emulated/0/DCIM/Camera/a, b.jpg
Row: 1 _id=294, datetaken=1735776000000, date_modified=1735776000, _size=NULL, width=40, height=30, _data=/storage/emulated/0/Pictures/Screenshots/Screenshot_20250102_120000.jpg
Row: 2 _id=295, datetaken=NULL, date_modified=NULL, _size=NULL, width=NULL, height=NULL, _data=/storage/emulated/0/Android/data/example.jpg"""


class PhoneAlbumTests(unittest.TestCase):
    def test_paused_batch_resumes_in_same_directory_without_copying_completed_files(self):
        selection = [photo_entry(f'/sdcard/DCIM/Camera/{i}.jpg', 0, '') for i in range(4)]
        paused = Event()
        seen = []

        class Source:
            def run(self, args, timeout):
                seen.append(args[2])
                Image.new('RGB', (24, 20)).save(args[-1])

        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder)
            batch = new_download_folder(parent)

            def record(index, _total, _errors):
                if index==2:
                    paused.set()

            manifest, count, failures = download_selection(Source(), selection, parent, record,
                                                            destination=batch, stop=paused, batch_id='first-job')
            self.assertEqual((count, failures), (2, 0))
            self.assertEqual(len(read_manifest(manifest)), 2)
            paused.clear()
            with self.assertRaisesRegex(ValueError, '其他下载批次'):
                download_selection(Source(), selection, parent, lambda *_:None, destination=batch, batch_id='another-job')
            resumed, count, failures = download_selection(Source(), selection, parent, lambda *_:None,
                                                           destination=batch, stop=paused,
                                                           predictions={'img_000004':{'category':'游戏与娱乐','score':0.8}},
                                                           batch_id='first-job')
            self.assertEqual((resumed, count, failures), (manifest, 4, 0))
            self.assertEqual(seen, [photo.path for photo in selection])
            self.assertEqual(read_manifest(manifest)[-1]['prediction'], '游戏与娱乐')
            with self.assertRaisesRegex(ValueError, '已有清单'):
                download_selection(Source(), selection, parent, lambda *_:None, destination=batch, batch_id='another-job')

    def test_album_filter_and_metadata_survive_download(self):
        photos = list(media_rows(INDEX))
        self.assertEqual([p.date_source for p in photos], ['手机拍摄时间', '手机相册时间'])
        self.assertEqual(photos[0].name, 'a, b.jpg')
        day = photos[0].taken_at[:10]
        self.assertEqual(filtered_photos(photos, '', day, day, True), [photos[0]])
        self.assertEqual(filtered_photos(photos, 'Pictures/Screenshots', day, day, False), [photos[1]])
        self.assertFalse(filtered_photos(photos, '', '2026-01-01', '2026-01-02', False))

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            library = folder / 'library'
            library.mkdir()
            source_file = library / 'original.jpg'
            exif = Image.Exif()
            exif[36867] = '2025:01:02 12:30:00'
            Image.new('RGB', (40, 30), 'red').save(source_file, exif=exif)

            class Source:
                def run(self, args, timeout):
                    self.assert_command(args)
                    shutil.copy2(source_file, args[-1])

                def assert_command(self, args):
                    if args[:2] != ['pull', '-a'] or args[2] != photos[0].path:
                        raise AssertionError(args)

            changes = []
            manifest, count, errors = download_selection(Source(), [photos[0]], folder,
                                                         lambda *data: changes.append(data))
            self.assertEqual((count, errors, changes), (1, 0, [(1, 1, 0)]))
            row, = read_manifest(manifest)
            self.assertEqual(row['taken_at'], '2025-01-02 12:30:00')
            self.assertEqual(row['date_source'], 'EXIF 拍摄时间')
            self.assertEqual(row['source_album'], 'DCIM/Camera')
            self.assertEqual(Path(row['path']).read_bytes(), source_file.read_bytes())
            with Image.open(row['path']) as image:
                self.assertEqual(original_metadata(image)[0], row['taken_at'])
            local_manifest = folder / 'local.csv'
            inventory(library, local_manifest)
            self.assertEqual(read_manifest(local_manifest)[0]['taken_at'], row['taken_at'])

            root = tk.Tk()
            root.withdraw()
            try:
                client = Organizer(root, local_manifest, workspace='client')
                client.start_date.set('2025-01-02')
                client.end_date.set('2025-01-02')
                client.capture_only.set(True)
                client.apply_filters()
                self.assertEqual(client.visible, [0])
                client.end_date.set('2025-01-01')
                client.apply_filters()
                self.assertEqual(client.visible, [0])
                with patch.object(PhoneGallery, 'load'):
                    gallery = PhoneGallery(root, lambda _: None)
                gallery.photos = photos
                gallery.apply()
                self.assertEqual(len(gallery.tree.get_children()), 1)
                self.assertEqual(len(gallery.page_items), 2)
                gallery.select_all()
                self.assertEqual(len(gallery.selected), 2)
                gallery.capture_only.set(True)
                gallery.apply()
                self.assertEqual(len(gallery.page_items), 1)
                self.assertFalse(gallery.selected)
                gallery.window.destroy()
            finally:
                root.destroy()
