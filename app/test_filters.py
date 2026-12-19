import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from album import ANNOTATION_TAGS,FIELDS,LABELS,read_manifest,save_manifest,split_tags

class FilterTests(unittest.TestCase):
    def test_old_event_and_document_tags(self):
        from album import annotation_tag_text, tag_comparison
        self.assertEqual(split_tags('备忘记录；个人记录'), ['个人记录'])
        self.assertEqual(split_tags("课件讲义,教材与课件,资料说明,资料和说明,通知与说明"), ["教材与课件","通知与说明"])
        self.assertEqual(split_tags('风景；风景和环境；风景画'), ['风景和环境','风景画'])
        self.assertEqual(annotation_tag_text(' 电影演出；资料说明,资料说明书'), ' 活动与现场；通知与说明,资料说明书')
        self.assertEqual(split_tags('运动；电影演出；活动与现场'), ['运动','活动与现场'])
        self.assertEqual(split_tags('现场和演出；桌面与环境；电影演出'), ['活动与现场','桌面与空间'])
        old = dict(category='生活与其他',scores={'电影演出':0.9},threshold=0.5)
        row = dict(label='生活与其他',tags='活动与现场',tag_prediction=json.dumps(old))
        self.assertEqual(tag_comparison(row)[:3], (('活动与现场',),(),()))

    def test_category_guide_and_game_alias(self):
        from album import CATEGORY_NOTES,category_title,annotation_label,annotation_category
        self.assertEqual(set(CATEGORY_NOTES),set(ANNOTATION_TAGS))
        for category in ANNOTATION_TAGS:
            self.assertEqual(annotation_category(category_title(category)),category)
        for old in ('娱乐图片','游戏与娱乐','游戏'):
            self.assertEqual(category_title(old),'游戏')
            self.assertEqual(annotation_label('游戏',old),old)
        self.assertEqual(annotation_label('课程学习','电子与电路'),'课程学习')

    def test_checkbox_intersection_and_state_union_with_comparison(self):
        import tkinter as tk
        from app import Organizer
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);image=folder/'a.png';Image.new('RGB',(50,60),'white').save(image);rows=[]
            for i in range(4):
                row=dict.fromkeys(FIELDS,'');row.update(id=str(i),path=str(image),sha256='repeat' if i<2 else str(i),label=LABELS[2],prediction=LABELS[1] if i<3 else LABELS[2],label_source='ai_visual',label_review='confirmed' if i==1 else 'pending',status='保留' if i==2 else '未决定');rows.append(row)
            manifest=folder/'manifest.csv';save_manifest(manifest,rows);root=tk.Tk();root.withdraw()
            try:
                app=Organizer(root,manifest);app.choose_category(LABELS[2])
                app.choose_inspection('完全重复');self.assertEqual(app.visible,[0,1])
                app.choose_inspection('全部检查')
                app.check_vars['待复核'].set(True);app.check_vars['标注与预测不同'].set(True)
                app.state_vars['未决定'].set(True);app.state_vars['保留'].set(True);app.checkbox_changed()
                self.assertEqual(app.visible,[0,2]);self.assertEqual(app.category.get(),LABELS[2])
                self.assertEqual(app.reference_label.cget('text'),'聊天记录');self.assertEqual(app.model_label.cget('text'),'文档与记录')
                self.assertEqual(app.reference_caption.cget('text'),'AI初标 · 未复核');self.assertIn('不同',app.comparison_badge.cget('text'))
                app.choose_inspection('有争议'); self.assertEqual(app.visible, [])
                self.assertIsNone(app.active)
                app.reset_filters();self.assertFalse(any(v.get() for v in [*app.check_vars.values(),*app.state_vars.values()]))
                self.assertEqual(app.visible, [0, 1, 2, 3])
                self.assertEqual(app.category.get(), '全部')
            finally:root.destroy()

    def test_multi_tag_save_and_legacy_category_compatibility(self):
        import tkinter as tk
        from app import Organizer

        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            image = folder / 'sample.png'
            Image.new('RGB', (50, 60), 'white').save(image)
            rows = []
            for index, label in enumerate([LABELS[0], LABELS[1], LABELS[6]]):
                row = dict.fromkeys(FIELDS, '')
                row.update(id=str(index), path=str(image), label=label, prediction=LABELS[1],
                           status='未决定', tags=['微信', '', '宠物；宠物用品'][index])
                if index == 1:
                    row['tag_prediction'] = json.dumps({'category': '学习与笔记', 'threshold': 0.10,
                                                        'scores': {'草稿字条': 0.05, '资料说明': 0.03, '作业笔记': 0.85}})
                if index == 2:
                    row['tag_prediction'] = json.dumps({'category': '生活与其他', 'threshold': 0.35,
                                                        'scores': {'动物': 0.1, '运动': 0.8}})
                rows.append(row)
            manifest = folder / 'manifest.csv'
            save_manifest(manifest, rows)
            root = tk.Tk()
            root.withdraw()
            try:
                app = Organizer(root, manifest, workspace='annotation')
                self.assertEqual(root.title(), 'KeepOrClear · 数据集标注端')
                self.assertEqual(app.mode.get(), '复核标注')
                self.assertEqual(set(app.nav_buttons), {'全部', *ANNOTATION_TAGS})
                self.assertIn('动物', app.tag_picker.cget('values'))
                app.tag_filter.set('动物')
                app.apply_filters()
                self.assertEqual(app.visible, [2])
                app.reset_filters()
                app.choose_category('学习与笔记')
                self.assertEqual(app.visible, [0, 1])
                self.assertEqual(app.comparison_badge.cget('text'), '主分类一致')
                self.assertEqual(app.category_picker.get(), '文档与记录')
                self.assertEqual(list(app.tag_vars),['草稿字条','表格','通知与说明','个人记录'])
                self.assertIn('私人字条',app.category_note.cget('text'))
                app.label.set('课程学习')
                self.assertEqual(list(app.tag_vars),['教材与课件','题目','笔记'])
                self.assertIn('电路图',app.category_note.cget('text'))
                app.label.set('文档与记录')
                self.assertEqual(app.draft(),app.saved_draft())
                app.choose_category('文档与记录')
                self.assertEqual(app.visible,[0,1])
                for choice in app.tag_choices.winfo_children():
                    if choice.cget('text') in {'草稿字条', '通知与说明'}:
                        choice.invoke()
                self.assertTrue(app.save_active())
                saved = read_manifest(manifest)[0]
                self.assertEqual(saved['label'], LABELS[0])
                self.assertEqual(split_tags(saved['tags']), ['微信', '草稿字条', '通知与说明'])
                app.show(1)
                self.assertIn('待核候选：草稿字条、通知与说明', app.predicted_tags.cget('text'))
                self.assertNotIn('模型多标', app.predicted_tags.cget('text'))

                app.reset_filters()
                app.search.set('微信')
                app.apply_filters()
                self.assertEqual(app.visible, [0])
                app.reset_filters()
                app.search.set('动物')
                app.apply_filters()
                self.assertEqual(app.visible, [2])
                self.assertIn('风景和环境', app.tag_vars)
                self.assertIn('桌面与空间', app.tag_vars)
                self.assertIn('活动与现场', app.tag_vars)
                self.assertIn('植物', app.tag_vars)
                self.assertIn('运动', app.tag_vars)
                self.assertNotIn('宠物', app.tag_vars)
                self.assertTrue(app.tag_vars['动物'].get())
                self.assertEqual(app.tags.get(), '动物；宠物用品')
                self.assertIn('模型漏标：动物', app.predicted_tags.cget('text'))
                self.assertIn('模型多标：运动', app.predicted_tags.cget('text'))
                self.assertNotIn('宠物用品', app.predicted_tags.cget('text'))
                self.assertEqual(app.draft(), app.saved_draft())
                self.assertEqual(read_manifest(manifest)[2]['tags'], '宠物；宠物用品')
                app.reset_filters()
                app.choose_inspection('标签不一致')
                self.assertEqual(app.visible, [2])
                app.reset_filters()
                app.show(2)
                app.category_picker.set('电子与电路')
                self.assertEqual(app.predicted_tags.cget('text'), '暂无标签预测')
                for choice in app.tag_choices.winfo_children():
                    if choice.cget('text') in {'仪器设备', '电路硬件'}:
                        choice.invoke()
                self.assertTrue(app.save_active())
                self.assertEqual(app.comparison_badge.cget('text'), '旧模型无此类别')
                saved = read_manifest(manifest)[2]
                self.assertEqual(saved['label'], '电子与电路')
                self.assertEqual(saved['prediction'], LABELS[1])
                self.assertEqual(split_tags(saved['tags']), ['宠物用品', '电路硬件', '仪器设备'])
                app.choose_category('电子与电路')
                self.assertEqual(app.visible, [2])
                self.assertTrue(app.tag_vars['仪器设备'].get())
                app.undo_last()
                self.assertEqual(read_manifest(manifest)[2]['label'], LABELS[6])
            finally:
                root.destroy()

if __name__=='__main__':unittest.main()
