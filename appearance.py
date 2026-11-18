"""Drawing and styles for the native desktop interface."""
import math
import time
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageTk

BG = "#F4F6F4"
PAPER = "#FFFFFF"
INK = "#203831"
MUTED = "#526B61"
RULE = "#D8E1DA"
TEAL = "#166650"
DEEP = "#143D34"
MINT = "#DEF1E6"
FONT = "Microsoft YaHei UI"
BODY_SIZE = 19
NOTE_SIZE = 17


def styles(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=(FONT, -BODY_SIZE), background=PAPER, foreground=INK)
    for name, size, weight, fg, bg in [
            ("Title", 32, "bold", INK, BG), ("Subtitle", 18, "normal", MUTED, BG),
            ("Card", 22, "bold", INK, PAPER), ("Muted", NOTE_SIZE, "normal", MUTED, PAPER),
            ("Meta", NOTE_SIZE, "normal", MUTED, BG), ("Field", 18, "bold", INK, PAPER)]:
        style.configure(name + ".TLabel", font=(FONT, -size, weight), foreground=fg, background=bg)
    for name in ("TEntry", "TCombobox"):
        style.configure(name, fieldbackground="#FBFCFA", bordercolor=RULE, lightcolor=RULE,
                        darkcolor=RULE, padding=(9, 6), arrowsize=12)
        style.map(name, bordercolor=[("focus", TEAL)], fieldbackground=[("disabled", "#F1F3F1"),
                  ("readonly", "#FBFCFA")], foreground=[("disabled", "#718078")])
    style.configure("TButton", background="#F0F4F0", bordercolor=RULE, lightcolor=RULE,
                    darkcolor=RULE, relief="flat", padding=(12, 6), focusthickness=0)
    style.map("TButton", background=[("pressed", "#CCE2D5"), ("active", "#E1ECE3")],
              bordercolor=[("focus", TEAL)])
    style.configure("TCheckbutton", indicatorbackground=PAPER, indicatorforeground=PAPER,
                    indicatorcolor=PAPER, padding=2, focuscolor=TEAL)
    style.map("TCheckbutton", indicatorbackground=[("selected", TEAL)],
              foreground=[("disabled", "#728078")], background=[("active", PAPER)])
    style.configure("Horizontal.TProgressbar", troughcolor="#E3EAE4", background=TEAL,
                    borderwidth=0, lightcolor=TEAL, darkcolor=TEAL, thickness=4)
    style.configure("Vertical.TScrollbar", arrowsize=9, background="#DFE7E1", troughcolor=BG,
                    borderwidth=0, relief="flat")
    # Put an antialiased indicator into ttk's native keyboard-operable control.
    states = []
    for selected, disabled in ((False,False),(True,False),(False,True),(True,True)):
        img = Image.new("RGBA",(68,72))
        d = ImageDraw.Draw(img)
        accent = "#9AAEA2" if disabled else TEAL
        d.rounded_rectangle((1,2,66,68),radius=14,fill=accent if selected else PAPER,
                            outline=accent if selected else "#A3B5A8",width=4)
        if selected:
            d.line((15,33,28,46,53,19),fill=PAPER,width=8,joint="curve")
        states.append(ImageTk.PhotoImage(img.resize((17,18),Image.Resampling.LANCZOS)))
    root.indicators = states
    style.element_create("Check.indicator","image",states[0],("disabled","selected",states[3]),
                         ("disabled",states[2]),("selected",states[1]),sticky="w")
    style.layout("Check.TCheckbutton",[("Checkbutton.padding",{"sticky":"nswe","children":[
        ("Check.indicator",{"side":"left","sticky":"w"}),("Checkbutton.focus",{"side":"left","children":[
            ("Checkbutton.label",{"sticky":"nswe"})]})]})])
    style.configure("Check.TCheckbutton",padding=(2,3),font=(FONT,-NOTE_SIZE))


def contours(canvas, width, height, color, count):
    """Draw nested field contours in the sidebar's own coordinate space."""
    for i in range(count):
        pts = []
        for n in range(121):
            t = 2 * math.pi * n / 120
            r = (0.17 + i * .047) * (1 + .15 * math.sin(3*t + .7) + .08 * math.sin(2*t - .6))
            x, y = r * math.cos(t), r * math.sin(t)
            pts.extend((width * (.77 + 1.12*x - .25*y), height * (.70 + .30*x + 1.12*y)))
        canvas.create_line(*pts, fill=color, width=1, smooth=True)


def icon(parent, kind, bg, fg, size=36):
    c = tk.Canvas(parent, width=size, height=size, bg=bg, highlightthickness=0)
    def line(*coords):
        c.create_line(*(v*size/32 for v in coords), fill=fg, width=1.7, joinstyle="round", capstyle="round")
    if kind == "video":
        line(6,10,20,10,20,23,6,23,6,10)
        line(20,14,26,11,26,22,20,19)
    elif kind == "png":
        line(6,8,26,8,26,24,6,24,6,8)
        line(7,22,13,16,17,20,20,17,25,23)
        c.create_oval(size*.60, size*.35, size*.70, size*.45, fill=fg, outline="")
    else:
        for k in range(3):
            line(5,13+4*k,12,9+4*k,19,12+4*k,27,7+4*k)
    return c


class ActionButton(tk.Canvas):
    def __init__(self, parent, command):
        super().__init__(parent, width=192, height=60, bg=PAPER, highlightthickness=0,
                         takefocus=True)
        self.command = command
        self.label, self.enabled, self.hot = "", False, False
        self.phase, self.started, self.timer = "idle", 0, None
        self.bind("<Enter>", lambda e: self.hover(True))
        self.bind("<Leave>", lambda e: self.hover(False))
        self.bind("<ButtonPress-1>", lambda e: self.focus_set())
        self.bind("<ButtonRelease-1>", lambda e: self.activate() if
                  0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height() else None)
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda e: self.activate())
        for key in ("<FocusIn>", "<FocusOut>", "<Configure>"):
            self.bind(key, lambda e: self.draw())

    def activate(self):
        if self.enabled and self.phase == "idle":
            self.command()

    def hover(self, value):
        self.hot = value
        self.draw()

    def set(self, label, enabled):
        self.label, self.enabled = label, bool(enabled)
        self.configure(cursor="hand2" if enabled else "arrow")
        self.draw()

    def animate(self, phase):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        self.phase, self.started = phase, time.monotonic()
        self.tick()

    def tick(self):
        self.timer = None
        if self.phase == "success" and time.monotonic() - self.started > 1.55:
            self.phase = "idle"
        self.draw()
        if self.phase != "idle":
            self.timer = self.after(20, self.tick)

    def draw(self):
        self.delete("all")
        cx, cy = self.winfo_width()/2, self.winfo_height()/2
        if cx < 4:
            return
        t = time.monotonic() - self.started
        phase = self.phase
        half = cx - 28
        if phase == "running":
            half *= (1-min(t/.24, 1))**3
        elif phase == "success":
            half = 0
        fill = (TEAL if phase != "idle" or self.enabled else "#DCE6DE")
        if self.hot and self.enabled and phase == "idle":
            fill = "#10503E"
        if phase == "idle" and self.focus_get() is self:
            self.create_line(cx-half, cy, cx+half, cy, width=45, capstyle="round", fill="#91BBA8")
        # A round-ended stroke contracts smoothly into an exact circle.
        if half > .5:
            self.create_line(cx-half, cy, cx+half, cy, width=39, capstyle="round", fill=fill)
        else:
            self.create_oval(cx-20, cy-20, cx+20, cy+20, fill=fill, outline="")
        if phase == "idle":
            self.create_text(cx, cy, text=self.label, font=(FONT,-BODY_SIZE,"bold"),
                             fill=PAPER if self.enabled else "#586D60")
        elif phase == "running" and t >= .20:
            self.create_arc(cx-9,cy-9,cx+9,cy+9, start=-t*270, extent=253,
                            style="arc", width=2, outline=PAPER)
        elif phase == "success":
            p = min(1, t/.34)
            a, b, end = (cx-9,cy), (cx-3,cy+6), (cx+10,cy-7)
            if p < .32:
                self.create_line(*a, a[0]+6*p/.32, a[1]+6*p/.32, width=3, fill=PAPER, capstyle="round")
            else:
                q = (p-.32)/.68
                self.create_line(*a,*b,b[0]+13*q,b[1]-13*q, width=3, fill=PAPER,
                                 joinstyle="round", capstyle="round")
            q = (t-.32)/.52
            if 0 < q < 1:
                for i in range(12):
                    angle = i*math.tau/12 + .12
                    dx, dy = math.cos(angle), math.sin(angle)
                    dist = 23 + 19*q
                    x, y = cx + dx*dist*1.35, cy + dy*dist*.67
                    self.create_line(x,y,x+dx*(1-q)*6,y+dy*(1-q)*4,
                                     fill=("#519A7C","#AE8439","#77A7AC")[i%3],
                                     width=max(1,3*(1-q)), capstyle="round")

