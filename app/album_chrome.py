"""Scalable Tk surfaces and line art for the album workspace."""
from tkinter import ttk
from PIL import Image, ImageDraw, ImageTk
from album_colors import mix, text_on


def rounded(root,style,p):
    """Stretch just the central pixels, retaining antialiased corners at all sizes."""
    if not hasattr(root,'album_images'):
        root.album_images = {}
    assets = root.album_images

    def texture(key,fill,line,radius):
        side = radius*2+(126 if ".surface" in key else 36)
        outside = p.bg if '.surface' in key or key.startswith('Bar.') else p.rail if 'Nav.TButton' in key else p.panel
        if key.startswith('Gallery.'):
            outside = p.gallery
        elif key.startswith('Head.'):
            outside = p.header
        im = Image.new('RGB',(side*4,side*4),outside)
        ImageDraw.Draw(im).rounded_rectangle((0,0,side*4-1,side*4-1),radius*4,
                                             fill=fill,outline=line,width=4)
        im = im.resize((side,side),Image.Resampling.LANCZOS)
        if key in assets:
            assets[key].paste(im)
        else:
            assets[key] = ImageTk.PhotoImage(im,master=root)
        return assets[key]

    def surface(name,base,edge,radius=16):
        key = name+'.surface'
        pic = texture(key,base,edge,radius)
        if key not in style.element_names():
            style.element_create(key,'image',pic,border=radius+1,padding=0,sticky='nsew')
            style.layout(name+'.TFrame',[(key,{'sticky':'nsew'})])
        style.configure(name+'.TFrame',background=base)

    def button(name,base,edge,hot,fg,disabled,muted,radius=9):
        key = name+'.shell'
        pics = [texture(key+str(i),color,line,radius) for i,(color,line) in enumerate([
            (base,edge),(hot,edge),(disabled,disabled),(base,p.outline)])]
        if key not in style.element_names():
            style.element_create(key,'image',pics[0],('disabled',pics[2]),('active',pics[1]),
                                 ('focus',pics[3]),border=radius+1,padding=2,height=52 if radius==14 else 36,sticky='nsew')
            style.layout(name,[(key,{'sticky':'nsew','children':[
                ('Button.padding',{'sticky':'nsew','children':[('Button.label',{'sticky':'nsew'})]})]})])
        style.map(name,foreground=[('disabled',muted),('active',fg),('!disabled',fg)])

    surface('Surface',p.panel,p.border)
    surface('Header',p.header,mix(p.header,p.ink,.18))
    surface('Photo',p.gallery,mix(p.gallery,p.ink,.18) if p.dark else p.border)
    surface('Rail',p.rail,mix(p.rail,p.nav_ink,.14),18)
    button('Head.TButton',p.field if p.dark else p.panel,p.border,p.selected,p.ink,p.field,p.muted)
    button('Gallery.Album.Primary.TButton',p.accent,p.highlight if p.dark else p.accent,p.hover,p.on_accent,p.field,p.muted)
    button('Gallery.TButton',p.panel,p.border,p.selected,p.ink,p.field,p.muted)
    button('TButton',p.panel,p.border,p.selected,p.ink,p.field,p.muted)
    button('Bar.TButton',p.panel,p.border,p.selected,p.ink,p.field,p.muted)
    button('Album.Primary.TButton',p.accent,p.highlight if p.dark else p.accent,p.hover,text_on(p.accent),p.field,p.muted)
    button('Album.Danger.TButton',p.danger,p.danger,p.danger,text_on(p.danger),p.field,p.muted)
    button('Nav.TButton',p.rail,mix(p.rail,p.nav_ink,.22),mix(p.rail,p.nav_ink,.07),
           p.nav_ink,p.rail,mix(p.rail,p.nav_ink,.72),14)
    button('Active.Nav.TButton',p.nav_active,p.highlight if p.dark else p.nav_active,p.nav_active,
           text_on(p.nav_active),p.nav_active,text_on(p.nav_active),14)
    style.configure('Nav.TButton',padding=(16,13),anchor='w',font=('Noto Sans SC',11,'bold'))
    style.configure('Active.Nav.TButton',padding=(16,14),anchor='w')
    style.configure('TButton',padding=(12,6))
    style.configure('Device.TLabel',background=p.panel,foreground=p.muted)
    style.configure('Status.TLabel',background=p.panel,foreground=p.outline)
    style.configure('Heading.TLabel',font=('Noto Sans SC',19,'bold'),background=p.header,foreground=p.ink)


def album_art(widget,p,brand=False):
    """Two overlapping prints with a sun and an alpine skyline."""
    im = Image.new('RGBA',(660,480))
    accent = p.highlight if p.dark else (p.nav_active if brand else p.outline)
    front = mix(p.ink,p.highlight,.12) if p.dark else p.panel
    if not brand:
        draw = ImageDraw.Draw(im)
        draw.ellipse((122,42,530,450),fill=mix(p.gallery,p.highlight,.10) if p.dark else p.field)
        for x,y,r in [(66,269,10),(590,155,9),(528,385,6)]:
            draw.ellipse((x-r,y-r,x+r,y+r),fill=p.nav_active)
    back = Image.new('RGBA',im.size)
    d = ImageDraw.Draw(back)
    d.rounded_rectangle((106,87,478,369),38,fill=accent)
    im.alpha_composite(back.rotate(13,resample=Image.Resampling.BICUBIC))
    photo = Image.new('RGBA',im.size)
    d = ImageDraw.Draw(photo)
    d.rounded_rectangle((174,114,548,398),38,fill=front,outline=accent,width=9)
    d.rounded_rectangle((201,141,521,368),21,fill=mix(front,p.accent,.18))
    d.ellipse((388,167,461,240),fill=p.highlight)
    d.polygon([(201,323),(300,213),(411,346),(521,284),(521,348),(501,368),(221,368),(201,348)],
              fill=mix(p.accent,front,.42))
    d.polygon([(213,359),(360,300),(413,263),(521,327),(521,348),(501,368),(221,368)],fill=p.accent)
    im.alpha_composite(photo.rotate(-5,resample=Image.Resampling.BICUBIC))
    art = im.resize((84,61) if brand else (202,147),Image.Resampling.LANCZOS)
    widget.image = ImageTk.PhotoImage(art,master=widget)
    widget.configure(image=widget.image)
