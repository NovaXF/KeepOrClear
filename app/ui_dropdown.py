"""Shared dropdowns for KeepOrClear's read-only fields and action menus."""
import sys
import tkinter as tk
from tkinter import ttk, font
from PIL import Image, ImageDraw, ImageTk


def install(root, palette=None):
    style = ttk.Style(root)
    root = root._root()
    if palette:
        p = palette
        colors = (p.panel, p.ink, p.muted, p.border, p.selected, p.outline, p.danger)
    else:
        from ui_polish import WHITE, INK, MUTED, LINE, TINT, ACCENT, RED
        colors = (WHITE, INK, MUTED, LINE, TINT, ACCENT, RED)
    root.drop_colors = colors
    bg, ink, muted, border, tint, accent, danger = colors
    size = max(12, round(root.winfo_fpixels('1i')*.15))
    def arrow(color):
        im = Image.new('RGBA',(size*4,size*4))
        ImageDraw.Draw(im).line([(size,1.6*size),(2*size,2.6*size),(3*size,1.6*size)],
                                fill=color,width=max(5,round(size*.4)),joint='curve')
        return im.resize((size,size),Image.Resampling.LANCZOS)
    if not hasattr(root,'drop_icons'):
        root.drop_icons = [ImageTk.PhotoImage(arrow(c),master=root) for c in (muted,accent)]
        normal, active = root.drop_icons
        style.element_create('Keep.chevron','image',normal,('active',active),('focus',active))
        for tag in ('TCombobox','TMenubutton'):
            for seq in ('<Button-1>','<Down>','<Alt-Down>','<F4>','<space>'):
                root.bind_class(tag,seq,open_list)
        for seq in ('<Shift-Button-1>','<Double-Button-1>','<Triple-Button-1>'):
            root.bind_class('TCombobox',seq,open_list)
        for seq in ('<Return>','<<Invoke>>'):
            root.bind_class('TMenubutton',seq,open_list)
    else:
        for icon,c in zip(root.drop_icons,(muted,accent)):
            icon.paste(arrow(c))
    def replace(layout):
        for i,(name,opts) in enumerate(layout):
            if name in ('Combobox.downarrow','Menubutton.indicator'):
                layout[i]=('Keep.chevron',dict(side='right',sticky=''))
            if 'children' in opts:
                replace(opts['children'])
        return layout
    style.layout('TMenubutton',replace(style.layout('TMenubutton')))
    style.layout('TCombobox',[('Combobox.field',dict(sticky='nswe',children=[
        ('Combobox.padding',dict(sticky='nswe',children=[
            ('Keep.chevron',dict(side='right',sticky='')),
            ('Combobox.textarea',dict(sticky='nswe'))]))]))])
    style.configure('TCombobox',bordercolor=border,lightcolor=border,darkcolor=border)
    style.map('TCombobox',**{key:[('disabled',border),('focus',accent),('active',accent)]
              for key in ('bordercolor','lightcolor','darkcolor')})


def bounds(widget):
    if sys.platform == 'win32':
        import ctypes as c
        from ctypes import wintypes as wt
        class Monitor(c.Structure):
            _fields_=[('size',wt.DWORD),('rect',wt.RECT),('work',wt.RECT),('flags',wt.DWORD)]
        api=c.WinDLL('user32')
        api.MonitorFromPoint.restype=wt.HANDLE
        pt=wt.POINT(widget.winfo_rootx()+widget.winfo_width()//2,widget.winfo_rooty())
        monitor=api.MonitorFromPoint(pt,2)
        info=Monitor(c.sizeof(Monitor))
        if api.GetMonitorInfoW(wt.HANDLE(monitor),c.byref(info)):
            r=info.work
            return r.left,r.top,r.right,r.bottom
    return 0,0,widget.winfo_screenwidth(),widget.winfo_screenheight()


def open_list(event):
    w=event.widget
    if w.instate(['disabled']):
        return 'break'
    combo=isinstance(w,ttk.Combobox)
    if combo and not w.instate(['readonly']):
        if event.num==1:
            w.tk.call('ttk::combobox::Press','',w,event.x,event.y)
        elif event.keysym in ('Down','F4'):
            w.tk.call('ttk::combobox::Post',w)
        else:
            return None
        return 'break'
    source=w if combo else w.nametowidget(str(w['menu']))
    if source['postcommand']:
        w.tk.call(source['postcommand'])
    if combo:
        rows=[(str(v),True) for v in w.tk.splitlist(w['values'])]
    else:
        rows=[]
        end=source.index('end')
        for i in range(0 if end is None else end+1):
            rows.append((None,False) if source.type(i)=='separator' else
                        (source.entrycget(i,'label'),source.entrycget(i,'state')!='disabled'))
    if rows:
        Popup(w,source,rows)
    return 'break'


class Popup:
    def __init__(self,w,source,rows):
        self.owner,self.source,self.rows=w,source,rows
        self.combo=w is source
        self.current=w.current() if self.combo else -1
        self.active=self.current
        self.previous=w.grab_current()
        self.colors=w._root().drop_colors
        bg,ink,muted,border,tint,accent,danger=self.colors
        self.font=font.Font(root=w,font=w['font'] if self.combo else ttk.Style(w).lookup('TButton','font'))
        self.h=max(round(w.winfo_fpixels('1i')*.34),self.font.metrics('linespace')+12)
        self.pad=max(8,self.h//3)
        left,top,right,bottom=bounds(w)
        self.ys=[0]
        for label,_ in rows:
            self.ys.append(self.ys[-1]+(self.h if label is not None else 9))
        x,y=w.winfo_rootx(),w.winfo_rooty()
        below=y+w.winfo_height()+4
        room=max(bottom-below,y-top-4)-10
        height=min(self.ys[-1],max(self.h,min(12,room//self.h)*self.h))
        scroll=height<self.ys[-1]
        width=max(w.winfo_width(),self.h*4,max(self.font.measure(t or '') for t,_ in rows)+
                  self.pad*(6 if self.combo else 4)+(16 if scroll else 0))
        width=min(width,right-left-12)
        x=max(left+4,min(x,right-width-5))
        y=below if below+height+10<=bottom else max(top+4,y-height-14)
        win=self.win=tk.Toplevel(w,bg=bg,bd=0,highlightthickness=1,highlightbackground=border,highlightcolor=border)
        win.withdraw()
        win.overrideredirect(True)
        win.transient(w.winfo_toplevel())
        win.geometry(f'{width}x{height+10}+{x}+{y}')
        c=self.canvas=tk.Canvas(win,bg=bg,bd=0,highlightthickness=0,yscrollincrement=1)
        if scroll:
            bar=ttk.Scrollbar(win,command=c.yview)
            bar.pack(side='right',fill='y',pady=4)
            c.configure(yscrollcommand=bar.set)
        c.pack(fill='both',expand=True,padx=4,pady=4)
        c.config(scrollregion=(0,0,width,self.ys[-1]))
        win.update_idletasks()
        win.deiconify()
        win.lift()
        win.update_idletasks()
        self.width=0
        c.bind('<Configure>',self.layout)
        if c.winfo_width()>1:self.layout()
        c.bind('<Motion>',self.hover)
        c.bind('<Leave>',lambda e:self.highlight(-1))
        c.bind('<Button-1>',self.hover)
        c.bind('<ButtonRelease-1>',self.click)
        win.bind('<ButtonPress>',self.outside)
        c.bind('<MouseWheel>',self.wheel)
        c.bind('<KeyPress>',self.key)
        win.bind('<FocusOut>',self.blur)
        win.bind('<Unmap>',lambda e:self.close() if e.widget==win else None)
        w.state(['pressed'])
        win.grab_set()
        c.focus_force()

    def layout(self,event=None):
        self.width=self.canvas.winfo_width()
        for i in range(len(self.rows)):
            self.draw(i)
        self.see()

    def draw(self,i):
        if i<0:return
        c=self.canvas
        tag='row'+str(i)
        c.delete(tag)
        bg,ink,muted,border,tint,accent,danger=self.colors
        label,enabled=self.rows[i]
        width=self.width
        pad=self.pad
        y=(self.ys[i]+self.ys[i+1])//2
        if label is None:
            c.create_line(pad,y,width-pad,y,fill=border,tags=tag)
            return
        if i==self.active:
            a,b=self.ys[i]+1,self.ys[i+1]-1
            c.create_polygon(0,a+5,0,a,5,a,width-5,a,width,a,width,a+5,
                             width,b-5,width,b,width-5,b,5,b,0,b,0,b-5,
                             smooth=True,fill=tint,tags=tag)
        color=ink if enabled else muted
        x=pad
        if self.combo:
            x+=2*pad
            if i==self.current:
                color=accent
                c.create_line(pad,y,pad+4,y+4,pad+11,y-4,width=2,fill=accent,tags=tag)
        elif enabled and label.startswith('删除'):
            color=danger
        if self.font.measure(label)>width-x-pad:
            lo,hi=0,len(label)
            while hi-lo>1:
                mid=(lo+hi)//2
                if self.font.measure(label[:mid]+'…')<=width-x-pad:lo=mid
                else:hi=mid
            label=label[:lo]+'…'
        c.create_text(x,y,text=label,anchor='w',fill=color,font=self.font,tags=tag)

    def highlight(self,i):
        if i>=0 and not self.rows[i][1]:i=-1
        old=self.active
        if old!=i:
            self.active=i
            self.draw(old)
            self.draw(i)

    def see(self):
        if self.active<0:return
        c=self.canvas
        y=c.canvasy(0)
        a,b=self.ys[self.active:self.active+2]
        if a<y or b>y+c.winfo_height():
            c.yview_moveto(max(0,a-(c.winfo_height()-self.h)//2)/self.ys[-1])

    def hover(self,e):
        from bisect import bisect_right
        i=bisect_right(self.ys,self.canvas.canvasy(e.y))-1
        self.highlight(i if 0<=i<len(self.rows) else -1)

    def wheel(self,e):
        self.canvas.yview_scroll(self.h*(-3 if e.delta>0 else 3),'units')
        self.hover(e)
        return 'break'

    def click(self,e):
        if not (0<=e.x<self.width and 0<=e.y<self.canvas.winfo_height()):return
        self.hover(e)
        self.choose()
        return 'break'

    def key(self,e):
        key=e.keysym
        choices=[i for i,(_,ok) in enumerate(self.rows) if ok]
        if key in ('Escape','F4','Tab','ISO_Left_Tab'):
            self.close()
            if key in ('Tab','ISO_Left_Tab'):
                target=self.owner.tk_focusPrev() if e.state&1 else self.owner.tk_focusNext()
                if target:target.focus_set()
        elif key in ('Return','KP_Enter','space'):
            self.choose()
        elif choices:
            if key in ('Up','Down','Home','End','Prior','Next'):
                n=len(choices)
                pos=choices.index(self.active) if self.active in choices else (-1 if key=='Down' else 0)
                step=max(1,self.canvas.winfo_height()//self.h-1)
                pos={'Up':(pos-1)%n,'Down':(pos+1)%n,'Home':0,'End':n-1,
                     'Prior':max(0,pos-step),'Next':min(n-1,pos+step)}[key]
                self.highlight(choices[pos])
                self.see()
        return 'break'

    def choose(self):
        i=self.active
        if i<0:return
        self.close()
        if self.combo:
            if tuple(str(v) for v in self.owner.tk.splitlist(self.owner['values']))!=tuple(v for v,_ in self.rows):return
            self.owner.current(i)
            self.owner.event_generate('<<ComboboxSelected>>',when='tail')
        else:
            self.source.invoke(i)

    def outside(self,e):
        if not (0<=e.x_root-self.win.winfo_rootx()<self.win.winfo_width() and
                0<=e.y_root-self.win.winfo_rooty()<self.win.winfo_height()):
            self.close()
            return 'break'

    def blur(self,e):
        if self.win:
            self.win.after_idle(self.check_focus)

    def check_focus(self):
        if self.win and self.win.focus_displayof() not in (self.win,self.canvas):
            self.close(False)

    def close(self,focus=True):
        if self.win is None:return
        win,self.win=self.win,None
        win.grab_release()
        win.destroy()
        if self.previous and self.previous.winfo_exists():self.previous.grab_set()
        if self.owner.winfo_exists():
            self.owner.state(['!pressed'])
            if focus:self.owner.focus_set()
