"""Desktop colour roles for NovaXF/SkillPaletteBrowser, index.html at c9939ee.
Each entry stores the original swatches and the indices for sidebar, action,
workspace tint, navigation highlight and light/dark working surface.
"""

CARDS = {
    '冰川白': ('Light Theme Baseline', ('#f3f6fa', '#ffffff', '#f8fbff', '#d8e1ec', '#0f172a', '#5d6b7c', '#2563eb', '#b42318', '#fff7df'), 4, 6, 4, 6, False),
    '极夜薄荷': ('Dark Theme Baseline', ('#0f172a', '#111827', '#172033', '#1f2937', '#334155', '#e5eefb', '#9aa8b8', '#60a5fa', '#2dd4bf', '#38bdf8', '#f87171'), 0, 7, 4, 8, True),
    '办公蓝': ('Productive Blue Light', ('#f3f6fa', '#ffffff', '#f9fbfe', '#d8e1ec', '#0f172a', '#526274', '#2563eb', '#1d4ed8', '#eaf3ff', '#dceeff', '#ea4335', '#d93025', '#fdecea'), 4, 6, 7, 9, False),
    '电光蓝': ('Bright Tech Blue', ('#0049ff', '#9ac1f0', '#f5f5f5', '#ffb600'), 0, 0, 1, 3, False),
    '天际蓝灰': ('Premium Blue Gray', ('#0f172a', '#334155', '#38bdf8', '#edf1fd'), 1, 2, 3, 2, False),
    '深蓝陶瓷': ('Deep Modern Blue', ('#1f4690', '#e9e5e0', '#121212'), 2, 0, 1, 0, False),
    '远洋工程': ('Soft Engineering Blue', ('#03171e', '#43829e', '#a1c8e2'), 0, 2, 1, 1, True),
    '画廊三原色': ('Gallery Primary Color Blocks', ('#6d8ec4', '#d5642c', '#f0c845'), 0, 1, 0, 2, False),
    '海军蓝金': ('Corporate Blue Gold', ('#0d5484', '#e5ab4a', '#0b2b40'), 2, 0, 0, 1, False),
    '石板玫瑰': ('Corporate Slate Rose Blue', ('#2d3c54', '#d55468', '#3e629c'), 0, 2, 2, 1, False),
    '鸢尾紫': ('Aesthetic Purple Blue', ('#53589b', '#262a2b', '#f1f0f5'), 1, 0, 2, 0, False),
    '冰晶银紫': ('Expo Future Cool', ('#e0e4e8', '#242e42', '#947fc1'), 1, 2, 0, 2, False),
    '极光青': ('Future Cyan', ('#13e8dd', '#012c44', '#000000'), 1, 0, 2, 0, True),
    '冷杉绿': ('Calm Blue Green', ('#1b4332', '#40916c', '#d8f3dc'), 0, 1, 2, 1, False),
    '翡翠奶油': ('Jade Cream Calm', ('#009c75', '#fdfae9'), 0, 0, 1, 1, False),
    '抹茶石墨': ('Matcha Graphite', ('#75bb72', '#3b3d4c'), 1, 0, 1, 0, True),
    '蜂蜜黑金': ('Honey Gold', ('#000000', '#f9c95f'), 0, 1, 0, 1, True),
    '炭黑橘光': ('Active Orange', ('#171717', '#fba73e'), 0, 1, 0, 1, True),
    '橙皮奶霜': ('Premium Orange', ('#ff8a00', '#363636', '#fff2df'), 1, 0, 2, 0, False),
    '榛果摩卡': ('Business Taupe', ('#d4a26a', '#3a3b3c', '#fbf7f0'), 1, 0, 2, 0, False),
    '黑白胶片': ('Minimal Black White', ('#0a0a0a', '#a3a3a3', '#f5f5f5'), 0, 0, 2, 2, False),
    '莓果炭黑': ('Modern Berry Charcoal', ('#f8f9fa', '#222222', '#d64a6c'), 1, 2, 0, 2, False),
    '靛蓝卡其': ('Corporate Indigo Khaki', ('#313c69', '#d9dbe8', '#ccb16e'), 0, 0, 1, 2, False),
    '墨蓝羊皮纸': ('Corporate Taupe Ink', ('#b28e5a', '#30323f', '#f0dec6'), 1, 0, 2, 0, False),
    '霓虹薄荷': ('Neon Mint Gunmetal', ('#00f79a', '#234047'), 1, 0, 1, 0, True),
    '雏菊山谷': ('Soft Chrysanthemum Valley', ('#e2e7bf', '#2b313f'), 1, 1, 0, 0, False),
    '菱角青': ('Water Chestnut Green Comfort', ('#2c9678', '#f5f4f7'), 0, 0, 1, 1, False),
    '静海奶杏': ('Silent Sea Black Cream', ('#252524', '#f1e8d0'), 0, 1, 0, 1, True),
    '鹤灰莲白': ('Crane Gray Lotus Dew', ('#4a4035', '#feeee1', '#423f3d'), 2, 0, 1, 1, False),
    '森林云海': ('Forest Cloud Sea', ('#cfced1', '#acb7bb', '#272a1d', '#36514e', '#6b8e91'), 2, 3, 1, 4, False),
    '夏日莓盘': ('Summer Berry Plate', ('#68869e', '#cdb78e', '#e99d94', '#353543', '#d0c6bd'), 3, 0, 4, 2, False),
    '霓虹粉': ('Pink Neon Collision', ('#393d4f', '#f257b7', '#ffffff'), 0, 1, 2, 1, True),
    '秋日橄榄': ('Autumn Olive Journal', ('#7d8760', '#b6b58c', '#eee7d2', '#545740'), 3, 0, 2, 1, False),
    '枫叶彩铅': ('Autumn Maple Pencil', ('#d96731', '#f09b57', '#f9e8d8', '#6d4a3d'), 3, 0, 2, 1, False),
    '藏蓝浅金': ('Navy Warm Beige Gold', ('#1f2a44', '#e8dcc8', '#c6a75e'), 0, 2, 1, 2, False),
    '酒红奶霜': ('Charcoal Red Cream', ('#7b2d29', '#fff2df', '#312520'), 2, 0, 1, 0, False),
    '墨绿霜杏': ('Ink Green Frost Cream', ('#0a3d2e', '#f6e0c9', '#30332c'), 2, 0, 1, 1, False),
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
