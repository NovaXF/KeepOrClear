import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from album import FIELDS, save_manifest
from app import Organizer, tk
from ui_layout import reflow, open_original


class LayoutTest(unittest.TestCase):
    def test_sidebar_states(self):
        with tempfile.TemporaryDirectory() as tmp,patch('app.ANNOTATION_SESSION',Path(tmp)/'session.json'):
            root=tk.Tk()
            root.withdraw()
            self.addCleanup(root.destroy)
            photo=Path(tmp)/'sample.png'
            Image.new('RGB',(30,40)).save(photo)
            rows=[dict(dict.fromkeys(FIELDS,''),path=str(photo),id=str(i),label='学习与笔记') for i in range(6)]
            rows[0].update(label='',prediction='学习与笔记')
            rows[1].update(label_source='ai')
            rows[2].update(label_source='human')
            rows[3].update(disputed='是',label_source='ai')
            rows[4].update(label_review='confirmed')
            rows[5].update(error='failed',label='')
            manifest=photo.with_suffix('.csv')
            save_manifest(manifest,rows)
            app=Organizer(root,manifest,'annotation')
            self.assertEqual(set(app.check_vars),{'优先复核','标注与预测不同','标签不一致','完全重复'})
            for key,expected in [('new',[0]),('review',[1,2]),('disputed',[3]),('confirmed',[4]),('error',[5]),(None,list(range(6)))]:
                _,button,count=app.annotation_buttons[key]
                self.assertEqual(int(count.cget('text')),len(expected))
                button.invoke()
                self.assertEqual(app.visible,expected)
                self.assertEqual(app.active,expected[0])
                self.assertEqual(int(app.nav_buttons['全部'][2].cget('text')),len(expected))
                if key=='new':
                    app.choose_category('学习与笔记')
                    self.assertEqual(app.visible,[0])
                    app.choose_category('生活与其他')
                    self.assertFalse(app.visible)
                    self.assertNotEqual(app.info.cget('text'),'这组已标完')
                    app.annotation_buttons['review'][1].invoke()
                    self.assertEqual(app.category.get(),'生活与其他')
                    self.assertEqual(app.visible,[])
                    app.choose_category('全部')
                    self.assertEqual(app.annotation_queue,'review')
            app.resume_annotation_queue()
            self.assertEqual(app.visible,[3])
            app.tags.set('draft')
            with patch('app.messagebox.askyesnocancel',return_value=None):
                app.annotation_buttons['new'][1].invoke()
            self.assertEqual(app.annotation_queue,'disputed')
            self.assertEqual(app.tags.get(),'draft')

    def test_resize_and_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.jpg'
            Image.new('RGB',(3000,2000),'green').save(path)
            manifest=path.with_suffix('.csv')
            save_manifest(manifest,[dict(dict.fromkeys(FIELDS,''),path=str(path),id=str(i)) for i in range(60)])
            root=tk.Tk()
            root.attributes('-alpha',0)
            errors=[]
            root.report_callback_exception=lambda t,v,tb:errors.append(v)
            def settle():
                root.after(300,root.quit)
                root.mainloop()
                root.update()
                if errors:raise errors[0]
            try:
                app=Organizer(root,manifest,'annotation')
                root.geometry('1100x720')
                settle()
                small=app.grid_specs
                print('small',small,app.grid_canvas.winfo_width())
                root.geometry('2559x1350')
                settle()
                print('large',app.grid_specs,app.grid_canvas.winfo_width())
                self.assertGreater(app.grid_specs[0],small[0])
                self.assertGreater(app.page_size,small[-1])
                app.page_limit.set('6')
                reflow(app)
                app.show(5)
                app.navigate(1)
                self.assertEqual((app.active,app.page),(6,1))
                app.tags.set('draft')
                app.tile_size.set('大图')
                app.page_limit.set('24')
                reflow(app)
                settle()
                self.assertIn(6,app.card_widgets)
                self.assertEqual(len(app.card_widgets),24)
                width=app.canvas.winfo_width()
                grip=app.content.grid_slaves(row=0,column=1)[0]
                grip.event_generate('<Button-1>',x=7,y=10)
                grip.event_generate('<B1-Motion>',x=-293,y=10)
                grip.event_generate('<ButtonRelease-1>')
                settle()
                self.assertGreater(app.canvas.winfo_width(),width+250)
                self.assertGreater(app.canvas.photo.width(),width)
                self.assertEqual(app.tags.get(),'draft')
                with patch.object(tk.Toplevel,'state'),patch.object(tk.Toplevel,'grab_set'):
                    open_original(app)
                    win=root.winfo_children()[-1]
                    win.attributes('-alpha',0)
                    settle()
                    view=win.winfo_children()[-1]
                    for control in win.winfo_children()[0].winfo_children():
                        if control.cget('text')=='100%':control.invoke()
                    view.event_generate('<MouseWheel>',delta=120,x=50,y=50)
                    view.event_generate('<Button-1>',x=20,y=20)
                    view.event_generate('<B1-Motion>',x=2000,y=1800)
                    settle()
                    self.assertLessEqual(view.photo.width(),view.winfo_width())
                    win.destroy()
                root.geometry('1100x720')
                settle()
                self.assertGreaterEqual(app.grid_canvas.winfo_width(),460)
            finally:
                root.destroy()
