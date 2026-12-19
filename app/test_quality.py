import unittest,tempfile
from pathlib import Path
from unittest.mock import Mock,patch
from types import SimpleNamespace
from PIL import Image
import album
from photo_quality import quality_hint
class QualityTests(unittest.TestCase):
    def test_quality(self):
        self.assertTrue(quality_hint(Image.new('RGB',(220,130),'black')))
        self.assertFalse(quality_hint(Image.effect_noise((240,160),70)))
        self.assertFalse(album.unusable_for_training(dict(tags='模糊误拍说明')))
        self.assertTrue(album.unusable_for_training(dict(tags='敏感信息；模糊误拍')))
    def test_split_and_verified(self):
        import team_learning,train
        with tempfile.TemporaryDirectory() as folder:
            src=Path(folder)/'in.csv'
            row=dict.fromkeys(album.FIELDS,'')
            row.update(id='a',path=str(src),label=album.LABELS[0],label_review='confirmed',tags='模糊误拍',sha256='abc',group='a',split='train')
            album.save_manifest(src,[row])
            dst=src.with_name('out.csv')
            album.split_manifest(src,dst,42,pilot=True)
            self.assertEqual(album.read_manifest(dst)[0]['split'],'')
            self.assertFalse(team_learning.verified_rows([row],{'hashes':[],'fingerprints':[]})[0])
            with self.assertRaises(ValueError):train.validate([row])
    def test_client_preview_only(self):
        from client_app import AlbumClient
        client=Mock(busy=False,quality_hints={},visible=[SimpleNamespace(path='a'),SimpleNamespace(path='b')])
        client.selected_items.return_value=[]
        client.run.side_effect=lambda work,done,msg:done(work())
        with patch('client_app.messagebox.askokcancel',return_value=True),patch('client_app.thumbnail',side_effect=[Image.new('RGB',(240,160)),Image.effect_noise((240,160),70)]):
            AlbumClient.find_blurred(client)
        self.assertEqual([p.path for p in client.visible],['a'])
        client.selection.clear.assert_called_once()
        AlbumClient.find_blurred(client)
        client.filter.assert_called_once()
