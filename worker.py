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

    def recover(current, expected):
        nonlocal session
        if current.proc.poll() is not None:
            current.close()
            session = MacroSession(source, cancel)
        if session.snapshot() != expected:
            raise ValueError("布局已变化，请重新读取。")
        return session

    try:
        threading.Thread(target=watch, daemon=True).start()
        session = MacroSession(source, cancel)
        send("ready", session.info)
        while True:
            action, payload = pipe.recv()
            if action == "close":
                break
            try:
                opts = Options(**payload["options"])
                if action == "check":
                    if session.snapshot() != session.info:
                        raise ValueError("布局内容已变化，请重新读取。")
                    indices = opts.selection(session.info["times"])
                    send("checked", preflight(opts, indices))
                elif action == "run":
                    result = export(session, session.info, opts, payload["overwrite"],
                                    cancel, send, recover)
                    send("result", result)
                    if cancel.is_set():
                        break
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
