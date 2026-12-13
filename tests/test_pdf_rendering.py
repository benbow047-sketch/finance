from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
from pypdfium2 import PdfDocument

from invoice import invoice_images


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
            images = invoice_images(document, Path(directory))
            self.assertEqual(len(images), 1)
            with Image.open(images[0]) as image:
                self.assertEqual(image.width, 2200)
                self.assertGreater(image.height, 1000)

    def test_renders_multiple_pages_in_order(self):
        with TemporaryDirectory() as directory:
            document = self.make_pdf(directory, 2)
            images = invoice_images(document, Path(directory))
            self.assertEqual([image.name for image in images], ["page-1.png", "page-2.png"])
            for output in images:
                with Image.open(output) as image:
                    self.assertEqual(image.width, 2200)


if __name__ == "__main__":
    unittest.main()
