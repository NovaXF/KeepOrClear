"""KeepOrClear album palettes and shared Tk styles."""
from typing import NamedTuple
from album_colors import CARDS, build_card, legible, mix, text_on, luminance, action_fill
from functools import lru_cache
from tkinter import ttk


class Palette(NamedTuple):
    bg: str
    panel: str
    field: str
    border: str
    ink: str
    muted: str
    accent: str
    hover: str
    selected: str
    on_accent: str
    danger: str
    rail: str = ''
    highlight: str = ''
    stage: str = ''

    @property
    def nav_ink(self):
        return legible(mix(self.rail,text_on(self.rail),.83),[self.rail])

    @property
    @lru_cache(maxsize=64)
    def nav_active(self):
        return action_fill(legible(self.highlight,[self.rail],2.0),dark=self.dark)

    @property
    def dark(self):
        return luminance(self.bg)<.35

    @property
    def gallery(self):
        return mix(self.bg,self.panel,.34) if self.dark else self.panel

    @property
    def header(self):
        return mix(self.panel,self.highlight,.19) if self.dark else self.panel

    @property
    def header_note(self):
        return legible(self.muted,[self.header])

    @property
    def signal(self):
        return legible(self.highlight,[self.header],3) if self.dark else self.outline

    @property
    @lru_cache(maxsize=64)
    def outline(self):
        return legible(self.highlight if self.dark else self.accent,[self.panel,self.selected,self.bg],4.5)


LEGACY = {
    '松林绿': Palette('#f1f5f2','#ffffff','#f7faf8','#d2e1d8','#1b332a','#52685f','#236747','#195439','#d8f3dc','#ffffff','#b53730'),
    '晴空蓝': Palette('#f3f6fa','#ffffff','#f9fbfe','#d8e1ec','#0f172a','#526274','#2563eb','#1d4ed8','#dceeff','#ffffff','#bf3027'),
    '雾紫': Palette('#f1f0f5','#ffffff','#faf9fd','#dbd9e9','#262638','#615f78','#53589b','#414582','#e4e4fa','#ffffff','#b02f51'),
    '暖砂': Palette('#f3eee6','#fffcf7','#fbf7f0','#dfd5c8','#3a3430','#706254','#84572b','#694321','#f3e3cb','#ffffff','#aa3623'),
    '深海夜色': Palette('#0f172a','#172033','#1f2937','#3c4c64','#e5eefb','#acbed4','#7ccaff','#a6ddff','#294668','#0f172a','#ff9991'),
}


PALETTES = {name:build_card(name,Palette) for name in CARDS}
for name,old in LEGACY.items():
    if name == '深海夜色':
        accent = action_fill(old.accent,dark=True)
        PALETTES[name] = old._replace(rail='#060d17',panel='#324862',field='#162339',
            border='#57738d',highlight=old.accent,stage='#080e19',accent=accent,
            on_accent=text_on(accent),hover=mix(accent,'#000000',.12),
            danger=action_fill(old.danger,dark=True),muted='#c1d4ea')
        continue
    PALETTES[name] = old._replace(rail=old.ink,highlight=old.selected,stage=old.bg,
        muted=legible(old.muted,[old.bg,old.panel,old.selected,old.field]))


def ui_font(size=10):
    return ('Noto Sans SC',size,'bold')


def apply_palette(root, p):
    root.configure(bg=p.bg)
    style = ttk.Style(root)
    if style.theme_use() != 'clam':
        style.theme_use('clam')
    font = ui_font()
    for role in ('Listbox.font','TCombobox.font','TEntry.font','Entry.font','Text.font','Menu.font','Label.font','Button.font'):
        root.option_add('*'+role,font)
    for key in ('TLabel','TEntry','TCombobox','TCheckbutton','TRadiobutton','TButton','Treeview','Treeview.Heading'):
        style.configure(key,font=font)
    style.configure('TButton',font=ui_font(11))
    style.configure('HeaderNote.TLabel',foreground=p.header_note,background=p.header)
    style.configure('Gallery.TFrame',background=p.gallery)
    style.configure('GalleryNote.TLabel',foreground=p.muted,background=p.gallery)
    style.configure('GalleryTitle.TLabel',foreground=p.ink,background=p.gallery)
    style.configure('HeaderMark.TFrame',background=p.signal)
    style.configure('.', font=font, background=p.panel, foreground=p.ink, bordercolor=p.border,
                    lightcolor=p.panel, darkcolor=p.panel, troughcolor=p.bg, arrowcolor=p.ink,
                    fieldbackground=p.field, selectbackground=p.selected, selectforeground=p.ink)
    style.configure('Canvas.TFrame', background=p.bg)
    for role, bg in [('Panel', p.panel), ('Canvas', p.bg), ('Selected', p.selected)]:
        for weight, fg in [('Title', p.ink), ('Note', p.muted)]:
            style.configure(f'{role}{weight}.TLabel', background=bg, foreground=fg)
        check = role+'.TCheckbutton'
        style.configure(check, background=bg, foreground=p.ink, indicatorbackground=p.field)
        style.map(check, background=[('active',p.selected)], indicatorbackground=[('selected',p.outline)],
                  indicatorforeground=[('selected',text_on(p.outline))])
    style.configure('TButton', padding=(10,5), width=0)
    style.map('TButton', background=[('disabled',p.bg),('pressed',p.border),('active',p.selected)],
              foreground=[('disabled',p.muted)], bordercolor=[('active',p.outline)])
    for name, color in [('Primary',p.accent), ('Danger',p.danger)]:
        key = 'Album.'+name+'.TButton'
        foreground = text_on(color)
        style.configure(key, background=color, foreground=foreground, bordercolor=color,
                        lightcolor=color, darkcolor=color)
        hover = p.hover if name == 'Primary' else color
        style.map(key, background=[('disabled',p.bg),('active',hover)],
                  foreground=[('disabled',p.muted),('!disabled',foreground)],
                  **{k:[('disabled',p.border),('active',hover)] for k in ('bordercolor','darkcolor','lightcolor')})
    for key in ('TEntry','TCombobox'):
        style.configure(key, padding=4, insertcolor=p.ink)
        style.map(key, fieldbackground=[('readonly',p.field)], foreground=[('readonly',p.ink)],
                  background=[('active',p.selected),('readonly',p.field)],
                  bordercolor=[('focus',p.outline)], selectbackground=[('readonly',p.field)],
                  selectforeground=[('readonly',p.ink)])
    for key, color in dict(background=p.field, foreground=p.ink,
                           selectBackground=p.selected, selectForeground=p.ink).items():
        root.option_add('*TCombobox*Listbox.'+key, color)
    style.configure('Treeview', rowheight=max(32,round(root.winfo_fpixels('1i')*.32)))
    style.map('Treeview', background=[('selected',p.selected)], foreground=[('selected',p.ink)])
    style.map('TRadiobutton', background=[('active',p.selected)])
    style.configure('Rail.TFrame',background=p.rail)
    style.configure('RailNote.TLabel',background=p.rail,foreground=p.nav_ink)
    style.configure('Brand.TLabel',background=p.panel,foreground=p.outline)
    style.configure('Nav.TButton',anchor='w',padding=(12,10),font=('Microsoft YaHei UI',11))
    style.configure('Active.Nav.TButton',font=('Microsoft YaHei UI',11,'bold'))
    for key,base,fg in [('Nav.TButton',p.rail,p.nav_ink),
                        ('Active.Nav.TButton',p.nav_active,text_on(p.nav_active))]:
        hover = mix(base,fg,.06) if key=='Nav.TButton' else base
        roles = ('background','lightcolor','darkcolor','bordercolor')
        style.configure(key,foreground=fg,**{role:base for role in roles})
        style.map(key,foreground=[('disabled',fg),('active',text_on(hover))],
                  **{role:[('disabled',base),('active',hover)] for role in roles})
    style.map('Treeview.Heading',background=[('active',p.selected)])
    style.configure('Vertical.TScrollbar',background=p.border,troughcolor=p.bg)
    style.map('Vertical.TScrollbar',background=[('active',p.outline)])


    from album_chrome import rounded
    rounded(root,style,p)
