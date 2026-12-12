from concurrent.futures import Future
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import patch

import app
from invoice import Invoice, Item, decimal


@unittest.skipUnless(sys.platform == "win32", "Windows desktop application")
class WordQueueTests(unittest.TestCase):
    def test_other_invoices_remain_editable_and_pending_names_are_reserved(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            paths = []
            for number in ("first", "second"):
                directory = base / number
                directory.mkdir()
                path = directory / "126_张三_12.05.pdf"
                path.write_text(number)
                paths.append(path)
            root = tk.Tk()
            root.withdraw()
            started, release = Event(), Event()

            def slow_word(path, *_args, **_kwargs):
                started.set()
                if not release.wait(10):
                    raise TimeoutError("Test did not release the Word task.")
                path.write_bytes(b"completed")

            try:
                with patch.object(app, "SETTINGS", base / "settings.json"):
                    ui = app.App(root)
                ui.fund.set("测试经费")
                ui.archive_enabled.set(False)
                ui.acceptance_dir.set(str(base / "Word"))
                result = Future()
                result.set_result(Invoice(date="2026-12-12", seller="测试单位", gross="12.05",
                                          items=(Item("物资", decimal(1), decimal("12.05")),)))
                with patch.object(app.POOL, "submit", return_value=result):
                    ui.start_import(paths)
                    self.wait_for(root, lambda: not ui.reading)

                with patch.object(app, "render_single_page", side_effect=slow_word):
                    ui.export()
                    self.wait_for(root, started.is_set)
                    self.assertEqual(ui.batch[0].state, "正在出单")
                    self.assertTrue(ui.save.instate(["disabled"]))
                    self.assertTrue(ui.clear_button.instate(["disabled"]))
                    self.assertEqual(ui.word_jobs_digests(), {ui.batch[0].digest})
                    ui.select_invoice(1)
                    self.assertFalse(ui.save.instate(["disabled"]))
                    ui.unit.set("贰号使用单位")
                    ui.export()
                    self.assertEqual([path.name for path in ui.word_jobs.values()],
                                     ["126_张三_12.05.docx", "126_张三_12.05 (2).docx"])
                    release.set()
                    self.wait_for(root, lambda: not ui.word_jobs)

                self.assertEqual(ui.selection, 1)
                self.assertEqual([item.state for item in ui.batch], ["已出单", "已出单"])
                self.assertTrue(all(item.word.is_file() for item in ui.batch))
                self.assertTrue(all(row["confirmed"] and row["word"] for row in ui.ledger.rows()))
            finally:
                release.set()
                root.destroy()

    def wait_for(self, root, ready):
        deadline = monotonic() + 5
        while not ready():
            self.assertLess(monotonic(), deadline)
            root.update()
            sleep(0.01)
