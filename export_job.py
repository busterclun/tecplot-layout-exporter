import ctypes
import hashlib
import json
import logging
import os
import shutil
import subprocess
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from dataclasses import asdict
from datetime import datetime
from fractions import Fraction
from pathlib import Path

from PIL import Image

from model import Cancelled


@contextmanager
def output_lock(root):
    key = hashlib.sha256(os.path.normcase(str(root.resolve())).encode()).hexdigest()
    api = ctypes.windll.kernel32
    api.CreateMutexW.restype = ctypes.c_void_p
    handle = api.CreateMutexW(None, False, "Local\\TecplotExporter_" + key)
    if not handle:
        raise ctypes.WinError()
    ref = ctypes.c_void_p(handle)
    try:
        if api.WaitForSingleObject(ref, 0) not in (0, 128):
            raise RuntimeError("另一个导出任务正在使用此输出目录。")
        try:
            yield
        finally:
            api.ReleaseMutex(ref)
    finally:
        api.CloseHandle(ref)


def stamp(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ino]


def preflight(opts, indices):
    for kind, enabled in (("MP4", opts.video), ("PNG", opts.images)):
        if enabled:
            target = opts.target(kind).parent
            target.mkdir(exist_ok=True, parents=True)
            with tempfile.TemporaryFile(dir=target):
                pass
    conflicts = {str(p): stamp(p) for p in opts.conflicts()}
    tail = any(p.suffix.lower() == ".png" and p.parent == opts.target("PNG").parent and
               int(p.stem.rsplit("_", 1)[1]) > len(indices) for p in map(Path, conflicts))
    return conflicts, tail


def verify_video(path, opts, count):
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError("Tecplot 未生成有效的视频文件。")
    exe = shutil.which("ffprobe")
    if not exe:
        return "MP4 已生成，ffprobe 不可用，未核验媒体流。"
    proc = subprocess.run(
        [exe, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_name,width,height,avg_frame_rate,nb_frames", "-of", "json", str(path)],
        capture_output=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW, check=True,
    )
    stream = json.loads(proc.stdout)["streams"][0]
    if (int(stream["width"]) != opts.video_width or int(stream["nb_frames"]) != count
            or Fraction(stream["avg_frame_rate"]) != opts.fps):
        raise ValueError(f"视频参数与任务不符：{stream}")
    return f"MP4 · {stream['codec_name']} · {stream['width']} × {stream['height']} · {opts.fps} FPS · {count} 帧"


def verify_images(stage, opts, count):
    if sum(1 for _ in stage.glob("frame_*.png")) != count:
        raise ValueError(f"PNG 数量与预期的 {count} 张不符。")
    samples = {1, (count + 1) // 2, count}
    size = None
    for i in range(1, count + 1):
        with Image.open(stage / f"frame_{i:06d}.png") as im:
            if im.format != "PNG" or im.width != opts.png_width or im.mode not in ("RGB", "RGBA"):
                raise ValueError(f"第 {i} 张 PNG 格式、宽度或色彩模式异常：{im.format} {im.size} {im.mode}")
            if size and im.size != size:
                raise ValueError(f"第 {i} 张 PNG 尺寸与首帧不同。")
            size = im.size
            if i in samples:
                im.load()
    return f"PNG · {size[0]} × {size[1]} · {count} 张，连续编号，已抽样解码"


def publish(src, dst, granted):
    if str(dst) in granted and dst.exists():
        if stamp(dst) != granted[str(dst)]:
            raise FileExistsError(f"确认后目标文件已变化，请重新检查：{dst}")
        os.replace(src, dst)
    else:
        src.rename(dst)  # Windows refuses to replace an existing destination.


def export(session, expected, opts, granted, cancel, notify, recover):
    actual = session.snapshot()
    if actual != expected:
        raise ValueError("活动绘图框、布局或时间序列已变化，请重新读取布局。")
    indices = opts.selection(actual["times"])
    destinations = opts.destinations()
    legacy = opts.video_dir is None and opts.png_dir is None
    root = Path(opts.output) if legacy else next(iter(destinations.values()))
    directories = {p.resolve() for p in destinations.values()}
    if legacy:
        directories.add(root.resolve())
    with ExitStack() as locks:
        for directory in sorted(directories):
            locks.enter_context(output_lock(directory))
        collisions, tail = preflight(opts, indices)
        if tail or any(granted.get(k) != v for k, v in collisions.items()):
            raise FileExistsError("目标目录中出现未授权的同名文件。请重新检查或选择新目录。")
        folder = root / "Export_Log"
        folder.mkdir(exist_ok=True)
        name = datetime.now().strftime("export_%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:8]
        logpath = folder / (name + ".txt")
        logger = logging.getLogger("export_job")
        logger.setLevel(logging.INFO)
        handler = logging.FileHandler(logpath, encoding="utf-8", mode="x")
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        logger.addHandler(handler)
        logger.propagate = False
        results, errors = [], []
        stopped = False
        try:
            notify("log", str(logpath))
            logger.info("开始 backend=%s %s", type(session).__name__, json.dumps(actual, ensure_ascii=False))
            logger.info("参数 %s；预计输出 %d 帧", json.dumps(asdict(opts), ensure_ascii=False), len(indices))
            def render_one(kind, renderer):
                stage = None
                try:
                    if cancel.is_set():
                        raise Cancelled()
                    stage = Path(tempfile.mkdtemp(prefix=f".partial_{kind}_", dir=destinations[kind]))
                    def progress(value):
                        notify("progress", (kind, value, len(indices)))
                    progress(0)
                    logger.info("%s 开始，暂存于 %s", kind, stage)
                    renderer.render(kind, opts, indices, stage, progress)
                    if cancel.is_set():
                        raise Cancelled()
                    if kind == "MP4":
                        summary = verify_video(stage / "video.mp4", opts, len(indices))
                    else:
                        summary = verify_images(stage, opts, len(indices))
                    if cancel.is_set():
                        raise Cancelled()
                    if kind == "MP4":
                        publish(stage / "video.mp4", opts.target(kind), granted)
                        logger.info("写入 %s", opts.target(kind))
                    else:
                        for i in range(1, len(indices) + 1):
                            dst = opts.target(kind, i)
                            publish(stage / f"frame_{i:06d}.png", dst, granted)
                            logger.info("写入 %s", dst)
                    stage.rmdir()
                    logger.info("完成 %s", summary)
                    notify("message", summary)
                    return summary, None
                except Cancelled as exc:
                    logger.info("已停止 %s，暂存目录 %s", kind, stage)
                    return None, exc
                except Exception as exc:
                    detail = f"{kind} 失败：{exc}"
                    if stage:
                        detail += f"\n暂存目录：{stage}"
                    logger.exception(detail)
                    notify("message", detail)
                    return detail, exc

            other = None
            fallback = ""
            if opts.parallel and len(destinations) == 2 and hasattr(session, "parallel_copy"):
                notify("message", "正在为 PNG 加载第二个 Tecplot 进程…")
                try:
                    other = locks.enter_context(session.parallel_copy(indices))
                except Cancelled:
                    stopped = True
                except Exception as exc:
                    fallback = "第二个进程未能就绪，已切换为顺序导出。"
                    logger.warning("%s 原因：%s", fallback, exc)
            notify("execution", {"parallel": other is not None, "notice": fallback})
            if other is not None:
                logger.info("双进程并行 MP4 pid=%d，PNG pid=%d", session.proc.pid, other.proc.pid)
                with ThreadPoolExecutor(max_workers=1) as pool:
                    png = pool.submit(render_one, "PNG", other)
                    outcomes = [render_one("MP4", session), png.result()]
            else:
                outcomes = []
                for kind in destinations:
                    if stopped or cancel.is_set():
                        break
                    summary, failure = render_one(kind, session)
                    outcomes.append((summary, failure))
                    if isinstance(failure, Cancelled):
                        break
                    if failure and kind == "MP4" and opts.images and not cancel.is_set():
                        try:
                            session = recover(session, expected)
                        except Exception as lost:
                            errors.append(f"无法继续图片导出：{lost}")
                            logger.exception(errors[-1])
                            break
            for summary, failure in outcomes:
                if isinstance(failure, Cancelled):
                    stopped = True
                elif failure:
                    errors.append(summary)
                else:
                    results.append(summary)
            stopped = stopped or cancel.is_set()
            status = "已停止" if stopped else ("部分完成" if results and errors else "失败") if errors else "完成"
            logger.info("结束 %s", status)
            return dict(status=status, results=results, errors=errors, output=str(root),
                        parallel=other is not None, notice=fallback,
                        destinations={k: str(v) for k, v in destinations.items()}, log=str(logpath))
        finally:
            handler.close()
            logger.removeHandler(handler)
