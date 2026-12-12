from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from inbox_monitor import InboxMonitor


class InboxMonitorTest(unittest.TestCase):
    def test_waits_for_a_complete_stable_pdf_and_ignores_unchanged_files(self):
        with TemporaryDirectory() as temporary, patch("inbox_monitor.monotonic") as clock:
            directory = Path(temporary)
            monitor = InboxMonitor(directory)
            invoice = directory / "invoice.PDF"
            invoice.write_bytes(b"%PDF-1.4\n")
            (directory / "ignore.txt").write_bytes(b"%%EOF")
            subdirectory = directory / "subfolder"
            subdirectory.mkdir()
            (subdirectory / "ignore.pdf").write_bytes(b"%%EOF")

            clock.return_value = 0
            self.assertEqual(monitor.ready_files(), [])
            clock.return_value = 2
            self.assertEqual(monitor.ready_files(), [])
            invoice.write_bytes(b"%PDF-1.4\nFirst version\n%%EOF")
            clock.return_value = 3
            self.assertEqual(monitor.ready_files(), [])
            clock.return_value = 5
            self.assertEqual(monitor.ready_files(), [invoice])
            monitor.mark_processed(invoice)
            self.assertEqual(monitor.ready_files(), [])
            invoice.write_bytes(b"%PDF-1.4\nReplacement version\n%%EOF")
            self.assertEqual(monitor.ready_files(), [])
            clock.return_value = 7
            self.assertEqual(monitor.ready_files(), [invoice])

    def test_recursive_scan_finds_new_subfolders_and_skips_output_directories(self):
        with TemporaryDirectory() as temporary, patch("inbox_monitor.monotonic") as clock:
            directory = Path(temporary)
            archive = directory / "archive"
            output = directory / "word"
            monitor = InboxMonitor(directory, recursive=True, excluded=(archive, output))
            first = directory / "incoming" / "deeper" / "01.PDF"
            skipped = (archive / "month" / "A.pdf", output / "B.pdf")
            for path in (first, *skipped):
                path.parent.mkdir(parents=True)
                path.write_bytes(b"%%EOF")
            clock.return_value = 0
            self.assertEqual(monitor.ready_files(), [])
            clock.return_value = 2
            self.assertEqual(monitor.ready_files(), [first])
            monitor.mark_processed(first)

            new = directory / "another project" / "02.pdf"
            new.parent.mkdir()
            new.write_bytes(b"%%EOF")
            clock.return_value = 3
            self.assertEqual(monitor.ready_files(), [])
            clock.return_value = 5
            self.assertEqual(monitor.ready_files(), [new])

            monitor.stop()
            self.assertEqual(monitor.ready_files(), [])
