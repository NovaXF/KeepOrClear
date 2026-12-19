"""Freeze dataset membership and prepare blinded visual audit sheets."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import random
import sys

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(os.environ.get('KEEPORCLEAR_PROJECT_ROOT', Path(__file__).resolve().parents[3]))
APP = ROOT/'app'
RUN = ROOT/'work/night-tenclass-20261203'
sys.path.insert(0, str(APP))
from album import read_manifest


def write(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)


def bitmap(bits):
    return int(''.join('1' if bit else '0' for bit in bits), 2)


def signatures(sample):
    row = sample['row']
    try:
        with Image.open(row['path']) as photo:
            photo.draft('RGB', (448,448))
            grayscale = ImageOps.exif_transpose(photo).convert('L')
            small = list(grayscale.resize((9,9), Image.Resampling.LANCZOS).get_flattened_data())
        horizontal = bitmap(small[y*9+x] > small[y*9+x+1] for y in range(8) for x in range(8))
        vertical = bitmap(small[y*9+x] > small[(y+1)*9+x] for y in range(8) for x in range(8))
        if horizontal.bit_count() < 5 or vertical.bit_count() < 5:
            return None
        return horizontal, vertical, grayscale.width / grayscale.height
    except (OSError, ValueError, SyntaxError):
        return None


def freeze():
    sources, unique = [], {}
    for group in range(3):
        batches = [path for path in ROOT.glob(f'训练集{group}*') if (path/'manifest.csv').is_file()]
        if len(batches)!=1:
            raise ValueError(f'训练集{group}清单数量为 {len(batches)}')
        manifest = batches[0]/'manifest.csv'
        raw = read_manifest(manifest)
        with manifest.open('rb') as stream:
            version = hashlib.file_digest(stream,'sha256').hexdigest()
        sources.append({'path':str(manifest), 'version':version, 'count':len(raw)})
        for row in raw:
            if not row['sha256'] or row['error'] or not Path(row['path']).is_file():
                continue
            day = (row['taken_at'] or row['modified_at'])[:10]
            item = unique.setdefault(row['sha256'], {'row':row, 'from':[], 'flags':[]})
            if row['label_review']=='confirmed':
                item['row']=row
            item['from'].append(group)
            if group==2:
                item['flags'].append('test' if day>='2026-04-01' else 'val')
            elif group==1 or (day and day<'2026-03-02'):
                item['flags'].append('train')
            else:
                item['flags'].append('reserve')
    samples = list(unique.values())
    parents=list(range(len(samples)))

    def representative(index):
        while parents[index]!=index:
            parents[index]=parents[parents[index]]
            index=parents[index]
        return index

    with ThreadPoolExecutor(max_workers=7) as pool:
        hashes=list(pool.map(signatures, samples))
    for i, current in enumerate(hashes):
        if current is None:
            continue
        dx, dy, ratio=current
        for j in range(i):
            earlier=hashes[j]
            if earlier is not None and abs(ratio-earlier[2])<0.045 and (dx^earlier[0]).bit_count()<=4 and (dy^earlier[1]).bit_count()<=4:
                parents[representative(i)]=representative(j)
    rules=('reserve','train','val','test')
    group_flags={}
    for i,sample in enumerate(samples):
        group=representative(i)
        sample['group']=group
        sample['eligible_eval']=bool(set(sample['flags'])&{'val','test'})
        value=max(rules.index(flag) for flag in sample['flags'])
        group_flags[group]=max(group_flags.get(group,0),value)
    for i,sample in enumerate(samples):
        sample['id']=i
        sample['split']=rules[group_flags[sample['group']]]
        sample['eligible_eval']=sample['split'] in sample['flags'] and sample['split'] in {'val','test'}
    counts=Counter(item['split'] for item in samples)
    print('Split counts',dict(counts),'dedup groups',len(group_flags),flush=True)
    return sources,samples


def audit_panels(samples):
    chosen={}
    glyph=ImageFont.truetype('C:/Windows/Fonts/consola.ttf',19)
    for split,size in [('val',72),('test',108)]:
        rng=random.Random('keeporclear-audit-v1-'+split)
        eligible=[item for item in samples if item['split']==split and item['eligible_eval']]
        rng.shuffle(eligible)
        seen=set(); audit=[]
        for item in eligible:
            if item['group'] not in seen:
                audit.append(item['id']);seen.add(item['group'])
            if len(audit)==size:
                break
        chosen[split]=audit
        for start in range(0,len(audit),12):
            panel=Image.new('RGB',(1440,1140),'#e8eaf0'); draw=ImageDraw.Draw(panel)
            for slot,index in enumerate(audit[start:start+12]):
                left,top=360*(slot%4),380*(slot//4)
                with Image.open(samples[index]['row']['path']) as original:
                    original.draft('RGB',(620,620))
                    image=ImageOps.exif_transpose(original).convert('RGB')
                    if image.height > image.width*3.5:
                        image=image.crop((0,0,image.width,min(image.height,round(image.width*2.8))))
                    image.thumbnail((344,348))
                panel.paste(image,(left+(360-image.width)//2,top+27))
                draw.text((left+8,top+3),str(index),fill='#182236',font=glyph)
            panel.save(RUN/'audit'/f'{split}-{start//12+1:02d}.jpg',quality=88)
    write(RUN/'audit_plan.json',chosen)


if __name__=='__main__':
    RUN.mkdir(exist_ok=True)
    (RUN/'audit').mkdir(exist_ok=True)
    sources,samples=freeze()
    write(RUN/'frozen.json', {'sources':sources,'samples':samples})
    audit_panels(samples)
    print('Blinded audit sheets prepared.',flush=True)
