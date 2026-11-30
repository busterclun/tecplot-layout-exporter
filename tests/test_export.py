"""Windows integration tests. Set TECPLOT_EXE to the installed tec360.exe."""
import dataclasses
import hashlib
import multiprocessing as mp
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from model import Cancelled, Options
from macro_backend import MacroSession
from export_job import export, preflight
from worker import serve


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


class Validation(unittest.TestCase):
    def test_invalid_ranges_and_names(self):
        opts = Options(str(Path.cwd()))
        for kwargs in (dict(start=2), dict(end=float("nan")), dict(start=.2, end=.3),
                       dict(step=0), dict(video_width=101), dict(video_ss=17),
                       dict(video=False, images=False), dict(png_prefix="../bad"),
                       dict(png_prefix="con"), dict(output="")):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                dataclasses.replace(opts, **kwargs).selection([0, .1, 1])
        with self.assertRaises(ValueError):
            opts.selection([])


@unittest.skipUnless(os.environ.get("TECPLOT_EXE") or shutil.which("tec360.exe"), "requires Tecplot 360")
class RetryAfterDisconnect(unittest.TestCase):
    def test_missing_layout_then_reconnected_drive(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            layout = base / "wave.lay"
            for file in (Path(__file__).resolve().parents[1] / "examples").iterdir():
                shutil.copy2(file, base / file.name)
            ctx = mp.get_context("spawn")
            ui, child = ctx.Pipe()
            cancel = ctx.Event()
            proc = ctx.Process(target=serve,args=(child,dict(layout=str(layout),
                exe=os.environ.get("TECPLOT_EXE") or shutil.which("tec360.exe")),cancel))
            proc.start()
            child.close()
            def receive():
                while ui.poll(60):
                    event,value = ui.recv()
                    if event not in ("message","execution","progress","log"):
                        return event,value
                self.fail("worker did not respond")
            try:
                self.assertEqual(receive()[0],"ready")
                renderer, = [p for p in psutil.Process(proc.pid).children() if p.name().lower()=="tec360.exe"]
                renderer.terminate()
                renderer.wait(10)
                missing = layout.with_suffix(".offline")
                layout.rename(missing)
                o = Options(str(base/"out"),start=.2,end=.4,video_width=320,png_width=408,parallel=True)
                payload = {"options":dataclasses.asdict(o)}
                ui.send(("check",payload))
                self.assertEqual(receive()[0],"error")
                missing.rename(layout)
                ui.send(("check",payload))
                self.assertEqual(receive(),("checked",({},False)))
                ui.send(("run",dict(payload,overwrite={})))
                event,result = receive()
                self.assertEqual(event,"result")
                self.assertEqual(result["status"],"完成",result)
                self.assertTrue(o.target("MP4").is_file())
                self.assertEqual(len(list(o.target("PNG").parent.glob("*.png"))),3)
            finally:
                ui.send(("close",{}))
                proc.join(10)
                ui.close()
                if proc.is_alive():
                    proc.terminate()
                    proc.join()


@unittest.skipUnless(os.environ.get("TECPLOT_EXE") or shutil.which("tec360.exe"), "requires Tecplot 360")
class RealExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.base = Path(cls.tmp.name)
        cls.folder = cls.base / "中文 布局"
        cls.folder.mkdir()
        data = cls.base / "data"
        data.mkdir()
        cls.data = data / "mesh.dat"
        cls.data.write_text('TITLE="QA transient"\nVARIABLES="X","Y","P"\n' + "".join(
            f'ZONE T="field", I=2, J=2, F=POINT, STRANDID=1, SOLUTIONTIME={t}\n'
            + "\n".join(f"{j % 2} {j // 2} {v}" for j,v in enumerate(values)) + "\n"
            for t,values in [(0,(1,2,3,4)), (.125,(4,3,2,1)), (.91,(1,4,4,1))]
        ), encoding="ascii")
        cls.exe = os.environ.get("TECPLOT_EXE") or shutil.which("tec360.exe")
        mcr = cls.folder / "make.mcr"
        mcr.write_text("""#!MC 1410
$!READDATASET '"../data/mesh.dat"'
$!PLOTTYPE=CARTESIAN2D
$!GLOBALCONTOUR 1 VAR=3
$!FIELDLAYERS SHOWCONTOUR=YES
$!SAVELAYOUT "sample.lay"
""", encoding="ascii")
        subprocess.run([cls.exe, "-b", mcr.name], cwd=cls.folder,
                       creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=90)
        cls.layout = cls.folder / "sample.lay"
        # Make the layout's data reference explicitly relative, as in a Fluent layout.
        import re
        raw = cls.layout.read_text(encoding="utf-8")
        raw = re.sub(r"(?im)^\$!VarSet \|LFDSFN1\|.*$",
                     lambda _: """$!VarSet |LFDSFN1| = '"../data/mesh.dat"'""", raw)
        cls.layout.write_text(raw, encoding="utf-8")
        cls.original = [digest(cls.data), digest(cls.layout)]

    def setUp(self):
        self.cancel = threading.Event()
        self.session = MacroSession({"exe":self.exe, "layout":str(self.layout)}, self.cancel)
        self.addCleanup(self.session.close)
        self.opts = Options(str(self.base / self._testMethodName / "输出 目录"),
                            video_width=320, png_width=408)

    def run_export(self, opts, grants=None, notify=None):
        return export(self.session, self.session.info, opts, grants or {},
                      self.cancel, notify or (lambda *a: None), lambda session, _:session)

    def test_regions_formats_conflicts(self):
        self.assertEqual(self.session.info["times"], [0,.125,.91])
        for region, video, images, step in (("Current Frame",True,True,1),
                ("All Frames",True,False,2), ("Work Area",False,True,1)):
            with self.subTest(region=region):
                o = dataclasses.replace(self.opts, region=region, video=video, images=images, step=step,
                        start=.125 if not video else None, end=.125 if not video else None,
                        output=str(Path(self.opts.output) / region))
                r = self.run_export(o)
                self.assertEqual(r["status"], "完成", r)
                counts = len(o.selection(self.session.info["times"]))
                self.assertEqual(o.target("MP4").exists(), video)
                self.assertEqual(len(list(o.target("PNG").parent.glob("*.png"))), counts if images else 0)
                if region == "Current Frame":
                    with Image.open(o.target("PNG",1)) as a, Image.open(o.target("PNG",2)) as b:
                        self.assertNotEqual(a.tobytes(), b.tobytes())
                    before = digest(o.target("MP4"))
                    with self.assertRaises(FileExistsError):
                        self.run_export(o)
                    self.assertEqual(digest(o.target("MP4")),before)
                    grants, tail = preflight(o, range(3))
                    self.assertFalse(tail)
                    self.assertEqual(self.run_export(o, grants)["status"], "完成")
                    self.assertTrue(preflight(o, range(1))[1])
        self.assertEqual([digest(self.data),digest(self.layout)], self.original)

    def test_one_frame_video(self):
        o = dataclasses.replace(self.opts, start=.125, end=.125)
        self.assertEqual(self.run_export(o)["status"], "完成")

    def test_stop_then_change_range_keeps_loaded_session(self):
        pid = self.session.proc.pid
        def stop_on_request():
            ready = self.session.work / "job1.ready"
            for _ in range(500):
                if ready.exists():
                    self.cancel.set()
                    return
                threading.Event().wait(.01)
        stage = self.base / "interrupted"
        stage.mkdir()
        stop = threading.Thread(target=stop_on_request)
        stop.start()
        try:
            with self.assertRaises(Cancelled):
                self.session.render("PNG", self.opts, [0, 1, 2], stage, lambda n: None)
        finally:
            stop.join()
        self.cancel.clear()
        changed = dataclasses.replace(self.opts, start=.91, end=.91)
        self.assertEqual(self.run_export(changed)["status"], "完成")
        self.assertEqual(self.session.proc.pid, pid)

    def test_parallel_renderers(self):
        from unittest.mock import patch
        render = MacroSession.render
        rendezvous = threading.Barrier(2, timeout=15)
        pids = {}
        def render_together(renderer, kind, *args):
            pids[kind] = renderer.proc.pid
            rendezvous.wait()
            return render(renderer, kind, *args)
        o = dataclasses.replace(self.opts, parallel=True)
        with patch.object(MacroSession, "render", render_together):
            result = self.run_export(o)
        self.assertEqual(result["status"], "完成", result)
        self.assertTrue(result["parallel"])
        self.assertNotEqual(pids["MP4"], pids["PNG"])
        self.assertTrue(o.target("MP4").is_file())
        self.assertTrue(o.target("PNG", 3).is_file())
        self.assertIsNone(self.session.proc.poll())

    def test_parallel_startup_fallback(self):
        from unittest.mock import patch
        o = dataclasses.replace(self.opts, parallel=True)
        with patch.object(self.session, "parallel_copy", side_effect=RuntimeError("第二会话不可用")):
            result = self.run_export(o)
        self.assertEqual(result["status"], "完成", result)
        self.assertFalse(result["parallel"])
        self.assertIn("顺序", result["notice"])

    def test_parallel_stop(self):
        def stop(event, value):
            if event == "progress":
                self.cancel.set()
        o = dataclasses.replace(self.opts, parallel=True)
        result = self.run_export(o, notify=stop)
        self.assertTrue(result["parallel"])
        self.assertEqual(result["status"], "已停止", result)
        self.assertFalse(o.target("MP4").is_file() or o.target("PNG").is_file())

    def test_separate_destinations_and_shared_folder_conflicts(self):
        base = self.base / self._testMethodName
        o = dataclasses.replace(self.opts, output="", video_dir=str(base/"动画 成品"),
                                png_dir=str(base/"图片 序列"))
        self.assertEqual(self.run_export(o)["status"], "完成")
        self.assertTrue((base/"动画 成品"/"VOF_Animation.mp4").is_file())
        self.assertEqual(len(list((base/"图片 序列").glob("VOF_*.png"))), 3)
        self.assertFalse(list((base/"动画 成品").glob("*.png")))
        together = dataclasses.replace(o, png_dir=o.video_dir)
        collisions, tail = preflight(together, range(3))
        self.assertFalse(tail)
        self.assertEqual(set(collisions), {str(o.target("MP4"))})
        images = dataclasses.replace(o, video=False, video_dir="invalid", png_dir=str(base/"仅图片"))
        self.assertEqual(self.run_export(images)["status"], "完成")
        self.assertTrue(images.target("PNG",3).is_file())

    def test_stop_after_video(self):
        def stop(event, data):
            if event == "message" and data.startswith("MP4"):
                self.cancel.set()
        r = self.run_export(self.opts, notify=stop)
        self.assertEqual(r["status"], "已停止")
        self.assertTrue(self.opts.target("MP4").is_file())
        self.assertFalse(self.opts.target("PNG").exists())

    def test_independent_failure_paths(self):
        # Fault injection targets the renderer. The successful format is always real.
        from unittest.mock import patch
        normal = self.session.render
        for fault in ("MP4", "PNG"):
            def render(kind,*args):
                if kind == fault:
                    raise OSError("test failure")
                normal(kind,*args)
            with self.subTest(fault=fault), patch.object(self.session,"render",render):
                o = dataclasses.replace(self.opts,output=str(Path(self.opts.output)/fault))
                r = self.run_export(o)
                self.assertEqual(r["status"],"部分完成")
                self.assertEqual(o.target("MP4").exists(),fault=="PNG")
                self.assertEqual(o.target("PNG").exists(),fault=="MP4")

if __name__ == "__main__":
    unittest.main(verbosity=2)
