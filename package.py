from argparse import ArgumentParser
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile


app = Path(__file__).resolve().parent
files = ("app.py", "archive.py", "desktop_style.py", "inbox_monitor.py", "invoice_tabs.py", "invoice.py", "forms.py", "ledger.py", "ledger_view.py", "template.docx", "finance.ico",
         "printing.py", "check-word.ps1", "start.ps1", "使用说明.txt", "启动验收单工具.cmd")


def main():
    parser = ArgumentParser(description="Build the portable Windows invoice application.")
    parser.add_argument("--dependencies", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    runtime = Path(sys.executable).resolve().parent
    if not (runtime / "pythonw.exe").is_file() or not (runtime / "tcl").is_dir():
        parser.error("Use a full Windows CPython installation with Tcl/Tk.")
    if not (args.dependencies / "rapidocr_onnxruntime").is_dir():
        parser.error("Install requirements.txt into the dependency directory first.")
    if not (args.dependencies / "pypdfium2_raw" / "pdfium.dll").is_file():
        parser.error("The Windows x64 PDFium wheel is missing from the dependency directory.")
    if not (args.dependencies / "xlsxwriter").is_dir():
        parser.error("XlsxWriter is missing from the dependency directory.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".tmp")
    try:
        with ZipFile(temporary, "w", ZIP_DEFLATED, compresslevel=4) as archive:
            for file in files:
                archive.write(app / file, f"验收单工具/{file}")
            for directory, prefix, excludes in (
                (args.dependencies, "ocr-deps", {"bin"}),
                (runtime, "runtime", {"BUILD", "include", "libs", "Scripts"}),
            ):
                for file in directory.rglob("*"):
                    rel = file.relative_to(directory)
                    if (not file.is_file() or rel.parts[0] in excludes or
                            {"__pycache__", "site-packages"} & set(rel.parts)):
                        continue
                    archive.write(file, f"验收单工具/{prefix}/{rel.as_posix()}")
        with ZipFile(temporary) as archive:
            if damaged := archive.testzip():
                raise OSError(f"Invalid ZIP entry: {damaged}")
        temporary.replace(args.output)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
