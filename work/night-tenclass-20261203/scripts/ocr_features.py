"""Compute local OCR layout evidence. No transcribed text is persisted."""
import json
from pathlib import Path
import re
import sys

from PIL import Image, ImageOps

from prepare import ROOT, RUN, write
sys.path.append(str(Path(__file__).with_name('ocr-deps')))

PATTERNS = {
    '学习与笔记': r'单选题|多选题|判断题|提交答案|下一题|上一题|选择题|课堂练习|随堂练习|参考答案|单项选择|考试时间|题目解析|课件|此题|学测|小作业',
    '聊天记录': r'群聊|聊天记录|发消息|发送消息|群公告|群昵称|语音通话|视频通话|消息免打扰|聊天背景|添加好友|撤回了一条消息|新消息',
    '订单与交易': r'购物车|立即购买|确认收货|实付款|订单详情|申请售后|去结算|去付款|交易成功|物流信息|发货时间|实付金额|退款进度|支付成功|商家发货|成交时间|商品评价|商品参数|签收成功|淘宝',
    '应用界面': r'使用时间|屏幕时间|设备使用限制|关于手机|隐私设置|账号设置|应用管理|版本号|系统设置|账户设置|拒绝权限|权限管理|连接失败|发生错误|重新加载|返回首页|系统更新',
    '文字与资讯': r'最新回复|微博正文|评论区|全部评论|正文|展开全文|发布于|热搜|长文|写于|文章内容|话题|关注作者|观点',
    '游戏与娱乐': r'三角洲行动|无畏契约|原神|崩坏|明日方舟|和平精英|王者荣耀|最终幻想|赛季战绩|全景战场|组队大厅|玩家等级|大红物资|赛季段位|游戏模式',
    '电子与电路': r'示波器|电路原理图|万用表|电路板|阻抗匹配|MOSFET|PWM调试|晶体管|稳压电路|电路设计|电机驱动|信号发生器',
    '二维码与条形码': r'扫一扫|扫码登录|扫描二维码|扫码加入|请使用微信扫码|二维码即将失效',
}


def prefix_evidence(photo, texts, boxes):
    import numpy as np

    counts={key:len(set(re.findall(pattern,' '.join(texts),re.IGNORECASE))) for key,pattern in PATTERNS.items()}
    dense=sum(len(text.replace(' ',''))>=15 for text in texts)
    side_left=side_right=0
    if boxes is not None:
        for text,box in zip(texts,boxes):
            if 2<=len(text)<=22:
                left=float(min(point[0] for point in box))/photo.width
                right=float(max(point[0] for point in box))/photo.width
                if left<.26 and right<.72: side_left += 1
                if right>.67 and left>.27: side_right += 1
    bands=np.asarray(photo.resize((120,216)))
    red,green,blue=(bands[:,:,i].astype(np.int16) for i in range(3))
    green_chat=(green-red>18)&(green-blue>35)&(red>100)&(red<219)&(green>175)
    cropped=green_chat[15:180,60:111]
    green_rows=int((cropped.mean(axis=1)>.09).sum())
    chat_rows=int(sum(cropped[i:i+5].mean()>.055 for i in range(0,len(cropped)-5,5)))
    return {'counts':counts,'dense':dense,'left':side_left,'right':side_right,
            'green':green_rows,'green_blocks':chat_rows}


def build_ocr():
    import cv2
    from rapidocr import RapidOCR

    cv2.setNumThreads(1)
    params = {'EngineConfig.onnxruntime.intra_op_num_threads':4,
              'EngineConfig.onnxruntime.inter_op_num_threads':1,'Global.use_cls':False,
              'Det.limit_type':'max','Det.limit_side_len':960}
    weights = ROOT/'runtime/team-base/ocr'
    if weights.is_dir():
        params.update({'Det.model_path':str(weights/'PP-OCRv6_det_small.onnx'),
                       'Rec.model_path':str(weights/'PP-OCRv6_rec_small.onnx')})
    return RapidOCR(params=params)


def recognize(path, engine):
    import numpy as np

    with Image.open(path) as source:
        photo=ImageOps.exif_transpose(source).convert('RGB')
    if photo.height>photo.width*3.1:
        photo=photo.crop((0,0,photo.width,round(photo.width*3)))
    photo.thumbnail((1000,1800))
    result=engine(np.asarray(photo)[:,:,::-1].copy(),use_cls=False)
    return prefix_evidence(photo,result.txts or (),result.boxes)


if __name__=='__main__':
    engine=build_ocr()
    out=RUN/'ocr.json'
    prior=json.loads(out.read_text(encoding='utf8')) if out.is_file() else {}
    samples=json.loads((RUN/'frozen.json').read_text(encoding='utf8'))['samples']
    samples=sorted(samples,key=lambda s:{'val':0,'train':1,'test':2,'reserve':3}[s['split']])
    tasks=[item for item in samples if '/Camera' not in item['row']['source_album'] and str(item['id']) not in prior]
    print('Local OCR tasks',len(tasks),flush=True)
    for n,sample in enumerate(tasks,1):
        try:
            prior[str(sample['id'])]=recognize(sample['row']['path'],engine)
        except (OSError,ValueError,SyntaxError,RuntimeError) as exc:
            if n==1:
                print(f'OCR initialization or first image error: {type(exc).__name__}: {exc}',flush=True)
            prior[str(sample['id'])]={}
        if n%80==0 or n==len(tasks):
            write(out,prior)
            print('OCR saved',n,len(tasks),flush=True)
    (RUN/'ocr.ready').touch()
