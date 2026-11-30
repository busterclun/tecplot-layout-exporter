"""A small local time index for Fluent layouts with one case/data pair per step."""
import hashlib
import json
import os
import tempfile
from pathlib import Path

from macro_backend import fluent_files
from model import check_times


def identify(source):
    layout = Path(source["layout"]).resolve()
    exe = Path(source["exe"]).resolve()
    try:
        raw = layout.read_bytes()
        parsed = fluent_files(raw)
        if not parsed:
            return None
        signature = hashlib.sha256(raw)
        for path in [exe, layout, *(layout.parent / p.decode("utf-8") for p in parsed[1])]:
            stat = path.stat()
            signature.update(f"\0{path}\0{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ino}".encode())
        key = hashlib.sha256(os.fsencode(str(layout))).hexdigest()
        folder = Path(os.environ["LOCALAPPDATA"]) / "TecplotLayoutExporter" / "time-index"
        return folder / (key + ".json"), signature.hexdigest(), len(parsed[1]) // 2
    except (OSError, UnicodeError, KeyError):
        return None


def read_index(identity, layout):
    if identity:
        path, signature, count = identity
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            info = record["info"]
            if (record["signature"] == signature and info["layout"] == str(layout)
                    and info["identity"] == str(layout) and isinstance(info["title"], str)
                    and isinstance(info["version"], str) and len(check_times(info["times"])) == count):
                return info
        except (OSError, KeyError, TypeError, ValueError):
            pass
    return None


def save_index(identity, info):
    if not identity or len(info["times"]) != identity[2]:
        return
    path, signature, _ = identity
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            json.dump(dict(signature=signature, info=info), f)
        tmp.replace(path)
    except OSError:
        pass
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
