import tempfile
import unittest
from pathlib import Path
from PIL import Image
from album import FIELDS,LABELS,save_manifest

class DetailTests(unittest.TestCase):
    def test_comparison_halves_stay_fixed_for_changing_text(self):
        import tkinter as tk
        from app import Organizer
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);image=folder/'a.png';Image.new('RGB',(60,90),'red').save(image);rows=[]
            for i in range(2):
                row=dict.fromkeys(FIELDS,'');row.update(id=str(i),path=str(image),label=LABELS[i],prediction=LABELS[6-i],status='未决定',label_source='ai_visual',label_review='pending');rows.append(row)
            manifest=folder/'manifest.csv';save_manifest(manifest,rows);root=tk.Tk();root.withdraw()
            try:
                app=Organizer(root,manifest);root.update_idletasks()
                for index in [0,1,0,1]:
                    app.show(index);root.update_idletasks()
                    left=app.comparison_left;right=app.comparison_right;body=app.comparison_body
                    self.assertLessEqual(abs(left.winfo_width()-right.winfo_width()),1)
                    self.assertLessEqual(abs(right.winfo_x()*2-body.winfo_width()),1)
                old_x=app.comparison_right.winfo_x()
                app.reference_label.configure(text='很长的参考类别文字'*10);app.model_label.configure(text='短');root.update_idletasks()
                self.assertEqual(app.comparison_right.winfo_x(),old_x)
                style=__import__('tkinter.ttk',fromlist=['Style']).Style(root)
                self.assertIn('Keep.Check.indicator',str(style.layout('TCheckbutton')))
                self.assertNotIn('focus',str(style.layout('TCheckbutton')))
                self.assertNotIn('indicator',str(style.layout('Segment.TRadiobutton')))
            finally:root.destroy()

if __name__=='__main__':unittest.main()
