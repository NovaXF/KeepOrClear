import tempfile
import unittest
from pathlib import Path
from lab_batch import ARCH
from lab_engine import sha
from lab_weights import quarantine,valid_repo

class WeightLibraryTests(unittest.TestCase):
    def test_published_heads(self):
        folder=Path(__file__).resolve().parents[1]/'team-weights'
        for key in ARCH:
            self.assertEqual(sha(folder/(key+'.pt')),key)

    def test_destinations(self):
        self.assertTrue(valid_repo('NovaXF/KeepOrClear'))
        for invalid in ('../other','owner/../x','https://example.com/x','owner/repo --help'):
            self.assertFalse(valid_repo(invalid))

    def test_only_local_heads_can_move(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)/'app'
            folder=home/'private/lab/train/example'
            folder.mkdir(parents=True)
            original=home/'keep.pt'
            original.write_bytes(b'head')
            key=sha(original)
            with self.assertRaises(ValueError):quarantine(home,original,key)
            record=folder/'run.json'
            record.write_text('{}')
            head=folder/'model.pt'
            head.write_bytes(original.read_bytes())
            with self.assertRaises(ValueError):quarantine(home,head,'0'*64)
            moved=quarantine(home,head,key)
            self.assertEqual(sha(moved),key)
            self.assertTrue(original.exists() and record.exists())
