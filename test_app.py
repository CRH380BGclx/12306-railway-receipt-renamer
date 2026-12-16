"""Exercise the actual Tk event loop and the two user-facing commands."""
import faulthandler
import gc
import os
import shutil
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

import app
import core
from test_core import ticket


class AppTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        ticket(self.folder, "001")
        if os.environ.get("RAILWAY_UI_FIXTURE_DIR"):
            for p in self.folder.iterdir():
                p.unlink()
            for index, p in enumerate(Path(os.environ["RAILWAY_UI_FIXTURE_DIR"]).glob("*.pdf")):
                shutil.copy2(p, self.folder / f"ticket_{index:03}.pdf")
        self.root = tk.Tk()
        self.root.withdraw()
        self.ui = app.App(self.root)
        self.root.report_callback_exception = self.callback_error
        self.errors = []
        self.ui.folder.set(str(self.folder))
        self.messages = []
        self.patches = [patch.object(app.messagebox, "showinfo", lambda *a, **kw: self.messages.append(a)),
                        patch.object(app.messagebox, "showerror", lambda *a, **kw: self.errors.append(a)),
                        patch.object(app.messagebox, "askyesno", lambda *a, **kw: True)]
        for p in self.patches:
            p.start()

    def callback_error(self, typ, value, trace):
        self.errors.append(f"{typ.__name__}: {value}")

    def wait_idle(self):
        limit = time.monotonic() + 15
        while time.monotonic() < limit:
            self.root.update()
            if not self.ui.busy and not self.errors:
                # Drain scheduled post-restore scan and callbacks as well.
                self.root.after(180, lambda: None)
                end = time.monotonic() + .22
                while time.monotonic() < end:
                    self.root.update()
                    time.sleep(.005)
                if not self.ui.busy:
                    break
            if self.errors:
                break
            time.sleep(.005)
        self.assertFalse(self.ui.busy, "The GUI job did not finish")
        self.assertFalse(self.errors, self.errors)

    def tearDown(self):
        self.ui.close()
        for p in self.patches:
            p.stop()
        gc.collect()
        self.temp.cleanup()

    def test_repeat_rename_restore_gui_commands(self):
        self.ui.scan()
        self.wait_idle()
        expected_count = len(self.ui.plan.entries)
        self.assertGreater(expected_count, 0)
        original_hashes = {p.name: core.digest(p) for p in self.folder.glob("*") if p.is_file()}
        for _ in range(12):
            self.assertEqual(len(self.ui.plan.entries), expected_count)
            self.ui.execute.invoke()
            self.wait_idle()
            self.assertFalse(self.ui.plan.entries)
            self.assertTrue(all((self.folder / name).exists() for name in [r.files[0].name for r in self.ui.plan.rows]))
            self.ui.undo.invoke()
            self.wait_idle()
            self.assertTrue(all((self.folder / name).is_file() and core.digest(self.folder / name) == sha for name, sha in original_hashes.items()))
            self.assertEqual(len(self.ui.plan.entries), expected_count)
            gc.collect()
        self.assertGreaterEqual(len(self.messages), 24)

    def test_worker_failure_keeps_interface_alive(self):
        class FailedJob:
            def __init__(self, request):
                pass
            def result(self):
                return {"ok": False, "error": "simulated worker failure"}
        with patch.object(app.backend, "Job", FailedJob):
            self.ui.run({"action": "scan"}, lambda value: None, "testing")
            end = time.monotonic() + .4
            while time.monotonic() < end:
                self.root.update()
                time.sleep(.01)
        self.assertTrue(self.root.winfo_exists())
        self.assertFalse(self.ui.busy)
        self.assertIsNone(self.ui.job)
        self.assertEqual(str(self.ui.browse.cget("state")), "normal")
        self.assertTrue(self.errors)


if __name__ == "__main__":
    faulthandler.enable()
    unittest.main(verbosity=2)
