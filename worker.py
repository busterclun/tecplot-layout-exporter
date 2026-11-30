import multiprocessing as mp
import os
import threading
from pathlib import Path

import psutil

from export_job import export, preflight
from layout_index import identify, read_index, save_index
from macro_backend import MacroSession
from model import Cancelled, Options


def serve(pipe, source, cancel):
    session = None
    closing = threading.Event()
    send_lock = threading.Lock()

    def send(event, value):
        with send_lock:
            pipe.send((event, value))

    def watch():
        parent = mp.parent_process()
        while not closing.wait(1):
            if parent and not parent.is_alive():
                for child in psutil.Process().children(recursive=True):
                    try:
                        child.terminate()
                    except psutil.NoSuchProcess:
                        pass
                os._exit(0)

    def release_session():
        nonlocal session
        if session is not None:
            session.close()
            session = None

    def ensure_session(indices):
        nonlocal session
        if Path(source["layout"]).stat().st_mtime_ns != layout_stamp:
            raise ValueError("布局已修改，请重新读取布局。")
        if (session is None or session.proc.poll() is not None
                or (session.local_steps is not None and not session.local_steps.keys() >= set(indices))):
            release_session()
            send("message", "正在恢复绘图进程，准备所选时间步…")
            session = MacroSession(source, cancel, expected, indices)
        if session.layout_stamp != layout_stamp or session.snapshot() != expected:
            release_session()
            raise ValueError("布局或时间序列已变化，请返回「读取布局」重新确认导出范围。")
        return session

    def recover(_current, _expected):
        return ensure_session(indices)

    try:
        threading.Thread(target=watch, daemon=True).start()
        layout = Path(source["layout"]).resolve(strict=True)
        layout_stamp = layout.stat().st_mtime_ns
        identity = identify(source)
        expected = None if source.get("refresh") else read_index(identity, layout)
        cached = expected is not None
        if not cached:
            session = MacroSession(source, cancel)
            expected = session.info
            if identity and identify(source) == identity:
                save_index(identity, expected)
        send("ready", expected)
        if cached:
            send("message", "已恢复时间步列表，开始导出时读取所选数据。")
        while True:
            action, payload = pipe.recv()
            if action == "close":
                break
            try:
                opts = Options(**payload["options"])
                indices = opts.selection(expected["times"])
                if action == "check":
                    if not Path(source["layout"]).is_file():
                        raise ValueError("布局文件暂不可读，请检查硬盘和原路径。")
                    send("checked", preflight(opts, indices))
                elif action == "run":
                    ensure_session(indices)
                    result = export(session, expected, opts, payload["overwrite"],
                                    cancel, send, recover)
                    send("result", result)
            except Cancelled:
                send("message", "已停止，时间步列表已保留。")
                send("stopped", None)
            except Exception as exc:
                send("error", str(exc))
    except (EOFError, BrokenPipeError):
        pass
    except Cancelled:
        send("fatal", "已取消读取布局。")
    except Exception as exc:
        send("fatal", str(exc))
    finally:
        closing.set()
        if session is not None:
            session.close()
        pipe.close()
