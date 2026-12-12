from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from archive import copy_invoice, digest_file, rename_invoice
from forms import render_form
from invoice import Invoice, Item, decimal
from ledger import Ledger


class LedgerCleanupTests(unittest.TestCase):
    def test_removes_verified_outputs_only_and_retains_a_failed_record(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            ledger = Ledger(base / "ledger.sqlite3")
            archive = base / "archive"
            original = base / "original.pdf"
            original.write_bytes(b"original invoice")
            pdf, created = copy_invoice(original, archive)
            self.assertTrue(created)
            self.assertEqual(copy_invoice(original, archive), (pdf, False))
            self.assertEqual(copy_invoice(pdf, archive), (pdf, False))
            digest = digest_file(pdf)
            day = "2026-12-12"
            invoice = Invoice(date=day, gross="12.05")
            ledger.register(digest, invoice, "项目", "张三", "126", pdf, owned_pdf=pdf)
            renamed = rename_invoice(pdf, "张三", "12.05", "126")
            ledger.update_pdf(digest, renamed, renamed)
            word = base / "126_张三_12.05.docx"
            render_form(word, dict(date=day, unit="单位", seller="供货商", fund="项目", storage="地点"),
                        [Item("物资", decimal(1), decimal("12.05"))], invoice_id=f"urn:sha256:{digest}")
            ledger.confirm(digest, day, "项目", "张三", "126", "供货商", 1205, renamed, word)

            legacy = base / "旧发票.pdf"
            legacy.write_bytes(b"unverified")
            ledger.register("legacy", invoice, "项目", "", "", legacy)
            locked = base / "locked.pdf"
            locked.write_bytes(b"locked")
            locked_digest = digest_file(locked)
            ledger.register(locked_digest, invoice, "项目", "", "", locked, owned_pdf=locked)
            unlink = Path.unlink

            def delete(path, *args, **kwargs):
                if path == locked:
                    raise PermissionError("文件正在使用")
                return unlink(path, *args, **kwargs)

            with patch.object(Path, "unlink", delete):
                removed, deleted, preserved, failed = ledger.remove_with_files({digest, "legacy", locked_digest})
            self.assertEqual(removed, {digest, "legacy"})
            self.assertEqual(deleted, 2)
            self.assertEqual(preserved, 1)
            self.assertEqual(failed, ["文件正在使用"])
            self.assertFalse(renamed.exists())
            self.assertFalse(word.exists())
            self.assertTrue(original.is_file())
            self.assertTrue(legacy.is_file())
            self.assertTrue(locked.is_file())
            self.assertEqual([row["digest"] for row in ledger.rows()], [locked_digest])
