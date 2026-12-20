"""Offline regression checks for the independent phone album."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from PIL import Image
from tk_runtime import tk
from client_app import AlbumClient, PALETTES, photo_key, load_json, write_json
from test_album_client import SimulatedPhone, photo_entry


class AlbumInterfaceTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.enterContext(patch('client_app.DATA', self.data))
        self.enterContext(patch('client_app.thumbnail', side_effect=lambda *args: Image.new('RGB',(40,30))))
        self.root = tk.Tk()
        self.root.withdraw()
        self.client = c = AlbumClient(self.root)
        self.addCleanup(self.cleanup_album)
        c.source = SimulatedPhone()
        c.items = [photo_entry(f'/sdcard/DCIM/Camera/{i}.jpg', 120, '2025-01-02 10:00:00')
                   for i in range(12)]
        c.filter()

    def cleanup_album(self):
        import gc
        self.client.thumbnails.shutdown(wait=True,cancel_futures=True)
        self.client.close()
        self.client = self.root = None
        gc.collect()

    def test_theme_and_group_selection(self):
        c = self.client
        write_json(self.data/'settings.json', {'download_directory':'D:/folder'})
        paths = [p.path for p in c.items]
        c.groups = dict.fromkeys(paths, paths)
        c.select_group(c.items[0])
        c.turn(1)
        for name in PALETTES:
            c.theme.set(name)
            c.change_theme()
            self.assertEqual(c.colors, PALETTES[name])
            self.assertEqual(c.page, 1)
            self.assertEqual(c.selected_items(), c.items)
        self.assertEqual(load_json(self.data/'settings.json'),
                         {'theme':name, 'download_directory':'D:/folder'})
        c.reset_filters()
        self.assertFalse(c.groups)

    def test_review_filters_and_analysis_scope(self):
        c = self.client
        for photo,score in zip(c.items,[.79,.80]):
            c.records[photo_key(c.source.serial,photo)] = dict(category='聊天记录',score=score)
        c.review.set('模型分数低于 0.80')
        c.filter()
        self.assertEqual(c.visible,c.items[:1])
        with patch('client_app.messagebox.askokcancel',return_value=True), patch.object(c,'run') as run, \
                patch('client_app.analyse_selection',return_value=({},1,0)) as analyse:
            c.analyse()
            run.call_args.args[0]()
            self.assertEqual(analyse.call_args.args[1],c.items[:1])
        c.review.set('尚未分类')
        c.filter()
        self.assertEqual(c.visible,c.items[2:])

    def test_metadata_stop_resume_and_cache(self):
        c = self.client
        key = photo_key(c.source.serial,c.items[0])
        c.records[key] = {'category':'聊天记录','score':.75}
        def fetch(source,item,folder):
            if item == c.items[0]:
                c.scan_stop.set()
            path = folder/'image.jpg'
            Image.new('RGB',(32,32)).save(path)
            return path

        def execute(work,done,message):
            done(work())

        with patch('client_app.messagebox.askokcancel',return_value=True), patch.object(c,'run',execute), \
                patch('client_app.download_original',side_effect=fetch) as read, \
                patch('client_app.original_metadata',return_value=('2025-01-01 10:00:00','30,120','camera')):
            c.read_metadata()
            self.assertEqual(read.call_count,1)
            self.assertEqual(c.records[key]['score'],.75)
            c.read_metadata()
            c.read_metadata()
            self.assertEqual(read.call_count,12)
            self.assertEqual(load_json(self.data/'analysis.json'),c.records)
            self.assertTrue(all(p.date_source=='EXIF 拍摄时间' for p in c.visible))

    def test_navigation_and_category_tag_intersection(self):
        c = self.client
        for i,item in enumerate(c.items):
            c.records[photo_key(c.source.serial,item)] = {
                'category':'生活与其他' if i%2 else '课程学习',
                'manual_tags':['重要凭证'] if i<4 else [],
                'tag_prediction':{'scores':{'美食':.4,'动物':.01}} if i%2 else {},
                'model_version':'模型甲' if i<6 else '模型乙'}
        c.filter()
        c.switch_page(2)
        self.assertEqual(c.class_list.size(),14)
        c.category.set('生活与其他')
        c.tag_filter.set('重要凭证')
        c.filter()
        self.assertEqual(c.visible,c.items[1:4:2])
        c.tag_filter.set('美食')
        c.version_filter.set('模型乙')
        c.filter()
        self.assertEqual(c.visible,c.items[7::2])
        c.select_page()
        for page in (1,3,4,0,2):
            c.switch_page(page)
            self.assertEqual(c.selected_items(),c.items[7::2])
        c.reset_filters()
        self.assertEqual(c.visible,c.items)
        c.tag_filter.set('动物')
        c.filter()
        self.assertFalse(c.visible)

    def test_export_manual_and_model_tags_separately(self):
        from album import read_manifest
        from phone_album import download_selection
        import json
        class Local:
            def run(self,args,timeout):
                Image.new('RGB',(10,10)).save(args[-1])
        meta = {'manual_tags':['语录'],'tag_prediction':{'scores':{'文章':.8}}}
        manifest,count,failed = download_selection(Local(),[photo_entry('/sdcard/DCIM/Camera/a.jpg',0,'')],self.data,
            lambda *args:None,predictions={'img_000001':meta})
        self.assertEqual((count,failed),(1,0))
        row = read_manifest(manifest)[0]
        self.assertEqual(row['tags'],'语录')
        self.assertEqual(json.loads(row['tag_prediction']),meta['tag_prediction'])

    def test_incompatible_head(self):
        import subprocess,sys
        bad = self.data/'wrong.pt'
        bad.write_bytes(b'invalid')
        check = 'from pathlib import Path;from album_archive import load_head;import sys;load_head(Path(sys.argv[1]))'
        result = subprocess.run([sys.executable,'-B','-c',check,str(bad)],
                                cwd=Path(__file__).resolve().parent, capture_output=True, timeout=60)
        self.assertNotEqual(result.returncode,0)
        self.assertIn(b'ValueError',result.stderr)


    def test_all_theme_contrasts(self):
        from album_colors import contrast,text_on,CARDS
        self.assertEqual(len(CARDS),37)
        for name,p in PALETTES.items():
            with self.subTest(theme=name):
                for fg,bgs in [(p.ink,[p.panel,p.field,p.selected,p.bg]),
                               (p.muted,[p.panel,p.field,p.bg,p.stage,p.selected]),
                               (p.nav_ink,[p.rail]),(text_on(p.nav_active),[p.nav_active]),
                               (p.outline,[p.panel,p.selected,p.bg]),
                               (p.on_accent,[p.accent,p.hover]),(text_on(p.danger),[p.danger])]:
                    for bg in bgs:
                        self.assertGreaterEqual(contrast(fg,bg),4.5,(name,fg,bg))
                self.assertGreaterEqual(contrast(p.rail,p.panel),2)
                self.assertNotEqual(p.bg,p.panel)
                self.assertGreaterEqual(contrast(p.header_note,p.header),4.5)
                self.assertGreaterEqual(contrast(p.ink,p.header),4.5)
                self.assertGreaterEqual(contrast(p.muted,p.gallery),4.5)
                if p.dark:
                    self.assertEqual(text_on(p.nav_active),'#ffffff')
                    self.assertEqual(p.on_accent,'#ffffff')
                    self.assertGreaterEqual(contrast(p.header,p.gallery),1.5)
                    self.assertEqual(len({p.rail,p.header,p.gallery,p.stage,p.panel}),5)

    def test_theme_chooser_preview_favorites_and_apply(self):
        c = self.client
        original = c.theme_name
        write_json(self.data/'settings.json',dict(theme=original,mode='smart'))
        self.assertEqual(c.theme_button.master.winfo_children(),[c.theme_button])
        c.theme_button.invoke()
        picker = c.chooser
        picker.preview('蜂蜜黑金')
        self.assertEqual(c.theme_name,'蜂蜜黑金')
        self.assertIn('蜂蜜黑金',c.theme_button['text'])
        picker.star('蜂蜜黑金')
        picker.group.current(3)
        picker.draw()
        self.assertEqual(picker.names,['蜂蜜黑金'])
        picker.cancel()
        self.assertEqual(c.theme_name,original)
        self.assertIn(original,c.theme_button['text'])
        c.open_themes()
        self.assertIn('蜂蜜黑金',c.chooser.stars)
        c.chooser.preview('森林云海')
        c.chooser.apply()
        self.assertEqual(load_json(self.data/'settings.json'),
                         dict(theme='森林云海',mode='smart',favorite_themes=['蜂蜜黑金']))

    def test_settings_connects_and_returns_to_album(self):
        c = self.client
        c.source = None
        c.items = []
        c.filter()
        self.assertFalse(c.bottom.winfo_manager())
        self.assertFalse(c.bar.winfo_manager())
        c.nav[4].invoke()
        self.assertEqual(c.active_page,4)
        self.assertFalse(c.connect_button.instate(['disabled']))
        self.assertTrue(str(c.theme_button).startswith(str(c.pages[4])+'.'))
        self.assertTrue(str(c.connect_button).startswith(str(c.pages[4])+'.'))
        phone = SimulatedPhone()
        items = [photo_entry('/sdcard/DCIM/Camera/example.jpg',0,'2025-01-02 10:00:00')]
        with patch.object(c,'run',side_effect=lambda work,done,msg:done((phone,items,[]))):
            c.connect_button.invoke()
        self.assertEqual(c.active_page,0)
        self.assertEqual(c.visible,items)
        self.assertTrue(c.bottom.winfo_manager())
        c.expand_button.invoke()
        self.assertTrue(c.pages[0].winfo_manager())
        c.expand_button.invoke()
        self.assertFalse(c.pages[0].winfo_manager())

    def test_failed_connection_stays_in_settings(self):
        c = self.client
        c.switch_page(4)
        c.connecting = True
        c.busy = True
        c.root.after_cancel(c.poll_id)
        c.events.put(('error',None,'手机未授权'))
        c.poll()
        self.assertIn('手机未授权',c.connection['text'])
        self.assertFalse(c.connect_button.instate(['disabled']))
        self.assertEqual(c.active_page,4)
