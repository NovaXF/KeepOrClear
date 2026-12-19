"""Theme-matched, explicit check marks instead of native cross indicators."""
from PIL import Image,ImageDraw,ImageTk

from ui_polish import ACCENT,INK,MUTED,LINE,WHITE,TINT

def install_buttons(style,root,images):
    """Stretch the center only, keeping corners and outlines crisp at any width."""
    scale=4
    radius=max(5,round(root.winfo_fpixels('1i')/16))
    size=radius*2+6
    normal=[(WHITE,'#BED0E9'),('#F0F6FF','#7BA8EE'),('#E1EDFF','#578FE3'),
            (WHITE,ACCENT),('#F7F9FC','#DFE6F1')]
    primary=[(ACCENT,ACCENT),('#1D4ED8','#1D4ED8'),('#1945B8','#1945B8'),
             (ACCENT,'#103D99'),('#E6EEFA','#D1DEF0')]
    states=('normal','active','pressed','focus','disabled')
    for part in ('Base','Primary','Left','Middle','Right'):
        name='Keep.'+part+'.surface'
        tiles={}
        for state,(fill,edge) in zip(states,primary if part=='Primary' else normal):
            im=Image.new('RGBA',(size*scale,size*scale))
            pen=ImageDraw.Draw(im)
            left=-size if part in ('Middle','Right') else 0
            right=size*2 if part in ('Middle','Left') else size
            pen.rounded_rectangle((left*scale,0,right*scale-1,size*scale-1),
                radius=radius*scale,fill=fill,outline=edge,width=scale*(2 if state=='focus' else 1))
            tiles[state]=ImageTk.PhotoImage(im.resize((size,size),Image.Resampling.LANCZOS),master=root)
        images[name]=tiles
        style.element_create(name,'image',tiles['normal'],
            *[(s,tiles[s]) for s in ('disabled','pressed','focus','active')],
            border=radius+1,padding=1,sticky='nswe')
        button_style='TButton' if part=='Base' else part+'.TButton'
        label=('Button.label',{'sticky':'nswe'})
        style.layout(button_style,[(name,{'sticky':'nswe','children':[
            ('Button.padding',{'sticky':'nswe','children':[label]})]})])
        if part=='Base':
            style.layout('TMenubutton',[(name,{'sticky':'nswe','children':[
                ('Menubutton.padding',{'sticky':'nswe','children':[
                    ('Menubutton.indicator',{'side':'right','sticky':''}),
                    ('Menubutton.label',{'sticky':'nswe'})]})]})])
    for name in ('TButton','TMenubutton'):
        style.configure(name,padding=(11,6),background=WHITE,foreground=INK,anchor='center',width=-1)
        style.map(name,background=[('disabled',WHITE),('active',WHITE)],
                  foreground=[('disabled','#778AA4'),('pressed','#1744A6'),('active','#1D4ED8')])
    style.configure('Primary.TButton',foreground=WHITE)
    style.map('Primary.TButton',foreground=[('disabled','#667D9E'),('!disabled',WHITE)])
    style.configure('Compact.TButton',padding=(9,5))
    style.configure('Link.TButton',foreground=ACCENT,padding=(9,5))
    for part in ('Left','Middle','Right','Fit'):
        style.configure(part+'.TButton',font=('Microsoft YaHei UI',10,'bold'),padding=(7,6))



def install(style,root):
    images={}
    install_buttons(style,root,images)
    for name in ['off','on','hover','focus','disabled']:
        scale=4;im=Image.new('RGBA',(22*scale,22*scale));draw=ImageDraw.Draw(im)
        fill=ACCENT if name=='on' else '#F5F6FA' if name=='disabled' else TINT if name=='hover' else WHITE
        outline=ACCENT if name in {'on','focus','hover'} else '#C8CFDD'
        draw.rounded_rectangle((2*scale,2*scale,19*scale,19*scale),radius=4*scale,fill=fill,outline=outline,width=scale)
        if name=='on':
            draw.line([(6*scale,10.5*scale),(9*scale,13.5*scale),(15*scale,7*scale)],fill=WHITE,width=2*scale,joint='curve')
        images[name]=ImageTk.PhotoImage(im.resize((22,22),Image.Resampling.LANCZOS),master=root)
    style.element_create('Keep.Check.indicator','image',images['off'],('selected',images['on']),('disabled',images['disabled']),('focus',images['focus']),('active',images['hover']),sticky='')
    style.layout('TCheckbutton',[('Checkbutton.padding',{'sticky':'nswe','children':[
        ('Keep.Check.indicator',{'side':'left','sticky':''}),
        ('Checkbutton.label',{'side':'left','sticky':'w'})]})])
    style.configure('TCheckbutton',background=WHITE,foreground=INK,padding=(0,2),font=('Microsoft YaHei UI',10))
    style.map('TCheckbutton',background=[('active',WHITE)],foreground=[('disabled',MUTED),('active',INK)])
    style.configure('Compact.TCheckbutton',font=('Microsoft YaHei UI',9),padding=(0,0))
    style.layout('Segment.TRadiobutton',[('Radiobutton.padding',{'sticky':'nswe','children':[('Radiobutton.label',{'sticky':'nswe'})]})])
    style.configure('Segment.TRadiobutton',background='#F2F4F9',foreground=MUTED,padding=(9,6),anchor='center',font=('Microsoft YaHei UI',9))
    style.map('Segment.TRadiobutton',background=[('selected',TINT),('active','#E8EBF4')],foreground=[('selected',ACCENT),('active',INK)])
    style.layout('Vertical.TScrollbar',[('Vertical.Scrollbar.trough',{'sticky':'ns','children':[('Vertical.Scrollbar.thumb',{'expand':'1','sticky':'nswe'})]})])
    style.configure('Vertical.TScrollbar',background='#CDD3E0',troughcolor=WHITE,bordercolor=WHITE,lightcolor='#CDD3E0',darkcolor='#CDD3E0',borderwidth=0,relief='flat',arrowsize=7,width=7,gripcount=0)
    style.map('Vertical.TScrollbar',background=[('active','#AEB6CB'),('pressed',ACCENT)])
    return images
