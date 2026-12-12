from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

from invoice import Invoice
from ledger import Ledger
from ledger_view import LedgerWindow


@unittest.skipUnless(sys.platform == "win32", "Windows desktop application")
class LedgerSelectionTests(unittest.TestCase):
    def test_drag_to_select_rows_and_bulk_remove_only_matching_filter(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            ledger = Ledger(base / "ledger.sqlite3")
            pdf = base / "original.pdf"
            pdf.touch()
            for index in range(4):
                project = "保留项目" if index == 3 else "当前项目"
                ledger.register(str(index), Invoice(date=f"2026-12-{12 - index}", gross="10.00"),
                                project, "", "", pdf)
            root = tk.Tk()
            root.withdraw()
            try:
                removed = []
                ui = LedgerWindow(root, ledger, on_remove=removed.append)
                ui.project.set("当前项目")
                ui.refresh()
                root.update()
                tree = ui.tree
                x, y, _width, height = tree.bbox("0", "#1")
                bottom = tree.bbox("2", "#1")[1] + height // 2
                tree.event_generate("<Button-1>", x=x + 5, y=y + height // 2)
                tree.event_generate("<B1-Motion>", x=x + 5, y=bottom)
                tree.event_generate("<ButtonRelease-1>", x=x + 5, y=bottom)
                self.assertEqual(tree.selection(), ("0", "1", "2"))
                tree.selection_remove(tree.selection())

                frame = ui.table.master
                select_all = next(child for section in frame.winfo_children() for child in section.winfo_children()
                                  if isinstance(child, ttk.Button) and child.cget("text") == "全选当前结果")
                select_all.invoke()
                self.assertEqual(tree.selection(), ("0", "1", "2"))
                with patch("ledger_view.messagebox.askyesno", return_value=True) as confirm, patch(
                    "ledger_view.messagebox.showinfo"
                ):
                    ui.remove_selected()
                self.assertIn("3 张", confirm.call_args.args[1])
                self.assertEqual(removed, [{"0", "1", "2"}])
                self.assertEqual([row["project"] for row in ledger.rows()], ["保留项目"])
                self.assertTrue(pdf.is_file())
            finally:
                root.destroy()
