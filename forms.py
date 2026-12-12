from copy import deepcopy
from datetime import date
from itertools import count
from pathlib import Path
import re
import subprocess
from threading import Lock
from zipfile import BadZipFile, ZipFile
from lxml import etree

from invoice import ZERO, money

ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "template.docx"
DOCUMENT_XML = "word/document.xml"
CORE_XML = "docProps/core.xml"
IDENTIFIER = "{http://purl.org/dc/elements/1.1/}identifier"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PROJECT_UNIT = "信息与通信工程学院"
STORAGE = "信息与通信工程学院416"
CAPACITY = 6
WORD_LOCK = Lock()


class PageOverflow(ValueError):
    pass


def stored_invoice_id(path):
    try:
        with ZipFile(path) as document:
            core = etree.fromstring(document.read(CORE_XML))
        return core.findtext(IDENTIFIER)
    except (BadZipFile, KeyError, OSError, etree.XMLSyntaxError):
        return None


def acceptance_path(folder, stem, invoice_id, reserved=()):
    for sequence in count(1):
        suffix = "" if sequence == 1 else f" ({sequence})"
        path = folder / f"{stem}{suffix}.docx"
        if path not in reserved and (not path.exists() or stored_invoice_id(path) == invoice_id):
            return path


def update_template(source, output, updates, detail_rows=None, font_size=None, invoice_id=None):
    with ZipFile(source) as original:
        root = etree.fromstring(original.read(DOCUMENT_XML))
        table = root.find(f".//{W}tbl")
        rows = table.findall(f"{W}tr")
        for (row, column), value in updates.items():
            cell = rows[row].findall(f"{W}tc")[column]
            texts = list(cell.iter(f"{W}t"))
            if not texts and value:
                paragraph = cell.find(f"{W}p")
                run = etree.SubElement(paragraph, f"{W}r")
                sample = rows[4].findall(f"{W}tc")[column].find(f".//{W}r/{W}rPr")
                if sample is not None:
                    run.append(deepcopy(sample))
                texts = [etree.SubElement(run, f"{W}t")]
            if texts:
                texts[0].text = str(value)
                for text in texts[1:]:
                    text.text = ""
                if value and font_size:
                    run = texts[0].getparent()
                    style = run.find(f"{W}rPr")
                    if style is None:
                        style = etree.Element(f"{W}rPr")
                        run.insert(0, style)
                    for tag in ("sz", "szCs"):
                        size = style.find(f"{W}{tag}")
                        if size is None:
                            size = etree.SubElement(style, f"{W}{tag}")
                        points = int(size.get(f"{W}val", str(font_size * 2)))
                        size.set(f"{W}val", str(min(points, font_size * 2)))
        if detail_rows is not None:
            for row in rows[4 + detail_rows:4 + CAPACITY]:
                table.remove(row)
        replacements = {DOCUMENT_XML: etree.tostring(root, encoding="UTF-8", standalone=True)}
        if invoice_id:
            core = etree.fromstring(original.read(CORE_XML))
            identifier = core.find(IDENTIFIER)
            if identifier is None:
                identifier = etree.SubElement(core, IDENTIFIER)
            identifier.text = invoice_id
            replacements[CORE_XML] = etree.tostring(core, encoding="UTF-8", standalone=True)
        with ZipFile(output, "w") as result:
            for member in original.infolist():
                content = replacements.get(member.filename)
                result.writestr(member, content if content is not None else original.read(member.filename))


def render_form(path, fields, items, *, detail_rows=None, font_size=None, invoice_id=None):
    bought = date.fromisoformat(fields["date"])
    updates = {
        (0, 1): fields["unit"], (0, 3): fields["seller"],
        (1, 1): f"{bought.year}年{bought.month}月{bought.day}日", (1, 3): fields["fund"],
        (10, 1): f'{sum((item.gross for item in items), ZERO):.2f}',
    }
    for i, item in enumerate(items, 1):
        values = (i, item.name, "", format(item.qty.normalize(), "f"),
                  f"{money(item.gross / item.qty):.2f}", f"{item.gross:.2f}",
                  fields["storage"])
        updates.update({(i + 3, col): value for col, value in enumerate(values)})
    update_template(TEMPLATE, path, updates, detail_rows, font_size, invoice_id)


def render_single_page(path, fields, items, pdf=None, *, invoice_id=None):
    layouts = [(None, None)]
    if len(items) < CAPACITY:
        layouts.append((len(items), None))
    layouts.extend((len(items), size) for size in (10, 9, 8))
    for detail_rows, font_size in layouts:
        render_form(path, fields, items, detail_rows=detail_rows, font_size=font_size, invoice_id=invoice_id)
        try:
            check_page(path, pdf)
            return
        except PageOverflow:
            continue
    raise PageOverflow("验收单删去空行并缩小字号后仍超过一页，请合并明细或缩短物资名称。")


def check_page(document, pdf=None):
    if word_pages(document, pdf) != 1:
        raise PageOverflow("这份验收单超出一页。请合并或精简物资名称后重试。")


def word_pages(document, pdf=None):
    args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            str(ROOT / "check-word.ps1"), "-Document", str(document)]
    if pdf:
        args += ["-Render", str(pdf)]
    with WORD_LOCK:
        result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=40, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise ValueError("无法用 Microsoft Word 检查页数。请确认 Word 可正常启动后重试。")
    count = result.stdout.strip()
    if not re.fullmatch(r"[1-9][0-9]*", count):
        raise ValueError("Microsoft Word 未返回有效页数，请重试。")
    return int(count)
