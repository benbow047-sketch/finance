import ctypes
import hashlib
from itertools import count
import json
import os
import re
from shutil import copy2
import tempfile
from pathlib import Path

from invoice import ZERO, decimal, money


PERSON = r"[\u3400-\u9fff·]{2,8}"
AMOUNT = r"\d+(?:\.\d{1,2})?"
AMOUNT_FIRST = re.compile(r"\d+\.\d{2}_(?P<person>[^_]{1,40})_(?P<number>.+?)(?: \(\d+\))?")
NUMBER_FIRST = re.compile(rf"(?P<number>.+)_(?P<person>[^_]{{1,40}})_{AMOUNT}(?: \(\d+\))?")
NAME_FIRST = re.compile(rf"(?P<person>[^_]{{1,40}})\s*_\s*{AMOUNT}(?: \(\d+\))?(?:_(?P<number>.+))?")
INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def invoice_filename_fields(path):
    stem = path.stem.strip()
    for pattern in (AMOUNT_FIRST, NUMBER_FIRST, NAME_FIRST):
        match = pattern.fullmatch(stem)
        if match and valid_filename_person(match["person"]):
            return match["person"].strip(), (match["number"] or "").strip()
    match = re.fullmatch(rf"{AMOUNT}\s*\+\s*({PERSON})", stem)
    return (match[1], "") if match and valid_filename_person(match[1]) else ("", "")


def valid_filename_person(person):
    return (any(char.isalpha() for char in person)
            and person.strip() not in {"发票", "电子发票", "普通发票", "增值税发票", "报销发票"})


def move_pdf(source, directory, stem):
    for sequence in count(1):
        suffix = "" if sequence == 1 else f" ({sequence})"
        target = directory / f"{stem}{suffix}.pdf"
        if target == source:
            return source
        if target.exists():
            continue
        try:
            # Windows rename refuses to overwrite, including a file created after the check.
            return source.rename(target)
        except FileExistsError:
            continue


def invoice_stem(person, amount, number):
    person = person.strip()
    if not person or len(person) > 40 or INVALID_FILENAME.search(person):
        raise ValueError("请填写有效的报销人姓名，最多 40 个字符。")
    number = number.strip()
    if not number or len(number) > 40 or number.endswith(".") or INVALID_FILENAME.search(number):
        raise ValueError("请填写有效的编号，最多 40 个字符，且不能包含文件名禁用符号。")
    total = decimal(amount)
    if total <= ZERO or money(total) != total:
        raise ValueError("请填写大于零且精确到分的发票价税合计。")
    return f"{total:.2f}_{person}_{number}"


def rename_invoice(path, person, amount, number):
    return move_pdf(path, path.parent, invoice_stem(person, amount, number))


def copy_reimbursement_files(pairs, destination):
    destination = destination.resolve()
    if not destination.is_dir():
        raise ValueError("请选择一个存在的打包文件夹。")
    for pair in pairs:
        for source in pair:
            if not source.is_file():
                raise FileNotFoundError(f"找不到材料文件：{source}")

    copied = []
    with tempfile.TemporaryDirectory(dir=destination, prefix=".打包-") as staging:
        drafts = []
        for index, (pdf, word) in enumerate(pairs):
            if (pdf.stem == word.stem and pdf.parent.resolve() == destination
                    and word.parent.resolve() == destination):
                continue
            draft_pdf = Path(staging) / f"{index}.pdf"
            draft_word = Path(staging) / f"{index}.docx"
            copy2(pdf, draft_pdf)
            copy2(word, draft_word)
            drafts.append((pdf.stem, draft_pdf, draft_word))
        try:
            for stem, draft_pdf, draft_word in drafts:
                for sequence in count(1):
                    name = stem if sequence == 1 else f"{stem} ({sequence})"
                    pdf_target = destination / f"{name}.pdf"
                    word_target = destination / f"{name}.docx"
                    if pdf_target.exists() or word_target.exists():
                        continue
                    draft_pdf.rename(pdf_target)
                    copied.append(pdf_target)
                    draft_word.rename(word_target)
                    copied.append(word_target)
                    break
        except OSError:
            for target in copied:
                target.unlink(missing_ok=True)
            raise
    return len(copied)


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


def read_settings(settings):
    try:
        values = json.loads(settings.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return values if isinstance(values, dict) else {}


def selected_dir(values, key):
    value = values.get(key)
    return Path(value) if isinstance(value, str) and Path(value).is_absolute() else None


def load_output_dirs(settings):
    values = read_settings(settings)
    archive = selected_dir(values, "archive") or default_archive_dir()
    acceptance = selected_dir(values, "acceptance") or archive.parent / "非固定资产验收单"
    return archive, acceptance


def load_inbox_dir(settings):
    return selected_dir(read_settings(settings), "inbox")


def save_output_dirs(settings, archive, acceptance, inbox=None, *,
                     archive_enabled=True, word_enabled=True, fund_history=(), removed_funds=(), inbox_recursive=False):
    values = read_settings(settings)
    values.update(archive=str(archive), acceptance=str(acceptance), archive_enabled=archive_enabled,
                  word_enabled=word_enabled, inbox_recursive=inbox_recursive)
    for key, value in (("fund_history", list(fund_history)), ("removed_funds", sorted(removed_funds)),
                       ("inbox", str(inbox) if inbox else "")):
        if value:
            values[key] = value
        else:
            values.pop(key, None)
    write_settings(settings, values)


def save_print_printer(settings, printer):
    values = read_settings(settings)
    if printer:
        values["print_printer"] = printer
    else:
        values.pop("print_printer", None)
    write_settings(settings, values)


def write_settings(settings, values):
    fd, temp = tempfile.mkstemp(dir=settings.parent, suffix=".tmp")
    draft = Path(temp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(values, stream, ensure_ascii=False)
        draft.replace(settings)
    finally:
        draft.unlink(missing_ok=True)


def digest_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def archive_invoice(source, root, *, expected_digest=None):
    path, _ = copy_invoice(source, root, expected_digest=expected_digest)
    return path


def copy_invoice(source, root, *, expected_digest=None):
    if source.parent.resolve() == root.resolve():
        if expected_digest and digest_file(source) != expected_digest:
            raise OSError("原发票内容已变化，请重新导入。")
        return source, False
    size = source.stat().st_size
    digest = digest_file(source)
    if expected_digest and digest != expected_digest:
        raise OSError("原发票内容已变化，请重新导入。")
    root.mkdir(parents=True, exist_ok=True)
    for existing in root.iterdir():
        if (existing.suffix.lower() == ".pdf" and existing.is_file()
                and existing.stat().st_size == size and digest_file(existing) == digest):
            return existing, False
    fd, temp = tempfile.mkstemp(dir=root, suffix=".tmp")
    draft = Path(temp)
    try:
        with os.fdopen(fd, "wb") as output, source.open("rb") as original:
            for block in iter(lambda: original.read(1024 * 1024), b""):
                output.write(block)
        if digest_file(draft) != digest:
            raise OSError("复制期间原发票发生变化，请重新选择。")
        stem = source.stem[:85].rstrip(" .") or "发票"
        return move_pdf(draft, root, stem), True
    finally:
        draft.unlink(missing_ok=True)
