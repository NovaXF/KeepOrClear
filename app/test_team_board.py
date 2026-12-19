import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import shutil
from team_board import HOME, board, publish, read, summary, advice


class BoardTests(unittest.TestCase):
    def test_shared_board(self):
        with TemporaryDirectory() as folder:
            home=Path(folder)
            shutil.copy(HOME/'reference.json',home)
            runs=home/'runs'
            run=runs/'20261212-120001'
            run.mkdir(parents=True)
            ref=read(home/'reference.json')
            score=ref.pop('score')
            ref.update(method='试验',sources_local=['PRIVATE_PATH'])
            (run/'输入来源.json').write_text(json.dumps(ref))
            pair=dict(baseline=score,candidate=score)
            result=dict(candidate_sha256='a'*64,team=pair,personal=pair,best_step=5,curve=[],recommended=False)
            (run/'对比结果.json').write_text(json.dumps(result))
            (run/'成员.json').write_text('"A"')
            row=summary(run)
            path=publish(row,home)
            self.assertNotIn('PRIVATE_PATH',path.read_text(encoding='utf8'))
            self.assertEqual(path,publish(row,home))
            rows,errors=board(home,runs)
            self.assertEqual(len(rows),2)
            self.assertTrue(rows[1]['shared'])
            self.assertEqual(rows[1]['local'],run)
            self.assertFalse(errors)
            self.assertIn('应用界面',advice(rows[0]))
            row.update(candidate_sha256='b'*64,author='B')
            row['team']['candidate'].update(correct=48,accuracy=48/57)
            publish(row,home)
            row['config']['team_benchmark_sha256']='wrong'
            publish(row,home)
            (path.parent/'bad.json').write_text('[]')
            rows,errors=board(home,runs)
            self.assertEqual(len(rows),3)
            self.assertEqual(len(errors),2)
            self.assertEqual(rows[0]['author'],'B')
            self.assertNotIn('local',rows[0])
