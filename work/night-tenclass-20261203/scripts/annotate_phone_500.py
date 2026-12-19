import json
import os
import sys
from collections import Counter
from pathlib import Path

import torch
from PIL import Image, ImageOps

ROOT = Path(os.environ.get('KEEPORCLEAR_PROJECT_ROOT', Path(__file__).resolve().parents[3]))
APP = ROOT / 'app'
BATCH = APP / 'private/ai-pilot-20261202-phone500'
sys.path.insert(0, str(APP))
sys.path.append(str(Path(__file__).with_name('phone-batch-deps')))

from album import ANNOTATION_TAGS, LABELS, annotation_category, read_manifest, save_manifest
from predict_tags import DEFAULT_THRESHOLD, MODEL, PROMPTS, TagScorer
from train import build, transform, views


CATEGORIES = {
    '学习与笔记': ('handwritten lecture notes on a page or blackboard', 'a school exam worksheet or textbook exercise',
                  'a presentation slide for a class lecture', 'a photo of a school assignment'),
    '电子与电路': ('an oscilloscope showing waveforms', 'a printed circuit board with electronic components',
                    'an electronics circuit diagram or schematic', 'electronic laboratory equipment on a workbench'),
    '聊天记录': ('a screenshot of a mobile chat conversation with message bubbles', 'a private WeChat conversation',
                 'a mobile group chat screen with messages from different people'),
    '订单与交易': ('a screenshot of an online shopping product listing', 'a store order receipt or parcel tracking screen',
                   'a transaction history or mobile payment confirmation'),
    '二维码与条形码': ('a large square black and white QR code centered on a screen', 'a large barcode on a white background'),
    '游戏与娱乐': ('a video game gameplay screenshot showing a game world', 'a panel from a manga or comic book',
                   'a still frame from anime or an animated film', 'a video game menu or results screen'),
    '表情包': ('a reaction sticker or emoji cutout on a plain background', 'a reaction meme image used as a chat sticker',
               'a cartoon expression sticker with a simple background'),
    '文字与资讯': ('a mobile news article screenshot with a headline and paragraphs',
                   'a graphic of a quotation over a background', 'a screenshot of a written opinion post on a social network'),
    '应用界面': ('a mobile phone application settings screen with switches and controls',
                 'a screenshot of a system error or dialog box', 'an application dashboard or mobile app menu'),
    '生活与其他': ('an ordinary personal snapshot of daily life', 'a scenic landscape or city street photo',
                   'a posed portrait photo of a person', 'a food or household object photo',
                   'a closeup of a plant or an animal'),
}


class Annotator:
    def __init__(self):
        self.scorer = TagScorer()
        self.device = self.scorer.device
        self.processor = self.scorer.processor
        self.model = self.scorer.model
        descriptions = dict(CATEGORIES)
        descriptions.update(PROMPTS)
        self.slices = {}
        prompts = []
        for key, options in descriptions.items():
            start = len(prompts)
            prompts.extend(f'This is a photo of {value}.' for value in options)
            self.slices[key] = slice(start, len(prompts))
        inputs = self.processor.tokenizer(prompts, padding='max_length', return_tensors='pt').to(self.device)
        with torch.inference_mode():
            self.text = torch.nn.functional.normalize(self.model.get_text_features(**inputs).pooler_output, dim=-1)
        checkpoint = ROOT / 'runtime/team-base/legacy-resnet18.pt'
        if not checkpoint.is_file():
            checkpoint = APP / 'private/ai-pilot-20261202/runs/resnet18/best.pt'
        learned = torch.load(checkpoint, map_location='cpu', weights_only=True)
        assert learned['labels'] == LABELS
        self.legacy = build(learned['model']).to(self.device)
        self.legacy.load_state_dict(learned['state'])
        self.legacy.eval()
        try:
            import zxingcpp
        except ImportError:
            zxingcpp = None
        self.barcodes = zxingcpp

    def read_code_type(self, image):
        if self.barcodes is None:
            return None
        standard = ['QRCode', 'MicroQRCode', 'RMQRCode', 'DataMatrix', 'Aztec', 'PDF417']
        scan = image.copy()
        scan.thumbnail((1100, 1100))
        for match in self.barcodes.read_barcodes(scan, try_rotate=True, try_downscale=True):
            box = match.position
            corners = [box.top_left, box.top_right, box.bottom_left, box.bottom_right]
            width = max(point.x for point in corners) - min(point.x for point in corners)
            height = max(point.y for point in corners) - min(point.y for point in corners)
            # Small incidental codes do not determine a screenshot's main category.
            if width >= scan.width * 0.28 and height >= scan.height * 0.08:
                return '二维码' if any(getattr(self.barcodes.BarcodeFormat, name, None) == match.format for name in standard) else '条形码'
        return None

    @torch.inference_mode()
    def score_batch(self, cases):
        large_views = []
        spans = []
        legacy_inputs = []
        for row, origin in cases:
            with Image.open(row['path']) as source:
                if source.format == 'JPEG':
                    source.draft('RGB', (1200, 1200))
                image = ImageOps.exif_transpose(source).convert('RGB')
            detected_code = self.read_code_type(image)
            start = len(large_views)
            views_mode = 'whole' if origin == 'camera' else 'tiles'
            for view in views(image, views_mode):
                resized = view.copy()
                resized.thumbnail((512, 512))
                large_views.append(resized)
            spans.append((slice(start, len(large_views)), detected_code))
            legacy_inputs.append(transform(large_views[start]))

        parts = []
        for start in range(0, len(large_views), 24):
            inputs = self.processor.image_processor(images=large_views[start:start + 24], return_tensors='pt').to(self.device)
            features = torch.nn.functional.normalize(self.model.get_image_features(**inputs).pooler_output, dim=-1)
            parts.append((features @ self.text.T * self.model.logit_scale.exp() + self.model.logit_bias).cpu())
        scores = torch.cat(parts)
        old_scores = self.legacy(torch.stack(legacy_inputs).to(self.device)).softmax(dim=1).cpu()
        return [(scores[span], old, code) for (span, code), old in zip(spans, old_scores)]

    def classify(self, row, origin, scores, old_scores, code):
        whole = scores[0]
        best = scores.amax(dim=0)
        mixed = 0.70 * whole + 0.30 * best
        legacy_class_scores = Counter()
        for category, value in zip(LABELS, old_scores.tolist()):
            legacy_class_scores[annotation_category(category)] += value
        main_scores = {}
        for name in CATEGORIES:
            logit = float(mixed[self.slices[name]].max())
            corroboration = legacy_class_scores[name] * (1.25 if origin == 'screenshots' else 0.65)
            main_scores[name] = logit + corroboration
        if origin == 'camera':
            main_scores['生活与其他'] += 1.10
        ranking = sorted(main_scores, key=main_scores.get, reverse=True)
        label = ranking[0] if code is None else '二维码与条形码'
        tag_scores = {tag: round(float(best[self.slices[tag]].max().sigmoid()), 6)
                      for tag in ANNOTATION_TAGS[label] if tag in PROMPTS}
        if code is not None:
            tag_scores[code] = 0.99
        ordered_tags = dict(sorted(tag_scores.items(), key=lambda item: item[1], reverse=True))
        tags = [tag for tag, score in ordered_tags.items() if score >= DEFAULT_THRESHOLD]
        margin = main_scores[ranking[0]] - main_scores[ranking[1]]
        disputed = code is None and (margin < .65 or float(mixed[self.slices[label]].max().sigmoid()) < .012)
        note = '本机模型 AI 初标，需人工复核。'
        if code is not None:
            note += '检测到画面主体为可读码。'
        elif disputed:
            note += f'候选主类：{ranking[0]} / {ranking[1]}。'
        old_index = int(old_scores.argmax())
        row.update(label=label, tags='；'.join(tags), disputed='是' if disputed else '', label_source='ai_visual_local',
                   label_review='pending', label_note=note, prediction=LABELS[old_index], score=f'{old_scores[old_index]:.6f}')
        if ordered_tags:
            row['tag_prediction'] = json.dumps({'model': MODEL, 'category': label, 'threshold': DEFAULT_THRESHOLD,
                                                'scores': ordered_tags}, ensure_ascii=False)


def run_annotation(root, input_name='manifest.csv', output_name='annotated.csv'):
    target = root / output_name
    if target.exists():
        raise FileExistsError(target.name)
    raw = read_manifest(root / input_name)
    where = {entry['sha256']: ('camera' if '/DCIM/Camera/' in entry['remote_path'] else 'screenshots')
             for entry in json.loads((root / 'source-private.json').read_text(encoding='utf-8'))}
    if len(raw) != 500:
        raise RuntimeError('批次尚未收齐 500 张本地副本。')
    assert all(Path(row['path']).is_file() and row['sha256'] in where for row in raw)
    pending = root / 'annotation-progress.csv'
    rows = read_manifest(pending) if pending.is_file() else raw
    assert [row['sha256'] for row in rows] == [row['sha256'] for row in raw]
    todo = [row for row in rows if not row['label']]
    if todo:
        annotator = Annotator()
        print(f'Local annotation, {len(todo)} images remaining, barcode detector={annotator.barcodes is not None}', flush=True)
        for start in range(0, len(todo), 8):
            chunk = todo[start:start + 8]
            cases = [(row, where[row['sha256']]) for row in chunk]
            for case, results in zip(cases, annotator.score_batch(cases)):
                annotator.classify(*case, *results)
            if start % 40 == 32 or start + 8 >= len(todo):
                save_manifest(pending, rows)
                print(f'Annotated {sum(bool(row["label"]) for row in rows)}/500 locally', flush=True)
    assert len(rows) == sum(row['label'] in CATEGORIES and row['label_review']=='pending' for row in rows) == 500
    save_manifest(target, rows)
    print(json.dumps({'total': len(rows), 'main_classes': dict(Counter(row['label'] for row in rows)),
                      'tagged': sum(bool(row['tags']) for row in rows),
                      'disputed': sum(bool(row['disputed']) for row in rows)}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    run_annotation(BATCH)
