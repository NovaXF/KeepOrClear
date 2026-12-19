import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image

class MediaTests(unittest.TestCase):
    def test_thumbnail_background_and_disk_reuse(self):
        from app import Organizer
        from ui_media import ThumbnailLoader
        import tkinter as tk
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);source=folder/'large.jpg';Image.new('RGB',(3200,2400),'red').save(source)
            root=tk.Tk();root.withdraw();loader=ThumbnailLoader(root,folder/'cache');received=[]
            try:
                loader.request(source,200,150,lambda key,im:received.append(im))
                deadline=time.monotonic()+4
                while not received and time.monotonic()<deadline:root.update();time.sleep(.01)
                self.assertEqual(received[0].size,(200,150));self.assertEqual(len(list((folder/'cache').glob('*.jpg'))),1)
                received.clear();real_open=Image.open
                def guarded(path,*args,**kwargs):
                    if Path(path)==source:raise AssertionError('Cached thumbnail should not decode original again')
                    return real_open(path,*args,**kwargs)
                with patch('ui_media.Image.open',side_effect=guarded):
                    loader.request(source,200,150,lambda key,im:received.append(im));deadline=time.monotonic()+4
                    while not received and time.monotonic()<deadline:root.update();time.sleep(.01)
                self.assertIsNotNone(received[0])
            finally:loader.close();root.destroy()

    def test_wheel_coalesces_without_render_or_image_decode(self):
        from app import Organizer
        from ui_media import PixelScroller
        import tkinter as tk
        root=tk.Tk();root.withdraw();canvas=tk.Canvas(root,width=200,height=200);canvas.pack();canvas.configure(scrollregion=(0,0,200,3000));root.update_idletasks()
        scroller=PixelScroller(canvas)
        try:
            before=canvas.yview()
            with patch('PIL.Image.open',side_effect=AssertionError('Wheel must not decode')),patch('ui_layout.render',side_effect=AssertionError('Wheel must not rebuild')):
                for _ in range(60):scroller.wheel(-120)
                deadline=time.monotonic()+2
                while scroller.timer and time.monotonic()<deadline:root.update();time.sleep(.01)
            self.assertGreater(canvas.yview()[0],before[0]);self.assertLess(scroller.frames,25);self.assertIsNone(scroller.timer)
        finally:scroller.close();root.destroy()

if __name__=='__main__':unittest.main()
