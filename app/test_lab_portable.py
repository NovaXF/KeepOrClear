import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from album import FIELDS, read_manifest
from lab_engine import NAMES, sha
from lab_reference import create
import lab_portable as portable


class PortableTests(unittest.TestCase):
    def test_block_network_before_open(self):
        with patch.object(zipfile, 'ZipFile') as opened:
            with self.assertRaises(ValueError):
                portable.inspect_zip('//host/share/images.zip')
            with self.assertRaises(ValueError):
                portable.unpack(dict(source='//host/share/images.zip'), None)
            opened.assert_not_called()

    def test_reject_unexpected_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'images.zip'
            with zipfile.ZipFile(path, 'w') as z:
                z.writestr('dataset.json', '{}')
                z.writestr('manifest.csv', '')
                z.writestr('../other.txt', 'invalid')
            with self.assertRaisesRegex(ValueError, '异常图片路径'):
                portable.inspect_zip(path)

    def test_roundtrip_without_local_image_path(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = root/'original.png'
            Image.new('RGB', (20, 20), 'blue').save(image)
            row = dict.fromkeys(FIELDS, '')
            row.update(path=str(image), sha256=sha(image), label=NAMES[0], label_review='confirmed')
            create(root/'set', 'demo', [row])
            archive = root/'images.zip'
            portable.package(dict(target=archive, items=[root/'set'], member='tester', name='demo', group=False))
            with zipfile.ZipFile(archive) as z:
                self.assertNotIn(str(root), z.read('manifest.csv').decode('utf8'))
            result = portable.run(dict(action='import', private=root/'private', uid='sample',
                                       preview=portable.inspect_zip(archive), source=archive, name='copy'))
            imported, = read_manifest(Path(result['path'])/'本轮数据划分.csv')
            self.assertTrue(Path(imported['path']).is_relative_to(result['path']))
            self.assertEqual(sha(imported['path']), row['sha256'])
            self.assertEqual(imported['source_member'], 'tester')
