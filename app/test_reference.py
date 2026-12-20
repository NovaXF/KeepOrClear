import os, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
from PIL import Image
import album, lab_engine as e, lab_dataset, lab_batch, lab_reference, lab_store

class ReferenceTests(unittest.TestCase):
    def test_network_manifest_rejected_before_read(self):
        source = '//host/share/labels.csv'
        with patch.object(lab_reference, 'sha') as digest:
            with self.assertRaises(ValueError):
                lab_reference.import_source(source)
            digest.assert_not_called()
        with tempfile.TemporaryDirectory() as tmp:
            request = Path(tmp)/'request.json'
            e.write(request, dict(create_reference=True, sources=[dict(path=source)]))
            with patch.object(lab_dataset, 'read_manifest') as read:
                with self.assertRaises(ValueError):
                    lab_dataset.prepare(request, Path(tmp)/'ref')
                read.assert_not_called()

    def test_optional_reference(self):
        import torch
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            private=root/'private/lab'
            rows=[]
            for i in range(12):
                path=root/f'{i}.png'
                Image.effect_noise((96,96),70).save(path)
                row=dict.fromkeys(album.FIELDS,'')
                row.update(id=str(i),path=str(path),sha256=e.sha(path),
                           label=e.NAMES[i%2],label_review='confirmed')
                rows.append(row)
            src=root/'labels.csv'
            album.save_manifest(src,rows)
            request=root/'request.json'
            plan=root/'private/training-plans/a'
            job=dict(name='default',sources=[dict(path=str(src),sha256=e.sha(src),indices=list(range(12)))],ratios=[60,20,20])
            e.write(request,job)
            lab_dataset.prepare(request,plan)
            self.assertEqual(sum(e.read(plan/'计划.json')['split_counts'].values()),12)
            self.assertFalse(lab_reference.catalog(private))
            ref=private/'references/test'
            e.write(request,dict(create_reference=True,name='example',sources=[dict(path=str(src),sha256=e.sha(src),indices=[0,1,1])]))
            lab_dataset.prepare(request,ref)
            self.assertEqual(list(lab_reference.catalog(private).values()),[ref])
            self.assertEqual(len(lab_batch.dataset(dict(plan=str(ref)))),2)
            e.write(request,dict(job,exclude_reference=str(ref)))
            clean=plan.with_name('b')
            lab_dataset.prepare(request,clean)
            self.assertEqual(e.read(clean/'计划.json')['excluded_counts']['benchmark_overlap'],2)
            e.torch=lab_batch.torch=torch
            train=private/'train/20261220-121200'
            out=private/'batches/20261220-121201'
            with patch.object(e,'features',e.features if os.getenv('KOC_REAL_TEST') else lambda rs:torch.zeros(len(rs),768)):
                e.run(dict(mode='train',plan=str(plan),author='test',weights=[],out=str(train),steps=2,lr=.01))
                run=e.read(train/'run.json')
                lab_store.validate(run,True)
                model=next(train.glob('*.pt'))
                lab_batch.run(dict(plan=str(ref),author='test',weights=[dict(key=e.sha(model),path=str(model))],out=str(out),reference=None))
            result=e.read(out/'000.json')
            lab_store.validate(result,False)
            self.assertEqual(result['dataset_kind'],'自定义对照集')
            self.assertEqual(sum(result['known_overlap'].values()),2)
            (ref/'removed').touch()
            self.assertFalse(lab_reference.catalog(private))
            with self.assertRaises(ValueError):lab_dataset.prepare(request,plan.with_name('c'))
            self.assertTrue(src.exists())
