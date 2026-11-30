import multiprocessing as mp
import os
import threading

import psutil

from export_job import export, preflight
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

    def ensure_session():
        nonlocal session
        if session is None or session.proc.poll() is not None:
            release_session()
            send("message", "正在从原路径重新读取布局和数据…")
            session = MacroSession(source, cancel)
        if session.layout_stamp != layout_stamp or session.snapshot() != expected:
            raise ValueError("布局或时间序列已变化，请返回「读取布局」重新确认导出范围。")
        return session

    def recover(_current, _expected):
        return ensure_session()

    try:
        threading.Thread(target=watch, daemon=True).start()
        session = MacroSession(source, cancel)
        expected = session.info
        layout_stamp = session.layout_stamp
        send("ready", expected)
        while True:
            action, payload = pipe.recv()
            if action == "close":
                break
            try:
                opts = Options(**payload["options"])
                ensure_session()
                if action == "check":
                    indices = opts.selection(expected["times"])
                    send("checked", preflight(opts, indices))
                elif action == "run":
                    result = export(session, expected, opts, payload["overwrite"],
                                    cancel, send, recover)
                    if result["errors"]:
                        release_session()
                    send("result", result)
                    if cancel.is_set():
                        break
            except Exception as exc:
                release_session()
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
