from argparse import ArgumentParser
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile


app = Path(__file__).resolve().parent
files = ("app.py", "archive.py", "desktop_style.py", "inbox_monitor.py", "invoice_tabs.py", "invoice.py", "forms.py", "ledger.py", "ledger_view.py", "template.docx", "finance.ico",
         "printing.py", "check-word.ps1", "使用说明.txt", "web_app.py", "web.html", "web.js")


def main():
    parser = ArgumentParser(description="Build the portable Windows invoice application.")
    parser.add_argument("--dependencies", type=Path, required=True)
    parser.add_argument("--vc-runtime", type=Path, required=True)
    parser.add_argument("--launcher", type=Path, required=True)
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
    cpp_runtime = ("msvcp140.dll", "msvcp140_1.dll")
    if any(not (args.vc_runtime / name).is_file() for name in cpp_runtime):
        parser.error("Use the x64 Microsoft.VC143.CRT directory from the Visual Studio Redist folder.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".tmp")
    try:
        with ZipFile(temporary, "w", ZIP_DEFLATED, compresslevel=4) as archive:
            archive.write(args.launcher, "验收单工具/InvoiceLauncher.exe")
            for name in cpp_runtime:
                archive.write(args.vc_runtime / name, f"验收单工具/runtime/{name}")
            for file in files:
                archive.write(app / file, f"验收单工具/{file}")
            for directory, prefix, excludes in (
                (args.dependencies, "ocr-deps", {"bin"}),
                (runtime, "runtime", {"BUILD", "include", "libs", "Scripts"}),
            ):
                for file in directory.rglob("*"):
                    rel = file.relative_to(directory)
                    if (not file.is_file() or rel.parts[0] in excludes or
                            (prefix == "runtime" and len(rel.parts) == 1 and rel.name in cpp_runtime) or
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
