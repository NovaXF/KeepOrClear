from pathlib import Path
import re
from datetime import date

def records(folder,code):
    items={}
    for path in folder.glob(code+'*.md'):
        if not re.fullmatch(code+r'\d+',path.stem):continue
        parts=path.read_text('utf-8-sig').splitlines()
        title=parts[0].removeprefix('# '+path.stem+' · ')
        if title==parts[0] or not title:raise ValueError(path)
        stamp,ref=parts[2].split(' · ')
        date.fromisoformat(stamp)
        if not parts[4].strip() or '|' in parts[4]+title:raise ValueError(path)
        items[path.stem]=(title,stamp,ref,parts[4])
    keys=sorted(items,key=lambda code:int(code[1:]),reverse=True)
    if len(set(int(k[1:]) for k in keys))!=len(keys):raise ValueError('编号重复')
    return {k:items[k] for k in keys}

def refresh(archive):
    train=records(archive/'模型训练','T')
    plans=records(archive/'方案变更','S')
    for key,(_,_,ref,_) in train.items():
        if ref not in plans or key not in plans[ref][2].split('、'):raise ValueError(key+' 缺少关联方案')
    for key,(_,_,refs,_) in plans.items():
        if refs=='未训练':continue
        for ref in refs.split('、'):
            if ref not in train or train[ref][2]!=key:raise ValueError(key+' 缺少关联训练')
    for title,items,other,tip in [
        ('模型训练',train,'方案变更','按实际训练实验计数。T01–T03 为十分类，三次测试集不同。T04–T08 为十二分类，360 张测试图片以 AI 初标为主，仅作回归比较。'),
        ('方案变更',plans,'模型训练','包括训练方法、分类、标签、数据复核、推理与产品变化。数量为当时的归档记录。标注时请查 [现行分类](../现行分类.md)。')]:
        lines=['# '+title+'记录','',f'[返回总览](../迭代总览.md) · [切换到{other}](../{other}/索引.md) · [报告要求](../报告要求.md)','',tip,'',f'共 {len(items)} 轮，最新在前。点击标题查看完整记录。','','| 编号 | 日期 | 内容 | 结果 | 关联 |','|---|---|---|---|---|']
        for key,(name,stamp,refs,summary) in items.items():
            cross='、'.join(f'[{r}](../{other}/{r}.md)' if r!='未训练' else '未训练' for r in refs.split('、'))
            lines.append(f'| {key} | {stamp} | [{name}]({key}.md) | {summary} | {cross} |')
        (archive/title/'索引.md').write_text('\n'.join(lines)+'\n','utf8')
    import album
    lines=['# 现行分类与标签','',f'[方案记录](方案变更/索引.md) · 生成时最新方案为 {next(iter(plans))}。按标注端显示名称列出。','','通用标签可跨类别多选，包括'+'、'.join(album.COMMON_TAGS)+'。「模糊误拍」会排除出主分类训练。','','| 主分类 | 分类标签 | 标注边界 |','|---|---|---|']
    for k,tags in album.ANNOTATION_TAGS.items():
        lines.append(f"| {album.display_category(k)} | {'、'.join(tags) or '无预设标签'} | {album.CATEGORY_NOTES[k]} |")
    (archive/'现行分类.md').write_text('\n'.join(lines)+'\n','utf8')
    print(f'训练 {len(train)} 轮，方案 {len(plans)} 轮，主分类 {len(album.ANNOTATION_TAGS)} 个。')

if __name__=='__main__':
    refresh(Path(__file__).resolve().parents[1]/'训练迭代')
