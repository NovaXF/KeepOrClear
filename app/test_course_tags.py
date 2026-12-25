import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from album import FIELDS, course_tags, read_manifest, save_manifest, tag_comparison


class CourseTags(unittest.TestCase):
    def test_migration(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'old.csv'
            with path.open('w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow(dict(label='课程学习', tags='教材与课件；笔记,题目；自定义', label_review='confirmed'))
                writer.writerow(dict(label='聊天记录', tags='笔记'))
            original = path.read_bytes()
            rows = read_manifest(path)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(rows[0]['tags'], '学习资料；习题；自定义')
            self.assertEqual(rows[1]['tags'], '笔记')
            save_manifest(path, rows)
            save_manifest(path, read_manifest(path))
            self.assertEqual(read_manifest(path), rows)
            self.assertEqual(Path(str(path) + '.before-course-tags.bak').read_bytes(), original)
            self.assertIn('学习资料；习题；自定义', path.read_text('utf-8-sig'))

    def test_old_scores(self):
        self.assertEqual(course_tags('课程学习', '课件讲义;笔记;笔记本'), '学习资料；笔记本')
        prediction = dict(category='课程学习', threshold=.5, scores={'教材与课件': .9, '题目': .8, '笔记': .1})
        row = dict(label='课程学习', tags='笔记；题目', tag_prediction=json.dumps(prediction))
        self.assertEqual(tag_comparison(row)[:3], (('学习资料', '习题'), (), ()))

    def test_old_checkboxes(self):
        import tkinter as tk
        from app import Organizer
        from PIL import Image
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'old.csv'
            image = path.with_suffix('.png')
            Image.new('RGB', (50, 50)).save(image)
            with path.open('w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow(dict(id='1', path=str(image), label='课程学习', tags='笔记；题目', status='未决定'))
            root = tk.Tk()
            root.withdraw()
            try:
                app = Organizer(root, path, workspace='annotation')
                self.assertEqual({k: v.get() for k, v in app.tag_vars.items()}, {'学习资料': True, '习题': True})
                self.assertEqual(app.draft(), app.saved_draft())
            finally:
                root.destroy()
