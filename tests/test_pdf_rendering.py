from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
from pypdfium2 import PdfDocument

from invoice import invoice_image


class PdfRenderingTests(unittest.TestCase):
    def make_pdf(self, directory, count):
        path = Path(directory) / "本地发票.pdf"
        with closing(PdfDocument.new()) as document:
            for _ in range(count):
                document.new_page(120, 80).close()
            document.save(path)
        return path

    def test_renders_pdf_in_process(self):
        with TemporaryDirectory() as directory:
            document = self.make_pdf(directory, 1)
            output = Path(directory) / "page.png"
            invoice_image(document, output)
            with Image.open(output) as image:
                self.assertEqual(image.width, 2200)
                self.assertGreater(image.height, 1000)

    def test_rejects_multiple_pages_before_rendering(self):
        with TemporaryDirectory() as directory:
            document = self.make_pdf(directory, 2)
            output = Path(directory) / "page.png"
            with self.assertRaisesRegex(ValueError, "多页"):
                invoice_image(document, output)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
