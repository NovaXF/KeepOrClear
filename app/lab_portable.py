"""Portable image packages and provenance-preserving local operations."""
import csv,io,json,re,sys,zipfile,os,tempfile,shutil
from pathlib import Path
from collections import Counter
from PIL import Image
from album import check_photo_path,FIELDS,read_manifest,save_manifest,annotation_category
from lab_engine import read,sha,write
from lab_reference import ROLES,create

FORMAT='keeporclear.images.v1'
LIMIT=128*1024**2
META=('label','tags','disputed','label_source','label_review','label_note','annotated_at','group','split','status')

def remember(row,member,batch):
    history=json.loads(row.get('origin_records') or '[]')
    if not isinstance(history,list) or not all(isinstance(x,dict) and isinstance(x.get('member'),str) for x in history):
        raise ValueError('来源记录格式错误')
    if not history:
        history=[dict(member=row.get('source_member') or member or '未知',batch=batch,
                      **{k:row.get(k,'') for k in META})]
    row['source_member']='、'.join(dict.fromkeys(h['member'] for h in history))
    row['origin_records']=json.dumps(history,ensure_ascii=False,separators=(',',':'))
    return history

def checked_name(value):
    if not isinstance(value,str) or not value.strip() or len(value)>80 or not value.isprintable():
        raise ValueError('名称或来源成员无效')
    return value.strip()

def load_items(job):
    for val in job['items']:
        path=Path(val)
        meta=read(path/'计划.json')
        snap=path/'本轮数据划分.csv'
        if (path/'removed').exists() or sha(snap)!=meta['snapshot_sha256']:
            raise ValueError('来源已变化，请重新选择')
        for r in read_manifest(snap):
            member=job['member'] if not meta.get('origin','').startswith('CSV') else '未知'
            remember(r,member,meta.get('name') or job['name'])
            yield r,meta.get('name') or job['name']

def package(job):
    target=Path(job['target'])
    if target.suffix.lower()!='.zip' or target.exists():raise ValueError('请选用未占用的 ZIP 文件名')
    buf=io.StringIO(newline='')
    writer=csv.DictWriter(buf,fieldnames=[*FIELDS,'dataset_name','collection_name'])
    writer.writeheader()
    images={}
    counts=Counter()
    for row,name in load_items(job):
        h=row['sha256']
        src=Path(row['path'])
        if not re.fullmatch('[0-9a-f]{64}',h) or sha(src)!=h:raise ValueError('原图已变化，已停止导出')
        if h not in images:
            with Image.open(src) as im:
                ext={'JPEG':'jpg','PNG':'png','WEBP':'webp','GIF':'gif','BMP':'bmp','TIFF':'tif','HEIF':'heic','AVIF':'avif'}.get(im.format,'img')
                im.verify()
            images[h]=(src,'images/'+h+'.'+ext)
        row.update(path=images[h][1],dataset_name=name,collection_name=job['name'] if job['group'] else '')
        writer.writerow(row)
        counts[row['split']]+=1
    if not images or not set(counts)<=set(ROLES):raise ValueError('数据集为空或用途不正确')
    manifest=buf.getvalue().encode('utf-8-sig')
    if len(manifest)>LIMIT:raise ValueError('清单过大，请分批导出')
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        temp=Path(tmp)/'package.zip'
        with zipfile.ZipFile(temp,'x',allowZip64=True) as z:
            z.writestr('dataset.json',json.dumps(dict(format=FORMAT,name=job['name'],member=job['member'],
                    group=job['group'],counts=counts),ensure_ascii=False))
            z.writestr('manifest.csv',manifest,compress_type=zipfile.ZIP_DEFLATED)
            for i,(h,(src,key)) in enumerate(images.items(),1):
                import hashlib
                digest=hashlib.sha256()
                with src.open('rb') as f,z.open(key,'w',force_zip64=True) as dest:
                    while chunk:=f.read(1024*1024):
                        digest.update(chunk)
                        dest.write(chunk)
                if digest.hexdigest()!=h:raise ValueError('打包时原图发生变化')
                if i%50==0:print('已处理',i,'/',len(images),flush=True)
        if os.name=='nt':temp.rename(target)
        else:os.link(temp,target)
    return dict(count=len(images))

def header(z):
    entries=z.infolist()
    keys={x.filename for x in entries}
    if len(entries)!=len(keys) or len(keys)>100002 or not {'dataset.json','manifest.csv'}<=keys:
        raise ValueError('请使用本软件导出的 ZIP 数据包')
    if z.getinfo('dataset.json').file_size>65536 or z.getinfo('manifest.csv').file_size>LIMIT:
        raise ValueError('清单超出大小限制')
    for x in entries:
        if x.filename in ('dataset.json','manifest.csv'):continue
        if not re.fullmatch(r'images/[a-f0-9]{64}\.(jpg|png|webp|gif|bmp|tif|heic|avif|img)',x.filename) or x.file_size>512*1024**2:
            raise ValueError('存在异常图片路径或过大的文件')
    info=json.loads(z.read('dataset.json'))
    if not isinstance(info,dict) or info.get('format')!=FORMAT or type(info.get('group'))!=bool:raise ValueError('不支持的数据包格式')
    for key in ('name','member'):checked_name(info.get(key))
    counts=info.get('counts')
    if not isinstance(counts,dict) or not counts or not set(counts)<=set(ROLES) or not all(type(n)==int and 0<n<=100000 for n in counts.values()):
        raise ValueError('数据包用途或张数异常')
    if len(counts)>1 and not info['group']:raise ValueError('组合信息缺失')
    return info

def inspect_zip(path):
    check_photo_path(str(path))
    with zipfile.ZipFile(path) as z:return header(z)

def unpack(job,stage):
    parts={}
    names={}
    check_photo_path(str(job['source']))
    with zipfile.ZipFile(job['source']) as z:
        info=header(z)
        if info!=job['preview']:raise ValueError('数据包已变化，请重新选择')
        if sum(e.file_size for e in z.infolist())>shutil.disk_usage(stage.parent).free-128*1024**2:
            raise ValueError('可用空间不足')
        used=set()
        allowed=set(z.namelist())
        with z.open('manifest.csv') as f:
            reader=csv.DictReader(io.TextIOWrapper(f,encoding='utf-8-sig',newline=''))
            for record in reader:
                row={k:record.get(k) or '' for k in FIELDS}
                r=row['split']
                key=row['path']
                h=row['sha256']
                if r not in info['counts'] or not re.fullmatch('[0-9a-f]{64}',h) or not key.startswith('images/'+h+'.') or key not in allowed:
                    raise ValueError('清单中的原图引用无效')
                name=checked_name(record['dataset_name'])
                if names.setdefault(r,name)!=name:raise ValueError('同一用途包含多个子集名称')
                if len(name)>24:name=name[:24]
                part=parts.setdefault(r,[])
                if len(part)>=info['counts'][r]:raise ValueError('清单张数不匹配')
                dest=(stage/r if info['group'] else stage)/'images'/Path(key).name
                dest.parent.mkdir(exist_ok=True,parents=True)
                if dest.exists():raise ValueError('同一子集含重复原图')
                with z.open(key) as src,dest.open('xb') as out:shutil.copyfileobj(src,out,1024*1024)
                if sha(dest)!=h:raise ValueError('图片内容与清单不一致')
                with Image.open(dest) as im:
                    row.update(width=str(im.width),height=str(im.height),bytes=str(dest.stat().st_size))
                    im.verify()
                used.add(key)
                row['path']=str(dest.resolve())
                remember(row,info['member'],name)
                part.append(row)
        if len(used)+2!=len(z.infolist()) or {k:len(v) for k,v in parts.items()}!=info['counts']:
            raise ValueError('图片或清单不完整')
    for r,rows in parts.items():
        target=stage/r if info['group'] else stage
        create(target,names[r][:24] if info['group'] else job['name'],rows,r,'ZIP 导入',existing=True)
    if info['group']:write(stage/'collection.json',dict(name=job['name'],origin='ZIP 导入'))
    return dict(count=sum(map(len,parts.values())),member=info['member'])

def combine(job,stage):
    unique={}
    conflicts=set()
    members=set()
    total=0
    for row,_ in load_items(job):
        total+=1
        h=row['sha256']
        if sha(row['path'])!=h:raise ValueError('原图内容已变化，请核对来源')
        if job['action']=='merge' and row['split']!=job['role']:raise ValueError('只能合并同一用途')
        members.update(x['member'] for x in json.loads(row['origin_records']))
        if h not in unique:
            unique[h]=row
            continue
        first=unique[h]
        history=json.loads(first['origin_records'])
        for entry in json.loads(row['origin_records']):
            if entry not in history:history.append(entry)
        first['origin_records']=json.dumps(history,ensure_ascii=False,separators=(',',':'))
        remember(first,'','')
        if annotation_category(first['label'])!=annotation_category(row['label']):
            conflicts.add(h)
            first['disputed']='是'
    rows=list(unique.values())
    draft=bool(conflicts) or job['action']=='edit'
    if draft:
        stage.mkdir()
        save_manifest(stage/'manifest.csv',rows)
    else:create(stage,job['name'],rows,job['role'],'合并')
    return dict(count=len(rows),duplicates=total-len(rows),conflicts=len(conflicts),draft=draft,members=sorted(members))

def overlap(private,hashes):
    hits=set()
    for record in (private/'train').glob('*/local.json'):
        try:
            path=read(record)['plan']
            check_photo_path(path)
            folder=Path(path).resolve()
            if folder.parent!=(private.parent/'training-plans').resolve():continue
            snap=folder/'本轮数据划分.csv'
            if sha(snap)!=read(folder/'计划.json')['snapshot_sha256']:continue
            hits.update(r['sha256'] for r in read_manifest(snap) if r['split'] in ('train','val'))
        except (KeyError,ValueError,OSError,TypeError):continue
    return len(hits.intersection(hashes))

def run(job):
    if job['action']=='export':return package(job)
    private=Path(job['private'])
    stage=private/'staging'
    stage.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=stage) as tmp:
        folder=Path(tmp)/'data'
        result=unpack(job,folder) if job['action']=='import' else combine(job,folder)
        root=private/('annotation-batches' if result.get('draft') else 'references')
        root.mkdir(exist_ok=True,parents=True)
        dest=root/job['uid']
        if result.get('draft'):
            write(folder/'batch.json',dict(name=job['name']))
        folder.rename(dest)
        if job['action']=='import' and job.get('edit'):
            paths=[dest/k for k in ROLES if (dest/k/'计划.json').exists()] if job['preview']['group'] else [dest]
            draft=Path(tmp)/'draft'
            report=combine(dict(action='edit',items=paths,member=job['preview']['member'],name=job['name']),draft)
            write(draft/'batch.json',dict(name=job['name']))
            batch=private/'annotation-batches'/job['uid']
            batch.parent.mkdir(parents=True,exist_ok=True)
            draft.rename(batch)
            result.update(batch=str(batch),conflicts=report['conflicts'])
        if job['action']=='merge' and job['role']=='test':
            rows=read_manifest(dest/('manifest.csv' if result.get('draft') else '本轮数据划分.csv'))
            result['overlap']=overlap(private,{r['sha256'] for r in rows})
        result['path']=str(dest)
        return result

if __name__=='__main__':
    request=Path(sys.argv[1])
    write(request.with_suffix('.result.json'),run(read(request)))
