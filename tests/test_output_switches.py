from concurrent.futures import Future
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

import app
from archive import read_settings
from invoice import Invoice, Item, decimal


@unittest.skipUnless(sys.platform == "win32", "Windows desktop application")
class OutputSwitchTests(unittest.TestCase):
    def test_archive_and_word_can_be_enabled_independently(self):
        for archive_enabled, word_enabled in [(True, True), (True, False), (False, True), (False, False)]:
            with self.subTest(archive_enabled=archive_enabled, word_enabled=word_enabled), TemporaryDirectory() as folder:
                base = Path(folder)
                settings = base / "settings.json"
                source = base / "张三_12.05_126.pdf"
                source.write_bytes(b"original invoice")
                root = tk.Tk()
                root.withdraw()
                try:
                    with patch.object(app, "SETTINGS", settings):
                        self.check_switches(root, source, settings, archive_enabled, word_enabled)
                finally:
                    root.destroy()

    def check_switches(self, root, source, settings, archive_enabled, word_enabled):
        ui = app.App(root)
        self.assertTrue(ui.archive_enabled.get())
        self.assertTrue(ui.word_enabled.get())
        ui.fund.set("测试经费")
        ui.archive_dir.set(str(settings.parent / "archive"))
        ui.acceptance_dir.set(str(settings.parent / "word"))
        ui.auto.set(True)

        toggles = [child for child in ui.select_archive.master.winfo_children()
                   if isinstance(child, ttk.Button) and child.cget("text") == "已启用"]
        archive_toggle, word_toggle = toggles
        for toggle, choose in ((archive_toggle, ui.select_archive), (word_toggle, ui.select_acceptance)):
            self.assertEqual(toggle.grid_info()["row"], choose.grid_info()["row"])
            self.assertEqual(toggle.grid_info()["column"] + 1, choose.grid_info()["column"])
        if not archive_enabled:
            archive_toggle.invoke()
        if not word_enabled:
            word_toggle.invoke()
        ui.save_settings()
        self.assertEqual(read_settings(settings)["archive_enabled"], archive_enabled)
        self.assertEqual(read_settings(settings)["word_enabled"], word_enabled)
        self.assertEqual(ui.auto_button.instate(["disabled"]), not word_enabled)

        result = Future()
        result.set_result(Invoice(date="2026-12-12", seller="测试供货单位", gross="12.05",
                                  items=(Item("物资", decimal(1), decimal("12.05")),)))

        def render(path, *_args, **_kwargs):
            path.write_bytes(b"test document")

        with patch.object(app.POOL, "submit", return_value=result) as scan, patch.object(
            app, "render_single_page", side_effect=render
        ) as word:
            self.assertTrue(ui.start_import([source]))
            expected_input = Path(ui.archive_dir.get()) / source.name if archive_enabled else source
            self.assertEqual(scan.call_args.args[1], expected_input)
            deadline = monotonic() + 5
            while ui.reading or ui.word_jobs:
                self.assertLess(monotonic(), deadline)
                root.update()
                sleep(0.01)
            if word_enabled:
                self.assertEqual(ui.active.word.name, "126_张三_12.05.docx")
            else:
                ui.save.invoke()
                ui.export()
                ui.confirm_button.invoke()
                self.assertEqual(ui.active.state, "已核对")
            self.assertEqual(word.call_count, int(word_enabled))

        self.assertEqual(source.read_bytes(), b"original invoice")
        self.assertEqual(Path(ui.archive_dir.get()).exists(), archive_enabled)
        self.assertEqual(Path(ui.acceptance_dir.get()).exists(), word_enabled)
        self.assertEqual(ui.ledger.rows()[0]["cents"], 1205)
        self.assertEqual(bool(ui.ledger.rows()[0]["word"]), word_enabled)
