from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from archive import invoice_filename_fields, invoice_stem, rename_invoice
from forms import acceptance_path


class FilenameTests(unittest.TestCase):
    def test_reads_current_and_legacy_invoice_names(self):
        examples = {
            "58.00_示例A_126.pdf": ("示例A", "126"),
            "58.00_示例A_A_126 (2).pdf": ("示例A", "A_126"),
            "58.00_示例A_001.25.pdf": ("示例A", "001.25"),
            "126_示例A_58.00.pdf": ("示例A", "126"),
            "A_126_示例A_58.00 (2).pdf": ("示例A", "A_126"),
            "示例A_58.00 (2)_126.pdf": ("示例A", "126"),
            "张三_58.00_126.pdf": ("张三", "126"),
            "27.80+张三.pdf": ("张三", ""),
            "电子发票_58.00_126.pdf": ("", ""),
        }
        for filename, fields in examples.items():
            with self.subTest(filename=filename):
                self.assertEqual(invoice_filename_fields(Path(filename)), fields)

    def test_pdf_and_word_use_the_same_amount_first_stem(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / "示例A_58.00_126.pdf"
            source.write_bytes(b"invoice")
            archive = rename_invoice(source, "示例A", "58", "126")
            self.assertEqual(archive.name, "58.00_示例A_126.pdf")
            self.assertEqual(rename_invoice(archive, "示例A", "58.00", "126"), archive)
            word_stem = invoice_stem("示例A", "58.00", "126")
            word = acceptance_path(directory, word_stem, "invoice-id")
            self.assertEqual(word.name, "58.00_示例A_126.docx")

            word.write_bytes(b"another file")
            self.assertEqual(acceptance_path(directory, word_stem, "invoice-id").name,
                             "58.00_示例A_126 (2).docx")
            source.write_bytes(b"another invoice")
            collision = rename_invoice(source, "示例A", "58.00", "126")
            self.assertEqual(collision.name, "58.00_示例A_126 (2).pdf")
            self.assertEqual(archive.read_bytes(), b"invoice")
