"""Three views sharing one live export configuration."""
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog

from appearance import BG, PAPER, INK, MUTED, RULE, TEAL, DEEP, MINT, FONT, BODY_SIZE, NOTE_SIZE, styles, contours, icon, ActionButton
from model import REGIONS

FORMATS = {"动画 + 图片": ("video","png"), "仅动画 (MP4)": ("video",), "仅图片 (PNG)": ("png",)}
WIDTHS = (640, 1280, 1920, 2400, 2560, 3840, 4096)
FRAME_RATES = (5, 10, 15, 24, 25, 30, 50, 60)
PAGES = ("读取布局", "设置输出格式", "检查与导出")
SUBTITLES = ("选择已保存的 .lay 文件，读取数据集和时间步。",
             "分别设置动画和图片的导出参数与保存位置。",
             "确认时间范围和文件位置，然后开始导出。")


class WorkspaceUI:
    def build(self):
        r = self.root
        r.title("Tecplot 双格式导出工具 · v1.0.2")
        r.geometry(f"{min(1150, r.winfo_screenwidth()-32)}x{min(800, r.winfo_screenheight()-80)}")
        r.minsize(min(800,r.winfo_screenwidth()-32), min(530,r.winfo_screenheight()-80))
        styles(r)
        r.option_add("*TCombobox*Listbox.font", (FONT, -BODY_SIZE))
        r.configure(bg=BG)
        self.fields, self.controls, self.groups, self.nav = {}, [], {}, []
        self.page = 0
        self.source_state = tk.StringVar(value="未读取布局")
        self.meta = tk.StringVar()
        self.status = tk.StringVar(value="请选择布局文件。")
        self.sidebar()
        host = tk.Frame(r, bg=BG)
        host.pack(side="left", fill="both", expand=True)
        self.footer(host)
        titlebar = tk.Frame(host, bg=BG)
        titlebar.pack(fill="x", padx=24, pady=(22,15))
        self.heading = ttk.Label(titlebar, style="Title.TLabel")
        self.heading.pack(anchor="w")
        self.subtitle = ttk.Label(titlebar, style="Subtitle.TLabel")
        self.subtitle.pack(anchor="w", pady=(4,0))
        self.canvas = tk.Canvas(host, bg=BG, highlightthickness=0)
        self.scroll = ttk.Scrollbar(host, command=self.canvas.yview)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=self.scroll_changed)
        self.body = tk.Frame(self.canvas, bg=BG)
        item = self.canvas.create_window(0,0,window=self.body,anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(item, width=e.width))
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        r.bind_all("<MouseWheel>", self.wheel)
        self.pages = [tk.Frame(self.body, bg=BG) for _ in PAGES]
        self.layout_page(self.pages[0])
        self.format_page(self.pages[1])
        self.review_page(self.pages[2])
        for key, var in self.fields.items():
            if key in ("exe", "layout"):
                var.trace_add("write", lambda *_: self.source_changed())
            elif key in ("start","end"):
                var.trace_add("write", lambda *_: self.refresh_time_choices())
            else:
                var.trace_add("write", lambda *_: self.preview())
        self.source_changed()
        self.show(0)

    def scroll_changed(self, first, last):
        self.scroll.set(first,last)
        if float(first) <= 0 and float(last) >= 1:
            self.scroll.pack_forget()
        elif not self.scroll.winfo_manager():
            self.scroll.pack(side="right",fill="y",before=self.canvas)

    def wheel(self, event):
        if event.widget.winfo_toplevel() == self.root and self.body.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-int(event.delta/120)*3, "units")

    def sidebar(self):
        rail = tk.Frame(self.root, width=216, bg=DEEP)
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)
        mark = tk.Frame(rail, bg=DEEP)
        mark.pack(fill="x", padx=16, pady=(27,0))
        icon(mark, "brand", "#22614E", "#C5ECD6", 32).pack(side="left")
        tk.Label(mark, text="Tecplot", font=("Segoe UI",-25,"bold"), bg=DEEP, fg=PAPER).pack(side="left", padx=8)
        tk.Label(rail, text="双格式导出工具", font=(FONT,-BODY_SIZE), bg=DEEP, fg="#C1D9CC").pack(anchor="w", padx=19, pady=(10,27))
        tk.Frame(rail,bg="#34594D",height=1).pack(fill="x",padx=18,pady=(0,16))
        for i, label in enumerate(PAGES):
            b = tk.Button(rail, anchor="w", text=f"  {i+1:02}   {label}", font=(FONT,-BODY_SIZE,"bold"),
                          command=lambda n=i: self.show(n), relief="flat", bd=0, cursor="hand2",
                          highlightthickness=0, activebackground="#376654", activeforeground=PAPER,
                          padx=9, pady=10)
            b.pack(fill="x", padx=10, pady=2)
            self.nav.append(b)
        foot = tk.Frame(rail,bg=DEEP)
        foot.pack(side="bottom",fill="x",padx=18,pady=19)
        tk.Label(foot,text="●",fg="#A7D8B8",bg=DEEP).pack(side="left")
        tk.Label(foot,textvariable=self.source_state,fg="#D3E6DA",bg=DEEP,font=(FONT,-NOTE_SIZE)).pack(side="left",padx=5)
        art = tk.Canvas(rail, height=145, width=216, bg=DEEP, highlightthickness=0)
        art.pack(side="bottom",fill="x")
        contours(art,216,145,"#326252",17)

    def footer(self, host):
        f = tk.Frame(host,bg=PAPER)
        f.pack(side="bottom",fill="x")
        tk.Frame(f,height=1,bg=RULE).pack(fill="x")
        row = tk.Frame(f,bg=PAPER)
        row.pack(fill="x",padx=18,pady=6)
        self.action = ActionButton(row, self.primary)
        self.action.pack(side="right")
        self.stop_button = ttk.Button(row, text="停止", command=self.stop)
        self.footer_row = row
        left = tk.Frame(row,bg=PAPER)
        left.pack(side="left",fill="both",expand=True,padx=(4,9))
        self.status_label = ttk.Label(left,textvariable=self.status,style="Muted.TLabel")
        self.status_label.pack(anchor="w",fill="x",expand=True)
        left.bind("<Configure>",lambda e: self.status_label.configure(wraplength=max(130,e.width-8)))
        track = tk.Frame(f,height=4,bg=RULE)
        track.pack(side="bottom",fill="x")
        self.bar = ttk.Progressbar(track)
        self.bar.place(x=0,y=0,relwidth=1,height=4)

    def card(self, parent):
        f = tk.Frame(parent,bg=PAPER,highlightbackground=RULE,highlightthickness=1,padx=16,pady=14)
        return f

    def title(self, parent, text):
        ttk.Label(parent,text=text,style="Card.TLabel").pack(anchor="w",pady=(0,10))

    def var(self, key, default):
        v = tk.BooleanVar(value=default) if isinstance(default,bool) else tk.StringVar(value=default)
        self.fields[key] = v
        return v

    def register(self, widget, state="normal", group=""):
        self.controls.append((widget,state,group))
        return widget

    def entry(self, parent, key, value, group=""):
        return self.register(ttk.Entry(parent, width=6, font=(FONT,-BODY_SIZE),
                                       textvariable=self.var(key,value)), group=group)

    def combo(self,parent,key,default,values=(),group=""):
        return self.register(ttk.Combobox(parent,width=8,height=15,font=(FONT,-BODY_SIZE),
                             values=values,textvariable=self.var(key,default)),group=group)

    def choose(self, key, kind):
        current = Path(self.fields[key].get())
        initial = current if current.is_dir() else current.parent
        options = dict(parent=self.root, initialdir=str(initial) if initial.is_dir() else None)
        if kind == "folder":
            path = filedialog.askdirectory(title="选择保存目录", **options)
        else:
            filters = [("Tecplot 布局", "*.lay")] if kind == "layout" else [("Tecplot 程序", "tec360.exe")]
            path = filedialog.askopenfilename(title="选择文件",filetypes=filters, **options)
        if path:
            self.fields[key].set(str(Path(path)))

    def path(self,parent,label,key,value,kind,group=""):
        ttk.Label(parent,text=label,style="Field.TLabel").pack(anchor="w",pady=(7,4))
        row = ttk.Frame(parent)
        row.pack(fill="x")
        field = self.entry(row,key,value,group)
        field.pack(side="left",fill="x",expand=True)
        field.bind("<Map>", lambda e:field.after_idle(lambda:field.xview_moveto(1)))
        self.fields[key].trace_add("write", lambda *_: field.after_idle(lambda:field.xview_moveto(1))
                                   if field.focus_get() != field else None)
        self.register(ttk.Button(row,text="浏览",width=4,command=lambda:self.choose(key,kind)),
                      group=group).pack(side="right",padx=(6,0))

    def layout_page(self,p):
        source = self.card(p)
        source.pack(fill="x",pady=(0,12))
        self.path(source,"布局文件 (.lay)","layout","","layout")
        self.path(source,"Tecplot 程序","exe","","exe")
        self.program_hint = tk.StringVar(value="正在查找 Tecplot…")
        ttk.Label(source,textvariable=self.program_hint,style="Muted.TLabel").pack(anchor="w",pady=(4,0))
        box = self.card(p)
        box.pack(fill="x")
        self.title(box,"布局信息")
        meta_label = ttk.Label(box,textvariable=self.meta,style="Muted.TLabel",justify="left")
        meta_label.pack(fill="x",anchor="w")
        box.bind("<Configure>", lambda e: meta_label.configure(wraplength=max(150,e.width-40)))
        self.reload_button = self.register(ttk.Button(box,text="重新读取",command=lambda: self.load_layout(refresh=True)))

    def format_page(self,p):
        selector = self.card(p)
        selector.pack(fill="x",pady=(0,10))
        ttk.Label(selector,text="输出内容",style="Field.TLabel").pack(side="left",padx=(0,14))
        self.format_mode = self.var("formats",next(iter(FORMATS)))
        self.format_choices = []
        for name in FORMATS:
            button = tk.Radiobutton(selector,text=name,variable=self.format_mode,value=name,
                                    indicatoron=False,bg=BG,fg=MUTED,selectcolor=MINT,
                                    activebackground=MINT,activeforeground=TEAL,relief="flat",
                                    offrelief="flat",bd=0,highlightthickness=0,padx=6,pady=7,
                                    cursor="hand2",font=(FONT,-BODY_SIZE))
            button.pack(side="left",fill="x",expand=True,padx=2)
            self.register(button)
            self.format_choices.append(button)
        self.execution_row = ttk.Frame(p)
        self.parallel_check = self.register(ttk.Checkbutton(
            self.execution_row,text=" 并行导出",style="Check.TCheckbutton",variable=self.var("parallel",True)))
        self.execution_hint = ttk.Label(self.execution_row,style="Muted.TLabel",wraplength=440)
        self.parallel_check.pack(side="left",padx=(8,0))
        self.execution_hint.configure(text="同时使用两个 Tecplot 进程，内存紧张时可关闭。")
        self.execution_hint.pack(side="left",fill="x",expand=True,padx=8,pady=6)
        self.execution_hint.bind("<Configure>",lambda e:self.execution_hint.configure(wraplength=max(100,e.width-4)))
        row = tk.Frame(p,bg=BG)
        self.format_cards = row
        row.pack(fill="x")
        default = Path.home()/"Documents"/"Tecplot_Output"
        boxes = []
        for i,(typ, name, sub, prefix, folder) in enumerate((
                ("video","MP4 动画","H.264 视频","VOF_Animation","Animation"),
                ("png","PNG 序列","逐帧无损图片","VOF","PNG_Sequence"))):
            box = self.card(row)
            boxes.append(box)
            head = ttk.Frame(box)
            head.pack(fill="x")
            icon(head,typ,MINT if not i else "#F4ECD9",TEAL if not i else "#856530").pack(side="left",padx=(0,8))
            head_text = ttk.Frame(head)
            head_text.pack(side="left")
            ttk.Label(head_text,text=name,style="Card.TLabel").pack(anchor="w")
            ttk.Label(head_text,text=sub,style="Muted.TLabel").pack(anchor="w")
            tk.Frame(box,bg=RULE,height=1).pack(fill="x",pady=(13,5))
            self.path(box,"保存目录",typ+"_dir",str(default/folder),"folder",typ)
            ttk.Label(box,text="文件名前缀",style="Field.TLabel").pack(anchor="w",pady=(10,4))
            self.entry(box,typ+"_prefix",prefix,typ).pack(fill="x")
            dims = ttk.Frame(box)
            dims.pack(fill="x",pady=(10,0))
            for j,(label,key,val) in enumerate([("宽度 (px)",typ+"_width","2400")] +
                                              ([("帧率 (FPS)","fps","15")] if not i else [])):
                dims.columnconfigure(j,weight=1,uniform="dims")
                ttk.Label(dims,text=label,style="Field.TLabel").grid(row=0,column=j,sticky="w")
                self.combo(dims,key,val,FRAME_RATES if key=="fps" else WIDTHS,typ).grid(
                    row=1,column=j,sticky="ew",pady=(4,0),padx=(0,6 if j==0 and not i else 0))
            aa = ttk.Frame(box)
            aa.pack(fill="x",pady=(12,0))
            self.register(ttk.Checkbutton(aa,text=" 抗锯齿",style="Check.TCheckbutton",
                          variable=self.var(typ+"_aa",True)),group=typ).pack(side="left")
            ss = self.entry(aa,typ+"_ss","2",typ+"_aa")
            ss.configure(width=3)
            ss.pack(side="right")
            ttk.Label(aa,text="采样倍数",style="Muted.TLabel").pack(side="right",padx=5)
        def layout(*_):
            active = FORMATS[self.format_mode.get()]
            wide = len(active)==2 and row.winfo_width() >= 680
            for j,(fmt,box) in enumerate(zip(("video","png"),boxes)):
                if fmt not in active:
                    box.grid_remove()
                    continue
                box.grid(row=0 if wide else active.index(fmt),column=j if wide else 0,sticky="nsew",
                         padx=((0,5) if j==0 else (5,0)) if wide else 0,pady=(0,10))
            row.columnconfigure(0,weight=1,uniform="cards")
            row.columnconfigure(1,weight=int(wide),uniform="cards" if wide else "")
            for button in self.format_choices:
                chosen = button.cget("value") == self.format_mode.get()
                button.configure(fg=TEAL if chosen else MUTED,font=(FONT,-BODY_SIZE,"bold" if chosen else "normal"))
        row.bind("<Configure>",layout)
        self.format_mode.trace_add("write",layout)
        layout()

    def review_page(self,p):
        box = self.card(p)
        box.pack(fill="x",pady=(0,10))
        self.title(box,"导出范围")
        reg = ttk.Frame(box)
        reg.pack(fill="x")
        self.register(ttk.Combobox(reg,textvariable=self.var("region","Current Frame"),values=list(REGIONS),font=(FONT,-BODY_SIZE),
                      width=15,state="readonly"),"readonly").pack(side="left")
        self.region_help = tk.StringVar()
        help_label = ttk.Label(reg,textvariable=self.region_help,style="Muted.TLabel",wraplength=260)
        help_label.pack(side="left",fill="x",expand=True,padx=10)
        help_label.bind("<Configure>",lambda e:help_label.configure(wraplength=max(100,e.width-4)))
        times = ttk.Frame(box)
        times.pack(fill="x",pady=(10,0))
        self.time_boxes = {}
        for j,(label,key,val) in enumerate((("起始时间步","start",""),("结束时间步","end",""),("时间步间隔","step","1"))):
            times.columnconfigure(j,weight=1,uniform="time")
            ttk.Label(times,text=label,style="Field.TLabel").grid(row=0,column=j,sticky="w")
            if key=="step":
                field = self.entry(times,key,val)
            else:
                field = ttk.Combobox(times,width=10,height=18,font=(FONT,-BODY_SIZE),
                                     textvariable=self.var(key,val),state="disabled")
                self.time_boxes[key] = field
            field.grid(row=1,column=j,sticky="ew",padx=(0,8),pady=(3,0))
        result = self.card(p)
        result.pack(fill="x")
        self.title(result,"输出清单")
        self.review = tk.StringVar()
        summary = ttk.Label(result,textvariable=self.review,justify="left",style="Muted.TLabel")
        summary.pack(anchor="w",fill="x")
        result.bind("<Configure>",lambda e:summary.configure(wraplength=max(100,e.width-40)))
        links = ttk.Frame(result)
        links.pack(fill="x",pady=(12,0))
        self.folder_buttons = {}
        for kind in ("MP4","PNG"):
            b = ttk.Button(links,text="打开 "+kind+" 目录",command=lambda k=kind:self.open_file(self.last_dirs[k]))
            b.pack(side="left",padx=(0,6))
            self.folder_buttons[kind]=b
        self.log_button = ttk.Button(links,text="打开日志",command=lambda:self.open_file(self.logpath))
        self.log_button.pack(side="left")

    def show(self,n):
        self.page = n
        self.heading.configure(text=PAGES[n])
        self.subtitle.configure(text=SUBTITLES[n])
        for i,w in enumerate(self.pages):
            w.pack_forget()
            self.nav[i].configure(bg="#315D4F" if n==i else DEEP,fg=PAPER if n==i else "#C3D8CC")
        self.pages[n].pack(fill="x",padx=24,pady=(0,18))
        self.canvas.yview_moveto(0)
        self.preview()

