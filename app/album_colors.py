"""Desktop colour roles for NovaXF/SkillPaletteBrowser, index.html at c9939ee.
Each entry stores the original swatches and the indices for sidebar, action,
workspace tint, navigation highlight and light/dark working surface.
"""

CARDS = {
    '冰川白': ('Light Theme Baseline', ('#f3f6fa', '#ffffff', '#f8fbff', '#d8e1ec', '#0f172a', '#5d6b7c', '#2563eb', '#b42318', '#fff7df'), 4, 6, 4, 6, False),
    '深蓝陶瓷': ('Deep Modern Blue', ('#1f4690', '#e9e5e0', '#121212'), 2, 0, 1, 0, False),
    '远洋工程': ('Soft Engineering Blue', ('#03171e', '#43829e', '#a1c8e2'), 0, 2, 1, 1, True),
    '鸢尾紫': ('Aesthetic Purple Blue', ('#53589b', '#262a2b', '#f1f0f5'), 1, 0, 2, 0, False),
    '冰晶银紫': ('Expo Future Cool', ('#e0e4e8', '#242e42', '#947fc1'), 1, 2, 0, 2, False),
    '冷杉绿': ('Calm Blue Green', ('#1b4332', '#40916c', '#d8f3dc'), 0, 1, 2, 1, False),
    '抹茶石墨': ('Matcha Graphite', ('#75bb72', '#3b3d4c'), 1, 0, 1, 0, True),
    '榛果摩卡': ('Business Taupe', ('#d4a26a', '#3a3b3c', '#fbf7f0'), 1, 0, 2, 0, False),
    '黑白胶片': ('Minimal Black White', ('#0a0a0a', '#a3a3a3', '#f5f5f5'), 0, 0, 2, 2, False),
    '夏日莓盘': ('Summer Berry Plate', ('#68869e', '#cdb78e', '#e99d94', '#353543', '#d0c6bd'), 3, 0, 4, 2, False),
    '枫叶彩铅': ('Autumn Maple Pencil', ('#d96731', '#f09b57', '#f9e8d8', '#6d4a3d'), 3, 0, 2, 1, False),
    '酒红奶霜': ('Charcoal Red Cream', ('#7b2d29', '#fff2df', '#312520'), 2, 0, 1, 0, False),
}

WHITE = '#ffffff'
BLACK = '#101216'


def mix(a,b,f):
    return '#' + ''.join(f'{round(int(a[i:i+2],16)*(1-f)+int(b[i:i+2],16)*f):02x}'
                         for i in (1,3,5))


def luminance(color):
    rgb = (int(color[i:i+2],16)/255 for i in (1,3,5))
    return sum(w*(v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4)
               for w,v in zip((.2126,.7152,.0722),rgb))


def contrast(a,b):
    x,y = sorted((luminance(a),luminance(b)))
    return (y+.05)/(x+.05)


def action_fill(color, *, dark=False):
    """Prefer white on coloured midtones. Keep very pale and luminous swatches bright."""
    if not dark and luminance(color) > .445:
        return color
    # Preserve hue while bringing white text up to a readable contrast.
    if contrast(WHITE,color) >= 4.5:
        return color
    low,high = 0.,1.
    for _ in range(10):
        ratio = (low+high)/2
        if contrast(WHITE,mix(color,'#000000',ratio)) >= 4.5:
            high = ratio
        else:
            low = ratio
    return mix(color,'#000000',high)


def text_on(bg):
    return WHITE if contrast(WHITE,bg)>=4.5 else '#000000'


def legible(start,backgrounds,ratio=4.5):
    end = text_on(backgrounds[0])
    for step in range(101):
        candidate = mix(start,end,step/100)
        if all(contrast(candidate,bg)>=ratio for bg in backgrounds):
            return candidate
    return end


def build_card(name,Palette):
    _,colors,rail_key,accent_key,tint_key,highlight_key,dark = CARDS[name]
    rail,accent,tint,highlight = (colors[i] for i in (rail_key,accent_key,tint_key,highlight_key))
    if dark:
        bg = mix('#10131b',rail,.09)
        rail = mix(rail,'#000000',.72)
        panel = legible(mix('#303746',tint,.055),[rail],2.0)
        field = mix(bg,panel,.32)
        stage = mix(bg,'#000000',.50)
        accent = legible(accent,[panel],3.15)
        ink = mix(WHITE,tint,.08)
        danger = '#ff968f'
    else:
        bg = mix(WHITE,tint,.12 if luminance(tint)<.55 else .57)
        # Pale source colours need a visible edge against white photo cards.
        if contrast(bg,WHITE)<1.09:
            bg = mix(bg,rail,.07)
        panel = WHITE
        field = mix(bg,WHITE,.52)
        stage = mix(bg,BLACK,.055)
        ink = mix(BLACK,rail,.30)
        danger = '#b82e34'
    selected = mix(panel,accent,.19 if dark else .16)
    accent = action_fill(accent,dark=dark)
    border = mix(panel,ink,.21) if dark else mix(bg,ink,.21)
    muted = legible(mix(ink,panel,.31 if dark else .43),[panel,bg,selected,field,stage],4.8)
    on_accent = text_on(accent)
    hover = mix(accent,BLACK if on_accent==WHITE else WHITE,.12)
    # Keep destructive actions distinct from red or berry primary actions.
    if int(accent[1:3],16)>int(accent[3:5],16)*1.6 and int(accent[1:3],16)>140:
        danger = '#ffb4a7' if dark else '#911c2a'
    return Palette(bg,panel,field,border,ink,muted,accent,hover,selected,on_accent,action_fill(danger,dark=dark),
                   rail,highlight,stage)
