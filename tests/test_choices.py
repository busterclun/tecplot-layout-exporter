import tkinter as tk
import unittest
from unittest.mock import patch

from main import Window


class DesktopChoices(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        with patch.object(Window,"search_local"):
            self.app = Window(self.root)

    def test_range_filters_and_resets(self):
        app = self.app
        info = dict(times=[.1,.100000000000001,2.5],title="test",layout="",version="")
        app.event("ready",info)
        start,end = app.time_boxes["start"],app.time_boxes["end"]
        labels = start.cget("values")
        self.assertEqual(len(set(labels)),3)
        start.current(1)
        self.assertEqual(end.cget("values"),labels[1:])
        end.current(0)
        self.assertEqual(start.cget("values"),labels[:2])
        self.assertEqual(app.config().selection(info["times"]),[1])
        app.source_changed()
        self.assertFalse(start.get() or end.get() or start.cget("values"))
        self.assertEqual(str(end.cget("state")),"disabled")
        app.event("ready",dict(info,times=[3.5]))
        self.assertEqual(start.get(),end.get())
        self.assertEqual(app.config().end,3.5)

    def test_layout_only_and_manual_program(self):
        app = self.app
        self.assertFalse("port" in app.fields)
        app.fields["exe"].set("manual.exe")
        app.detected("discovered.exe")
        self.assertEqual(app.fields["exe"].get(),"manual.exe")
