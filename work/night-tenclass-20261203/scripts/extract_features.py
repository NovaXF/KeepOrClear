"""Cache local SigLIP and ImageNet representations for an auditable experiment."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

from PIL import Image, ImageOps
import torch
from torch import nn
from torchvision.models import resnet18

from prepare import APP, ROOT, RUN
from annotate_phone_500 import Annotator, CATEGORIES, PROMPTS
from train import transform


EXTRA = {
    '聊天记录': ('a Chinese messenger conversation with left and right speech bubbles', 'a messaging app group conversation'),
    '文字与资讯': ('a social media post with an article written in Chinese', 'the main text of a forum post with comments'),
    '应用界面': ('a phone software interface listing settings or installed apps', 'a mobile login or permission dialog'),
    '表情包': ('a cutout cartoon reaction sticker sent as a standalone image', 'a single meme face with a caption on a blank background'),
    '二维码与条形码': ('a large QR scan code as the main subject of the image',),
    '生活与其他': ('a snapshot of a friend, an everyday object, a trip, or a meal',),
}


class Encoder(Annotator):
    def __init__(self):
        super().__init__()
        self.slices={}
        descriptions={key:items+EXTRA.get(key,()) for key,items in CATEGORIES.items()} | PROMPTS
        prompts=[]
        for key, examples in descriptions.items():
            start=len(prompts)
            prompts.extend(f'This is a photo of {value}.' for value in examples)
            self.slices[key] = (start,len(prompts))
        with torch.inference_mode():
            batch=self.processor.tokenizer(prompts,padding='max_length',return_tensors='pt').to(self.device)
            self.text=torch.nn.functional.normalize(self.model.get_text_features(**batch).pooler_output,dim=-1)
        weights=ROOT/'runtime/torch-cache/hub/checkpoints/resnet18-f37072fd.pth'
        self.imagenet=resnet18(weights=None)
        self.imagenet.load_state_dict(torch.load(weights,map_location='cpu',weights_only=True))
        self.imagenet.fc=nn.Identity()
        self.imagenet.eval().to(self.device)

    def decode(self,sample):
        path=sample['row']['path']
        try:
            with Image.open(path) as raw:
                raw.draft('RGB',(980,980))
                im=ImageOps.exif_transpose(raw).convert('RGB')
            phone_view=im.height>im.width*1.85 and '/Camera' not in sample['row']['source_album']
            barcode=self.read_code_type(im)
            views=[im]
            if phone_view:
                span=min(im.width*2, im.height)
                if span<im.height*.92:
                    views.extend((im.crop((0,0,im.width,span)),im.crop((0,im.height-span,im.width,im.height))))
            for image in views:
                image.thumbnail((392,512))
            return views, barcode, True
        except (OSError,ValueError,SyntaxError):
            return [Image.new('RGB',(224,224))],None,False

    @torch.inference_mode()
    def encode(self,samples,pool):
        flat=[]; ranges=[]; barcodes=[]; valid=[]
        for views, barcode, ok in pool.map(self.decode,samples):
            ranges.append(slice(len(flat),len(flat)+len(views)))
            flat.extend(views);barcodes.append(barcode or ''); valid.append(ok)
        outputs=[]
        for start in range(0,len(flat),36):
            pixels=self.processor.image_processor(images=flat[start:start+36],return_tensors='pt').to(self.device)
            outputs.append(torch.nn.functional.normalize(self.model.get_image_features(**pixels).pooler_output,dim=-1))
        embeds=torch.cat(outputs)
        sig_scores=(embeds@self.text.T*self.model.logit_scale.exp()+self.model.logit_bias).cpu()
        legacy_batch=torch.stack([transform(flat[span.start]) for span in ranges]).to(self.device)
        legacy=self.legacy(legacy_batch).softmax(1).cpu()
        imagenet=torch.nn.functional.normalize(self.imagenet(legacy_batch),dim=-1).cpu()
        sig_whole=embeds[[span.start for span in ranges]].cpu()
        sig_average=torch.stack([torch.nn.functional.normalize(embeds[span].mean(dim=0),dim=0).cpu() for span in ranges])
        return {'sig_whole':sig_whole,'sig_average':sig_average,'imagenet':imagenet,'legacy':legacy,
                'text_whole':sig_scores[[span.start for span in ranges]],
                'text_peak':torch.stack([sig_scores[span].max(0).values for span in ranges]),
                'barcodes':barcodes,'valid':valid}


if __name__=='__main__':
    frozen=json.loads((RUN/'frozen.json').read_text(encoding='utf8'))
    samples=frozen['samples'];encoder=Encoder()
    chunks=RUN/'feature-chunks';chunks.mkdir(exist_ok=True)
    (RUN/'prompts.json').write_text(json.dumps(encoder.slices,ensure_ascii=False),encoding='utf8')
    print('Encoding',len(samples),'photos; GPU',encoder.device,flush=True)
    with ThreadPoolExecutor(max_workers=7) as pool:
        for start in range(0,len(samples),24):
            target=chunks/f'{start:05d}.pt'
            if target.is_file():
                continue
            record=encoder.encode(samples[start:start+24],pool)
            temp=target.with_suffix('.tmp'); torch.save(record,temp);temp.replace(target)
            if start%96==72 or start+24>=len(samples):
                print('Features',min(start+24,len(samples)),'/',len(samples),flush=True)
    (RUN/'features.ready').touch()
