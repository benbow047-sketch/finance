import ctypes
import hashlib
from itertools import count
import json
import os
import re
import tempfile
from pathlib import Path

from invoice import ZERO, decimal, money


PERSON = r"[\u3400-\u9fff·]{2,8}"
AMOUNT = r"\d+(?:\.\d{1,2})?"
NAMED_INVOICE = re.compile(rf"({PERSON})\s*_\s*{AMOUNT}(?: \(\d+\))?(?:_(.+))?")
INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def name_from_filename(path):
    stem = path.stem.strip()
    match = NAMED_INVOICE.fullmatch(stem) or re.fullmatch(rf"{AMOUNT}\s*\+\s*({PERSON})", stem)
    if match:
        name = match[1]
        if name not in {"发票", "电子发票", "普通发票", "增值税发票", "报销发票"}:
            return name
    return ""


def number_from_filename(path):
    match = NAMED_INVOICE.fullmatch(path.stem.strip())
    return (match[2] or "") if match and name_from_filename(path) else ""


def move_pdf(source, directory, stem, tail=""):
    for sequence in count(1):
        suffix = "" if sequence == 1 else f" ({sequence})"
        target = directory / f"{stem}{suffix}{tail}.pdf"
        if target == source:
            return source
        if target.exists():
            continue
        try:
            # Windows rename refuses to overwrite, including a file created after the check.
            return source.rename(target)
        except FileExistsError:
            continue


def rename_invoice(path, person, amount, number):
    person = person.strip()
    if not person or len(person) > 40 or INVALID_FILENAME.search(person):
        raise ValueError("请填写有效的报销人姓名，最多 40 个字符。")
    number = number.strip()
    if not number or len(number) > 40 or number.endswith(".") or INVALID_FILENAME.search(number):
        raise ValueError("请填写有效的编号，最多 40 个字符，且不能包含文件名禁用符号。")
    total = decimal(amount)
    if total <= ZERO or money(total) != total:
        raise ValueError("请填写大于零且精确到分的发票价税合计。")
    return move_pdf(path, path.parent, f"{person}_{total:.2f}", f"_{number}")


def known_folder(folder_id, fallback):
    buffer = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, folder_id, None, 0, buffer) == 0:
        return Path(buffer.value)
    return Path.home() / fallback


def default_archive_dir():
    finance = known_folder(0x10, "Desktop") / "财务"
    if finance.is_dir():
        return finance / "发票归档"
    return known_folder(5, "Documents") / "报销归档"


def load_output_dirs(settings):
    try:
        values = json.loads(settings.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        values = {}
    if not isinstance(values, dict):
        values = {}

    def selected_dir(key):
        value = values.get(key)
        return Path(value) if isinstance(value, str) and Path(value).is_absolute() else None

    archive = selected_dir("archive") or default_archive_dir()
    acceptance = selected_dir("acceptance") or archive.parent / "非固定资产验收单"
    return archive, acceptance


def save_output_dirs(settings, archive, acceptance):
    fd, temp = tempfile.mkstemp(dir=settings.parent, suffix=".tmp")
    draft = Path(temp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"archive": str(archive), "acceptance": str(acceptance)}, stream, ensure_ascii=False)
        draft.replace(settings)
    finally:
        draft.unlink(missing_ok=True)


def digest_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def archive_invoice(source, root):
    if source.parent.resolve() == root.resolve():
        return source
    size = source.stat().st_size
    digest = digest_file(source)
    root.mkdir(parents=True, exist_ok=True)
    for existing in root.iterdir():
        if (existing.suffix.lower() == ".pdf" and existing.is_file()
                and existing.stat().st_size == size and digest_file(existing) == digest):
            return existing
    fd, temp = tempfile.mkstemp(dir=root, suffix=".tmp")
    draft = Path(temp)
    try:
        with os.fdopen(fd, "wb") as output, source.open("rb") as original:
            for block in iter(lambda: original.read(1024 * 1024), b""):
                output.write(block)
        if digest_file(draft) != digest:
            raise OSError("复制期间原发票发生变化，请重新选择。")
        stem = source.stem[:85].rstrip(" .") or "发票"
        return move_pdf(draft, root, stem)
    finally:
        draft.unlink(missing_ok=True)
