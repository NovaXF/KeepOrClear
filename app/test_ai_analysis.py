import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import ai_analysis as ai
from lab_store import review
from lab_ui import Lab


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        for name in ('AI复盘模板.md','AI本地分析指南.md'):
            (self.home/name).write_bytes(Path(__file__).with_name(name).read_bytes())
        self.r = dict(candidate_sha256='a'*64, date='20261221-123456', test_version='b'*64,
                      author='SECRET', memo={'text':'SECRET'}, labels=['甲','乙'],
                      config=dict(method='SECRET',reason='SECRET',split_counts=dict(train=9,val=3,test=3)),
                      candidate=dict(matrix=[[1,2],[0,0]], n=3, correct=1, accuracy=1/3, macro_f1=.5),
                      curve=[[1,2,1],[2,1,2]], best_step=1)
        self.note = dict(schema='koc.review.v1',candidate_sha256='a'*64,date=self.r['date'],
                         changes=['一'], evidence=['二'], risks=['三'], actions=['四'])

    def test_summary(self):
        r = self.r
        r.update(accuracy_curve=[[1,.7,.5],[2,.9,.4]], baseline_sha256='c'*64,
                 baseline=r['candidate'], fixed=1, regressed=1)
        parent = dict(r,candidate_sha256='c'*64,test_version='d'*64)
        t = dict(r,author='OTHER',known_overlap={'train':1},reference_name='SECRET')
        summary, detail = ai.build(r,{'p':(parent,None)}, {'t':(t,None)}, {'p'},'p')
        self.assertEqual(summary['curve_stats']['last']['gap_pp'],50)
        self.assertEqual(summary['classes']['top_errors'],[[0,1,2]])
        self.assertIsNone(summary['classes']['rows'][1][-1])
        self.assertNotIn('score',summary['history'][0])
        self.assertTrue(summary['history'][0]['parent'])
        self.assertFalse(summary['retests'][0]['self_test'])
        self.assertNotIn('SECRET',ai.compact([summary,detail]))
        self.assertNotIn('curve',summary)

    def test_limits(self):
        runs={i:(dict(self.r,date=str(i)),None) for i in range(8)}
        s,d=ai.build(self.r,runs,runs,{0},0)
        self.assertEqual([len(s['history']),len(s['retests']),len(d['history'])],[3,4,8])
        self.assertEqual(s['history'][0]['date'],'0')
        self.assertNotIn('val_acc',s['curve_stats']['best'])

    def test_parse(self):
        body=json.dumps(self.note)
        self.assertEqual(review(body,self.r),self.note)
        self.assertEqual(review('```json\n'+body+'\n```',self.r),self.note)
        for bad in ('prefix'+body,body+'!',json.dumps(dict(self.note,date='wrong')),
                    json.dumps(dict(self.note,candidate_sha256='0'*64)),
                    json.dumps(dict(self.note,extra=True)),json.dumps(dict(self.note,actions=['a'*181]))):
            with self.assertRaises(ValueError):
                review(bad,self.r)

    @patch('lab_ui.messagebox')
    @patch('lab_ui.view')
    def test_copy_detect_preview_save(self,view,dialogs):
        r=self.r
        lab=Mock(home=self.home,runs={'k':(r,None)},tests={},checked=set(),base_key=None)
        lab.current.return_value=r
        lab.library.selection.return_value=['k']
        target=self.home/'team-reviews'/'note.md'
        lab.note_path.return_value=target
        Lab.copy_prompt(lab,r)
        self.assertIn('curve_stats',lab.window.clipboard_append.call_args.args[0])
        Lab.copy_prompt(lab,r,local=True)
        folder=ai.folder(self.home,r)
        self.assertIn(str(folder.resolve()),lab.window.clipboard_append.call_args.args[0])
        result=folder/'复盘结果.md'
        result.write_text(json.dumps(self.note),encoding='utf8')
        Lab.copy_prompt(lab,r,local=True)
        Lab.import_note(lab)
        self.assertFalse(target.exists())
        view.call_args.args[3][0][1]()
        self.assertEqual(review(target.read_text('utf8'),r),self.note)
