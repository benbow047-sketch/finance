from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from archive import read_settings, save_output_dirs, save_print_printer
from printing import print_batch, print_layout, submit_print_jobs


class PrintingTests(unittest.TestCase):
    def test_selected_printer_does_not_fall_back_to_windows_default(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "invoice.pdf"
            path.touch()
            with patch("printing.default_printer") as system_default, patch(
                "printing.print_pdf", side_effect=OSError("不可用")
            ) as submit:
                self.assertEqual(print_batch([("发票", path)], "pdf", printer="Selected"), (0, ["发票：不可用"]))
            system_default.assert_not_called()
            submit.assert_called_once_with(path, "Selected")

    def test_printer_setting_is_preserved_by_other_settings(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            settings = base / "settings.json"
            save_print_printer(settings, "Selected")
            save_output_dirs(settings, base / "pdf", base / "word", fund_history=["项目"])
            self.assertEqual(read_settings(settings)["print_printer"], "Selected")
            save_print_printer(settings, None)
            self.assertNotIn("print_printer", read_settings(settings))
            self.assertEqual(read_settings(settings)["fund_history"], ["项目"])

    def test_batch_continues_after_missing_file_and_print_failure(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            first, second, third = (base / name for name in ("first.pdf", "second.pdf", "third.pdf"))
            for path in (first, second, third):
                path.touch()
            with patch("printing.default_printer", return_value="Test printer") as printer, patch(
                "printing.print_pdf", side_effect=[None, OSError("打印机错误"), None]
            ) as submit:
                successful, failed = submit_print_jobs([("一号", first), ("缺少", ""), ("二号", second),
                                                         ("三号", third)], "pdf")
            self.assertEqual(successful, [0, 3])
            self.assertEqual(failed, ["缺少：找不到对应文件。", "二号：打印机错误"])
            printer.assert_called_once()
            self.assertEqual([call.args for call in submit.call_args_list],
                             [(first, "Test printer"), (second, "Test printer"), (third, "Test printer")])

    def test_word_uses_temporary_pdf_and_keeps_the_original_job_name(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / "验收单.docx"
            source.touch()
            with patch("printing.default_printer", return_value="Test printer"), patch(
                "printing.word_pages"
            ) as export, patch("printing.print_pdf") as submit:
                self.assertEqual(print_batch([("一号", source)], "word"), (1, []))
            exported = export.call_args.args[1]
            self.assertEqual(export.call_args.args[0], source)
            submit.assert_called_once_with(exported, "Test printer", name=source.name)

    def test_landscape_page_rotates_into_a_portrait_printable_area(self):
        scale, rotation, (x, y, width, height) = print_layout((840, 595), (2400, 3300), (300, 300))
        self.assertEqual(rotation, 90)
        self.assertLessEqual(scale, 300 / 72)
        self.assertGreaterEqual(min(x, y), 0)
        self.assertLessEqual(x + width, 2400)
        self.assertLessEqual(y + height, 3300)
