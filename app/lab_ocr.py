"""Original T10 OCR tokenization and layout preprocessing."""
from pathlib import Path
from collections import Counter
import sys
root=Path(__file__).resolve().parent.parent
from PIL import Image,ImageOps
import os,time,re,zlib,math
sys.path.append(str(root/'runtime/team-deps'))
import numpy as np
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
def build():
    import cv2
    from rapidocr import RapidOCR
    cv2.setNumThreads(1)
    w=root/'runtime/team-base/ocr'
    return RapidOCR(params={'EngineConfig.onnxruntime.intra_op_num_threads':2,'EngineConfig.onnxruntime.inter_op_num_threads':1,'Global.use_cls':False,'Det.limit_type':'max','Det.limit_side_len':960,'Det.model_path':str(w/'PP-OCRv6_det_small.onnx'),'Rec.model_path':str(w/'PP-OCRv6_rec_small.onnx')})
def extract(path,engine):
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
