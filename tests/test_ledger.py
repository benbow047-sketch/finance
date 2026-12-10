from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from invoice import Invoice, parse_invoice
from ledger import Ledger
from ledger_view import export_workbook, totals


class LedgerTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
