"""Read-only historical comparisons. Never register these as trainable weights."""
from lab_engine import read
from lab_store import review,check
from ui_layout import INK,ACCENT,BG
GRAY='#53647B'
GREEN='#087961'
RED='#b34435'

def examples(home,archive):
    data={}
    for tag in sorted(archive,reverse=True):
        if not tag.startswith('T') or not tag[1:].isdigit() or int(tag[1:])<9:continue
        folder=home/'lab-examples'
        try:
            r=read(folder/(tag+'.json'))
            check(r['id']==tag and r['candidate_sha256'] in archive[tag]['weights'])
            check(len(r['labels'])==13 and len(r['curve'])>1 and isinstance(r['test_version'],str) and isinstance(r['ai']['test_version'],str))
            for group in (r,r['ai']):
                for side in ('candidate','baseline'):
                    s=group[side];m=s['matrix']
                    check(len(m)==13 and all(len(row)==13 for row in m))
                    check(s['correct']==sum(a[i] for i,a in enumerate(m)) and sum(map(sum,m))==s['n'])
            r['note']=review((folder/(tag+'.md')).read_text('utf-8-sig'),r)
            data[tag]=r
        except (OSError,ValueError,KeyError,TypeError):continue
    return data

def prompt_body(r):
    cfg=r['config']
    counts=cfg['split_counts']
    lines=[r['id']+'   '+cfg['method'],cfg['reason'],
           f"训练 {counts['train']} 张   验证 {counts['val']} 张   测试集 {counts['test']} 张" ,
           f"学习率 {cfg['learning_rate']}    最佳步 {r['best_step']} / {cfg['steps']}    对照 {r['comparison']}"]
    for title,g in [('人工',r),('AI 匹配',r['ai'])]:
        a,b=g['baseline'],g['candidate']
        lines.append(f"{title}    {a['correct']} → {b['correct']} / {b['n']}     宏 F1  {a['macro_f1']:.4f} → {b['macro_f1']:.4f}")
    for k,t in [('changes','主要改动'),('evidence','结果依据'),('risks','风险与局限'),('actions','下一步建议')]:
        lines.extend(['\n'+t,*r['note'][k]])
    return '\n'.join(lines)

def summary(r,ai,label,rect):
    g=r['ai'] if ai else r
    a,b=g['baseline'],g['candidate']
    delta=b['correct']-a['correct']
    label(8,19,r['comparison']+'  →  '+r['id']+'    '+r['config']['method'],INK,True)
    counts=r['config']['split_counts']
    label(8,48,'同批 '+str(b['n'])+(' 张 AI 参考图' if ai else ' 张人工确认图')+f"   训练 {counts['train']} 张  /  验证 {counts['val']} 张",GRAY)
    cards=[('AI 匹配率' if ai else '人工准确率',f"{a['accuracy']:.2%} → {b['accuracy']:.2%}",delta),
           ('宏 F1',f"{a['macro_f1']:.4f} → {b['macro_f1']:.4f}",b['macro_f1']-a['macro_f1']),
           (f"命中 {a['correct']} → {b['correct']} / {b['n']}",f"改对 {g['fixed']} 张   改错 {g['regressed']} 张",delta)]
    for j,(t,v,d) in enumerate(cards):
        x=8+j*233;rect(x,72,222,68,BG);label(x+12,90,t,GRAY);label(x+12,119,v,GREEN if d>0 else RED if d<0 else INK,True)
    label(8,166,'哪些类别变了？',INK,True)
    label(185,166,'左侧为退步，右侧为提升。条形长度按净变化张数绘制。',GRAY)
    changes=[]
    for i,name in enumerate(r['labels']):
        old=a['matrix'][i][i];new=b['matrix'][i][i]
        if old!=new:changes.append((new-old,name,old,new,sum(b['matrix'][i])))
    limit=max([abs(t[0]) for t in changes]+[1]);y=199
    for d,name,old,new,n in sorted(changes):
        label(8,y,name);label(141,y,f'{old} → {new} / {n}')
        rect(453,y-15,1,30,'#ADB8C9')
        w=155*abs(d)/limit;color=RED if d<0 else GREEN
        rect(453-w if d<0 else 454,y-6,w,12,color)
        label(648,y,f'{d:+} 张',color,True)
        y+=30
    label(8,y+7,'下一步建议',ACCENT,True)
    label(8,y+28,r['note']['actions'][0],INK,anchor='nw',width=675)
