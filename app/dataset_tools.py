"""Data readiness checks and explicitly selected persistent training samples."""
import hashlib
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from PIL import Image, ImageOps
from album import unusable_for_training
from album import LABELS, FIELDS, read_manifest, save_manifest

def is_disputed(row):
    return row.get('disputed','').strip().lower() not in {'','0','false','否'}

def audit(rows, check_files=True,pilot=False):
    errors=[]; warnings=[]; counts=Counter(); groups=defaultdict(list)
    hashes=defaultdict(list); ids=Counter(); splits=Counter(); synthetic=0
    for row in rows:
        name=row.get('id',''); ids[name]+=1
        label=row.get('label','')
        if row.get('error'):warnings.append(f'{name}：记录为读取失败')
        if check_files and not Path(row.get('path','')).is_file():errors.append(f'{name}：本机图片不存在')
        if label and label not in LABELS:errors.append(f'{name}：未知标签 {label}')
        if '合成' in row.get('tags','') or 'SYNTHETIC' in row.get('tags','').upper():synthetic+=1
        if row.get('split') not in {'','train','val','test'}:errors.append(f'{name}：非法数据划分')
        if row.get('sha256'):hashes[row['sha256']].append(row)
        eligible=not unusable_for_training(row) and label in LABELS and not row.get('error') and not is_disputed(row)
        if eligible:
            counts[label]+=1
            if not row.get('group') or not row.get('sha256'):errors.append(f'{name}：可训练样本缺少分组或哈希')
            else:groups[row['group']].append(row)
        elif row.get('split'):errors.append(f'{name}：未标注、争议或错误样本进入了数据划分')
        if row.get('split'):splits[row['split']]+=1
    for name,count in ids.items():
        if not name or count>1:errors.append(f'匿名ID为空或重复：{name}')
    for key,items in groups.items():
        if len({r['label'] for r in items})>1:errors.append(f'近似组 {key[:12]} 的标签冲突')
        if len({r['split'] for r in items if r['split']})>1:errors.append(f'近似组 {key[:12]} 跨训练/验证/测试集')
    for key,items in hashes.items():
        if len({r.get('group','') for r in items})>1:errors.append(f'完全重复图 {key[:12]} 分组不一致')
        if len({r.get('split','') for r in items if r.get('split')})>1:errors.append(f'完全重复图 {key[:12]} 跨集合')
    class_groups={label:len({r['group'] for rs in groups.values() for r in rs if r['label']==label}) for label in LABELS}
    for label in LABELS:
        if class_groups[label]<3:
            (warnings if pilot else errors).append(f'{label}：仅 {class_groups[label]} 个独立组，无法三路划分')
    for part in ['train','val','test']:
        if not pilot and splits[part] and {r['label'] for r in rows if r.get('split')==part}!=set(LABELS):errors.append(f'{part}未覆盖全部类别')
    pending=sum(r.get('label_source','').startswith('ai') and r.get('label_review')!='confirmed' for r in rows)
    if pending:warnings.append(f'{pending} 条AI初标未经人工复核，只能用于明确标记的流程试跑；不能当独立人工真值。')
    if synthetic:warnings.append(f'包含 {synthetic} 条已标记的合成演示图片，不可当作课程真实数据')
    warnings.append('3组/类只是程序运行门槛，不代表足够训练；近似图仍需人工统一组ID。')
    return {'total':len(rows),'label_counts':dict(counts),'class_groups':class_groups,'splits':dict(splits),'synthetic':synthetic,'ai_pending':pending,'errors':list(dict.fromkeys(errors)),'warnings':warnings}

def format_audit(report):
    lines=[f"共 {report['total']} 张；合成标记 {report['synthetic']} 张",'','类别：可用标注 / 独立组']
    lines += [f"{label}：{report['label_counts'].get(label,0)} / {report['class_groups'][label]}" for label in LABELS]
    lines+=['',f"划分：{report['splits']}",'','需要处理：']+(report['errors'] or ['未发现结构性问题'])
    lines+=['','提醒：']+report['warnings']
    return '\n'.join(lines)

def collect_sample(cached_file, destination, device, remote_path):
    """Copy ONE user-selected image to stable storage, with private provenance."""
    destination=Path(destination).resolve();destination.mkdir(parents=True,exist_ok=True)
    source=Path(cached_file)
    with source.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
    with Image.open(source) as im:
        im.load();fmt=im.format
        oriented=ImageOps.exif_transpose(im);width,height=oriented.size
    suffix={ 'JPEG':'.jpg','PNG':'.png','WEBP':'.webp','BMP':'.bmp','TIFF':'.tif'}.get(fmt,'.image')
    images=destination/'images';images.mkdir(exist_ok=True)
    output=images/(digest+suffix)
    manifest=destination/'manifest.csv'; rows=read_manifest(manifest) if manifest.exists() else []
    if not output.exists():
        temp=output.with_suffix('.partial')
        try:
            shutil.copyfile(source,temp)
            with temp.open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:raise RuntimeError('样本复制校验失败')
            temp.replace(output)
        finally:temp.unlink(missing_ok=True)
    else:
        with output.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:raise RuntimeError('已有样本内容与文件名哈希不符')
    if not any(r['sha256']==digest for r in rows):
        for existing in rows:existing['split']=''
        row=dict.fromkeys(FIELDS,'');row.update(id='img_'+digest[:20],path=str(output),bytes=output.stat().st_size,sha256=digest,width=width,height=height,group=digest,status='未决定')
        rows.append(row);save_manifest(manifest,rows)
    provenance=destination/'source-private.json'
    items=json.loads(provenance.read_text(encoding='utf-8')) if provenance.exists() else []
    record={'sha256':digest,'device':device,'remote_path':remote_path}
    if record not in items:
        items.append(record)
        temp=provenance.with_suffix('.tmp');temp.write_text(json.dumps(items,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(provenance)
    return manifest

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('manifest');a=p.parse_args()
    print(format_audit(audit(read_manifest(a.manifest))))
