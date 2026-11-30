import ctypes
import multiprocessing as mp
import os
import queue
import sys
import threading
import tkinter as tk
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

from model import Options, REGIONS
from worker import serve
from discovery import discover
from workspace_ui import WorkspaceUI, FORMATS


class Window(WorkspaceUI):
    def __init__(self,root):
        self.root = root
        self.ctx = mp.get_context("spawn")
        self.proc = self.pipe = self.cancel = self.info = self.options = None
        self.busy = self.closing = self.disconnecting = self.exporting = False
        self.last_dirs = {}
        self.time_labels = ()
        self.time_indices = {}
        self.setting_times = False
        self.search_results = queue.SimpleQueue()
        self.searching = False
        self.logpath = ""
        icon_file = sys.executable if getattr(sys, "frozen", False) else str(Path(__file__).with_name("TecplotExporter.ico"))
        if Path(icon_file).is_file():
            root.iconbitmap(default=icon_file)
        self.build()
        self.search_local()
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(100,self.poll)

    def search_local(self):
        if self.searching or self.closing:
            return
        self.searching = True
        def search():
            try:
                result = discover()
            except Exception:
                result = ""
            self.search_results.put(result)
        threading.Thread(target=search,daemon=True).start()

    def detected(self,exe):
        self.searching = False
        self.program_hint.set("已找到本机 Tecplot 安装。" if exe else "可手动浏览选择 tec360.exe。")
        if exe and not self.fields["exe"].get() and not self.busy and not self.info:
            self.fields["exe"].set(exe)

    def set_info(self,info):
        self.info = info
        times = info["times"] if info else ()
        self.time_labels = tuple(f"{i} · {t}" for i,t in enumerate(times,1))
        self.time_indices = {label:i for i,label in enumerate(self.time_labels)}
        self.setting_times = True
        try:
            self.fields["start"].set(self.time_labels[0] if times else "")
            self.fields["end"].set(self.time_labels[-1] if times else "")
        finally:
            self.setting_times = False
        self.refresh_time_choices()

    def refresh_time_choices(self):
        if self.setting_times:
            return
        start = self.time_indices.get(self.fields["start"].get(),0)
        end = self.time_indices.get(self.fields["end"].get(),len(self.time_labels)-1)
        self.time_boxes["start"].configure(values=self.time_labels[:end+1])
        self.time_boxes["end"].configure(values=self.time_labels[start:])
        self.preview()

    def source_changed(self):
        self.set_info(None)
        self.source_state.set("未读取布局")
        self.meta.set("读取布局后，这里会显示数据集名称、时间步数和可导出时间范围。")
        self.status.set("可以读取布局。" if self.fields["layout"].get() else "请选择布局文件。")
        if self.proc and self.proc.is_alive() and self.pipe and not self.disconnecting:
            self.disconnecting = True
            self.pipe.send(("close",{}))
        self.reload_button.pack_forget()
        self.preview()

    def config(self):
        v = {k:t.get() for k,t in self.fields.items()}
        active = FORMATS[v["formats"]]
        video, png = "video" in active, "png" in active
        def num(key, default, enabled):
            try:
                return int(v[key]) if enabled else default
            except ValueError:
                raise ValueError("宽度、帧率、采样倍数和时间步间隔须为整数。") from None
        def time_value(key):
            if not self.info:
                return None
            if v[key] not in self.time_indices:
                raise ValueError("请从已读取的时间步中选择起点和终点。")
            return self.info["times"][self.time_indices[v[key]]]
        return Options(output="", video_dir=v["video_dir"], png_dir=v["png_dir"],
            video=video, images=png, video_prefix=v["video_prefix"], png_prefix=v["png_prefix"],
            parallel=video and png and v["parallel"],
            video_width=num("video_width",2400,video), png_width=num("png_width",2400,png),
            fps=num("fps",15,video), video_ss=num("video_ss",1,video and v["video_aa"]),
            png_ss=num("png_ss",1,png and v["png_aa"]), region=v["region"],
            start=time_value("start"), end=time_value("end"), step=num("step",1,True))

    def preview(self):
        self.region_help.set(REGIONS[self.fields["region"].get()][1])
        for box in self.time_boxes.values():
            box.configure(state="readonly" if self.info and not self.busy else "disabled")
        active = FORMATS[self.format_mode.get()]
        if len(active)==2:
            self.execution_row.pack(fill="x",before=self.format_cards,pady=(0,10))
        else:
            self.execution_row.pack_forget()
        for widget, state, group in self.controls:
            enabled = not self.busy
            if group:
                enabled = enabled and group.split("_")[0] in active
                if group.endswith("_aa"):
                    enabled = enabled and self.fields[group].get()
            widget.configure(state=state if enabled else "disabled")
        self.log_button.configure(state="normal" if self.logpath else "disabled")
        for kind, b in self.folder_buttons.items():
            key = "video" if kind=="MP4" else "png"
            available = (key in active and kind in self.last_dirs and
                         Path(self.fields[key+"_dir"].get()) == self.last_dirs[kind])
            b.configure(state="normal" if available else "disabled")
        valid = False
        try:
            opts = self.config()
            lines = []
            if self.info:
                times = self.info["times"]
                indices = opts.selection(times)
                lines.append(f"{len(indices)} 帧    ·    {times[indices[0]]:g} ～ {times[indices[-1]]:g}    ·    {opts.region}")
                valid = True
            else:
                lines.append("读取布局后可计算导出帧数。")
            if opts.video and opts.images:
                lines.append("执行方式    " + ("双进程并行" if opts.parallel else "顺序导出"))
            if opts.video:
                lines += [f"MP4   ·   {opts.video_width} px   ·   {opts.fps} FPS",str(opts.target("MP4"))]
            if opts.images:
                lines += [f"PNG   ·   {opts.png_width} px   ·   连续编号",str(opts.target("PNG"))]
            if not opts.video and not opts.images:
                lines.append("请至少启用一种输出格式。")
            self.review.set("\n".join(lines))
        except ValueError as exc:
            self.review.set(str(exc))
        if self.exporting:
            label, enabled = "正在导出", False
        elif self.page == 0 and not self.info:
            label = "读取布局"
            enabled = all(self.fields[k].get().strip() for k in ("layout","exe"))
        elif self.page < 2:
            label, enabled = ("设置输出格式  →" if self.page == 0 else "检查与导出  →"), True
        elif not self.info:
            label, enabled = "选择布局文件  →", True
        else:
            label, enabled = "开始导出", valid
        self.action.set(label,enabled and not self.busy)

    def primary(self):
        if self.busy:
            return
        if self.page == 0 and not self.info:
            self.load_layout()
        elif self.page < 2:
            self.show(self.page+1)
        elif not self.info:
            self.show(0)
        else:
            self.start()

    def working(self,text):
        self.busy = True
        self.status.set(text)
        self.bar.stop()
        self.bar.configure(mode="indeterminate")
        self.bar.start(40)
        self.stop_button.pack(side="right",before=self.action,padx=(2,5))
        self.stop_button.configure(state="normal")
        self.preview()

    def idle(self,text):
        self.busy = self.exporting = False
        self.stop_button.pack_forget()
        self.bar.stop()
        self.bar.configure(mode="determinate",maximum=100,value=0)
        self.action.animate("idle")
        self.status.set(text)
        self.preview()

    def load_layout(self, refresh=False):
        if self.closing:
            return
        if self.proc and self.proc.is_alive():
            if not self.disconnecting and self.pipe:
                self.pipe.send(("close",{}))
                self.disconnecting = True
            self.working("正在关闭上一次读取的布局…")
            self.root.after(150,self.load_layout,refresh)
            return
        try:
            src = {k:self.fields[k].get() for k in ("exe","layout")}
            if not all(Path(path).is_file() for path in src.values()):
                raise ValueError("请选择有效的 tec360.exe 和 .lay 文件。")
            src["refresh"] = refresh
            self.set_info(None)
            self.reload_button.pack_forget()
            self.disconnecting = False
            if self.pipe:
                self.pipe.close()
            self.pipe, child = self.ctx.Pipe()
            self.cancel = self.ctx.Event()
            self.proc = self.ctx.Process(target=serve,args=(child,src,self.cancel))
            self.proc.start()
            child.close()
            self.source_state.set("正在读取")
            self.working("正在读取布局和时间序列…")
        except Exception as exc:
            self.source_state.set("未读取布局")
            self.idle(str(exc))

    def start(self):
        if self.busy or not self.info:
            return
        self.options = self.config()
        self.parallel_run = False
        self.run_notice = ""
        self.frame_counts = {"MP4":0, "PNG":0}
        self.cancel.clear()
        self.exporting = True
        self.action.animate("running")
        self.working("正在检查保存目录及同名文件…")
        self.pipe.send(("check", {"options":asdict(self.options)}))

    def checked(self,conflicts,tail):
        if self.cancel.is_set() or self.closing:
            self.idle("已取消检查。")
            return
        if conflicts:
            dialog = tk.Toplevel(self.root)
            dialog.title("输出文件冲突")
            dialog.transient(self.root)
            dialog.grab_set()
            box = ttk.Frame(dialog,padding=18)
            box.pack()
            ttk.Label(box,text=f"发现 {len(conflicts)} 个同名文件",style="Card.TLabel").pack(anchor="w")
            ttk.Label(box,text="\n".join(list(conflicts)[:3]),wraplength=520).pack(anchor="w",pady=8)
            if tail:
                ttk.Label(box,text="旧图片序列更长，请修改目录或前缀。").pack(anchor="w")
            buttons = ttk.Frame(box)
            buttons.pack()
            choice = []
            def pick(value):
                choice.append(value)
                dialog.destroy()
            for label,value in (("新建子目录","new"),("返回修改","edit"),("覆盖同名文件","replace")):
                ttk.Button(buttons,text=label,command=lambda v=value:pick(v),
                           state="disabled" if tail and value=="replace" else "normal").pack(side="left",padx=3)
            self.root.wait_window(dialog)
            if not choice or choice[0]=="edit":
                self.idle("请修改文件名前缀或保存目录。")
                self.show(1)
                return
            if choice[0]=="new":
                sub = datetime.now().strftime("Run_%Y%m%d_%H%M%S_%f")
                for kind,directory in self.options.destinations().items():
                    key = "video_dir" if kind=="MP4" else "png_dir"
                    dest = str(directory/sub)
                    setattr(self.options,key,dest)
                    self.fields[key].set(dest)
                conflicts = {}
        self.pipe.send(("run",{"options":asdict(self.options),"overwrite":conflicts}))

    def stop(self):
        if self.cancel:
            self.cancel.set()
            self.status.set("已请求停止，正在等待当前操作结束…")
            self.stop_button.configure(state="disabled")

    def event(self,event,value):
        if event=="ready":
            if self.disconnecting or self.closing:
                return
            self.set_info(value)
            ts = value["times"]
            self.source_state.set("布局已就绪")
            self.meta.set(f"{value['title']}    ·    Tecplot {value['version']}\n"
                          f"{len(ts)} 个时间步    ·    {ts[0]:g} ～ {ts[-1]:g}\n{value['layout']}")
            self.reload_button.pack(anchor="w",pady=(10,0))
            self.idle(f"布局已就绪，共 {len(ts)} 个时间步。")
        elif event=="stopped":
            self.idle("已停止，可重新选择时间步继续导出。")
        elif event=="checked":
            self.source_state.set("布局已就绪")
            self.checked(*value)
        elif event=="execution":
            self.parallel_run = value["parallel"]
            self.run_notice = value["notice"]
            if self.run_notice:
                self.status.set(self.run_notice)
        elif event=="progress":
            kind,n,total = value
            if self.cancel.is_set():
                return
            if self.parallel_run:
                self.frame_counts[kind] = n
                self.status.set("并行导出    " + "    ·    ".join(
                    f"{fmt}  {count}/{total} 帧" for fmt,count in self.frame_counts.items()))
                self.bar.stop()
                self.bar.configure(mode="determinate",maximum=2*total,value=sum(self.frame_counts.values()))
                return
            prefix = "顺序导出    " if self.run_notice else "正在导出 "
            self.status.set(f"{prefix}{kind}    ·    {n} / {total} 帧")
            self.bar.stop()
            self.bar.configure(mode="determinate",maximum=total,value=n)
        elif event=="message":
            self.status.set(value.splitlines()[0])
        elif event=="log":
            self.logpath = value
            self.last_dirs = self.options.destinations()
            self.preview()
        elif event=="result":
            status = value["status"]
            self.idle(value.get("notice","") + ("导出完成" if status=="完成" else status) + "    " + "  /  ".join(value["results"]))
            if status=="完成":
                self.bar.configure(value=100)
                self.action.animate("success")
            elif value["errors"] and not self.closing:
                self.source_state.set("等待重试")
                messagebox.showwarning(status,"\n".join(value["errors"]),parent=self.root)
        elif event in ("fatal","error"):
            if event=="fatal":
                self.set_info(None)
                self.source_state.set("未读取布局")
                self.reload_button.pack_forget()
            elif self.info:
                self.source_state.set("等待重试")
            self.idle(value.splitlines()[0])
            if not self.closing and not (self.cancel and self.cancel.is_set()):
                messagebox.showwarning("任务提示",value,parent=self.root)

    def poll(self):
        if self.searching and not self.closing:
            try:
                result = self.search_results.get_nowait()
            except queue.Empty:
                pass
            else:
                self.detected(result)
        try:
            while self.pipe and self.pipe.poll():
                self.event(*self.pipe.recv())
        except (EOFError,OSError):
            if self.pipe:
                self.pipe.close()
                self.pipe = None
            self.set_info(None)
            self.source_state.set("未读取布局")
            self.reload_button.pack_forget()
            if self.busy and not self.disconnecting:
                self.idle("后台进程已退出，请重新读取布局。")
            self.preview()
        if self.closing and (not self.proc or not self.proc.is_alive()):
            self.root.destroy()
        else:
            self.root.after(100,self.poll)

    def open_file(self,path):
        try:
            os.startfile(path)
        except OSError as exc:
            messagebox.showwarning("无法打开",str(exc),parent=self.root)

    def close(self):
        if self.closing:
            return
        if self.busy and not messagebox.askyesno("停止并关闭","停止当前任务并关闭后台 Tecplot 进程？",parent=self.root):
            return
        self.closing = True
        if self.proc and self.proc.is_alive():
            self.stop()
            try:
                if self.pipe:
                    self.pipe.send(("close",{}))
            except (BrokenPipeError,OSError):
                pass
            self.status.set("正在关闭后台进程…")
        else:
            self.root.destroy()


if __name__=="__main__":
    mp.freeze_support()
    ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    Window(root)
    root.mainloop()

