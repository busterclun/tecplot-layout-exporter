"""A private, licensed tec360 -b session. One layout load per connection."""
import ctypes
from contextlib import contextmanager
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from model import Cancelled, REGIONS, check_times


def extend(command, addon="extendmcr"):
    return f"$!EXTENDEDCOMMAND COMMANDPROCESSORID='{addon}' COMMAND='{command}'"


def append(file, value):
    return extend(f'FILE.APPENDSTRING "{file}" "{value}"')


def version_of(exe):
    api = ctypes.windll.version
    size = api.GetFileVersionInfoSizeW(str(exe), None)
    data = ctypes.create_string_buffer(size)
    ptr = ctypes.c_void_p()
    length = ctypes.c_uint()
    if size and api.GetFileVersionInfoW(str(exe), 0, size, data):
        if api.VerQueryValueW(data, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            fields = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_uint32))
            major = fields[2]
            return f"{major >> 16} R{major & 65535}"
    return exe.parent.parent.name


FIELDS = ("fmt", "first", "stride", "count", "width", "fps", "ss", "region", "dest")


def session_macro(layout):
    # Only the absolute input path is inserted. Job values travel as data files.
    # A separate ready marker publishes the fully flushed request.
    lines = [
        "#!MC 1410", f'$!OPENLAYOUT R"({layout})"',
        extend("QUERY.NUMTIMESTEPS NSTEPS", "extend time mcr"),
        append("meta.txt", "|DATASETTITLE|"), append("meta.txt", "|NSTEPS|"),
        "$!IF |NSTEPS| > 0", "$!LOOP |NSTEPS|",
        extend("QUERY.TIMEATSTEP |LOOP| T", "extend time mcr"),
        append("meta.txt", "|T%.17g|"), "$!ENDLOOP", "$!ENDIF",
        append("ready", "1"),
        "$!LOOP 2147483647", "$!VARSET |REQ| = |LOOP|",
        "$!LOOP 2147483647",
        extend('QUERY.FILEEXISTS "quit" EXITNOW'),
        '$!IF "|EXITNOW|" == "YES"', "$!QUIT", "$!ENDIF",
        extend('QUERY.FILEEXISTS "job|REQ%d|.ready" HASJOB'),
        '$!IF "|HASJOB|" == "YES"', "$!BREAK", "$!ENDIF",
        "$!DELAY 1", "$!ENDLOOP",
    ]
    for i, field in enumerate(FIELDS, 1):
        lines.append(extend(f'FILE.READSTRING "job|REQ%d|.txt" {i} {field}'))
    lines += [
        '$!IF "|fmt|" == "MP4"',
        '$!EXPORTSETUP EXPORTFORMAT=MPEG4 EXPORTFNAME="|dest|/video.mp4" ANIMATIONSPEED=|fps|',
        "$!ELSE", "$!EXPORTSETUP EXPORTFORMAT=PNG CONVERTTO256COLORS=NO", "$!ENDIF",
        "$!EXPORTSETUP IMAGEWIDTH=|width| EXPORTREGION=|region|",
        "$!IF |ss| > 1", "$!EXPORTSETUP USESUPERSAMPLEANTIALIASING=YES SUPERSAMPLEFACTOR=|ss|",
        "$!ELSE", "$!EXPORTSETUP USESUPERSAMPLEANTIALIASING=NO", "$!ENDIF",
        "$!LOOP |count|", "$!VARSET |FRAMEINDEX| = |LOOP|",
        extend('QUERY.FILEEXISTS "stop|REQ%d|" STOPNOW'), '$!IF "|STOPNOW|" == "YES"',
        "$!BREAK", "$!ENDIF",
        "$!VARSET |TINDEX| = (|first| + (|FRAMEINDEX| - 1) * |stride|)",
        extend("SET.CURTIMESTEP |TINDEX%d|", "extend time mcr"),
        '$!IF "|fmt|" == "MP4"', "$!IF |FRAMEINDEX| == 1", "$!EXPORTSTART",
        "$!ELSE", "$!EXPORTNEXTFRAME", "$!ENDIF", "$!ELSE",
        '$!EXPORTSETUP EXPORTFNAME="|dest|/frame_|FRAMEINDEX%06d|.png"', "$!EXPORT",
        "$!ENDIF", append("progress|REQ%d|.txt", "|FRAMEINDEX%d|"),
        "$!ENDLOOP", '$!IF "|EXPORTISRECORDING|" == "YES"', "$!EXPORTFINISH", "$!ENDIF",
        append("done|REQ%d|", "1"), "$!ENDLOOP",
    ]
    return "\n".join(lines) + "\n"


def fluent_files(raw):
    if raw.count(b"'Fluent Data Loader'") != 1 or raw.lower().count(b'$!readdataset') != 1:
        return None
    pattern = rb'("MultipleCaseAndData"\s+"FILELIST_Files"\s+)"(\d+)"((?:\s+"[^"\r\n]+\.(?:cas|dat)(?:\.h5)?")+)'
    match = re.search(pattern, raw, re.I)
    if not match:
        return None
    paths = re.findall(rb'"([^"]+)"', match[3])
    if len(paths) != int(match[2]) or len(paths) % 2 or any(
        not re.search(rb'\.cas(?:\.h5)?$', a, re.I) or not re.search(rb'\.dat(?:\.h5)?$', b, re.I)
        for a, b in zip(paths[::2], paths[1::2])
    ):
        return None
    return match, paths


def fluent_range_layout(layout, count, indices):
    """Keep relative references valid by placing the disposable copy beside its source."""
    raw = layout.read_bytes()
    parsed = fluent_files(raw)
    if not parsed:
        return None
    match, paths = parsed
    if len(paths) != count * 2:
        return None
    chosen = [path for i in indices for path in paths[2*i:2*i+2]]
    replacement = match[1] + b'"' + str(len(chosen)).encode() + b'"'
    replacement += b''.join(b' "' + path + b'"' for path in chosen)
    try:
        tmp = tempfile.NamedTemporaryFile(prefix=".tec_range_", suffix=".lay", dir=layout.parent, delete=False)
    except PermissionError:
        return None
    try:
        with tmp:
            tmp.write(raw[:match.start()] + replacement + raw[match.end():])
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise
    return Path(tmp.name)


class MacroSession:
    def __init__(self, source, cancel, expected=None, indices=None):
        self.exe = Path(source["exe"]).resolve(strict=True)
        self.layout = Path(source["layout"]).resolve(strict=True)
        self.layout_stamp = self.layout.stat().st_mtime_ns
        if self.exe.name.lower() != "tec360.exe" or self.layout.suffix.lower() != ".lay":
            raise ValueError("请分别选择 tec360.exe 和已保存的 .lay 文件。")
        self.cancel = cancel
        self.temp = tempfile.TemporaryDirectory(prefix="tec_export_")
        self.work = Path(self.temp.name)
        self.request = 0
        self.proc = None
        self.range_layout = None
        self.local_steps = None
        try:
            if expected and len(indices) < len(expected["times"]):
                self.range_layout = fluent_range_layout(self.layout, len(expected["times"]), indices)
            (self.work / "session.mcr").write_text(session_macro(self.range_layout or self.layout), encoding="utf-8")
            self.proc = subprocess.Popen(
                [str(self.exe), "-b", "session.mcr"], cwd=self.work,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            while not (self.work / "ready").exists():
                self.check()
                time.sleep(.12)
            rows = (self.work / "meta.txt").read_text(encoding="utf-8-sig").splitlines()
            times = check_times([float(s) for s in rows[2:]])
            if len(times) != int(rows[1]):
                raise RuntimeError("Tecplot 返回的时间步数量不完整。")
            self.info = dict(title=rows[0], times=times, layout=str(self.layout),
                             version=version_of(self.exe), identity=str(self.layout))
            if self.range_layout:
                if times != [expected["times"][i] for i in indices] or rows[0] != expected["title"]:
                    raise ValueError("所选源文件的时间与已读取的布局不一致，请重新读取布局。")
                self.local_steps = {index: pos for pos, index in enumerate(indices)}
                self.info = expected
        except BaseException:
            self.close()
            raise

    def check(self, allow_cancel=True):
        if allow_cancel and self.cancel.is_set():
            raise Cancelled("宏任务已停止。")
        if self.proc.poll() is not None:
            log = self.work / "batch.log"
            detail = "请检查 Tecplot 许可、布局中的数据引用和安装组件。"
            if log.exists():
                with log.open("rb") as stream:
                    stream.seek(max(0, log.stat().st_size - 2400))
                    tail = stream.read().decode("utf-8", "replace").strip()
                    if "has no transient data" in tail:
                        raise ValueError("活动绘图框没有瞬态数据。请在 Tecplot 中检查数据集的 Strand 和 Solution Times。")
                    errors = tail.find("Error:")
                    if "read error while reading" in tail.lower():
                        detail = "读取源数据时发生错误。请确认硬盘已恢复为原盘符，且布局引用的数据可读，再点「开始导出」重试。"
                    detail += "\n" + (tail[errors:] if errors >= 0 else tail)
            raise RuntimeError(f"Tecplot 批处理已退出 ({self.proc.returncode})。{detail}")

    def snapshot(self):
        self.check()
        return self.info

    @contextmanager
    def parallel_copy(self, indices=None):
        if self.layout.stat().st_mtime_ns != self.layout_stamp:
            raise ValueError("布局文件已被修改。")
        if indices is None:
            indices = self.local_steps
        other = MacroSession({"exe":self.exe, "layout":self.layout}, self.cancel,
                             self.info if indices is not None else None, indices)
        try:
            if other.info != self.info or self.layout.stat().st_mtime_ns != self.layout_stamp:
                raise ValueError("两个会话读取的布局或时间序列不同。")
            yield other
        finally:
            other.close()

    def render(self, kind, opts, indices, dest, progress):
        self.check()
        self.request += 1
        n = self.request
        video = kind == "MP4"
        steps = [self.local_steps[i] for i in indices] if self.local_steps else indices
        stride = steps[1] - steps[0] if len(steps) > 1 else 1
        values = (kind, steps[0] + 1, stride, len(indices),
                  opts.video_width if video else opts.png_width, opts.fps if video else 15,
                  opts.video_ss if video else opts.png_ss, REGIONS[opts.region][0], dest.as_posix())
        with (self.work / f"job{n}.txt").open("x", encoding="utf-8") as job:
            job.write("\n".join(map(str, values)) + "\n")
            job.flush()
            os.fsync(job.fileno())
        (self.work / f"job{n}.ready").touch()
        marks = self.work / f"progress{n}.txt"
        offset = 0
        while not (self.work / f"done{n}").exists():
            if self.cancel.is_set():
                (self.work / f"stop{n}").touch(exist_ok=True)
            self.check(allow_cancel=False)
            if marks.exists():
                with marks.open("rb") as stream:
                    stream.seek(offset)
                    block = stream.read()
                end = block.rfind(b"\n") + 1
                if end:
                    offset += end
                    progress(int(block[:end].splitlines()[-1]))
            time.sleep(.15)
        self.check()
        progress(len(indices))

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            (self.work / "quit").touch()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.terminate()  # Only this private -b process, never the user's GUI.
                self.proc.wait()
        self.temp.cleanup()
        if self.range_layout:
            self.range_layout.unlink(missing_ok=True)
