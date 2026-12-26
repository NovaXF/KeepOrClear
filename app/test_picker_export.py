import csv
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

from lab_engine import sha
from lab_picker import export_zip


class PickerExportTest(unittest.TestCase):
    def test_tags_stay_with_each_selected_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photo = root / 'original.png'
            Image.new('RGB', (8, 8)).save(photo)
            digest = sha(photo)
            base = dict(path=str(photo), label='聊天记录', sha256=digest)
            tags = ['群聊；敏感信息', '私聊,自定义"文字"\n第二行', '']
            rows = [dict(base, tags=value) for value in tags] + [base]
            target = root / 'selected.zip'
            export_zip(target, rows, [])
            with zipfile.ZipFile(target) as archive:
                text = archive.read('labels.csv').decode('utf-8-sig')
                reader = csv.DictReader(io.StringIO(text, newline=''))
                self.assertEqual(reader.fieldnames, ['path', 'label', 'sha256', 'tags'])
                records = list(reader)
                self.assertEqual([r['tags'] for r in records], tags + [''])
                for i, record in enumerate(records, 1):
                    self.assertEqual(record['path'], f'images/{i:06d}.png')
                    self.assertEqual(record['label'], base['label'])
                    self.assertEqual(record['sha256'], digest)
                    self.assertEqual(archive.read(record['path']), photo.read_bytes())
