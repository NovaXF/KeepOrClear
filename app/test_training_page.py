import tempfile
from tk_runtime import tk
from tkinter import ttk
import unittest
from pathlib import Path
from unittest.mock import patch

from lab_engine import read, sha, write
from model_center import ModelCenter
from ui_controls import install


class TrainingPageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)/'app'
        self.home.mkdir()
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.root.option_add('*Font', ('Microsoft YaHei UI', 10))
        style = ttk.Style(self.root)
        style.theme_use('clam')
        self.images = install(style,self.root)
        with patch('model_center.__file__', str(self.home/'model_center.py')), patch.object(ModelCenter,'request_login'):
            self.lab = ModelCenter(self.root, None, None, team=True)
        self.lab.window.geometry('1060x620')
        self.root.update()
        self.assertEqual(self.lab.active_page,'模型训练')

    def test_switch_and_import(self):
        lab = self.lab
        self.assertNotIn('交叉复测', lab.pages)
        self.assertNotIn('开始训练', lab.pages)
        self.assertFalse(lab.inherit)
        lab.member_draft.set('test-user')
        lab.training_memo.set('test model')
        lab.set_start(True)
        weight = self.home.parent/'sample.bin'
        weight.write_bytes(b'test')
        with patch('lab_ui.filedialog.askopenfilename',return_value=str(weight)):
            lab.import_pt()
        h = sha(weight)
        self.assertEqual(lab.options[lab.model_box.get()], h)
        lab.mode_buttons['eval'].invoke()
        self.root.update()
        self.assertEqual(lab.eval_options[lab.model_box.get()], h)
        self.assertTrue(lab.history.winfo_ismapped())
        self.assertFalse(lab.team_train_button.winfo_ismapped())
        self.assertTrue(lab.eval_button.instate(['disabled']))
        lab.mode_buttons['train'].invoke()
        self.root.update()
        self.assertTrue(lab.team_train_button.winfo_ismapped())
        self.assertEqual(lab.training_memo.get(), 'test model')
        lab.team_plan = self.home/'plan'
        lab.team_plan.mkdir()
        snapshot = lab.team_plan/'本轮数据划分.csv'
        snapshot.write_text('test',encoding='utf8')
        write(lab.team_plan/'计划.json',dict(snapshot_sha256=sha(snapshot),sources_local=[]))
        lab.data_selection.selected = dict.fromkeys(('train','val','test'),lab.team_plan)
        with patch.object(lab,'launch') as launch:
            lab.start_lab('train')
            job = read(launch.call_args.args[0][1])
            self.assertEqual(job['author'], 'test-user')
            self.assertEqual(job['weights'][0]['key'], h)
        lab.show('交叉复测')
        lab.plans={'sample':lab.team_plan}
        lab.snap_box.set('sample')
        with patch.object(lab,'launch_batch') as batch:
            lab.start_lab('eval')
            batch.assert_called_once_with([h],None,'sample')

    def test_selection_and_history(self):
        lab = self.lab
        for name in ('one','two'):
            (self.home/(name+'.pt')).write_bytes(name.encode())
        lab.reload()
        h,other = list(lab.paths)
        lab.open_model(h,'train')
        lab.show('准备数据')
        lab.show('开始训练')
        self.assertEqual(lab.options[lab.model_box.get()],h)
        for digest in (h,other):
            record=dict(candidate_sha256=digest,author='test',date='20261219',test_version='test',
                        candidate=dict(correct=1,n=1,accuracy=1,macro_f1=1),baseline_sha256=None)
            lab.tests[digest]=(record,None)
        lab.model_history(h)
        self.assertEqual(lab.history.get_children(),(h,))
        lab.all_tests.invoke()
        self.assertEqual(len(lab.history.get_children()),2)
        lab.model_box.set(lab.option(other))
        lab.pick_model(None)
        lab.show('开始训练')
        self.assertEqual(lab.model_box.get(),lab.option(h))
        lab.show('交叉复测')
        self.assertEqual(lab.model_box.get(),lab.option(other))

    def test_archived_and_missing_weights(self):
        from lab_batch import T09
        lab = self.lab
        weight = self.home/'model.pt'
        weight.write_bytes(b'head')
        lab.reload()
        h = sha(weight)
        lab.open_model(h,'train')
        lab.eval_choices({T09:self.home/'old.pt'})
        lab.open_model(T09,'eval')
        self.assertEqual(lab.eval_options[lab.model_box.get()],T09)
        lab.switch_mode('train')
        self.assertEqual(lab.model_box.get(),lab.option(h))
        lab.open_model(T09,'train')
        self.assertEqual(lab.eval_options[lab.model_box.get()],T09)
        lab.open_model(h,'train')
        weight.unlink()
        lab.reload()
        self.assertEqual(lab.model_box.get(),'')
        self.assertTrue(lab.team_train_button.instate(['disabled']))
