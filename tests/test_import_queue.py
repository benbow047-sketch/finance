from concurrent.futures import Future
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import patch

import app
from invoice import Invoice


@unittest.skipUnless(sys.platform == "win32", "Windows desktop application")
class ImportQueueTests(unittest.TestCase):
    def test_separate_imports_append_and_wait_for_ocr_without_losing_draft(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        with patch.object(app, "SETTINGS", base / "settings.json"):
            ui = app.App(root)

        ui.fund.set("测试经费")
        ui.archive_dir.set(str(base / "archive"))
        paths = [base / f"invoice-{i}.pdf" for i in range(1, 5)]
        for path in paths:
            path.write_bytes(path.name.encode())

        futures = [Future() for _ in paths]
        with patch.object(app.POOL, "submit", side_effect=futures) as scan, patch.object(
            app.filedialog, "askopenfilenames", side_effect=[(str(path),) for path in paths]
        ), patch.object(app.messagebox, "askyesno") as confirm:
            ui.select.invoke()
            self.assertEqual(ui.active.state, "识别中")
            self.assertFalse(ui.select.instate(["disabled"]))
            ui.select.invoke()
            ui.select.invoke()
            self.assertEqual([invoice.number for invoice in ui.batch], [1, 2, 3])
            self.assertEqual([invoice.state for invoice in ui.batch], ["识别中", "等待识别", "等待识别"])
            self.assertEqual(scan.call_count, 1)
            self.assertIn("排队 2 张", ui.batch_progress.get())

            futures[0].set_result(Invoice(gross="12.05"))
            self.wait_for(root, lambda: scan.call_count == 2)
            ui.person.set("已填姓名")
            ui.invoice_number.set("126")
            futures[1].set_exception(ValueError("测试识别失败"))
            self.wait_for(root, lambda: scan.call_count == 3)
            futures[2].set_result(Invoice(gross="5.00"))
            self.wait_for(root, lambda: not ui.reading)

            ui.select.invoke()
            self.assertEqual([invoice.number for invoice in ui.batch], [1, 2, 3, 4])
            self.assertIs(ui.active, ui.batch[0])
            self.assertEqual(ui.person.get(), "已填姓名")
            self.assertEqual(ui.invoice_number.get(), "126")
            self.assertEqual(ui.batch[1].state, "识别失败")
            self.assertEqual([call.args[1].name for call in scan.call_args_list], [path.name for path in paths])
            confirm.assert_not_called()
            futures[3].set_result(Invoice(gross="8.00"))
            self.wait_for(root, lambda: not ui.reading)
            self.assertEqual(ui.summary.get(), "¥25.05")

    def wait_for(self, root, ready):
        deadline = monotonic() + 5
        while not ready():
            self.assertLess(monotonic(), deadline)
            root.update()
            sleep(0.01)
