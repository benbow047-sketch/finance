from contextlib import closing
import ctypes as ct
from ctypes import wintypes as w
from pathlib import Path
from tempfile import TemporaryDirectory

from forms import word_pages
from invoice import PDFIUM_LOCK


class DocInfo(ct.Structure):
    _fields_ = [("size", ct.c_int), ("name", w.LPCWSTR), ("output", w.LPCWSTR),
                ("datatype", w.LPCWSTR), ("flags", w.DWORD)]


class BitmapInfo(ct.Structure):
    _fields_ = [("size", w.DWORD), ("width", w.LONG), ("height", w.LONG),
                ("planes", w.WORD), ("bits", w.WORD), ("compression", w.DWORD),
                ("image_size", w.DWORD), ("x_resolution", w.LONG), ("y_resolution", w.LONG),
                ("colors_used", w.DWORD), ("colors_important", w.DWORD)]


class PrinterInfo(ct.Structure):
    _fields_ = [("printer_name", w.LPWSTR), ("server_name", w.LPWSTR), ("attributes", w.DWORD)]


def bind(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


def default_printer():
    get_name = bind(ct.WinDLL("winspool.drv", use_last_error=True), "GetDefaultPrinterW", w.BOOL,
                    w.LPWSTR, ct.POINTER(w.DWORD))
    size = w.DWORD()
    get_name(None, ct.byref(size))
    if not size.value:
        raise OSError("找不到 Windows 默认打印机。请在系统设置中选择默认打印机。")
    name = ct.create_unicode_buffer(size.value)
    if not get_name(name, ct.byref(size)):
        raise ct.WinError(ct.get_last_error())
    return name.value


def printer_names():
    enumerate_printers = bind(ct.WinDLL("winspool.drv", use_last_error=True), "EnumPrintersW", w.BOOL,
                              w.DWORD, w.LPWSTR, w.DWORD, ct.c_void_p, w.DWORD,
                              ct.POINTER(w.DWORD), ct.POINTER(w.DWORD))
    flags = 0x2 | 0x4  # Local printers and network printers connected by the user.
    size = w.DWORD()
    count = w.DWORD()
    if enumerate_printers(flags, None, 4, None, 0, ct.byref(size), ct.byref(count)):
        return []
    if not size.value:
        raise ct.WinError(ct.get_last_error())
    buffer = ct.create_string_buffer(size.value)
    if not enumerate_printers(flags, None, 4, buffer, size.value, ct.byref(size), ct.byref(count)):
        raise ct.WinError(ct.get_last_error())
    printers = (PrinterInfo * count.value).from_buffer(buffer)
    return sorted({entry.printer_name for entry in printers if entry.printer_name}, key=str.casefold)


def print_layout(page_size, area, dpi):
    width, height = page_size
    pixels_x, pixels_y = area
    dpi_x, dpi_y = dpi
    paper_w, paper_h = pixels_x / dpi_x, pixels_y / dpi_y
    scale = min(paper_w / width, paper_h / height)
    turned_scale = min(paper_w / height, paper_h / width)
    rotation = 0
    if turned_scale > scale:
        width, height = height, width
        scale, rotation = turned_scale, 90
    dest_w = max(1, min(pixels_x, round(width * scale * dpi_x)))
    dest_h = max(1, min(pixels_y, round(height * scale * dpi_y)))
    bounds = ((pixels_x - dest_w) // 2, (pixels_y - dest_h) // 2, dest_w, dest_h)
    render_scale = min(300 / 72, scale * max(dpi_x, dpi_y))
    return render_scale, rotation, bounds


def print_pdf(path, printer, *, name=None, output=None):
    from pypdfium2 import PdfDocument

    gdi = ct.WinDLL("gdi32", use_last_error=True)
    create_dc = bind(gdi, "CreateDCW", w.HDC, w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, ct.c_void_p)
    cap = bind(gdi, "GetDeviceCaps", ct.c_int, w.HDC, ct.c_int)
    start_doc = bind(gdi, "StartDocW", ct.c_int, w.HDC, ct.POINTER(DocInfo))
    draw = bind(gdi, "StretchDIBits", ct.c_int, w.HDC, *([ct.c_int] * 8),
                ct.c_void_p, ct.POINTER(BitmapInfo), w.UINT, w.DWORD)
    bind(gdi, "SetStretchBltMode", ct.c_int, w.HDC, ct.c_int)
    for method in ("StartPage", "EndPage", "EndDoc", "AbortDoc", "DeleteDC"):
        bind(gdi, method, ct.c_int, w.HDC)

    with PDFIUM_LOCK:
        document = PdfDocument(path)
    dc = None
    started = False
    try:
        with PDFIUM_LOCK:
            page_count = len(document)
        if not page_count:
            raise ValueError("PDF 没有可打印的页面。")
        dc = create_dc("WINSPOOL", printer, None, None)
        if not dc:
            raise OSError(f"无法连接打印机「{printer}」。")
        area = (cap(dc, 8), cap(dc, 10))
        dpi = (cap(dc, 88), cap(dc, 90))
        if min(*area, *dpi) <= 0:
            raise OSError("打印机未返回有效的纸张设置。")
        job = DocInfo(ct.sizeof(DocInfo), name or path.name, str(output) if output else None, None, 0)
        if start_doc(dc, ct.byref(job)) <= 0:
            raise OSError("打印机拒绝了作业，请检查打印机状态。")
        started = True
        for index in range(page_count):
            with PDFIUM_LOCK, closing(document[index]) as page:
                scale, rotation, bounds = print_layout(page.get_size(), area, dpi)
                with closing(page.render(scale=scale, rotation=rotation, optimize_mode="print")) as bitmap:
                    with bitmap.to_pil() as image, image.convert("RGB") as rgb:
                        pixels = rgb.tobytes("raw", "BGRX")
                        width, height = rgb.size
            info = BitmapInfo(ct.sizeof(BitmapInfo), width, -height, 1, 32, 0, len(pixels))
            if gdi.StartPage(dc) <= 0:
                raise OSError(f"无法开始打印第 {index + 1} 页。")
            gdi.SetStretchBltMode(dc, 4)
            if draw(dc, *bounds, 0, 0, width, height, pixels, ct.byref(info), 0, 0x00CC0020) <= 0:
                raise OSError(f"无法提交第 {index + 1} 页。")
            if gdi.EndPage(dc) <= 0:
                raise OSError(f"无法结束第 {index + 1} 页的打印。")
        if gdi.EndDoc(dc) <= 0:
            raise OSError("打印作业未能提交完成。")
        started = False
    finally:
        if dc:
            if started:
                gdi.AbortDoc(dc)
            gdi.DeleteDC(dc)
        with PDFIUM_LOCK:
            document.close()


def print_batch(records, column, *, printer=None):
    submitted, failed = submit_print_jobs(records, column, printer=printer)
    return len(submitted), failed


def submit_print_jobs(records, column, *, printer=None):
    submitted = []
    failed = []
    for index, (label, filename) in enumerate(records):
        try:
            if not filename or not Path(filename).is_file():
                raise FileNotFoundError("找不到对应文件。")
            path = Path(filename)
            if printer is None:
                printer = default_printer()
            if column == "word":
                with TemporaryDirectory() as temp:
                    pdf = Path(temp) / "print.pdf"
                    word_pages(path, pdf)
                    print_pdf(pdf, printer, name=path.name)
            else:
                print_pdf(path, printer)
        except Exception as error:
            failed.append(f"{label}：{str(error) or '提交打印失败。'}")
        else:
            submitted.append(index)
    return submitted, failed
