from ui_polish import WHITE,INK,ACCENT,LINE,TINT,BG,GREEN,RED,MUTED as GRAY
from lab_engine import NAMES
from lab_store import latest
from lab_batch import ARCH
class Charts:
    def render_detail(self,choice,rows,selected,label,rect,end):
        c=self.graph
        mode={3:3,4:5,5:1,6:4,7:0}[choice]
        rows=sorted(rows,key=lambda r:r['date'])
        self.models={r['candidate_sha256']:r for r in rows}
        if mode==0:
            data={k:r for k,r in latest(self.tests).items() if k[0] in self.models}
            label(10,18,'成员 / 测试集 / 对照',GRAY)
            if not data:label(10,74,'暂无复测记录',ACCENT)
            cols=list(dict.fromkeys(k[1:] for k in data))
            for j,(a,v,b) in enumerate(cols):label(232+j*164,68,a[:10]+'\n'+v[:8]+' / '+(b or '无对照')[:8],INK,True,'center')
            for i,h in enumerate(dict.fromkeys(k[0] for k in data)):
                y=123+i*70
                owner=self.models.get(h,{}).get('author','')
                label(8,y,ARCH.get(h,h[:10])+'\n'+owner[:10])
                for j,col in enumerate(cols):
                    x=232+j*164;r=data.get((h,*col))
                    if not r:label(x,y,'未测',GRAY,False,'center');continue
                    s=r['candidate'];d=100*(s['accuracy']-r['baseline']['accuracy']) if col[2] else 0
                    rect(x-80,y-31,158,62,'#def4ec' if d>0 else '#fff0e9' if d<0 else BG)
                    t=('* ' if owner==col[0] else '')+f"{s['accuracy']:.1%} · {s['n']} 张\nF1 {s['macro_f1']:.3f}  "+(f'{d:+.1f}pp' if col[2] else '—')
                    label(x,y,t,GREEN if d>0 else RED if d<0 else INK,False,'center')
            return end()
        if mode==3:
            r=next((r for r in rows if selected and r['candidate_sha256']==selected['candidate_sha256']),rows[-1])
            label(10,16,'真实类别 ↓   预测类别 →    '+r.get('id',r['candidate_sha256'][:10])+'',GRAY)
            for i,a in enumerate(r['candidate']['matrix']):
                label(8,80+i*34,f'{i+1}  '+r.get('labels',NAMES)[i]);label(168+i*42,48,str(i+1),INK,True,'center')
                for j,v in enumerate(a):
                    ratio=v/max(1,sum(a));x=148+j*42;y=64+i*34
                    rect(x,y,40,32,('#127863' if i==j else '#c05b36') if ratio>.5 else ('#cdeee3' if i==j else '#ffe1d5') if v else BG)
                    label(x+20,y+16,str(v) if sum(a) else '—',WHITE if ratio>.5 else INK,False,'center')
            return end()
        if mode==5:
            from lab_monitor import plot
            width=max(700,c.winfo_width()-38)
            acc=selected.get('accuracy_curve')
            info=selected.get('id',selected['candidate_sha256'][:10])+'    最佳步 '+str(selected['best_step'])
            if not acc:info+='    该记录没有逐步准确率'
            label(10,14,info,GRAY)
            if acc:plot(c,32,width,206,'准确率',acc,selected['best_step'],True)
            plot(c,238 if acc else 32,width,206,'损失',selected['curve'],selected['best_step'],False)
            return end()
        else:
            if mode==4:rows=[r for r in rows if r['candidate_sha256'] in self.models]
            if not rows:label(10,36,'请同步训练摘要以获取训练量。');return end()
            label(10,18,'准确率 / '+('训练图片数' if mode==4 else '版本序号'),GRAY)
            maximum=1;series=[[r['candidate']['accuracy'] for r in rows]]
            xs=[self.models[r['candidate_sha256']]['config']['split_counts']['train'] for r in rows] if mode==4 else list(range(1,len(rows)+1))
        for i in range(6):
            y=55+50*i;c.create_line(76,y,680,y,fill=LINE)
            label(8,y,f'{maximum*(5-i)/5:.2f}')
        for j,ys in enumerate(series):
            pts=[];color=[ACCENT,GREEN][j]
            for i,(v,a) in enumerate(zip(ys,xs)):
                x=88+565*(a-min(xs))/max(1,max(xs)-min(xs));y=305-250*v/maximum
                pts.extend([x,y])
                if len(xs)<45 or mode==4:c.create_oval(x-4,y-4,x+4,y+4,fill=color,outline='')
                if not j and (i%max(1,len(xs)//8)==0 or i==len(xs)-1):label(x,326,str(a),GRAY,False,'center')
            if mode!=4 and len(xs)>1:c.create_line(*pts,fill=color,width=2)
        if mode!=5:
            for i,r in enumerate(rows):label(16,365+i*27,f"{xs[i]}    {r.get('id',r['candidate_sha256'][:12])}     {r['candidate']['accuracy']:.2%}    {r['candidate']['n']} 张")
        end()
