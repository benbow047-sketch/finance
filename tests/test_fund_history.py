from concurrent.futures import Future
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import patch

import app
from archive import save_output_dirs, read_settings
from invoice import Invoice
from ledger import Ledger


@unittest.skipUnless(sys.platform == "win32", "Windows desktop application")
class FundHistoryTests(unittest.TestCase):
    def test_deleted_project_stays_hidden_even_if_it_is_in_the_ledger(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            settings = base / "settings.json"
            ledger = Ledger(base / "发票台账.sqlite3")
            ledger.register("first", Invoice(), "要删除的项目", "", "", base / "first.pdf")
            ledger.register("second", Invoice(), "要保留的项目", "", "", base / "second.pdf")
            with patch.object(app, "SETTINGS", settings):
                root = tk.Tk()
                root.withdraw()
                try:
                    ui = app.App(root)
                    root.deiconify()
                    root.update()
                    ui.fund.set("要删除的项目")
                    ui.manage_fund_history()
                    root.update()
                    dialog = root.grab_current()
                    panel = dialog.winfo_children()[0]
                    entries = next(widget for widget in panel.winfo_children() if isinstance(widget, tk.Listbox))
                    for index, item in enumerate(entries.get(0, "end")):
                        if item == "要删除的项目":
                            entries.selection_set(index)
                    entries.event_generate("<<ListboxSelect>>")
                    root.update()
                    buttons = panel.winfo_children()[-1].winfo_children()
                    buttons[0].invoke()
                    self.assertEqual(entries.get(0, "end"), ("要保留的项目",))
                    self.assertEqual(ui.fund.get(), "")
                    buttons[1].invoke()
                finally:
                    root.destroy()

                root = tk.Tk()
                root.withdraw()
                try:
                    reopened = app.App(root)
                    root.update_idletasks()
                    self.assertEqual(reopened.fund_entry.cget("values"), ("要保留的项目",))
                    self.assertIn("要删除的项目", ledger.recent_projects(10))
                    reopened.fund.set("要删除的项目")
                    reopened.remember_fund()
                    self.assertEqual(reopened.fund_history[0], "要删除的项目")
                finally:
                    root.destroy()

    def test_reopen_offers_saved_and_older_projects_without_filling_the_field(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            settings = base / "settings.json"
            save_output_dirs(settings, base / "PDF", base / "Word", archive_enabled=False,
                             fund_history=["之前选择的项目"])
            source = base / "test.pdf"
            source.write_bytes(b"sample")
            ledger = Ledger(base / "发票台账.sqlite3")
            ledger.register("old", Invoice(), "旧台账项目", "", "", source)

            with patch.object(app, "SETTINGS", settings):
                root = tk.Tk()
                root.withdraw()
                try:
                    ui = app.App(root)
                    self.assertEqual(ui.fund_entry.cget("values"), ("之前选择的项目", "旧台账项目"))
                    self.assertEqual(ui.fund.get(), "")
                    ui.fund_entry.insert(0, "本次新项目")
                    result = Future()
                    result.set_result(Invoice())
                    with patch.object(app.POOL, "submit", return_value=result):
                        self.assertTrue(ui.start_import([source]))
                        deadline = monotonic() + 5
                        while ui.reading:
                            self.assertLess(monotonic(), deadline)
                            root.update()
                            sleep(0.01)
                    self.assertTrue(ui.fund_entry.instate(["disabled"]))
                    self.assertIs(read_settings(settings)["archive_enabled"], False)
                finally:
                    root.destroy()

                root = tk.Tk()
                root.withdraw()
                try:
                    reopened = app.App(root)
                    self.assertEqual(reopened.fund.get(), "")
                    self.assertEqual(reopened.fund_entry.cget("values"),
                                     ("本次新项目", "之前选择的项目", "旧台账项目"))
                    reopened.fund_entry.current(2)
                    self.assertEqual(reopened.fund.get(), "旧台账项目")
                finally:
                    root.destroy()
