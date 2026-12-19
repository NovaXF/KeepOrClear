"""Shared desktop colors, help bubbles and compact controls."""
import tkinter as tk
BG='#F3F6FA'
WHITE='#FFFFFF'
INK='#0F172A'
MUTED='#526274'
LINE='#D8E1EC'
ACCENT='#2563EB'
HOVER='#1D4ED8'
TINT='#EAF3FF'
SELECT='#DCEEFF'
ALT='#F9FBFE'
GREEN='#08795D'
RED='#BA362D'

class Hint:
    def __init__(self,widget,body):
        self.widget=widget
        self.body=body
        self.window=self.timer=None
        for event in ('<Leave>','<FocusOut>','<Unmap>','<Destroy>','<Escape>','<MouseWheel>'):
            widget.bind(event,self.hide,add='+')
    def hide(self,event=None):
        if self.timer:
            self.widget.after_cancel(self.timer)
            self.timer=None
        if self.window:
            self.window.destroy()
            self.window=None
    def defer(self,x,y,body=None):
        self.hide()
        if body:self.body=body
        self.timer=self.widget.after(280,lambda:self.show(x,y))
    def show(self,x,y):
        self.hide()
        if not self.widget.winfo_ismapped():return
        body=self.body() if callable(self.body) else self.body
        if not body:return
        w=self.window=tk.Toplevel(self.widget)
        w.withdraw();w.overrideredirect(True)
        w.transient(self.widget.winfo_toplevel())
        tk.Label(w,text=body,justify='left',bg='#21344E',fg=WHITE,font=('Microsoft YaHei UI',10),
                 padx=12,pady=9,wraplength=335).pack()
        w.update_idletasks()
        x=max(6,min(x,w.winfo_screenwidth()-w.winfo_reqwidth()-10))
        if y+w.winfo_reqheight()>w.winfo_screenheight()-15:y-=w.winfo_reqheight()+42
        w.geometry(f'+{x}+{max(6,y)}')
        w.deiconify();w.lift()

def help_icon(parent,body):
    b=tk.Label(parent,text='?',font=('Segoe UI',10,'bold'),width=2,bg=TINT,fg=ACCENT,bd=0,padx=0,pady=0,
               cursor='question_arrow',takefocus=1,highlightthickness=0)
    hint=b.hint=Hint(b,body)
    def locate(event):
        x=b.winfo_rootx();y=b.winfo_rooty()+b.winfo_height()+4
        if event.type==tk.EventType.Enter:hint.defer(x,y)
        else:hint.show(x,y)
    for seq in ('<Enter>','<Button-1>','<FocusIn>','<Return>','<space>'):b.bind(seq,locate)
    return b

def heading(parent,title,body,size=10):
    bar=tk.Frame(parent,bg=parent['bg'])
    tk.Label(bar,text=title,bg=parent['bg'],fg=INK,font=('Microsoft YaHei UI',size,'bold')).pack(side='left')
    if body:help_icon(bar,body).pack(side='left',padx=7)
    return bar

def style_desktop(style):
    style.configure('Treeview',background=WHITE,fieldbackground=WHITE,foreground=INK,
                    bordercolor=LINE,lightcolor=WHITE,darkcolor=WHITE,borderwidth=1)
    style.configure('Treeview.Heading',font=('Microsoft YaHei UI',9,'bold'),background=BG,foreground=MUTED,
                    padding=(4,5),borderwidth=0,relief='flat')
    style.map('Treeview.Heading',background=[('active',TINT)])
    style.map('Treeview',background=[('selected',SELECT)],foreground=[('selected','#143F81')])
    style.map('TEntry',bordercolor=[('focus',ACCENT)])
    style.map('TCombobox',bordercolor=[('focus',ACCENT),('active','#A7C5F5')])
