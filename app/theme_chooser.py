"""Live two-column theme chooser with a persistent shortlist."""
from tkinter import ttk, messagebox
from tk_runtime import tk
from album_colors import CARDS, text_on, luminance
from album_style import PALETTES, LEGACY
from client_services import load_json, write_json


def swatches(name):
    p = PALETTES[name]
    return CARDS[name][1] if name in CARDS else (p.rail,p.accent,p.selected,p.bg)


class ThemeChooser:
    def __init__(self,client):
        self.client = client
        self.original = client.theme_name
        self.path = client.settings_path
        saved = load_json(self.path).get('favorite_themes',[])
        self.stars = {k for k in PALETTES if isinstance(saved,list) and k in saved}
        win = self.window = tk.Toplevel(client.root)
        win.title('相册主题')
        win.transient(client.root)
        win.protocol('WM_DELETE_WINDOW',self.cancel)
        win.bind('<Escape>',self.cancel)
        win.bind('<Control-Return>',self.apply)
        self.zoom = max(1,win.winfo_fpixels('1i')/96)
        width = round(440*self.zoom)
        height = min(round(625*self.zoom),win.winfo_screenheight()-90)
        x = max(0,min(client.root.winfo_rootx()+client.root.winfo_width()-width-15,
                      win.winfo_screenwidth()-width-20))
        y = max(0,min(client.root.winfo_rooty()+40,win.winfo_screenheight()-height-60))
        win.geometry(f'{width}x{height}+{x}+{y}')
        win.minsize(width,380)
        panel = ttk.Frame(win,padding=12)
        panel.pack(fill='both',expand=True)
        top = ttk.Frame(panel)
        top.pack(fill='x',pady=(0,8))
        self.group = ttk.Combobox(top,state='readonly',width=11,
                                  values=['全部主题','浅色','深色','我的收藏','原有主题'])
        self.group.current(0)
        self.group.pack(side='left')
        self.group.bind('<<ComboboxSelected>>',lambda e:self.draw(reset=True))
        self.count = ttk.Label(top)
        self.count.pack(side='left',padx=8)
        self.copy_button = ttk.Button(top,text='复制收藏',command=self.copy_names)
        self.copy_button.pack(side='right')
        foot = ttk.Frame(panel)
        foot.pack(side='bottom',fill='x',pady=(8,0))
        ttk.Button(foot,text='应用主题',style='Album.Primary.TButton',command=self.apply).pack(side='right')
        ttk.Button(foot,text='取消',command=self.cancel).pack(side='right',padx=6)
        self.current = ttk.Label(foot,font=('Noto Sans SC',10,'bold'))
        self.current.pack(side='left')
        self.hint = ttk.Label(panel,text='单击预览，点星号收藏。用方向键切换，Esc 还原。')
        self.hint.pack(side='bottom',anchor='w',pady=(8,0))
        self.canvas = tk.Canvas(panel,bd=0,highlightthickness=0,cursor='hand2')
        bar = ttk.Scrollbar(panel,command=self.canvas.yview)
        bar.pack(side='right',fill='y')
        self.canvas.pack(side='left',fill='both',expand=True)
        self.canvas.configure(yscrollcommand=bar.set,yscrollincrement=1)
        self.canvas.bind('<Configure>',lambda e:self.draw(reveal=True))
        self.canvas.bind('<MouseWheel>',lambda e:self.canvas.yview_scroll(-round(e.delta*self.row/120),'units'))
        self.canvas.bind('<Button-1>',self.click)
        for key,step in [('Left',-1),('Right',1),('Up',-2),('Down',2)]:
            self.canvas.bind('<'+key+'>',lambda e,delta=step:self.advance(delta))
        self.canvas.bind('<space>',lambda e:self.star(self.client.theme_name))
        self.canvas.focus_set()
        self.draw()

    def draw(self,reset=False,reveal=False):
        c = self.canvas
        c.delete('all')
        p = self.client.colors
        c.configure(background=p.panel)
        self.current.configure(text=self.client.theme_name)
        self.copy_button.state(['!disabled'] if self.stars else ['disabled'])
        group = self.group.current()
        self.names = [name for name,t in PALETTES.items()
                      if (True,luminance(t.bg)>.4,luminance(t.bg)<=.4,
                          name in self.stars,name in LEGACY)[group]]
        self.count.configure(text=f'{len(self.names)} 套   ★ {len(self.stars)}')
        w = self.col = max(1,c.winfo_width()//2)
        h = self.row = round(116*self.zoom)
        total = max(h,((len(self.names)+1)//2)*h)
        c.configure(scrollregion=(0,0,2*w,total))
        if not self.names:
            c.create_text(w,h//2,text='还没有收藏，点色卡上的 ☆ 添加',fill=p.muted)
        for index,name in enumerate(self.names):
            self.card(name,index%2*w,index//2*h,w,h)
        if reset:
            c.yview_moveto(0)
        if reveal and self.client.theme_name in self.names:
            top = self.names.index(self.client.theme_name)//2*h
            if c.winfo_height()>h and (top<c.canvasy(0) or top+h>c.canvasy(c.winfo_height())):
                c.yview_moveto(max(0,top-self.row)/total)

    def card(self,name,x,y,w,h):
        c,t = self.canvas,PALETTES[name]
        active = name==self.client.theme_name
        left,right = x+5,x+w-6
        bottom = y+h-6
        label = bottom-round(30*self.zoom)
        def box(x1,y1,x2,y2,color):
            c.create_rectangle(x1,y1,x2,y2,fill=color,outline='')
        box(left,y+5,right,bottom,t.panel)
        box(left+1,y+18,right-1,label-7,t.bg)
        rail = left+int(w*.24)
        box(left+5,y+22,rail,label-11,t.rail)
        box(left+8,y+27,rail-3,y+35,t.nav_active)
        for dy in (41,48):
            box(left+10,y+dy,rail-7,y+dy+2,t.nav_ink)
        box(rail+4,y+22,right-5,y+33,t.header)
        box(right-35,y+24,right-8,y+31,t.accent)
        box(left+6,y+10,left+36,y+13,t.ink)
        span = (right-rail-10)/3
        for i in range(3):
            a = rail+4+i*span
            box(a,y+37,a+span-3,label-11,t.selected if i==0 else t.panel)
            box(a+3,y+40,a+span-6,label-18,t.stage)
            box(a+3,label-16,a+span*.6,label-14,t.muted)
        colors = swatches(name)
        for i,color in enumerate(colors):
            box(left+1+(right-left-2)*i/len(colors),label-6,
                left+1+(right-left-2)*(i+1)/len(colors),label,color)
        c.create_text(left+9,(label+bottom)//2,text=name,anchor='w',fill=t.ink,
                      font=('Noto Sans SC',10,'bold'))
        c.create_text(right-18,(label+bottom)//2,text='★' if name in self.stars else '☆',
                      fill=t.outline,font=('Segoe UI Symbol',14))
        c.create_rectangle(left,y+5,right,bottom,outline=self.client.colors.outline if active
                           else self.client.colors.border,width=3 if active else 1)
        if active:
            box(right-27,y+5,right,y+18,self.client.colors.outline)
            c.create_text(right-14,y+11,text='✓',fill=text_on(self.client.colors.outline))

    def click(self,event):
        self.canvas.focus_set()
        x,y = event.x,int(self.canvas.canvasy(event.y))
        i = y//self.row*2+x//self.col
        if 0<=i<len(self.names):
            if x%self.col>self.col-43 and y%self.row>self.row-40*self.zoom:
                self.star(self.names[i])
            else:
                self.preview(self.names[i])

    def preview(self,name):
        self.client.theme.set(name)
        self.client.change_theme(save=False)
        self.draw(reveal=True)

    def advance(self,delta):
        if self.names:
            name = self.client.theme_name
            i = self.names.index(name)+delta if name in self.names else 0
            self.preview(self.names[i%len(self.names)])

    def star(self,name):
        updated = self.stars ^ {name}
        data = load_json(self.path)
        data['favorite_themes'] = [n for n in PALETTES if n in updated]
        try:
            write_json(self.path,data)
        except OSError as exc:
            messagebox.showerror('无法保存收藏',str(exc),parent=self.window)
            return
        self.stars = updated
        self.hint.configure(text=f'已{"收藏" if name in updated else "取消收藏"}「{name}」 · 收藏自动保存')
        self.draw()

    def copy_names(self):
        self.window.clipboard_clear()
        self.window.clipboard_append('、'.join(n for n in PALETTES if n in self.stars))
        self.hint.configure(text=f'已复制 {len(self.stars)} 套主题名称')

    def finish(self):
        self.client.chooser = None
        self.window.destroy()

    def cancel(self,event=None):
        self.preview(self.original)
        self.finish()

    def apply(self,event=None):
        self.client.change_theme()
        self.finish()
