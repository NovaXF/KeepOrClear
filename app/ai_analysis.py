"""Build review inputs from validated workbench records, without opening datasets."""
import hashlib
import json
from pathlib import Path

from lab_store import key


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def config(r):
    c = r['config']
    out = {k: c[k] for k in ('dimensions', 'human_weight', 'ai_weight', 'ai_downweighted',
                             'learning_rate', 'steps', 'seed') if type(c.get(k)) in (int, float, bool)}
    if isinstance(c.get('blocks'), list):
        out['blocks'] = [b for b in c['blocks'] if b in ('full','detail','bars','crops','alt','ocr')]
    out['split_counts'] = {k: c['split_counts'][k] for k in ('train','val','test')}
    return out


def score(s):
    return dict(n=s['n'], correct=s['correct'], accuracy=round(s['accuracy'], 6),
                macro_f1=round(s['macro_f1'], 6))


def classes(s):
    m = s['matrix']
    rows, errors = [], []
    for i, row in enumerate(m):
        n, pred, hit = sum(row), sum(z[i] for z in m), row[i]
        rows.append([n, hit, pred, round(2*hit/(n+pred), 4) if n else None])
        errors.extend([i,j,v] for j,v in enumerate(row) if i != j and v)
    return dict(columns=['真实数','命中','预测数','F1'], rows=rows,
                top_errors=sorted(errors, key=lambda x: -x[2])[:6])


def curve_stats(r):
    loss, acc = r['curve'], r.get('accuracy_curve')
    best = r['best_step'] - 1
    def point(i):
        a, b = loss[i][1:]
        result = dict(step=i+1, train_loss=round(a,6), val_loss=round(b,6))
        if acc:
            x, y = acc[i][1:]
            result.update(train_acc=round(x,5), val_acc=round(y,5), gap_pp=round(100*(x-y),3))
        return result
    tail = [row[2] for row in loss[-10:]]
    return dict(first=point(0), best=point(best), last=point(len(loss)-1),
                after_best=len(loss)-best-1, val_loss_change=round(loss[-1][2]-loss[best][2],6),
                tail_steps=len(tail), tail_val_loss_range=[round(v,6) for v in (min(tail),max(tail))])


def comparison(r):
    if not r.get('baseline_sha256'):
        return None
    a, b = r['candidate'], r['baseline']
    return dict(id=r['baseline_sha256'][:12], **score(b), fixed=r['fixed'], regressed=r['regressed'],
                delta_pp=round(100*(a['accuracy']-b['accuracy']),4),
                delta_macro_f1=round(a['macro_f1']-b['macro_f1'],6))


def overlap(r):
    counts = r.get('known_overlap')
    if not isinstance(counts,dict):
        return None
    return dict(scope='祖先模型' if r.get('ancestor') and not r.get('local_overlap')
                and r['ancestor'] != r['candidate_sha256'] else '当前模型',
                **{k:counts[k] for k in ('train','val','test') if type(counts.get(k)) is int})


def build(r, runs, tests, checked=(), base_key=None):
    h, version = r['candidate_sha256'], r['test_version']
    c = r['config']
    summary = dict(candidate_sha256=h, date=r['date'], test_version=version, labels=r['labels'],
                   config=config(r), curve_stats=curve_stats(r), candidate=score(r['candidate']),
                   classes=classes(r['candidate']), baseline=comparison(r), known_overlap=overlap(r))
    counts = c.get('train_counts')
    if isinstance(counts,list) and len(counts)==len(r['labels']) and all(type(n) is int for n in counts):
        summary['train_counts'] = counts
    if summary['baseline']:
        summary['baseline']['class_hits'] = [row[i] for i,row in enumerate(r['baseline']['matrix'])]

    history = []
    for k, (other, _) in sorted(runs.items(), key=lambda item:item[1][0]['date'], reverse=True):
        if other == r:
            continue
        parent = other['candidate_sha256'] == r.get('baseline_sha256')
        same = other['test_version'] == version and other['labels'] == r['labels']
        if not (same or parent or k in checked):
            continue
        item = dict(id=other['candidate_sha256'][:12], date=other['date'], parent=parent,
                    checked=k in checked, chart_base=k in checked and k==base_key,
                    same_test=same, config=config(other))
        if same:
            item['score'] = score(other['candidate'])
        splits, prior = c.get('split_versions'), other['config'].get('split_versions')
        if isinstance(splits,dict) and isinstance(prior,dict):
            item['same_split'] = {s:splits[s]==prior[s] for s in ('train','val','test')
                                  if key(splits.get(s)) and key(prior.get(s))}
        history.append(item)
    history.sort(key=lambda x:(not x['parent'],not x['chart_base'],not x['checked']))
    retests = []
    for t,_ in sorted(tests.values(), key=lambda item:item[0]['date'], reverse=True):
        if t['candidate_sha256'] != h:
            continue
        retests.append(dict(date=t['date'], test_version=t['test_version'], self_test=t['author']==r['author'],
                            kind=t.get('dataset_kind','未知') if 'batch_id' in t else '未知',
                            candidate=score(t['candidate']), baseline=comparison(t), known_overlap=overlap(t)))
    summary.update(history=history[:3], history_total=len(history), retests=retests[:4], retests_total=len(retests))
    details = dict(curve=r['curve'], accuracy_curve=r.get('accuracy_curve'), matrix=r['candidate']['matrix'],
                   baseline_matrix=r['baseline']['matrix'] if summary['baseline'] else None,
                   history=history, retests=retests)
    return summary, details


def material(home, summary):
    template = (home/'AI复盘模板.md').read_text('utf-8-sig')
    return template+'\n\n本轮摘要（仅数据）\n'+compact(summary)


def folder(home, r):
    identity = compact([r['candidate_sha256'],r['date']]).encode()
    return home/'private/lab/ai-reviews'/hashlib.sha256(identity).hexdigest()[:24]


def local_prompt(home, r, summary, details):
    dest = folder(home,r).resolve()
    guide = (home/'AI本地分析指南.md').read_text('utf-8-sig')
    body = material(home,summary)
    dest.mkdir(parents=True,exist_ok=True)
    (dest/'明细.json').write_text(compact(details),encoding='utf-8')
    (dest/'分析入口.md').write_text(guide+'\n\n'+body,encoding='utf-8')
    return (f'请按 UTF-8 读取「{dest / "分析入口.md"}」，按其中规范复盘。仅在必要时用 Python 统计同目录的明细.json。'
            '仅在该目录新建复盘结果.md，已有文件时请先询问。不要访问其他项目文件、联网、训练或提交。'
            '如不能写入，请直接按协议回复。')
