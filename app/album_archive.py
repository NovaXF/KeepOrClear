"""Local S18/S19 inference. No training scripts are executed at runtime."""
from pathlib import Path
import sys
from collections import Counter
import math
import re
import zlib

from PIL import Image, ImageOps
from album import ANNOTATION_TAGS, display_category, model_version

ARCHIVE = {
    'T09 · 人工加权': (18, 'weighted.pt'),
    'T09 · 均等权重': (18, 'equal.pt'),
    'T09 · 类别均衡': (18, 'balanced.pt'),
    'T09 · 温和加权': (18, 'mild.pt'),
    'T10 · 多视图 + OCR': (19, 'head_multi_text.pt'),
    'T10 · 轻量文字融合': (19, 'head_multi_light.pt'),
    'T10 · 多视图': (19, 'head_multi.pt'),
    'T10 · 单视图': (19, 'head_single.pt'),
    'T10 · 修订微调': (19, 'revised.pt'),
}


def archive_files(root):
    archive = root/'训练迭代'
    result = {}
    for title,(index,name) in ARCHIVE.items():
        path = next(archive.glob(f'第{index}轮*/{name}'),None)
        if path and path.is_file():
            result[title] = path
    return result


def load_head(path):
    import torch
    if path.stat().st_size > 64*1024**2:
        raise ValueError('请选择项目训练生成的十三分类 .pt 分类头。')
    try:
        state = torch.load(path, map_location='cpu', weights_only=True)
        size = state['W'].shape[0]
        valid = (size in (768,4608,8731) and state['W'].shape == (size,13)
                 and state['mean'].shape == (size,) and state['bias'].shape == (13,)
                 and len(state['classes']) == 13
                 and set(state['classes']) == set(map(display_category,ANNOTATION_TAGS))
                 and state['scale'] == 10 and ('head' not in state or size == 768)
                 and (size != 8731 or state['idf'].shape == (4096,)))
        for key in ('W','mean','bias') + (('idf',) if size == 8731 else ()):
            valid = valid and state[key].dtype == torch.float32 and torch.isfinite(state[key]).all()
        if valid:
            return state
    except Exception as exc:
        raise ValueError('无法加载此文件，请选用本项目 T09 / T10 的十三分类权重。') from exc
    raise ValueError('分类名称、参数或特征维度不匹配，支持 T09、T10 单图、多视图及标准多视图 + OCR。')


class ArchiveModel:
    def __init__(self, root, path):
        import torch
        from round4_model import Features
        self.state = load_head(path)
        self.labels = self.state['classes']
        self.width = self.state['W'].shape[0]
        self.version = model_version('十三分类 · '+path.name,path)
        self.text_scale = .2 if path.name=='head_multi_light.pt' else .45
        self.features = Features(root)
        if 'head' in self.state:
            self.features.net.vision_model.head.load_state_dict(self.state['head'])
        self.ocr = None
        if self.width == 8731:
            sys.path.append(str(root/'runtime/team-deps'))
            self.ocr = build(root)
        self.torch = torch

    def read(self,path):
        from phone_album import original_metadata
        with Image.open(path) as image:
            info = original_metadata(image)
            image.draft('RGB',(448,448))
            pixels = ImageOps.exif_transpose(image).convert('RGB')
        return info,(pixels,extract(path,self.ocr) if self.ocr else None)

    def encode(self,images,size):
        import numpy as np
        torch = self.torch
        rgb = np.stack([np.asarray(im.resize((size,size),Image.Resampling.BICUBIC)) for im in images])
        pixels = torch.from_numpy(rgb).to(self.features.device).permute(0,3,1,2).float()/127.5-1
        with torch.autocast('cuda',enabled=self.features.device=='cuda',dtype=torch.float16):
            output = self.features.net(pixel_values=pixels,interpolate_pos_encoding=size==336)
        return torch.nn.functional.normalize(output.pooler_output.float()).cpu()

    def predict(self,batch):
        torch = self.torch
        images,ocr = zip(*batch)
        with torch.inference_mode():
            if self.width == 768:
                blocks = [self.encode(images,224)]
            else:
                two = self.features.batch(images)
                bars,crops = [],[]
                for im in images:
                    w,h = im.size
                    side = min(w,h)
                    crops.extend([im.crop((0,0,side,side)),im.crop((w-side,h-side,w,h))])
                    strip = max(1,min(h//2,w//2))
                    panel = Image.new('RGB',(224,224))
                    for i,y in enumerate((0,h-strip)):
                        panel.paste(im.crop((0,y,w,y+strip)).resize((224,112),Image.Resampling.BICUBIC),(0,112*i))
                    bars.append(panel)
                blocks = [two[:,:768], self.encode(images,336)*.55, self.encode(bars,224)*.4,
                          self.encode(crops,224).reshape(len(images),-1)*.45,two[:,768:]*.55]
                if self.ocr:
                    tf = torch.zeros(len(images),4096)
                    for i,row in enumerate(ocr):
                        for k,n in row['tokens'].items():
                            tf[i,k] = n
                    blocks.extend([torch.nn.functional.normalize(tf.log1p()*self.state['idf'])*self.text_scale,
                                   torch.tensor([r['cues'] for r in ocr],dtype=torch.float32)*.7*self.text_scale,
                                   torch.tensor([r['layout'] for r in ocr],dtype=torch.float32)*.3*self.text_scale])
            z = (torch.cat(blocks,1)-self.state['mean'])*self.state['scale']
            return (z@self.state['W']+self.state['bias']).softmax(1)


# Same OCR vocabulary and feature order as the archived S19 training pipeline.
patterns=[
'评论|转发|赞过|点赞|收藏|热评|置顶|回复|共.*条评论','关注|粉丝|博主|作者|发布于|分享|动态|正文|话题|展开全文|相关推荐','微博|小红书|抖音|知乎|哔哩|来自|IP属地|小时前|分钟前|弹幕|举报',
'消息|好友|群聊|撤回|通话|语音|群公告|聊天|已读|未读|发送|微信号|朋友圈','昨天|星期|上午|下午|晚上|周[一二三四五六日]|[0-9]{1,2}[:：][0-9]{2}',
'订单|付款|实付|支付|交易|下单|退款|发货|收货|物流|快递|签收|收款|配送|运费','购买|购物车|到手|优惠|商家|客服|商品|店铺|折扣|淘宝|拼多多|京东|销量|已售|[¥￥]',
'设置|权限|系统|版本|密码|登录|账户|账号|设备|连接|失败|网络|退出|安装|应用|文件|操作|导出|更新',
'单选|多选|判断题|作业|答案|考试|试卷|题目|选择题|课程|课堂|学分|求解|解答|解析|填空|下列|正确的是|第.*章',
'电压|电流|电阻|电路|原理图|芯片|功率|电容|信号|mosfet|二极管|放大器',
'赛季|战绩|组队|玩家|战斗|角色|游戏|击杀|对局|道具|装备|技能|等级|段位|皮肤|任务|奖励|排位',
'二维码|扫一扫|扫码|条形码|识别图中|扫描','阅读|文章|全文|来源|作者|段落|原文|复制|摘录|资料|参考文献|编辑|摘要|目录',
'签字|盖章|证明|合同|姓名|签名|登记|编号|单位|申请表|日期']
def build(root):
    import cv2
    from rapidocr import RapidOCR
    cv2.setNumThreads(1)
    w=root/'runtime/team-base/ocr'
    return RapidOCR(params={'EngineConfig.onnxruntime.intra_op_num_threads':2,'EngineConfig.onnxruntime.inter_op_num_threads':1,'Global.use_cls':False,'Det.limit_type':'max','Det.limit_side_len':960,'Det.model_path':str(w/'PP-OCRv6_det_small.onnx'),'Rec.model_path':str(w/'PP-OCRv6_rec_small.onnx')})
def extract(path,engine):
    import numpy as np
    with Image.open(path) as im:
        im.draft('RGB',(720,960))
        photo=ImageOps.exif_transpose(im).convert('RGB')
    photo.thumbnail((1000,12000))
    n=max(1,min(8,math.ceil(photo.height/max(900,photo.width*2.5))))
    lines=[];loc=[];tokens=Counter()
    for i in range(n):
        tile=photo.crop((0,photo.height*i//n,photo.width,photo.height*(i+1)//n))
        res=engine(np.asarray(tile)[:,:,::-1].copy(),use_cls=False)
        if not res.txts:continue
        for text,box,score in zip(res.txts,res.boxes,res.scores):
            if score<.55:continue
            text=''.join(text.lower().split())
            l,r=box[:,0].min()/tile.width,box[:,0].max()/tile.width
            yy=(i+box[:,1].mean()/tile.height)/n
            lines.append(text)
            loc.append([l,r,yy,len(text),score])
            s=re.sub('[^一-鿿a-z]+',' ',text)
            for part in s.split():
                for size in [1,2]:
                    for j in range(len(part)-size+1):
                        tokens[zlib.crc32(part[j:j+size].encode())%4096]+=1
    full=' '.join(lines)
    cues=[min(3,len(re.findall(p,full)))/3 for p in patterns]
    L,R,Y,N,S=np.array(loc or [[0,0,0,0,0]]).T
    layout=[min(1,len(lines)/40),min(1,len(full)/500),S.mean(),min(1,N.mean()/18),L.std(),R.std(),(R-L).mean(),(N>15).mean(),(N<6).mean(),((L<.25)&(R<.7)).mean(),((L>.3)&(R>.72)).mean(),(Y<.2).mean(),(Y>.8).mean()]
    return dict(cues=cues,layout=layout,tokens=dict(tokens),lines=len(lines),tiles=n)
