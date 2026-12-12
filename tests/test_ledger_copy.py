import csv
from concurrent.futures import Future
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from invoice import Invoice
from ledger import Ledger
from ledger_view import LedgerWindow, SYSTEM_PRINTER


@unittest.skipUnless(sys.platform == "win32", "Windows desktop application")
class LedgerCopyTests(unittest.TestCase):
    def test_copies_complete_cell_and_selected_rows_as_text(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            ledger = Ledger(base / "ledger.sqlite3")
            project = "不会因为台账列宽而被截断的经费来源完整名称"
            number = "00000000000000000126"
            ledger.register("first", Invoice(date="2026-12-12", number=number, gross="12.05"),
                            project, "张三", "0001", base / "first.pdf")
            ledger.register("second", Invoice(date="2026-12-11", number="00987654321098765432", gross="7.40"),
                            "其他项目", "李四", "0002", base / "second.pdf")
            root = tk.Tk()
            self.addCleanup(root.destroy)
            root.withdraw()
            settings = base / "settings.json"
            ui = LedgerWindow(root, ledger, settings=settings)
            root.update()

            with patch.object(ui.window, "clipboard_clear"), patch.object(ui.window, "clipboard_append") as copy, patch.object(
                ui.copy_menu, "tk_popup"
            ):
                for column, expected in (("#5", number), ("#2", project)):
                    x, y, width, height = ui.tree.bbox("0", column)
                    event = SimpleNamespace(x=x + width // 2, y=y + height // 2, x_root=0, y_root=0)
                    ui.show_copy_menu(event)
                    ui.copy_menu.invoke(0)
                    copy.assert_called_with(expected)

                ui.tree.selection_set("1", "0")
                self.assertEqual(ui.copy_selected(), "break")
                rows = list(csv.reader(StringIO(copy.call_args.args[0]), dialect="excel-tab"))
                self.assertEqual(rows[0][1:5], [project, "张三", "0001", number])
                self.assertEqual(rows[1][2:4], ["李四", "0002"])

            result = Future()
            result.set_result((2, []))
            with patch("ledger_view.printer_names", return_value=["Test printer"]):
                ui.refresh_printers()
            self.assertEqual(ui.printer_picker.cget("values"), (SYSTEM_PRINTER, "Test printer"))
            ui.printer_picker.current(1)
            ui.save_printer_choice()
            reopened = LedgerWindow(root, ledger, settings=settings)
            self.assertEqual(reopened.selected_printer(), "Test printer")
            reopened.window.destroy()
            with patch("ledger_view.PRINT_POOL.submit", return_value=result) as submit:
                ui.print_buttons[0].invoke()
                self.assertEqual(submit.call_args.args[1:], (
                    [(number, str(base / "first.pdf")), ("00987654321098765432", str(base / "second.pdf"))],
                    "pdf",
                ))
                self.assertEqual(submit.call_args.kwargs, {"printer": "Test printer"})
                ui.window.after_cancel(ui.print_callback)
                ui.finish_print(result)
                ui.print_buttons[1].invoke()
                self.assertEqual(submit.call_args.args[1:], ([(number, None), ("00987654321098765432", None)], "word"))
                self.assertEqual(submit.call_args.kwargs, {"printer": "Test printer"})
                ui.window.after_cancel(ui.print_callback)
                ui.finish_print(result)
