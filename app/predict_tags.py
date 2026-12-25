"""Generate review suggestions locally using an independent score per tag."""
import argparse
import json
from pathlib import Path

import torch
from PIL import Image, ImageOps

from album import ANNOTATION_TAGS, annotation_category, model_version, read_manifest, save_manifest
from train import transform, views


MODEL = 'google/siglip-base-patch16-224'
REVISION = '7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed'
RUNTIME = Path(__file__).resolve().parent.parent / 'runtime'
DEFAULT_THRESHOLD = 0.10
IMAGENET_THRESHOLD = 0.35

# Text that relies on knowing the meaning or intent of a screenshot stays manual.
PROMPTS = {
    '草稿字条': ('a short handwritten message on a scrap of paper', 'rough calculations and doodles on loose scratch paper'),
    '学习资料': ('a classroom lecture slide explaining a concept', 'a printed lecture handout', 'a printed textbook page explaining a course topic', 'a lecture slide explaining an electronic circuit', 'a page of handwritten or digital study notes', 'a classroom blackboard with formulas and diagrams'),
    '习题': ('a school worksheet or exam question', 'a screenshot of an online quiz or multiple choice question', 'a worked example with a problem statement and solution'),
    '表格': ('a spreadsheet with rows and columns', 'a registration questionnaire or form'),
    '通知与说明': ('an official notice or announcement', 'a document listing competition rules, task requirements or acceptance criteria',),
    '个人记录': ('a mobile notes app showing a personal memo or reminder', 'a personality test result with type description and scores', 'a personal grade report or course lookup result',),
    '电路硬件': ('a printed circuit board with chips or electronic components',),
    '技术图纸': ('an electrical schematic diagram', 'a mechanical engineering dimension drawing'),
    '代码': ('a code editor displaying programming source code',),
    '仪器设备': ('an oscilloscope screen', 'electronic laboratory test equipment'),
    '知识资讯': ('an encyclopedia entry, a news report or informational article',),
    '观点段子': ('a short opinion or written joke',),
    '私聊': ('a private two-person chat conversation screenshot',),
    '群聊': ('a group chat screenshot with multiple participants',),
    '商品信息': ('a product on sale with prices and details', 'a product review or shopping cart'),
    '交易记录': ('a purchase receipt or payment confirmation','an order, refund or parcel tracking screen'),
    '二维码': ('a black and white square QR code',),
    '条形码': ('a one-dimensional barcode made of vertical lines',),
    '游戏': ('a video game gameplay screenshot', 'a video game interface'),
    '漫画': ('a comic book panel with speech bubbles', 'a black and white manga page'),
    '动画': ('an animated scene with subtitles centered near the bottom, no comic panels',),
    '电影电视剧': ('a live action movie or television drama scene',),
    '综艺访谈': ('a television talk show or interview',),
    '其他视频': ('a video player with footage of real people',),
    '通知消息': ('a friend request or group membership application notification',),
    '文章': ('a long article or essay with paragraphs',),
    '插画': ('a single standalone character illustration or fan art without comic panels',),
    '游戏与娱乐': ('a social media post about games, anime, celebrities or entertainment',),
    '知识经验': ('a public post sharing practical tips, a tutorial or personal experience',),
    '日常生活': ('a personal social media post with everyday photos',),
    '热点时事': ('a social media trending topics list',),
    '评论': ('a social media comment thread with replies and avatars',),
    '系统设置': ('a mobile app settings screen with controls and switches',),
    '异常报错': ('an application error dialog or error message screenshot',),
    '操作教程': ('a step-by-step tutorial with app interface screenshots',),
    '风景和环境': ('a scenic outdoor landscape', 'a city street with buildings', 'the exterior of an ordinary building, storefront or entrance'),
    '美食': ('a plate of prepared food', 'a meal or dessert'),
    '人像': ('a portrait or posed photo of a person', 'a person posing for a travel photo'),
    '动物': ('an animal, pet, bird, or wild animal',),
    '植物': ('a closeup of a plant, flower, or foliage',),
    '物品': ('a closeup of an everyday object as the main subject',),
    '活动与现场': ('a stage performance or live concert', 'a photo of a movie theater screen', 'a school sports day with a crowd at a stadium', 'a live public event with spectators', 'students working together in a busy lab', 'classmates attending a lesson', 'a social gathering with friends'),
    '桌面与空间': ('a wide view of a computer desk setup and its surroundings',
                  'a student dormitory room with desks and furniture',
                  'a wide view of a laboratory workbench with equipment and computers',
                  'an office or study room interior with tables and chairs'),
    '运动': ('people playing a sport or doing physical exercise',),
}


class TagScorer:
    model_name = MODEL
    supported = PROMPTS.keys()

    def __init__(self, model_dir=None):
        try:
            from transformers import AutoProcessor, SiglipModel
        except ImportError as exc:
            raise RuntimeError('缺少 Transformers，请在项目 Python 环境安装 requirements.txt。') from exc
        self.device = 'cuda' if torch.cuda.is_available() else 'cpu'
        local = Path(model_dir) if model_dir else RUNTIME / 'siglip-base-patch16-224'
        source = str(local) if model_dir or local.is_dir() else MODEL
        options = {'local_files_only': True} if source != MODEL else {
            'revision': REVISION, 'cache_dir': RUNTIME / 'tag-model-cache', 'token': False,
        }
        print(f'标签模型：{MODEL}，设备：{self.device}', flush=True)
        self.processor = AutoProcessor.from_pretrained(source, use_fast=False, **options)
        self.model = SiglipModel.from_pretrained(source, use_safetensors=True, **options).to(self.device).eval()
        weights = local / 'model.safetensors'
        self.model_version = (model_version(MODEL, weights) if source != MODEL and weights.is_file()
                              else f'{MODEL} · revision:{REVISION}' if source == MODEL
                              else 'SigLIP · 本地版本未记录')

    @torch.inference_mode()
    def score(self, image_views, tags):
        texts = [f'This is a photo of {prompt}.' for tag in tags for prompt in PROMPTS[tag]]
        inputs = self.processor(text=texts, images=list(image_views), padding='max_length',
                                return_tensors='pt').to(self.device)
        probabilities = self.model(**inputs).logits_per_image.sigmoid().amax(dim=0).cpu().tolist()
        scores = {}
        offset = 0
        for tag in tags:
            count = len(PROMPTS[tag])
            scores[tag] = max(probabilities[offset:offset + count])
            offset += count
        return dict(sorted(scores.items(), key=lambda item: item[1], reverse=True))


class ImageNetTagScorer:
    """Suggest only tags with a direct counterpart in the cached ImageNet model."""
    model_name = 'torchvision/resnet18-imagenet1k-v1'

    def __init__(self):
        from torchvision.models import ResNet18_Weights, resnet18

        weights = ResNet18_Weights.IMAGENET1K_V1
        path = RUNTIME / 'torch-cache' / 'hub' / 'checkpoints' / Path(weights.url).name
        if not path.is_file():
            raise RuntimeError('缺少项目现有 ResNet18 预训练权重，请先准备权重或使用 SigLIP。')
        names = weights.meta['categories']
        indexes = {name: index for index, name in enumerate(names)}
        animal_count = indexes['abacus']  # The first 398 ImageNet classes are animals.
        self.classes = {
            '动物': tuple(range(animal_count)),
            '风景和环境': tuple(indexes[name] for name in ('alp', 'cliff', 'geyser', 'lakeside', 'promontory',
                                                     'sandbar', 'seashore', 'valley', 'volcano')),
            '美食': tuple(indexes[name] for name in ('ice cream', 'bagel', 'pretzel', 'carbonara', 'pizza',
                                                     'meat loaf', 'potpie', 'burrito', 'guacamole',
                                                     'mashed potato', 'hotdog', 'cheeseburger', 'French loaf')),
            '植物': tuple(indexes[name] for name in ('rapeseed', 'daisy', "yellow lady's slipper")),
            '运动': tuple(indexes[name] for name in ('ballplayer', 'basketball', 'volleyball', 'soccer ball',
                                                     'ski', 'tennis ball', 'rugby ball', 'balance beam')),
            '仪器设备': (indexes['oscilloscope'],),
        }
        self.supported = self.classes.keys()
        self.device = 'cuda' if torch.cuda.is_available() else 'cpu'
        self.model = resnet18(weights=None)
        self.model.load_state_dict(torch.load(path, map_location='cpu', weights_only=True))
        self.model_version = model_version(self.model_name, path)
        self.model.to(self.device).eval()
        print(f'标签模型：{self.model_name}，设备：{self.device}，覆盖：'+ '、'.join(self.supported), flush=True)

    @torch.inference_mode()
    def score(self, image_views, tags):
        batch = torch.stack([transform(image) for image in image_views]).to(self.device)
        probabilities = self.model(batch).softmax(dim=1)
        scores = {tag: float(probabilities[:, self.classes[tag]].sum(dim=1).max()) for tag in tags}
        return dict(sorted(scores.items(), key=lambda item: item[1], reverse=True))


def predict_tag_rows(rows, scorer, threshold, mode):
    successful = failures = suggestions = 0
    for index, row in enumerate(rows, 1):
        row['tag_prediction'] = ''
        category = annotation_category(row['label'] or row['prediction'])
        tags = [tag for tag in ANNOTATION_TAGS.get(category, ()) if tag in scorer.supported]
        if row['error'] or not tags:
            continue
        try:
            with Image.open(row['path']) as source:
                image = ImageOps.exif_transpose(source).convert('RGB')
        except (OSError, ValueError, Image.DecompressionBombError):
            failures += 1
            continue
        scores = scorer.score(views(image, mode), tags)
        row['tag_prediction'] = json.dumps({'model': scorer.model_name, 'model_version': scorer.model_version, 'category': category,
                                            'threshold': threshold, 'scores': scores}, ensure_ascii=False)
        successful += 1
        suggestions += any(value >= threshold for value in scores.values())
        if index % 10 == 0:
            print(f'已检查 {index}/{len(rows)} 张，完成标签预测 {successful} 张。', flush=True)
    return successful, suggestions, failures


def main():
    parser = argparse.ArgumentParser(description='使用本地视觉模型为已分类图片建议多个标签')
    parser.add_argument('manifest', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--model-dir', type=Path)
    parser.add_argument('--engine', choices=['auto', 'siglip', 'imagenet'], default='auto')
    parser.add_argument('--threshold', type=float)
    parser.add_argument('--views', choices=['whole', 'tiles'], default='tiles')
    args = parser.parse_args()
    if args.threshold is not None and not 0 < args.threshold < 1:
        parser.error('阈值必须大于 0 且小于 1')
    if args.output.exists():
        parser.error('输出清单已存在，请使用新文件名')
    rows = read_manifest(args.manifest)
    if not any(ANNOTATION_TAGS.get(annotation_category(row['label'] or row['prediction'])) for row in rows):
        parser.error('请先为图片填写主分类，或运行现有分类模型')
    local = args.model_dir or RUNTIME / 'siglip-base-patch16-224'
    use_siglip = args.engine == 'siglip' or (args.engine == 'auto' and (local / 'model.safetensors').is_file())
    scorer = TagScorer(args.model_dir) if use_siglip else ImageNetTagScorer()
    threshold = args.threshold if args.threshold is not None else (DEFAULT_THRESHOLD if use_siglip else IMAGENET_THRESHOLD)
    successful, suggestions, failures = predict_tag_rows(rows, scorer, threshold, args.views)
    if not successful:
        parser.error(f'没有可评分的图片，请检查图片路径和当前模型的标签范围（读取失败 {failures} 张）')
    save_manifest(args.output, rows)
    print(f'已评分 {successful} 张，有候选标签 {suggestions} 张，读取失败 {failures} 张。', flush=True)


if __name__ == '__main__':
    main()
