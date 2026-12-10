import os
from datetime import date
from decimal import InvalidOperation
from pathlib import Path
import re
import sqlite3
import tempfile
from subprocess import TimeoutExpired
from concurrent.futures import ThreadPoolExecutor
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from archive import (
    archive_invoice, digest_file, load_output_dirs, name_from_filename, number_from_filename,
    rename_invoice, save_output_dirs,
)
from desktop_style import SURFACE, configure_desktop
from forms import CAPACITY, PROJECT_UNIT, STORAGE, acceptance_path, render_single_page, stored_invoice_id
from invoice import Item, Invoice, ZERO, decimal, invoice_image, money, parse_invoice
from invoice_tabs import BatchInvoice, InvoiceTabs
from ledger import Ledger, amount_cents, amount_text, status
from ledger_view import LedgerWindow

ROOT = Path(__file__).resolve().parent
SETTINGS = ROOT / "归档设置.json"
CATEGORIES = ("逐项填写", "电子元件", "机械零件", "其他合并")
POOL = ThreadPoolExecutor(max_workers=1)
ENGINE = None


def recognize(path):
    global ENGINE
    from rapidocr_onnxruntime import RapidOCR
    if ENGINE is None:
        ENGINE = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=2)
    with tempfile.TemporaryDirectory() as temp:
        image = Path(temp) / "page.png"
        invoice_image(path, image)
        raw, _ = ENGINE(str(image))
        return parse_invoice(raw)


class App:
    def __init__(self, root):
        self.root = root
        self.batch = []
        self.selection = None
        self.reading = False
        self.form_entries = []
        settings_dir = SETTINGS.parent
        if settings_dir.parent.name == "非固定资产验收单工具" and settings_dir.name.startswith("app-"):
            settings_dir = settings_dir.parent
        self.ledger = Ledger(settings_dir / "发票台账.sqlite3")
        self.batch_name = ""
        self.batch_number = ""
        archive, acceptance = load_output_dirs(SETTINGS)
        self.archive_dir = tk.StringVar(value=str(archive))
        self.acceptance_dir = tk.StringVar(value=str(acceptance))
        self.fund = tk.StringVar()
        self.person = tk.StringVar()
        self.invoice_number = tk.StringVar()
        self.unit = tk.StringVar(value=PROJECT_UNIT)
        self.storage = tk.StringVar(value=STORAGE)
        self.seller, self.bought, self.total = (tk.StringVar() for _ in range(3))
        self.mode = tk.StringVar(value=CATEGORIES[0])
        self.group = tk.StringVar()
        self.auto = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="输入本次经费来源后，选择要处理的发票。")
        self.filename = tk.StringVar(value="尚未选择发票")
        self.summary = tk.StringVar()
        self.entries = [[tk.StringVar() for _ in range(3)] for _ in range(CAPACITY)]
        root.title("非固定资产验收单")
        root.minsize(850, 720)
        configure_desktop(root)
        frame = ttk.Frame(root, padding=(22, 16))
        frame.pack(fill="both", expand=True)

        header = ttk.Frame(frame)
        header.pack(fill="x", pady=(0, 12))
        ttk.Label(header, text="非固定资产验收单", style="Title.TLabel").pack(side="left")
        ttk.Button(header, text="发票台账",
                   command=lambda: LedgerWindow(root, self.ledger, self.on_ledger_removed)).pack(side="right")

        setup = ttk.Frame(frame)
        setup.pack(fill="x")
        setup.columnconfigure(0, weight=1, uniform="setup")
        setup.columnconfigure(1, weight=1, uniform="setup")
        settings = ttk.Frame(setup, style="Card.TFrame", padding=(13, 9))
        settings.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        settings.columnconfigure(1, weight=1)
        ttk.Label(settings, text="本次报销", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 3))
        self.fund_entry = self.field(settings, 1, "经费来源", self.fund)
        self.fund_entry.focus_set()
        self.field(settings, 2, "使用单位", self.unit)
        self.field(settings, 3, "存放地点或使用人", self.storage)

        destinations = ttk.Frame(setup, style="Card.TFrame", padding=(13, 9))
        destinations.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        destinations.columnconfigure(0, weight=1)
        ttk.Label(destinations, text="保存位置", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 3))
        self.select_archive = self.directory_row(destinations, 1, "发票归档路径", self.archive_dir)
        self.directory_row(destinations, 3, "非固定资产验收单路径", self.acceptance_dir)

        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=(12, 9))
        self.select = ttk.Button(bar, text="选择发票 PDF", command=self.choose, style="Primary.TButton")
        self.select.pack(side="left")
        ttk.Checkbutton(bar, text="字段齐全时自动生成", variable=self.auto).pack(side="left", padx=14)

        self.tabs_panel = ttk.Frame(frame, style="Card.TFrame", padding=(12, 7))
        batch_bar = ttk.Frame(self.tabs_panel, style="Surface.TFrame")
        batch_bar.pack(fill="x", pady=(0, 5))
        ttk.Label(batch_bar, textvariable=self.summary, style="Section.TLabel").pack(side="left")
        self.clear_button = ttk.Button(batch_bar, text="清空本批", command=self.clear_batch, state="disabled",
                                       style="Quiet.TButton")
        self.clear_button.pack(side="right")
        self.remove_button = ttk.Button(batch_bar, text="移除本张", command=self.remove_invoice, state="disabled",
                                        style="Quiet.TButton")
        self.remove_button.pack(side="right", padx=(0, 6))
        self.tabs = InvoiceTabs(self.tabs_panel, self.select_invoice, self.remove_invoice)
        self.tabs.pack(fill="x")

        detail = ttk.Frame(frame, style="Card.TFrame", padding=(13, 9))
        detail.pack(fill="both", expand=True)
        self.detail = detail
        detail.columnconfigure(0, weight=1, uniform="detail")
        detail.columnconfigure(1, weight=1, uniform="detail")
        detail.rowconfigure(2, weight=1)
        selected = ttk.Frame(detail, style="Surface.TFrame")
        selected.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 3))
        ttk.Label(selected, textvariable=self.filename, style="Section.TLabel").pack(side="left")
        self.original = ttk.Button(selected, text="查看原发票", command=self.open_original, state="disabled",
                                   style="Compact.TButton")
        self.original.pack(side="right")

        left = ttk.Frame(detail, style="Surface.TFrame")
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 12))
        left.columnconfigure(1, weight=1)
        right = ttk.Frame(detail, style="Surface.TFrame")
        right.grid(row=1, column=1, sticky="nsew")
        right.columnconfigure(1, weight=1)
        self.person_entry = self.field(left, 0, "报销人姓名", self.person)
        self.number_entry = self.field(right, 0, "编号", self.invoice_number, reserve_action=True)
        self.rename_button = ttk.Button(right, text="重命名 PDF", command=self.rename_pdf, state="disabled",
                                        style="Compact.TButton")
        self.rename_button.grid(row=0, column=2, sticky="w", padx=(6, 0))
        date_entry = self.field(left, 1, "开票日期", self.bought, "YYYY-MM-DD")
        seller_entry = self.field(right, 1, "供货单位", self.seller)
        total_entry = self.field(left, 2, "价税合计（元）", self.total)
        total_entry.bind("<FocusOut>", self.finish_form_edit)
        self.form_entries.extend((date_entry, seller_entry, total_entry))
        ttk.Label(right, text="物资填写方式", style="Card.TLabel").grid(row=2, column=0, sticky="w", padx=(0, 8))
        self.pick = ttk.Combobox(right, textvariable=self.mode, values=CATEGORIES, state="readonly")
        self.pick.grid(row=2, column=1, columnspan=2, sticky="ew", pady=2)
        self.pick.bind("<<ComboboxSelected>>", self.change_mode)
        items_panel = ttk.Frame(detail, style="Surface.TFrame")
        items_panel.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(6, 0))
        items_panel.columnconfigure(1, weight=1)
        items_panel.rowconfigure(1, weight=1)
        self.group_label = ttk.Label(items_panel, text="合并物资名称", style="Card.TLabel")
        self.group_label.grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.group_entry = ttk.Entry(items_panel, textvariable=self.group)
        self.group_entry.grid(row=0, column=1, sticky="ew", pady=2)

        self.table_area = ttk.Frame(items_panel, style="Surface.TFrame")
        self.table_area.grid(row=1, column=0, columnspan=2, sticky="nsew")
        canvas = tk.Canvas(self.table_area, height=155, background=SURFACE, highlightthickness=0)
        canvas.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(self.table_area, command=canvas.yview)
        scroll.pack(side="right", fill="y")
        canvas.configure(yscrollcommand=scroll.set)
        self.table = ttk.Frame(canvas, style="Surface.TFrame")
        table_item = canvas.create_window(0, 0, window=self.table, anchor="nw")
        self.table.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(table_item, width=event.width))
        def scroll_items(event):
            canvas.yview_scroll(-int(event.delta / 120), "units")
            return "break"
        canvas.bind("<MouseWheel>", scroll_items)
        self.table.columnconfigure(0, weight=1)
        for col, name in enumerate(("物资名称", "数量", "含税总价（元）")):
            ttk.Label(self.table, text=name, style="CardMuted.TLabel").grid(
                row=0, column=col, sticky="w", padx=(0, 7), pady=(1, 2))
        for i, values in enumerate(self.entries, 1):
            for col, value in enumerate(values):
                entry = ttk.Entry(self.table, textvariable=value, width=(13 if col else 34), style="Line.TEntry")
                entry.grid(row=i, column=col, sticky="ew", padx=(0, 7), pady=1)
                entry.bind("<MouseWheel>", scroll_items)
                self.form_entries.append(entry)
        self.change_mode()
        footer = ttk.Frame(detail, style="Surface.TFrame")
        footer.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.save = ttk.Button(footer, text="核对并生成 Word", command=self.export, state="disabled",
                               style="Primary.TButton")
        self.save.pack(side="left")
        self.confirm_button = ttk.Button(footer, text="只确认金额", command=self.confirm_amount, state="disabled")
        self.confirm_button.pack(side="left", padx=8)
        self.word_button = ttk.Button(footer, text="打开本张 Word", command=self.open_word, state="disabled")
        self.word_button.pack(side="right")
        ttk.Label(detail, textvariable=self.status, wraplength=760, style="CardMuted.TLabel").grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(7, 0))
        self.set_form_state()

    @staticmethod
    def field(frame, row, label, variable, hint="", reserve_action=False):
        ttk.Label(frame, text=label, style="Card.TLabel").grid(row=row, column=0, sticky="w", padx=(0, 9))
        entry = ttk.Entry(frame, textvariable=variable)
        entry.grid(row=row, column=1, columnspan=1 if hint or reserve_action else 2, sticky="ew", pady=2)
        if hint:
            ttk.Label(frame, text=hint, style="CardMuted.TLabel").grid(row=row, column=2, sticky="w", padx=(8, 0))
        return entry

    def change_mode(self, _event=None):
        mode = self.mode.get()
        if mode == CATEGORIES[0]:
            self.group_entry.grid_remove()
            self.group_label.grid_remove()
            self.table_area.grid()
        else:
            self.table_area.grid_remove()
            self.group_entry.grid()
            self.group_label.grid()
            if _event is not None:
                self.group.set("" if mode == "其他合并" else mode)
            editable = self.active is not None and self.active.editable
            self.group_entry.configure(state="normal" if editable and mode == "其他合并" else "readonly")

    def directory_row(self, frame, row, label, variable):
        ttk.Label(frame, text=label, style="CardMuted.TLabel").grid(
            row=row, column=0, columnspan=3, sticky="w", pady=(1, 0))
        entry = ttk.Entry(frame, textvariable=variable, state="readonly")
        entry.grid(row=row + 1, column=0, sticky="ew", pady=(1, 3))
        variable.trace_add("write", lambda *_: entry.after_idle(entry.xview_moveto, 1))
        entry.after_idle(entry.xview_moveto, 1)
        select = ttk.Button(frame, text="选择", width=5, style="Compact.TButton",
                            command=lambda: self.choose_directory(label, variable))
        select.grid(row=row + 1, column=1, padx=5)
        ttk.Button(frame, text="打开", width=5, style="Compact.TButton",
                   command=lambda: self.open_directory(variable)).grid(row=row + 1, column=2)
        return select

    def choose_directory(self, label, variable):
        old = Path(variable.get())
        folder = filedialog.askdirectory(title=f"选择{label}", initialdir=str(old if old.exists() else old.parent))
        if not folder:
            return
        variable.set(folder)
        try:
            save_output_dirs(SETTINGS, self.archive_dir.get(), self.acceptance_dir.get())
        except OSError as error:
            messagebox.showwarning("目录设置仅本次有效", str(error))

    def open_directory(self, variable):
        folder = Path(variable.get())
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(folder)
        except OSError as error:
            messagebox.showwarning("打开目录失败", str(error))

    @property
    def active(self):
        return self.batch[self.selection] if self.selection is not None else None

    def form_variables(self):
        return {"person": self.person, "reference": self.invoice_number, "seller": self.seller,
                "date": self.bought, "total": self.total, "mode": self.mode, "group": self.group}

    def capture_form(self):
        invoice = self.active
        if invoice and invoice.editable:
            invoice.values = {key: variable.get().strip() for key, variable in self.form_variables().items()}
            invoice.lines = tuple(tuple(cell.get().strip() for cell in row) for row in self.entries)

    def finish_form_edit(self, _event):
        self.capture_form()
        if self.batch:
            self.refresh_batch()

    def set_form_state(self):
        invoice = self.active
        editable = bool(invoice and invoice.editable)
        state = "normal" if editable else "readonly"
        for entry in self.form_entries:
            entry.configure(state=state)
        self.person_entry.configure(state="normal" if invoice is None else state)
        self.number_entry.configure(state="normal" if invoice is None else state)
        self.pick.configure(state="readonly" if editable else "disabled")
        for button in (self.save, self.confirm_button, self.rename_button):
            button.configure(state="normal" if editable else "disabled")
        self.original.configure(state="normal" if invoice else "disabled")
        self.word_button.configure(state="normal" if invoice and invoice.word else "disabled")
        self.remove_button.configure(state="normal" if invoice and not self.reading else "disabled")

    def show_invoice(self):
        invoice = self.active
        if invoice is None:
            return
        for key, variable in self.form_variables().items():
            variable.set(invoice.values.get(key, CATEGORIES[0] if key == "mode" else ""))
        for index, row in enumerate(self.entries):
            values = invoice.lines[index] if index < len(invoice.lines) else ("", "", "")
            for variable, value in zip(row, values):
                variable.set(value)
        path = invoice.pdf or invoice.source
        self.filename.set(f"{invoice.number}号　{path.name}")
        self.status.set(invoice.note or invoice.state)
        self.set_form_state()
        self.change_mode()

    def select_invoice(self, index):
        if not 0 <= index < len(self.batch):
            return
        self.capture_form()
        self.selection = index
        self.show_invoice()
        self.refresh_batch()
        self.tabs.reveal(index)

    def refresh_batch(self):
        total = resolved = generated = 0
        for index, invoice in enumerate(self.batch):
            cents = amount_cents(invoice.values.get("total", ""))
            if invoice.countable and cents is not None:
                total += cents
            resolved += invoice.state not in {"等待识别", "识别中"}
            generated += invoice.state == "已出单"
            price = f" ¥{amount_text(cents)}" if cents is not None else ""
            self.tabs.update_tab(index, f"{invoice.number}号{price} {invoice.state}",
                                 index == self.selection, removable=not self.reading)
        self.summary.set(f"本批 {len(self.batch)} 张　已读取 {resolved} 张　"
                         f"已出单 {generated} 张　含税合计 ¥{amount_text(total)}")

    def clear_batch(self):
        if self.reading or not self.batch:
            return
        if not messagebox.askyesno(
            "确认清空本批",
            f"清空主页面的 {len(self.batch)} 个页签及未保存的编辑？已登记的台账和归档文件会保留。",
            default="no",
        ):
            return
        self.reset_batch("本批已清空，可以选择下一批发票。")

    def remove_invoice(self, index=None):
        index = self.selection if index is None else index
        if self.reading or index is None or not 0 <= index < len(self.batch):
            return
        invoice = self.batch[index]
        if not messagebox.askyesno(
            "确认移除本张",
            f"从主页面移除 {invoice.number} 号及本张未保存的编辑？台账和归档文件会保留。",
            default="no",
        ):
            return
        previous = self.active
        if previous is not invoice:
            self.capture_form()
        self.batch.pop(index)
        if not self.batch:
            self.reset_batch("本批页签已移除，可以选择下一批发票。")
            return
        aliases = [item for item in self.batch if item.duplicate_of is invoice]
        if aliases:
            primary, *duplicates = aliases
            primary.duplicate_of = None
            primary.pdf, primary.word = invoice.pdf, invoice.word
            primary.state, primary.note, primary.countable = invoice.state, invoice.note, invoice.countable
            if invoice.state in {"已核对", "已出单"}:
                primary.values, primary.lines = dict(invoice.values), invoice.lines
            for item in duplicates:
                item.duplicate_of = primary
                item.note = f"与 {primary.number} 号内容相同，本批只计一次。"
        if previous in self.batch:
            self.selection = self.batch.index(previous)
            self.tabs.set_count(len(self.batch), preserve_scroll=True)
            self.show_invoice()
            self.refresh_batch()
        else:
            self.selection = None
            self.tabs.set_count(len(self.batch), preserve_scroll=True)
            self.select_invoice(min(index, len(self.batch) - 1))

    def reset_batch(self, note):
        self.selection = None
        self.batch.clear()
        self.tabs.set_count(0)
        self.tabs_panel.pack_forget()
        for variable in self.form_variables().values():
            variable.set("")
        for row in self.entries:
            for cell in row:
                cell.set("")
        self.mode.set(CATEGORIES[0])
        self.filename.set("尚未选择发票")
        self.status.set(note)
        self.set_form_state()
        self.change_mode()

    def on_ledger_removed(self, digests):
        self.capture_form()
        for invoice in self.batch:
            if invoice.digest in digests:
                invoice.state, invoice.countable = "已移除", False
                invoice.note = "已从台账移除。需要重新计入汇总时，请重新导入。"
        self.show_invoice()
        if self.batch:
            self.refresh_batch()

    def choose(self):
        if self.reading:
            return
        if not self.fund.get().strip():
            messagebox.showinfo("经费来源", "请先在主页面填写本次经费来源。")
            self.fund_entry.focus_set()
            return
        paths = filedialog.askopenfilenames(title="选择发票，可多选", filetypes=[("PDF 发票", "*.pdf")])
        if paths:
            self.start_import(paths)

    def start_import(self, paths):
        paths = tuple(map(Path, paths))
        if self.reading or not paths:
            return False
        if any(invoice.editable for invoice in self.batch) and not messagebox.askyesno(
            "开始新批次", "当前批次还有可编辑的发票。是否开始新批次？未保存的修改将不再显示。", default="no",
        ):
            return False
        if not self.batch:
            self.batch_name = self.person.get().strip()
            self.batch_number = self.invoice_number.get().strip()
        self.batch = []
        self.selection = None
        seen = {}
        for number, source in enumerate(paths, 1):
            invoice = BatchInvoice(source, number)
            self.batch.append(invoice)
            try:
                invoice.pdf = archive_invoice(source, Path(self.archive_dir.get()))
                invoice.digest = digest_file(invoice.pdf)
            except OSError as error:
                invoice.state, invoice.note = "归档失败", str(error)
                continue
            invoice.values = {
                "person": name_from_filename(invoice.pdf) or name_from_filename(source) or self.batch_name,
                "reference": number_from_filename(invoice.pdf) or self.batch_number,
                "mode": CATEGORIES[0],
            }
            if invoice.digest in seen:
                invoice.duplicate_of = seen[invoice.digest]
                invoice.state, invoice.countable = "重复", False
                invoice.note = f"与 {invoice.duplicate_of.number} 号内容相同，本批只计一次。"
            else:
                seen[invoice.digest] = invoice
        self.fund_entry.configure(state="readonly")
        self.select_archive.configure(state="disabled")
        self.select.configure(state="disabled")
        self.clear_button.configure(state="disabled")
        self.reading = True
        self.tabs_panel.pack(fill="x", before=self.detail, pady=(0, 9))
        self.tabs.set_count(len(self.batch))
        self.select_invoice(0)
        self.scan_queue = iter(i for i, invoice in enumerate(self.batch) if invoice.state == "等待识别")
        self.scan_next()
        return True

    def scan_next(self):
        index = next(self.scan_queue, None)
        if index is None:
            self.reading = False
            self.select.configure(state="normal")
            self.select_archive.configure(state="normal")
            self.clear_button.configure(state="normal")
            self.set_form_state()
            self.refresh_batch()
            return
        invoice = self.batch[index]
        invoice.state = "识别中"
        if self.active is invoice:
            self.show_invoice()
        self.refresh_batch()
        future = POOL.submit(recognize, invoice.pdf)
        self.root.after(80, self.finish_scan, index, future)

    def finish_scan(self, index, future):
        if not future.done():
            self.root.after(80, self.finish_scan, index, future)
            return
        invoice = self.batch[index]
        try:
            data = future.result()
            invoice.state = "待核对"
            invoice.note = "请核对日期、供货单位、含税金额和物资。"
        except Exception as error:
            data = Invoice()
            invoice.state = "识别失败"
            invoice.note = str(error) if isinstance(error, ValueError) else "请查看原发票后补录。"
        invoice.values.update(date=data.date, seller=data.seller, total=data.gross,
                              mode=data.suggestion or CATEGORIES[0], group=data.suggestion)
        invoice.lines = tuple((item.name, format(item.qty, "f"), f"{item.gross:.2f}")
                              for item in data.items[:CAPACITY])
        try:
            row, known = self.ledger.register(
                invoice.digest, data, self.fund.get().strip(), invoice.values["person"],
                invoice.values["reference"], invoice.pdf,
            )
        except (OSError, sqlite3.Error) as error:
            invoice.state, invoice.note = "登记失败", str(error)
        else:
            if row["word"] and Path(row["word"]).is_file():
                invoice.word = Path(row["word"])
            if row["digest"] != invoice.digest or invoice.word:
                invoice.state, invoice.countable = "重复", False
                invoice.note = f"这张票已在台账中，状态为「{status(row)}」。"
            elif known and row["confirmed"]:
                invoice.state = "已核对"
                invoice.values.update(date=row["day"], seller=row["seller"],
                                      total=amount_text(row["cents"]).replace(",", ""))
                invoice.note = "这张票已核对，可继续生成验收单。"
            if invoice.editable:
                if len(data.items) > CAPACITY and not data.suggestion:
                    invoice.note = "明细超出模板容量，请选择适用的归并方式。"
                if all(invoice.values.get(key) for key in ("person", "reference", "total")):
                    self.rename_entry(invoice, report=False)
                if (self.auto.get() and not known and data.items and
                        (data.suggestion or len(data.items) <= CAPACITY)
                        and data.date and data.seller
                        and all(invoice.values.get(key) for key in ("person", "reference", "total"))):
                    self.export_entry(invoice, automatic=True)
        for related in self.batch:
            if related.duplicate_of is invoice:
                related.pdf, related.word = invoice.pdf, invoice.word
                related.lines = invoice.lines
                related.values = dict(invoice.values)
        if self.active is invoice or (self.active and self.active.duplicate_of is invoice):
            self.show_invoice()
        self.refresh_batch()
        self.scan_next()

    def rename_entry(self, invoice, report=True):
        values = invoice.values
        try:
            invoice.pdf = rename_invoice(invoice.pdf, values["person"], values["total"], values["reference"])
            self.ledger.update_pdf(invoice.digest, invoice.pdf)
            for related in self.batch:
                if related.duplicate_of is invoice:
                    related.pdf = invoice.pdf
        except (ValueError, OSError, InvalidOperation, sqlite3.Error) as error:
            if report:
                message = "请填写有效的发票价税合计。" if isinstance(error, InvalidOperation) else str(error)
                messagebox.showwarning("PDF 未改名", message)
            return False
        return True

    def rename_pdf(self):
        self.capture_form()
        invoice = self.active
        if invoice and invoice.editable and self.rename_entry(invoice):
            invoice.note = f"归档 PDF 已命名为 {invoice.pdf.name}。"
            self.show_invoice()
            self.refresh_batch()

    def open_original(self):
        if self.active:
            self.open_file(self.active.pdf or self.active.source)

    def open_word(self):
        if self.active and self.active.word:
            self.open_file(self.active.word)

    @staticmethod
    def open_file(path):
        try:
            os.startfile(path)
        except OSError as error:
            messagebox.showwarning("无法打开文件", str(error))

    def save_ledger(self, invoice, word=None):
        values = invoice.values
        day = date.fromisoformat(values.get("date", "")).isoformat()
        cents = amount_cents(values.get("total", ""))
        if cents is None:
            raise ValueError("请填写发票上的价税合计，金额须精确到分。")
        self.ledger.confirm(
            invoice.digest, day, self.fund.get().strip(), values.get("person", ""),
            values.get("reference", ""), values.get("seller", ""), cents, invoice.pdf, word,
        )

    def confirm_amount(self):
        self.capture_form()
        invoice = self.active
        if not invoice or not invoice.editable:
            return
        try:
            self.save_ledger(invoice)
        except (ValueError, sqlite3.Error) as error:
            messagebox.showwarning("无法确认金额", str(error))
            return
        invoice.state, invoice.note = "已核对", "金额已确认，可在发票台账查看汇总。"
        self.show_invoice()
        self.refresh_batch()

    def verified_form(self, invoice):
        values = {"date": invoice.values.get("date", ""), "seller": invoice.values.get("seller", ""),
                  "unit": self.unit.get().strip(), "storage": self.storage.get().strip(),
                  "fund": self.fund.get().strip()}
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", values["date"]):
            raise ValueError("请将购置日期填写为 YYYY-MM-DD。")
        try:
            date.fromisoformat(values["date"])
        except ValueError:
            raise ValueError("请检查购置日期是否有效。") from None
        if not values["seller"]:
            raise ValueError("请按发票填写供货单位。")
        total = decimal(invoice.values.get("total", ""))
        if total <= ZERO or money(total) != total:
            raise ValueError("请填写大于零且精确到分的发票价税合计。")
        if invoice.values.get("mode", CATEGORIES[0]) == CATEGORIES[0]:
            items = []
            for name, qty, gross in invoice.lines:
                if not any((name, qty, gross)):
                    continue
                if not all((name, qty, gross)):
                    raise ValueError("请填写每行的物资名称、数量和含税总价。")
                quantity, amount = decimal(qty), decimal(gross)
                if quantity <= ZERO or amount <= ZERO or money(amount) != amount:
                    raise ValueError("数量和含税总价须大于零，总价精确到分。")
                items.append(Item(name, quantity, amount))
            if not items:
                raise ValueError(
                    f"已读取发票价税合计 {total:.2f} 元，物资明细尚未填写。\n"
                    "请按发票补填明细，或选择适用的物资归并方式。"
                )
            item_total = sum((item.gross for item in items), ZERO)
            if item_total != total:
                raise ValueError(
                    f"物资含税总价合计 {item_total:.2f} 元，发票价税合计 {total:.2f} 元，"
                    f"相差 {abs(item_total - total):.2f} 元。\n"
                    "请按发票核对各行含税金额。若有折扣，请填折扣后的含税总价。"
                )
        else:
            name = invoice.values.get("group", "").strip()
            if not name:
                raise ValueError("请填写合并后的物资名称。")
            items = [Item(name, decimal("1"), total)]
        return values, items

    def export(self):
        self.capture_form()
        if self.active and self.active.editable:
            self.export_entry(self.active)
            self.show_invoice()
            self.refresh_batch()

    def export_entry(self, invoice, automatic=False):
        try:
            fields, items = self.verified_form(invoice)
            if invoice.values.get("reference") and not self.rename_entry(invoice, report=not automatic):
                invoice.note = "归档 PDF 改名失败，请核对编号或关闭已打开的 PDF 后重试。"
                return
            folder = Path(self.acceptance_dir.get())
            stem = invoice.pdf.stem[:64].rstrip(" .")
            invoice_id = f"urn:sha256:{invoice.digest}"
            target = acceptance_path(folder, stem, invoice_id)
            replace = stored_invoice_id(target) == invoice_id
            if replace and automatic:
                invoice.note = "已有同名验收单，请手动确认后重新生成。"
                return
            if replace and not messagebox.askyesno("文件已存在", f"是否覆盖 {target.name}？"):
                return
            if self.active is invoice:
                self.status.set("正在生成验收单并检查页数……")
                self.root.update_idletasks()
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                draft = Path(temp) / "验收单.docx"
                render_single_page(draft, fields, items, invoice_id=invoice_id)
                if replace and stored_invoice_id(target) == invoice_id:
                    draft.replace(target)
                else:
                    draft.rename(target)
        except InvalidOperation:
            invoice.note = "金额和数量请使用阿拉伯数字。"
            if not automatic:
                messagebox.showwarning("请检查金额和数量", invoice.note)
            return
        except (ValueError, OSError, TimeoutExpired) as error:
            invoice.note = str(error)
            if not automatic:
                messagebox.showwarning("生成遇到问题", invoice.note)
            return
        try:
            self.save_ledger(invoice, target)
        except (ValueError, sqlite3.Error) as error:
            messagebox.showwarning("Word 已保存，台账更新失败", f"{target}\n{error}")
            return
        invoice.word = target
        invoice.state, invoice.note = "已出单", f"验收单已保存到 {target.parent}。"
        for related in self.batch:
            if related.duplicate_of is invoice:
                related.word = target


def main():
    window = tk.Tk()
    App(window)
    window.mainloop()


if __name__ == "__main__":
    main()
