import asyncio
from contextlib import closing
from io import BytesIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from invoice import Invoice, parse_invoice
from ledger import Ledger
from ledger_view import export_workbook, totals
from web_app import BrowserWorkflow


class LedgerTests(unittest.TestCase):
    def test_package_copies_both_files_without_overwriting_and_requires_complete_records(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root / "报销材料"
            destination.mkdir()
            pdf, word = root / "发票.pdf", root / "验收单.docx"
            pdf.write_bytes(b"invoice")
            word.write_bytes(b"acceptance")
            existing = destination / pdf.name
            existing.write_bytes(b"other invoice")
            workflow = BrowserWorkflow.__new__(BrowserWorkflow)
            workflow.packaging = set()
            workflow.ledger = Ledger(root / "ledger.sqlite3")
            day = "2026-12-13"
            workflow.ledger.register("one", Invoice(date=day, gross="30.00"), "", "", "", pdf)
            workflow.ledger.confirm("one", day, "", "", "", "", 3000, pdf, word)

            request = {"ids": ["one"], "path": str(destination)}
            with patch("web_app.os.startfile") as open_folder:
                result = asyncio.run(workflow.package_ledger(request))
            self.assertEqual((result["invoices"], result["copied"]), (1, 2))
            open_folder.assert_called_once_with(destination, "explore")
            self.assertEqual(existing.read_bytes(), b"other invoice")
            self.assertEqual((destination / "发票 (2).pdf").read_bytes(), pdf.read_bytes())
            self.assertEqual((destination / "发票 (2).docx").read_bytes(), word.read_bytes())
            word.unlink()
            before = set(destination.iterdir())
            with self.assertRaises(FileNotFoundError):
                asyncio.run(workflow.package_ledger(request))
            self.assertEqual(set(destination.iterdir()), before)
            self.assertFalse(workflow.packaging)

    def test_web_ledger_and_export_include_only_issued_invoices(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            workflow = BrowserWorkflow.__new__(BrowserWorkflow)
            workflow.ledger = Ledger(root / "ledger.sqlite3")
            day = "2026-12-13"
            for state, amount in (("pending", "10.00"), ("confirmed", "20.00"), ("issued", "30.00")):
                workflow.ledger.register(state, Invoice(date=day, gross=amount),
                                         state, "", "", root / f"{state}.pdf")
            workflow.ledger.confirm("confirmed", day, "confirmed", "", "", "", 2000, root / "confirmed.pdf")
            workflow.ledger.confirm("issued", day, "issued", "", "", "", 3000, root / "issued.pdf", root / "acceptance.docx")

            all_issued, visible = workflow.ledger_rows({})
            self.assertEqual([row["digest"] for row in all_issued], ["issued"])
            self.assertEqual(totals(visible), (3000, 0, 0))
            self.assertEqual(len(workflow.ledger.rows()), 3)
            with ZipFile(BytesIO(workflow.ledger_action("xlsx", {}))) as workbook:
                strings = workbook.read("xl/sharedStrings.xml").decode()
                self.assertIn("acceptance.docx", strings)
                self.assertNotIn("pending.pdf", strings)
                self.assertNotIn("confirmed.pdf", strings)
            with self.assertRaisesRegex(ValueError, "已出单"):
                workflow.ledger_action("ledger_print", {"column": "pdf", "ids": ["confirmed"]})

    def test_invoice_number_is_read_as_text(self):
        raw = [[[(0, 0), (160, 0), (160, 20), (0, 20)], "发票号码：00123456789012345678", 1]]
        invoice = parse_invoice(raw)
        self.assertEqual(invoice.number, "00123456789012345678")
        self.assertEqual(invoice.key, invoice.number)

    def test_register_and_export_without_duplicate_amounts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            ledger = Ledger(root / "ledger.sqlite3")
            first = Invoice(date="2026-12-01", gross="56.67", number="00123456789012345678",
                            key="00123456789012345678")
            _, known = ledger.register("digest-a", first, "项目一", "张三", "001", root / "a.pdf")
            self.assertFalse(known)
            duplicate, known = ledger.register("different-pdf", first, "项目二", "", "", root / "b.pdf")
            self.assertTrue(known)
            self.assertEqual(duplicate["digest"], "digest-a")
            _, known = ledger.register("digest-a", first, "项目一", "张三", "001", root / "a.pdf")
            self.assertTrue(known)
            ledger.confirm("digest-a", first.date, "项目一", "张三", "001", "供应商",
                           5667, root / "a.pdf", root / "a.docx")
            ledger.register("digest-b", Invoice(date="2026-12-02", gross="27.80"),
                            "项目二", "李四", "002", root / "b.pdf")
            ledger.register("digest-c", Invoice(date="2026-12-03"),
                            "项目二", "李四", "003", root / "c.pdf")
            reopened = Ledger(ledger.path).rows()
            self.assertEqual(len(reopened), 3)
            self.assertEqual(totals(reopened), (5667, 2780, 1))
            workbook = root / "发票台账.xlsx"
            export_workbook(workbook, reopened)
            with ZipFile(workbook) as package:
                self.assertIsNone(package.testzip())
                ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                summary = ElementTree.fromstring(package.read("xl/worksheets/sheet1.xml"))
                cached_total = summary.findtext(".//m:c[@r='E5']/m:v", namespaces=ns)
                self.assertEqual(cached_total, "84.47")
                strings = package.read("xl/sharedStrings.xml").decode()
                self.assertIn("00123456789012345678", strings)

    def test_legacy_rows_and_duplicate_imports_keep_batch_and_print_history(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            ledger = Ledger(root / "ledger.sqlite3")
            data = Invoice(date="2026-12-01", gross="2.16", number="00123456789012345678",
                           key="00123456789012345678")
            ledger.register("first", data, "项目", "", "报销编号", root / "a.pdf")
            with closing(sqlite3.connect(ledger.path)) as connection, connection:
                for field in ("batch_number", "pdf_printed_at", "word_printed_at"):
                    connection.execute(f"ALTER TABLE invoices DROP COLUMN {field}")

            legacy, = ledger.rows()
            self.assertEqual(BrowserWorkflow.ledger_record(legacy, None)["cells"][:4],
                             ("", "2.16", "未记录", "无验收单"))
            ledger.record_print_submissions("pdf", ["first"])
            ledger.confirm("first", data.date, "项目", "", "报销编号", "", 216, root / "a.pdf", root / "a.docx")
            row, known = ledger.register("other-copy", data, "项目", "", "", root / "b.pdf", batch_number=3)
            self.assertTrue(known)
            self.assertEqual(row["digest"], "first")
            self.assertEqual(BrowserWorkflow.ledger_record(row, [3, 4])["cells"][:4],
                             ("3 号、4 号", "2.16", "已提交", "未记录"))
            ledger.record_print_submissions("word", ["first"])
            row, = Ledger(ledger.path).rows()
            self.assertEqual(BrowserWorkflow.ledger_record(row, None)["cells"][:4],
                             ("3 号", "2.16", "已提交", "已提交"))


if __name__ == "__main__":
    unittest.main()
