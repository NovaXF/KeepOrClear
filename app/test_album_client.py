from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image

from client_app import AlbumClient
from client_services import TRASH, change_trash, coordinates, move_to_trash, within_radius
from phone_album import photo_entry


class SimulatedPhone:
    serial = 'simulated'

    def __init__(self):
        self.commands = []

    def run(self, args, timeout=30):
        self.commands.append(args)
        if 'stat -c' in args[1]:
            return b'103:1735776000'
        return b''


class AlbumClientTests(unittest.TestCase):
    def test_client_starts_in_fresh_process_without_tcl_environment(self):
        env = {key: value for key, value in os.environ.items()
               if key.upper() not in {'TCL_LIBRARY', 'TK_LIBRARY'}}
        app_dir = Path(__file__).resolve().parent
        probe = '''
import runpy
import tkinter

create_root = tkinter.Tk

def create_test_root(*args, **kwargs):
    root = create_root(*args, **kwargs)
    root.withdraw()
    root.after_idle(root.destroy)
    return root

tkinter.Tk = create_test_root
runpy.run_path('client_app.py', run_name='__main__')
'''
        result = subprocess.run([sys.executable, '-B', '-c', probe], cwd=app_dir, env=env,
                                capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_trash_commands_are_limited_to_selected_unchanged_file(self):
        phone = SimulatedPhone()
        day = datetime.fromtimestamp(1735776000).isoformat(sep=' ')
        stable = photo_entry("/sdcard/DCIM/Camera/a'b.jpg", 103, day)
        stale = photo_entry('/sdcard/DCIM/Camera/stale.jpg', 202, day)
        moved, failed = move_to_trash(phone, [stable, stale])
        self.assertEqual(len(moved), 1)
        self.assertEqual(failed, [stale.path])
        record = moved[0]
        self.assertEqual(record.original, stable.path)
        self.assertTrue(record.stored.startswith(TRASH+'/'))
        self.assertEqual(sum('mv -n' in args[1] for args in phone.commands), 1)
        self.assertFalse(any('rm --' in args[1] for args in phone.commands))
        self.assertEqual(change_trash(phone, moved), (moved, []))
        self.assertEqual(change_trash(phone, moved, permanently=True), (moved, []))
        self.assertIn(f'rm --', phone.commands[-1][1])
        self.assertIn(TRASH, phone.commands[-1][1])

    def test_client_filters_a_standalone_thumbnail_gallery(self):
        phone = SimulatedPhone()
        first = photo_entry('/sdcard/DCIM/Camera/a.jpg', 100, '2025-01-02 10:00:00')
        second = photo_entry('/sdcard/Pictures/b.jpg', 100, '2025-01-04 10:00:00')
        self.assertEqual(coordinates('30.25，120.17'), (30.25, 120.17))
        self.assertFalse(within_radius('31.3, 121.5', {'lat':30.25,'lon':120.17,'km':3}))

        with TemporaryDirectory() as folder, patch('client_app.DATA', Path(folder)), patch(
                'client_app.thumbnail', return_value=Image.new('RGB', (32, 22))):
            root = tk.Tk();root.withdraw()
            client = AlbumClient(root)
            try:
                self.assertEqual(root.title(), 'KeepOrClear · 手机相册')
                client.source = phone
                client.items = [first, second]
                from client_services import photo_key
                client.records[photo_key(phone.serial, first)] = {'gps':'30.25,120.17','category':'聊天记录'}
                client.places['测试地点'] = {'lat':30.25,'lon':120.17,'km':2}
                client.place.set('测试地点')
                client.category.set('聊天记录')
                client.filter()
                self.assertEqual(client.visible, [first])
                self.assertEqual(len(client.tiles), 1)
                client.select_page()
                self.assertEqual(client.selected_items(), [first])
                self.assertFalse(phone.commands)
            finally:
                client.close()

    def test_download_all_uses_current_filter_across_pages(self):
        phone = SimulatedPhone()
        items = [photo_entry(f'/sdcard/DCIM/Camera/{i}.jpg', 120, '2025-01-02 10:00:00') for i in range(30)]
        other = photo_entry('/sdcard/Pictures/other.jpg', 300, '2025-03-02 10:00:00')
        with TemporaryDirectory() as folder, patch('client_app.DATA', Path(folder)), patch(
                'client_app.thumbnail', return_value=Image.new('RGB', (32, 22))):
            root = tk.Tk();root.withdraw()
            client = AlbumClient(root)
            try:
                client.source = phone
                client.items = items + [other]
                client.start.insert(0, '2025-01-01')
                client.end.insert(0, '2025-01-31')
                client.filter()
                client.turn(1)
                client.select_page()
                with patch('client_app.messagebox.askokcancel', return_value=True), patch.object(client, 'start_download') as start:
                    client.download_all()
                self.assertEqual(len(client.selected_items()), client.PER_PAGE)
                start.assert_called_once_with(tuple(items))
                client.reset_filters()
                self.assertEqual(len(client.visible), len(items)+1)
                bottom = client.download_button.master
                self.assertEqual(root.pack_slaves().index(bottom), 1)
            finally:
                client.close()

    def test_download_uses_exact_entered_directory(self):
        item = photo_entry('/sdcard/DCIM/Camera/a.jpg', 120, '2025-01-02 10:00:00')
        with TemporaryDirectory() as folder, patch('client_app.DATA', Path(folder)):
            root = tk.Tk();root.withdraw()
            client = AlbumClient(root)
            try:
                client.source = SimulatedPhone()
                destination = Path(folder)/'训练集1（2026.1.1-2026.4.1）'
                destination.mkdir()
                with patch('client_app.messagebox.askokcancel', return_value=True) as confirm, patch.object(client, 'resume_download') as resume:
                    client.start_download([item])
                    self.assertIsNone(client.pending_download)
                    client.download_directory.set(str(destination))
                    client.start_download([item])
                self.assertEqual(client.pending_download.destination, destination)
                self.assertIn(str(destination), confirm.call_args.args[1])
                resume.assert_called_once()
            finally:
                client.close()
