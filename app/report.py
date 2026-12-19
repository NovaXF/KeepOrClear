"""Export real run logs to shareable figures; no private paths in report."""
import argparse
import csv
import html
import json
import os
from pathlib import Path
os.environ.setdefault('MPLCONFIGDIR',str(Path(__file__).parent/'private/matplotlib'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

def create_report(history_path, evaluation_path, output, synthetic=False):
    history=json.loads(Path(history_path).read_text(encoding='utf-8'))
    result=json.loads(Path(evaluation_path).read_text(encoding='utf-8'))
    if not history:raise ValueError('训练日志为空')
    out=Path(output)
    if out.exists():raise ValueError('报告目录已存在，请使用新目录')
    out.mkdir(parents=True)
    plt.rcParams['font.sans-serif']=['Microsoft YaHei','SimHei','DejaVu Sans']
    plt.rcParams['axes.unicode_minus']=False
    pilot=result.get('pilot',False)
    prefix='合成数据流程测试 · 非课程实验' if synthetic else 'AI初标流程试跑 · 非独立人工真值评价' if pilot else '实验日志导出'
    epochs=[r['epoch'] for r in history]
    fig,axes=plt.subplots(1,2,figsize=(11,4),layout='constrained')
    axes[0].plot(epochs,[r['train_loss'] for r in history],marker='o',label='训练损失')
    if all('loss' in r['val'] for r in history):axes[0].plot(epochs,[r['val']['loss'] for r in history],marker='o',label='验证损失')
    axes[0].set(xlabel='Epoch',ylabel='交叉熵');axes[0].legend()
    for key,title in [('accuracy','验证初标一致率' if pilot else '验证准确率'),('macro_f1','验证宏平均F1')]:axes[1].plot(epochs,[r['val'][key] for r in history],marker='o',label=title)
    axes[1].set(xlabel='Epoch',ylim=(0,1));axes[1].legend();fig.suptitle(prefix)
    fig.savefig(out/'curves.png',dpi=160);plt.close(fig)
    matrix=result['confusion_matrix'];labels=result['labels']
    fig,ax=plt.subplots(figsize=(10,8),layout='constrained')
    image=ax.imshow(matrix,cmap='Blues');fig.colorbar(image,ax=ax)
    ax.set(xticks=range(len(labels)),yticks=range(len(labels)),xticklabels=labels,yticklabels=labels,xlabel='预测类别',ylabel='真实类别',title=prefix+' · 混淆矩阵')
    plt.setp(ax.get_xticklabels(),rotation=35,ha='right')
    for i,row in enumerate(matrix):
        for j,value in enumerate(row):ax.text(j,i,str(value),ha='center',va='center')
    fig.savefig(out/'confusion.png',dpi=160);plt.close(fig)
    with (out/'metrics.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['label','precision','recall','f1','support']);writer.writeheader()
        writer.writerows({'label':label,**values} for label,values in result['per_class'].items())
    cases=[r for r in result.get('cases',[]) if not r['correct']]
    with (out/'failures.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['id','truth','prediction','score','correct']);writer.writeheader();writer.writerows(cases)
    table=''.join('<tr>'+''.join(f'<td>{html.escape(str(v))}</td>' for v in [label,*(round(values[k],4) for k in ['precision','recall','f1']),values['support']])+'</tr>' for label,values in result['per_class'].items())
    document=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{prefix}</title><style>body{{font:16px system-ui;max-width:1100px;margin:40px auto;padding:20px;background:#f7f9fc;color:#172434}}img{{max-width:100%}}td,th{{padding:10px;border-bottom:1px solid #ddd}}.notice{{background:#fff0cb;padding:16px}}</style><h1>{prefix}</h1><p class="notice">图表只反映所提供日志；请核对数据来源及划分。小样本或合成流程结果不能代表实际分类效果。</p><p>评价集合：{html.escape(str(result.get('subset','未记录')))}；视图：{html.escape(str(result.get('views','未记录')))}。准确率 {result['accuracy']:.4f}；宏平均F1 {result['macro_f1']:.4f}。</p><img src="curves.png" alt="训练与验证曲线"><img src="confusion.png" alt="混淆矩阵"><table><tr><th>类别</th><th>Precision</th><th>Recall</th><th>F1</th><th>样本数</th></tr>{table}</table><p>错误案例 {len(cases)} 条，见 failures.csv（仅匿名ID，不含图片和私人路径）。本页不会自动嵌入私人原图。</p></html>'''
    if pilot:
        document=document.replace('准确率 ', '与AI初标的一致率 ')
        document=document.replace('图表只反映所提供日志；','当前标签未经人工复核，结果仅用于验证流程，不是独立分类效果；图表只反映所提供日志；')
    (out/'index.html').write_text(document,encoding='utf-8')
    return out

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('history');p.add_argument('evaluation');p.add_argument('output');p.add_argument('--synthetic',action='store_true');a=p.parse_args()
    print(create_report(a.history,a.evaluation,a.output,a.synthetic))
