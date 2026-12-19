import unittest
import tempfile
from unittest.mock import patch
from pathlib import Path
from PIL import Image
from app import Organizer,tk
from album import FIELDS,save_manifest,read_manifest


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'sample.csv'
        session=patch('app.ANNOTATION_SESSION',Path(tmp.name)/'session.json')
        session.start()
        self.addCleanup(session.stop)
        photo=self.path.with_suffix('.jpg')
        Image.new('RGB',(50,50)).save(photo)
        rows=[dict(dict.fromkeys(FIELDS,''),id=str(i),label='学习与笔记',label_review='pending',
                   path=str(photo),label_source='ai',split='train',score=str((14-i)/15)) for i in range(14)]
        save_manifest(self.path,rows)
        self.root=tk.Tk()
        self.root.attributes('-alpha',0)
        self.addCleanup(self.root.destroy)
        self.errors=[]
        self.root.report_callback_exception=lambda t,v,tb:self.errors.append(v)
        self.app=Organizer(self.root,self.path,'annotation')
        self.app.page_limit.set('6')
        self.root.geometry('1100x720')
        self.root.update()
        self.app.start_annotation_queue('review')
        self.root.update()

    def tearDown(self):
        if self.errors:raise self.errors[0]

    def test_redo_chat(self):
        a=self.app
        a.label.set('聊天记录')
        choice=next(w for w in a.tag_choices.winfo_children() if w.cget('text')=='AI聊天')
        choice.invoke()
        a.review_next_button.invoke()
        saved=read_manifest(self.path)
        self.assertEqual(saved[0]['tags'],'AI聊天')
        a.review_next(dispute=True)
        a.undo_last()
        a.undo_last()
        self.assertEqual(a.active,0)
        self.root.focus_force()
        self.root.update()
        self.root.event_generate('<Control-y>')
        self.root.update()
        self.assertEqual(read_manifest(self.path),saved)
        self.assertEqual(a.active,1)
        a.redo_button.invoke()
        self.assertEqual(a.active,2)
        self.assertEqual(read_manifest(self.path)[1]['disputed'],'是')
        self.assertTrue(a.redo_button.instate(['disabled']))
        a.undo_last()
        a.review_next()
        self.assertFalse(a.redo)
        a.reset_filters()
        a.tag_filter.set('AI聊天')
        a.apply_filters()
        self.assertEqual(a.visible,[0])
        self.assertTrue(a.tag_vars['AI聊天'].get())
        a.undo_last()
        a.open_manifest(self.path)
        self.assertFalse(a.redo)

    def test_keyboard_and_sort(self):
        a=self.app
        a.focus_picture(10)
        a.label.set('电子与电路')
        a.tags.set('电路板')
        a.review_next_button.invoke()
        self.assertNotIn(10,a.visible)
        self.assertTrue(read_manifest(self.path)[10]['annotated_at'])
        self.root.focus_force()
        self.root.update()
        self.root.event_generate('<Control-z>')
        self.root.update()
        self.assertEqual((a.active,a.page),(10,1))
        self.assertIn(10,a.card_widgets)
        restored=read_manifest(self.path)
        self.assertEqual(restored[10]['label'],'学习与笔记')
        self.assertEqual(restored[10]['tags'],'')
        self.assertTrue(all(r['split']=='train' and not r['annotated_at'] for r in restored))
        a.review_next()
        a.review_next(dispute=True)
        a.recent_annotations()
        self.assertEqual(a.visible[:2],[11,10])
        a.undo_last()
        self.assertEqual(a.active,11)
        a.open_manifest(self.path)
        self.assertEqual(a.visible[0],10)
        self.assertFalse(a.undo)
        a.sort_order.set('默认')
        a.change_sort()
        self.assertEqual(a.visible,list(range(14)))
        a.sort_order.set('预测分从低到高')
        a.change_sort()
        self.assertEqual(a.visible[0],13)
        self.assertEqual(a.active,13)
        footer=a.undo_button.master
        self.assertTrue(all(w.winfo_ismapped() and w.winfo_width()>=w.winfo_reqwidth()-2 for w in footer.winfo_children()))

    def test_filter_intersection_and_last(self):
        a=self.app
        a.choose_category('学习与笔记')
        a.check_vars['优先复核'].set(True)
        a.checkbox_changed()
        self.assertEqual(a.annotation_queue,'review')
        a.start_annotation_queue('confirmed')
        self.assertTrue(a.check_vars['优先复核'].get())
        self.assertEqual(a.category.get(),'学习与笔记')
        a.start_annotation_queue('review')
        a.check_vars['优先复核'].set(False)
        a.checkbox_changed()
        a.review_next()
        a.review_next()
        a.start_annotation_queue('confirmed')
        a.undo_last()
        self.assertEqual((a.active,a.annotation_queue),(1,'review'))
        a.tags.set('草稿')
        with patch('app.messagebox.askokcancel',return_value=False):
            a.undo_last()
        self.assertEqual(a.tags.get(),'草稿')
        a.tags.set('')
        a.undo_last()
        self.assertEqual(a.active,0)
        a.open_manifest(self.path)
        a.start_annotation_queue('review')
        for _ in range(14):a.review_next()
        self.assertIsNone(a.active)
        a.undo_last()
        self.assertEqual(a.active,13)
