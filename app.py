import os
from collections import deque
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

from PIL import Image, ImageTk

from archive import (
    copy_invoice, digest_file, invoice_filename_fields, invoice_stem, load_inbox_dir, load_output_dirs,
    read_settings, rename_invoice, save_output_dirs,
)
from desktop_style import FONT, SURFACE, configure_desktop, fit_canvas_content, present_window
from forms import CAPACITY, PROJECT_UNIT, STORAGE, acceptance_path, render_single_page, stored_invoice_id
from inbox_monitor import InboxMonitor
from invoice import Item, Invoice, ZERO, decimal, invoice_images, money, parse_invoice_pages
from invoice_tabs import BatchInvoice, InvoiceList
from ledger import Ledger, amount_cents, amount_text, status
from ledger_view import LedgerWindow

ROOT = Path(__file__).resolve().parent
SETTINGS = ROOT / "归档设置.json"
FUND_HISTORY_LIMIT = 30
CATEGORIES = ("逐项填写", "电子元件", "机械零件", "其他合并")
POOL = ThreadPoolExecutor(max_workers=1)
MONITOR_POOL = ThreadPoolExecutor(max_workers=1)
WORD_POOL = ThreadPoolExecutor(max_workers=1)
ENGINE = None


def recognize(path):
    global ENGINE
    from rapidocr_onnxruntime import RapidOCR
    if ENGINE is None:
        ENGINE = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=2)
    with tempfile.TemporaryDirectory() as temp:
        return parse_invoice_pages(ENGINE(str(image))[0] for image in invoice_images(path, Path(temp)))


def write_word(target, fields, items, invoice_id, replace):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        draft = Path(temp) / "验收单.docx"
        render_single_page(draft, fields, items, invoice_id=invoice_id)
        if replace and stored_invoice_id(target) == invoice_id:
            draft.replace(target)
        else:
            draft.rename(target)


def show_path_end(entry, variable):
    pending = None

    def scroll():
        nonlocal pending
        pending = None
        entry.xview_moveto(1)

    def schedule(*_):
        nonlocal pending
        if pending is None:
            pending = entry.after_idle(scroll)

    trace = variable.trace_add("write", schedule)

    def cancel(_event):
        if pending is not None:
            entry.after_cancel(pending)
        variable.trace_remove("write", trace)

    entry.bind("<Destroy>", cancel, add=True)
    schedule()


class App:
    def initialize_workflow(self, root, settings, text, flag):
        self.root = root
        self.batch = []
        self.selection = None
        self.reading = False
        self.scan_queue = deque()
        self.word_jobs = {}
        self.next_number = 1
        self.monitor = None
        self.monitor_job = None
        self.monitored_digests = set()
        self.monitor_count = 0
        self.form_entries = []
        self.settings = settings
        settings_dir = self.settings.parent
        if settings_dir.parent.name == "非固定资产验收单工具" and settings_dir.name.startswith("app-"):
            settings_dir = settings_dir.parent
        self.ledger = Ledger(settings_dir / "发票台账.sqlite3")
        self.batch_name = ""
        self.batch_number = ""
        archive, acceptance = load_output_dirs(self.settings)
        self.archive_dir = text(value=str(archive))
        self.acceptance_dir = text(value=str(acceptance))
        self.inbox_dir = text(value=str(load_inbox_dir(self.settings) or ""))
        preferences = read_settings(self.settings)
        self.inbox_recursive = flag(value=preferences.get("inbox_recursive") is True)
        self.archive_enabled = flag(value=preferences.get("archive_enabled") is not False)
        self.word_enabled = flag(value=preferences.get("word_enabled") is not False)
        removed = preferences.get("removed_funds", [])
        self.removed_funds = set()
        if isinstance(removed, list):
            self.removed_funds.update(name.strip() for name in removed if isinstance(name, str) and name.strip())
        self.fund_history = self.load_fund_history(preferences.get("fund_history"))
        self.monitor_status = text(value="未启动")
        self.fund = text()
        self.person = text()
        self.invoice_number = text()
        self.unit = text(value=PROJECT_UNIT)
        self.storage = text(value=STORAGE)
        self.seller, self.bought, self.total = (text() for _ in range(3))
        self.mode = text(value=CATEGORIES[0])
        self.group = text()
        self.auto = flag(value=False)
        self.status = text(value="输入本次经费来源后，选择要处理的发票。")
        self.filename = text()
        self.detail_title = text(value="尚未选择发票")
        self.summary = text()
        self.batch_count = text()
        self.batch_progress = text()
        self.entries = [[text() for _ in range(3)] for _ in range(CAPACITY)]

    def __init__(self, root):
        self.initialize_workflow(root, SETTINGS, tk.StringVar, tk.BooleanVar)
        root.title("非固定资产验收单")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.iconbitmap(default=str(ROOT / "finance.ico"))
        root.minsize(850, 720)
        configure_desktop(root)

        header = ttk.Frame(root, style="Surface.TFrame", padding=(22, 9))
        header.pack(fill="x")
        with Image.open(ROOT / "finance.ico") as icon:
            self.header_icon = ImageTk.PhotoImage(icon.ico.getimage((32, 32)), master=root)
        ttk.Label(header, image=self.header_icon, style="Card.TLabel").pack(side="left", padx=(0, 8))
        ttk.Label(header, text="非固定资产验收单", style="Brand.TLabel").pack(side="left")
        self.settings_button = ttk.Button(header, text="报销设置", command=self.toggle_settings, style="Quiet.TButton")
        self.settings_button.pack(side="right")
        ttk.Button(header, text="发票台账", style="Quiet.TButton",
                   command=lambda: LedgerWindow(root, self.ledger, self.on_ledger_removed,
                                                self.word_jobs_digests, settings=self.settings)).pack(side="right", padx=5)
        ttk.Separator(root).pack(fill="x")

        frame = ttk.Frame(root, padding=(22, 15))
        frame.pack(fill="both", expand=True)
        heading = ttk.Frame(frame)
        heading.pack(fill="x", pady=(0, 8))
        ttk.Label(heading, text="发票核对", style="Title.TLabel").pack(side="left")
        self.select = ttk.Button(heading, text="＋ 导入发票 PDF", command=self.choose, style="Primary.TButton")
        self.select.pack(side="right")

        settings_card = ttk.Frame(frame, style="SettingsCard.TFrame", padding=(12, 8))
        settings_card.pack(fill="x", pady=(0, 11))
        settings_card.columnconfigure(0, weight=2, uniform="settings")
        settings_card.columnconfigure(1, weight=3, uniform="settings")
        settings = ttk.Frame(settings_card, style="Settings.TFrame")
        settings.grid(row=0, column=0, sticky="nsew", padx=(0, 13))
        settings.columnconfigure(0, weight=1)
        ttk.Label(settings, text="经费来源", style="Settings.TLabel").grid(row=0, column=0, sticky="w")
        fund_controls = ttk.Frame(settings, style="Settings.TFrame")
        fund_controls.grid(row=1, column=0, sticky="ew", pady=(2, 5))
        self.fund_entry = ttk.Combobox(fund_controls, textvariable=self.fund, width=10,
                                      values=self.fund_history, style="Settings.TCombobox")
        self.fund_entry.pack(side="left", fill="x", expand=True)
        ttk.Button(fund_controls, text="管理历史", command=self.manage_fund_history,
                   style="Compact.TButton").pack(side="left", padx=(6, 0))
        self.fund_entry.focus_set()
        self.unit_panel = ttk.Frame(settings, style="Settings.TFrame")
        self.unit_panel.grid(row=2, column=0, sticky="ew")
        self.unit_panel.columnconfigure(0, weight=1)
        self.stacked_field(self.unit_panel, 0, 0, "使用单位", self.unit, settings=True)

        destinations = self.settings_panel = ttk.Frame(settings_card, style="Settings.TFrame")
        destinations.grid(row=0, column=1, sticky="nsew")
        destinations.columnconfigure(0, weight=1)
        self.select_archive = self.directory_row(destinations, 0, "发票归档路径", self.archive_dir,
                                                 self.archive_enabled)
        self.select_acceptance = self.directory_row(destinations, 2, "非固定资产验收单路径", self.acceptance_dir,
                                                    self.word_enabled)

        ttk.Separator(settings_card).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(3, 6))
        inbox = ttk.Frame(settings_card, style="Settings.TFrame", padding=(0, 2))
        inbox.grid(row=2, column=0, columnspan=2, sticky="ew")
        inbox.columnconfigure(1, weight=1)
        ttk.Label(inbox, text="待处理发票目录", style="Settings.TLabel").grid(row=0, column=0, padx=(0, 8))
        inbox_path = ttk.Entry(inbox, textvariable=self.inbox_dir, state="readonly", width=12,
                               style="Folder.Settings.TEntry")
        inbox_path.grid(row=0, column=1, sticky="ew")
        show_path_end(inbox_path, self.inbox_dir)
        self.select_inbox = ttk.Button(inbox, text="选择", style="Compact.TButton",
                                      command=lambda: self.choose_directory("待处理发票目录", self.inbox_dir))
        self.select_inbox.grid(row=0, column=2, padx=(6, 4))
        ttk.Button(inbox, text="打开", style="Quiet.TButton", command=self.open_inbox).grid(row=0, column=3)
        self.recursive_inbox = ttk.Checkbutton(inbox, text="包含子文件夹", variable=self.inbox_recursive,
                                              command=self.save_settings, style="Settings.TCheckbutton")
        self.recursive_inbox.grid(row=0, column=4, sticky="w", padx=(8, 2))
        ttk.Label(inbox, textvariable=self.monitor_status, width=18, style="Settings.TLabel").grid(
            row=0, column=5, sticky="e", padx=(8, 4))
        self.watch_button = ttk.Button(inbox, text="开始监控", command=self.toggle_monitor, style="Compact.TButton")
        self.watch_button.grid(row=0, column=6)

        workspace = ttk.Frame(frame)
        workspace.pack(fill="both", expand=True)
        workspace.rowconfigure(0, weight=1)
        workspace.columnconfigure(1, weight=1)
        queue = ttk.Frame(workspace, style="Card.TFrame", padding=(9, 8))
        queue.grid(row=0, column=0, sticky="nsew", padx=(0, 11))
        top = ttk.Frame(queue, style="Ledger.TFrame")
        top.pack(fill="x", pady=(0, 5))
        ttk.Label(top, text="本批发票", style="LedgerHeading.TLabel").pack(side="left")
        self.clear_button = ttk.Button(top, text="清空本批", command=self.clear_batch, state="disabled",
                                       style="Quiet.TButton")
        self.clear_button.pack(side="right")
        ttk.Label(top, textvariable=self.batch_count, style="LedgerMuted.TLabel").pack(side="right", padx=(0, 3))
        self.tabs = InvoiceList(queue, self.select_invoice, self.remove_invoice)
        self.tabs.pack(fill="both", expand=True)
        totals = ttk.Frame(queue, style="Total.TFrame", padding=(9, 4))
        totals.pack(fill="x", pady=(6, 0))
        ttk.Label(totals, text="本批含税合计", style="Total.TLabel").pack(anchor="w")
        amount = ttk.Label(totals, textvariable=self.summary, style="BatchAmount.TLabel", anchor="w", width=1)
        amount.pack(fill="x")
        ttk.Label(totals, textvariable=self.batch_progress, style="Total.TLabel").pack(anchor="w")

        detail = ttk.Frame(workspace, style="Card.TFrame", padding=(13, 9))
        detail.grid(row=0, column=1, sticky="nsew")
        detail.columnconfigure(0, weight=1)
        detail.rowconfigure(3, weight=1)
        selected = ttk.Frame(detail, style="Surface.TFrame")
        selected.grid(row=0, column=0, sticky="ew", pady=(1, 6))
        selected.columnconfigure(0, weight=1)
        identification = ttk.Frame(selected, style="Surface.TFrame")
        identification.grid(row=0, column=0, sticky="w")
        ttk.Label(identification, textvariable=self.detail_title, style="DetailTitle.TLabel").pack(side="left")
        self.detail_state = ttk.Label(identification, style="Status.TLabel")
        self.detail_state.pack(side="left", padx=(7, 0))
        self.detail_state.pack_forget()
        ttk.Label(selected, textvariable=self.filename, width=1, style="CardMuted.TLabel").grid(
            row=1, column=0, sticky="ew", pady=(2, 0))
        self.rename_button = ttk.Button(selected, text="重命名 PDF", command=self.rename_pdf, state="disabled",
                                        style="Compact.TButton")
        self.rename_button.grid(row=0, column=1, rowspan=2, padx=(4, 4))
        self.original = ttk.Button(selected, text="查看原发票", command=self.open_original, state="disabled",
                                   style="Compact.TButton")
        self.original.grid(row=0, column=2, rowspan=2)

        ttk.Separator(detail).grid(row=1, column=0, sticky="ew", pady=(0, 6))
        fields = ttk.Frame(detail, style="Surface.TFrame")
        fields.grid(row=2, column=0, sticky="ew", pady=(0, 7))
        for column in range(3):
            fields.columnconfigure(column, weight=1, uniform="fields")
        self.person_entry = self.stacked_field(fields, 0, 0, "报销人姓名", self.person)
        self.number_entry = self.stacked_field(fields, 0, 1, "编号", self.invoice_number)
        date_entry = self.stacked_field(fields, 0, 2, "开票日期 (YYYY-MM-DD)", self.bought)
        seller_entry = self.stacked_field(fields, 2, 0, "供货单位", self.seller)
        self.stacked_field(fields, 2, 1, "存放地点或使用人", self.storage)
        total_entry = self.stacked_field(fields, 2, 2, "价税合计（元）", self.total)
        total_entry.bind("<FocusOut>", self.finish_form_edit)
        self.form_entries.extend((date_entry, seller_entry, total_entry))

        items_panel = ttk.Frame(detail, style="Surface.TFrame")
        items_panel.grid(row=3, column=0, sticky="nsew")
        items_panel.columnconfigure(1, weight=1)
        items_panel.rowconfigure(2, weight=1)
        ttk.Label(items_panel, text="物资明细", style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 4))
        self.pick = ttk.Combobox(items_panel, textvariable=self.mode, values=CATEGORIES, state="readonly", width=11)
        self.pick.grid(row=0, column=1, sticky="e", pady=(0, 4))
        self.pick.bind("<<ComboboxSelected>>", self.change_mode)
        self.group_label = ttk.Label(items_panel, text="合并物资名称", style="CardMuted.TLabel")
        self.group_label.grid(row=1, column=0, sticky="w", padx=(0, 10))
        self.group_entry = ttk.Entry(items_panel, textvariable=self.group)
        self.group_entry.grid(row=1, column=1, sticky="ew", pady=(2, 0))

        self.table_area = ttk.Frame(items_panel, style="Surface.TFrame")
        self.table_area.grid(row=2, column=0, columnspan=2, sticky="nsew")
        canvas = tk.Canvas(self.table_area, height=145, background=SURFACE, highlightthickness=0)
        canvas.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(self.table_area, command=canvas.yview)
        scroll.pack(side="right", fill="y")
        canvas.configure(yscrollcommand=scroll.set)
        self.table = ttk.Frame(canvas, style="Surface.TFrame")
        table_item = canvas.create_window(0, 0, window=self.table, anchor="nw")
        fit_canvas_content(canvas, self.table, table_item)

        def scroll_items(event):
            canvas.yview_scroll(-int(event.delta / 120), "units")
            return "break"

        canvas.bind("<MouseWheel>", scroll_items)
        self.table.columnconfigure(0, weight=1)
        for col, name in enumerate(("物资名称", "数量", "含税总价（元）")):
            ttk.Label(self.table, text=name, style="TableHeading.TLabel",
                      anchor="w" if col == 0 else "e").grid(row=0, column=col, sticky="ew", pady=(0, 3))
        for i, values in enumerate(self.entries, 1):
            for col, value in enumerate(values):
                entry = ttk.Entry(self.table, textvariable=value, width=(11 if col else 22), style="Line.TEntry",
                                  justify="left" if col == 0 else "right")
                entry.grid(row=i, column=col, sticky="ew", padx=(0, 3), pady=1)
                entry.bind("<MouseWheel>", scroll_items)
                self.form_entries.append(entry)
        self.change_mode()

        ttk.Separator(detail).grid(row=4, column=0, sticky="ew", pady=(7, 5))
        footer = ttk.Frame(detail, style="Surface.TFrame")
        footer.grid(row=5, column=0, sticky="ew")
        self.auto_button = ttk.Checkbutton(footer, text="字段齐全时自动生成", variable=self.auto,
                                           style="Surface.TCheckbutton")
        self.auto_button.pack(side="left")
        self.save = ttk.Button(footer, text="核对并生成 Word", command=self.export, state="disabled",
                               style="Primary.TButton")
        self.save.pack(side="right")
        self.confirm_button = ttk.Button(footer, text="只确认金额", command=self.confirm_amount,
                                         state="disabled", style="Compact.TButton")
        self.confirm_button.pack(side="right", padx=(4, 5))
        self.word_button = ttk.Button(footer, text="打开本张 Word", command=self.open_word,
                                      state="disabled", style="Quiet.TButton")
        note = ttk.Label(detail, textvariable=self.status, style="CardMuted.TLabel")
        note.grid(row=6, column=0, sticky="ew", pady=(7, 0))
        def resize_note(event):
            width = max(100, event.width - 26)
            if int(note.cget("wraplength") or 0) != width:
                note.configure(wraplength=width)

        detail.bind("<Configure>", resize_note)
        self.set_form_state()
        self.refresh_batch()

    def toggle_settings(self):
        if self.settings_panel.winfo_manager():
            self.settings_panel.grid_remove()
            self.unit_panel.grid_remove()
            self.settings_button.configure(text="报销设置")
        else:
            self.settings_panel.grid()
            self.unit_panel.grid()
            self.settings_button.configure(text="收起设置")

    @staticmethod
    def stacked_field(frame, row, column, label, variable, *, settings=False):
        label_style = "Settings.TLabel" if settings else "CardMuted.TLabel"
        entry_style = "Unit.Settings.TEntry" if settings else "Field.TEntry"
        ttk.Label(frame, text=label, style=label_style).grid(row=row, column=column, sticky="w")
        entry = ttk.Entry(frame, textvariable=variable, width=12, style=entry_style)
        entry.grid(row=row + 1, column=column, sticky="ew", padx=(0, 6), pady=(2, 5))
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

    def directory_row(self, frame, row, label, variable, enabled):
        ttk.Label(frame, text=label, style="Settings.TLabel").grid(
            row=row, column=0, columnspan=4, sticky="w", pady=(1, 0))
        toggle = ttk.Button(frame, style="Switch.TButton", compound="left")

        def update_toggle():
            active = enabled.get()
            toggle.configure(text="已启用" if active else "已停用", image=self.root.switch_images[active])

        def switch():
            enabled.set(not enabled.get())
            update_toggle()
            self.set_form_state()
            self.save_settings()

        toggle.configure(command=switch)
        update_toggle()
        toggle.grid(row=row + 1, column=1, padx=(5, 0))
        entry = ttk.Entry(frame, textvariable=variable, state="readonly", width=12, style="Folder.Settings.TEntry")
        entry.grid(row=row + 1, column=0, sticky="ew", pady=(1, 3))
        show_path_end(entry, variable)
        select = ttk.Button(frame, text="选择", width=5, style="Compact.TButton",
                            command=lambda: self.choose_directory(label, variable))
        select.grid(row=row + 1, column=2, padx=5)
        ttk.Button(frame, text="打开", width=5, style="Quiet.TButton",
                   command=lambda: self.open_directory(variable)).grid(row=row + 1, column=3)
        return select

    def choose_directory(self, label, variable):
        old = Path(variable.get() or self.archive_dir.get())
        folder = filedialog.askdirectory(title=f"选择{label}", initialdir=str(old if old.exists() else old.parent))
        if not folder:
            return
        variable.set(folder)
        self.save_settings()

    def save_settings(self):
        try:
            save_output_dirs(self.settings, self.archive_dir.get(), self.acceptance_dir.get(), self.inbox_dir.get(),
                             archive_enabled=self.archive_enabled.get(), word_enabled=self.word_enabled.get(),
                             fund_history=self.fund_history, removed_funds=self.removed_funds,
                             inbox_recursive=self.inbox_recursive.get())
        except OSError as error:
            messagebox.showwarning("报销设置仅本次有效", str(error))

    def load_fund_history(self, saved):
        projects = {}
        if isinstance(saved, list):
            projects.update((value.strip(), None) for value in saved if isinstance(value, str) and value.strip())
        if self.ledger.path.is_file():
            try:
                projects.update(dict.fromkeys(self.ledger.recent_projects(FUND_HISTORY_LIMIT + len(self.removed_funds))))
            except (OSError, sqlite3.Error):
                pass
        return [name for name in projects if name not in self.removed_funds][:FUND_HISTORY_LIMIT]

    def remember_fund(self):
        fund = self.fund.get().strip()
        if fund and self.fund_history[:1] != [fund]:
            self.removed_funds.discard(fund)
            self.fund_history = list(dict.fromkeys([fund, *self.fund_history]))[:FUND_HISTORY_LIMIT]
            self.fund_entry.configure(values=self.fund_history)
            self.save_settings()

    def remove_funds(self, selected):
        self.removed_funds.update(selected)
        self.fund_history = self.load_fund_history(self.fund_history)
        self.fund_entry.configure(values=self.fund_history)
        if not self.fund_entry.instate(["disabled"]) and self.fund.get().strip() in selected:
            self.fund.set("")
        self.save_settings()

    def manage_fund_history(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("经费来源历史")
        dialog.transient(self.root)
        dialog.minsize(420, 250)
        panel = ttk.Frame(dialog, padding=12)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(0, weight=1)
        entries = tk.Listbox(panel, selectmode="extended", exportselection=False, width=54,
                             font=(FONT, 10))
        entries.grid(row=0, column=0, sticky="nsew")
        rows = ttk.Scrollbar(panel, command=entries.yview)
        rows.grid(row=0, column=1, sticky="ns")
        columns = ttk.Scrollbar(panel, orient="horizontal", command=entries.xview)
        columns.grid(row=1, column=0, sticky="ew")
        entries.configure(yscrollcommand=rows.set, xscrollcommand=columns.set)
        actions = ttk.Frame(panel)
        actions.grid(row=2, column=0, columnspan=2, sticky="e", pady=(8, 0))

        def refresh():
            entries.delete(0, "end")
            entries.insert("end", *self.fund_history)
            remove.configure(state="disabled")

        def delete_selected(_event=None):
            selected = {entries.get(index) for index in entries.curselection()}
            if selected:
                self.remove_funds(selected)
                refresh()

        remove = ttk.Button(actions, text="删除所选", command=delete_selected)
        remove.pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="完成", command=dialog.destroy).pack(side="left")
        entries.bind("<<ListboxSelect>>",
                     lambda event: remove.configure(state="normal" if entries.curselection() else "disabled"))
        entries.bind("<Delete>", delete_selected)
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        refresh()
        dialog.grab_set()
        entries.focus_set()

    def open_directory(self, variable):
        folder = Path(variable.get())
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(folder)
        except OSError as error:
            messagebox.showwarning("打开目录失败", str(error))

    def open_inbox(self):
        if self.inbox_dir.get():
            self.open_directory(self.inbox_dir)
        else:
            self.choose_directory("待处理发票目录", self.inbox_dir)

    def close(self):
        if self.word_jobs:
            messagebox.showinfo("正在生成验收单", "验收单生成完成后可以关闭窗口。", parent=self.root)
            return
        if self.monitor is not None:
            self.monitor.stop()
        self.root.destroy()

    def toggle_monitor(self):
        if self.monitor is not None:
            self.monitor.stop()
            self.root.after_cancel(self.monitor_job)
            self.monitor = None
            self.monitor_job = None
            self.watch_button.configure(text="开始监控")
            self.select_inbox.configure(state="normal")
            self.recursive_inbox.configure(state="normal")
            self.select_acceptance.configure(state="normal")
            if not self.reading:
                self.select_archive.configure(state="normal")
            self.monitor_status.set("已暂停")
            return
        if not self.fund.get().strip():
            messagebox.showinfo("经费来源", "请先在主页面填写本次经费来源。")
            self.fund_entry.focus_set()
            return
        if not self.inbox_dir.get():
            self.choose_directory("待处理发票目录", self.inbox_dir)
            if not self.inbox_dir.get():
                return
        try:
            directory = Path(self.inbox_dir.get()).resolve(strict=True)
            if not directory.is_dir():
                raise OSError("请选择有效的待处理发票目录。")
            destinations = (Path(self.archive_dir.get()).resolve(), Path(self.acceptance_dir.get()).resolve())
            if directory in destinations:
                raise OSError("请为待处理发票选择一个独立目录。")
        except (OSError, RuntimeError) as error:
            messagebox.showwarning("无法开始监控", str(error))
            return
        self.monitor = InboxMonitor(directory, recursive=self.inbox_recursive.get(), excluded=destinations)
        self.monitor_count = 0
        self.watch_button.configure(text="暂停监控")
        for widget in (self.select_inbox, self.recursive_inbox, self.select_archive, self.select_acceptance):
            widget.configure(state="disabled")
        self.monitor_status.set("监控中")
        self.poll_inbox()

    def poll_inbox(self):
        monitor = self.monitor
        future = MONITOR_POOL.submit(monitor.ready_files)
        self.monitor_job = self.root.after(80, self.finish_inbox_scan, monitor, future)

    def finish_inbox_scan(self, monitor, future):
        if monitor is not self.monitor:
            return
        if not future.done():
            self.monitor_job = self.root.after(80, self.finish_inbox_scan, monitor, future)
            return
        try:
            paths = future.result()
            if not self.fund.get().strip():
                self.monitor_status.set("请填写本次经费来源")
                return
            before = len(self.batch)
            completed = self.append_sources(paths, watched=True)
            for path in completed:
                monitor.mark_processed(path)
            self.monitor_count += len(self.batch) - before
            note = "监控中" if len(completed) == len(paths) else "读取失败，正在重试"
            self.monitor_status.set(f"{note}　已导入 {self.monitor_count} 张")
        except (OSError, sqlite3.Error):
            self.monitor_status.set("读取失败，正在重试")
        finally:
            if monitor is self.monitor:
                self.monitor_job = self.root.after(800, self.poll_inbox)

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
        for button, enabled in ((self.save, editable and self.word_enabled.get()),
                                (self.confirm_button, editable),
                                (self.rename_button, editable and self.archive_enabled.get()),
                                (self.auto_button, self.word_enabled.get())):
            button.configure(state="normal" if enabled else "disabled")
        self.original.configure(state="normal" if invoice else "disabled")
        self.clear_button.configure(state="normal" if self.batch and not self.reading and not self.word_jobs
                                    else "disabled")
        if invoice and invoice.word:
            self.save.pack_forget()
            self.word_button.configure(state="normal", style="Primary.TButton")
            self.word_button.pack(side="right", before=self.confirm_button)
        else:
            self.word_button.pack_forget()
            self.save.pack(side="right", before=self.confirm_button)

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
        self.detail_title.set(f"{invoice.number} 号发票")
        self.filename.set(path.name)
        style = {"待核对": "Status.TLabel", "已核对": "Confirmed.Status.TLabel", "已出单": "Issued.Status.TLabel"}
        self.detail_state.configure(text=invoice.state, style=style.get(invoice.state, "Neutral.Status.TLabel"))
        self.detail_state.pack(side="left", padx=(7, 0))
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
        total = resolved = generated = pending = waiting = 0
        for index, invoice in enumerate(self.batch):
            cents = amount_cents(invoice.values.get("total", ""))
            if invoice.countable and cents is not None:
                total += cents
            resolved += invoice.state not in {"等待识别", "识别中"}
            waiting += invoice.state == "等待识别"
            generated += invoice.state == "已出单"
            pending += invoice.state == "待核对"
            price = f"¥{amount_text(cents)}" if cents is not None else ""
            person = invoice.values.get("person", "")
            if len(person) > 6:
                person = person[:6] + "…"
            subtitle = f"{person}  {invoice.state}" if person else invoice.state
            self.tabs.update_row(index, f"{invoice.number} 号\n{subtitle}", price,
                                 index == self.selection, removable=not self.reading and invoice not in self.word_jobs,
                                 state=invoice.state)
        self.batch_count.set(f"共 {len(self.batch)} 张")
        self.summary.set(f"¥{amount_text(total)}")
        progress = f"已读取 {resolved}/{len(self.batch)} 张　排队 {waiting} 张\n" if self.reading else ""
        self.batch_progress.set(f"{progress}待核对 {pending} 张　已出单 {generated} 张")

    def clear_batch(self):
        if self.reading or self.word_jobs or not self.batch:
            return
        if not messagebox.askyesno(
            "确认清空本批",
            f"清空本批 {len(self.batch)} 张发票及未保存的编辑？已登记的台账和归档文件会保留。",
            default="no",
        ) or self.reading or self.word_jobs:
            return
        self.reset_batch("本批已清空，可以选择下一批发票。")

    def remove_invoice(self, index=None):
        index = self.selection if index is None else index
        if self.reading or index is None or not 0 <= index < len(self.batch):
            return
        invoice = self.batch[index]
        if invoice in self.word_jobs:
            return
        if not messagebox.askyesno(
            "确认移除本张",
            f"从主页面移除 {invoice.number} 号及本张未保存的编辑？台账和归档文件会保留。",
            default="no",
        ) or self.reading or invoice in self.word_jobs:
            return
        previous = self.active
        if previous is not invoice:
            self.capture_form()
        self.batch.pop(index)
        if not self.batch:
            self.reset_batch("本批发票已移除，可以选择下一批发票。")
            return
        aliases = [item for item in self.batch if item.duplicate_of is invoice]
        if aliases:
            primary, *duplicates = aliases
            primary.duplicate_of = None
            primary.pdf, primary.word = invoice.pdf, invoice.word
            primary.archived = invoice.archived
            primary.owned_pdf = invoice.owned_pdf
            primary.ledger_digest = invoice.ledger_digest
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
        self.next_number = 1
        self.tabs.set_count(0)
        self.clear_button.configure(state="disabled")
        for variable in self.form_variables().values():
            variable.set("")
        for row in self.entries:
            for cell in row:
                cell.set("")
        self.mode.set(CATEGORIES[0])
        self.detail_title.set("尚未选择发票")
        self.filename.set("")
        self.detail_state.pack_forget()
        self.status.set(note)
        self.set_form_state()
        self.change_mode()
        self.refresh_batch()

    def on_ledger_removed(self, digests):
        self.capture_form()
        for invoice in self.batch:
            primary = invoice.duplicate_of or invoice
            if invoice.digest in digests or primary.ledger_digest in digests:
                invoice.state, invoice.countable = "已移除", False
                invoice.note = "已从台账移除。需要重新计入汇总时，请重新导入。"
                if invoice.pdf and not invoice.pdf.is_file():
                    invoice.pdf = None
                if invoice.word and not invoice.word.is_file():
                    invoice.word = None
        self.show_invoice()
        if self.batch:
            self.refresh_batch()

    def word_jobs_digests(self):
        return {invoice.digest for invoice in self.word_jobs}

    def choose(self):
        if not self.fund.get().strip():
            messagebox.showinfo("经费来源", "请先在主页面填写本次经费来源。")
            self.fund_entry.focus_set()
            return
        paths = filedialog.askopenfilenames(title="选择发票，可多选", filetypes=[("PDF 发票", "*.pdf")])
        if paths:
            self.start_import(paths)

    def start_import(self, paths):
        return bool(self.append_sources(tuple(map(Path, paths))))

    def append_sources(self, paths, watched=False):
        if not paths:
            return []
        first_new_index = len(self.batch)
        if self.batch:
            self.capture_form()
        else:
            self.batch_name = self.person.get().strip()
            self.batch_number = self.invoice_number.get().strip()
        seen = {invoice.digest: invoice for invoice in self.batch if invoice.digest and not invoice.duplicate_of}
        completed = []
        for source in paths:
            invoice = BatchInvoice(source, self.next_number)
            try:
                if watched:
                    source_digest = digest_file(source)
                    if (source_digest in seen or source_digest in self.monitored_digests
                            or self.ledger.contains(source_digest)):
                        completed.append(source)
                        continue
                if self.archive_enabled.get():
                    invoice.pdf, copied = copy_invoice(source, Path(self.archive_dir.get()))
                    invoice.archived = True
                    if copied:
                        invoice.owned_pdf = invoice.pdf
                else:
                    invoice.pdf = source
                invoice.digest = digest_file(invoice.pdf)
            except (OSError, sqlite3.Error) as error:
                if watched:
                    continue
                invoice.state = "归档失败" if self.archive_enabled.get() else "读取失败"
                invoice.note = str(error)
            else:
                person, reference = invoice_filename_fields(invoice.pdf)
                if invoice.pdf != source and not (person and reference):
                    source_person, source_reference = invoice_filename_fields(source)
                    person, reference = person or source_person, reference or source_reference
                invoice.values = {
                    "person": person or self.batch_name,
                    "reference": reference or self.batch_number,
                    "mode": CATEGORIES[0],
                }
                if invoice.digest in seen:
                    invoice.duplicate_of = seen[invoice.digest]
                    invoice.state, invoice.countable = "重复", False
                    invoice.note = f"与 {invoice.duplicate_of.number} 号内容相同，本批只计一次。"
                else:
                    seen[invoice.digest] = invoice
                    self.scan_queue.append(len(self.batch))
                if watched:
                    self.monitored_digests.add(invoice.digest)
            self.batch.append(invoice)
            self.next_number += 1
            completed.append(source)
        if len(self.batch) == first_new_index:
            return completed
        first_project_use = not self.fund_entry.instate(["disabled"])
        self.fund_entry.configure(state="disabled")
        self.select_archive.configure(state="disabled")
        self.clear_button.configure(state="disabled")
        was_reading = self.reading
        self.reading = True
        self.tabs.set_count(len(self.batch), preserve_scroll=bool(first_new_index))
        if self.selection is None:
            self.select_invoice(0)
        else:
            self.set_form_state()
            self.refresh_batch()
        if not was_reading:
            self.scan_next()
        if first_project_use:
            self.remember_fund()
        return completed

    def scan_next(self):
        if not self.scan_queue:
            self.reading = False
            if self.monitor is None:
                self.select_archive.configure(state="normal")
            self.set_form_state()
            self.refresh_batch()
            return
        index = self.scan_queue.popleft()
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
            if data.page_count == 1:
                invoice.note = "请核对日期、供货单位、含税金额和物资。"
            elif not data.gross:
                invoice.note = "已确认多页属于同一张发票，未读到明确的价税合计，请按原件补填。"
            elif data.suggestion:
                invoice.note = f"已读取 {data.page_count} 页，建议合并为{data.suggestion}，请核对整票含税金额。"
            else:
                invoice.note = "已读取多页发票的价税合计，请按原件填写明细或选择归并方式。"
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
                invoice.values["reference"], invoice.pdf, keep_existing_pdf=not invoice.archived,
                owned_pdf=invoice.owned_pdf, batch_number=invoice.number,
            )
        except (OSError, sqlite3.Error) as error:
            invoice.state, invoice.note = "登记失败", str(error)
        else:
            invoice.ledger_digest = row["digest"]
            if row["digest"] == invoice.digest:
                invoice.owned_pdf = Path(row["owned_pdf"]) if row["owned_pdf"] else None
                if not invoice.archived:
                    invoice.pdf = Path(row["pdf"])
            if row["word"] and Path(row["word"]).is_file():
                invoice.word = Path(row["word"])
            if row["digest"] != invoice.digest or invoice.word:
                invoice.state, invoice.countable = "重复", False
                invoice.note = f"这张票已有一条记录，状态为「{status(row)}」。"
            elif known and row["confirmed"]:
                invoice.state = "已核对"
                invoice.values.update(date=row["day"], seller=row["seller"],
                                      total=amount_text(row["cents"]).replace(",", ""))
                invoice.note = "这张票已核对，可继续生成验收单。"
            if invoice.editable:
                if len(data.items) > CAPACITY and not data.suggestion:
                    invoice.note = "明细超出模板容量，请选择适用的归并方式。"
                if (invoice.archived and self.archive_enabled.get()
                        and all(invoice.values.get(key) for key in ("person", "reference", "total"))):
                    self.rename_entry(invoice, report=False)
                if (self.auto.get() and not known and data.items and
                        (data.suggestion or len(data.items) <= CAPACITY)
                        and data.date and data.seller
                        and all(invoice.values.get(key) for key in ("person", "reference", "total"))):
                    self.export_entry(invoice, automatic=True)
        for related in self.batch:
            if related.duplicate_of is invoice:
                related.pdf, related.word = invoice.pdf, invoice.word
                related.archived = invoice.archived
                related.owned_pdf = invoice.owned_pdf
                related.lines = invoice.lines
                related.values = dict(invoice.values)
        if self.active is invoice or (self.active and self.active.duplicate_of is invoice):
            self.show_invoice()
        self.refresh_batch()
        self.scan_next()

    def rename_entry(self, invoice, report=True):
        if not self.archive_enabled.get():
            return False
        values = invoice.values
        try:
            if not invoice.archived:
                invoice.pdf, copied = copy_invoice(invoice.pdf, Path(self.archive_dir.get()),
                                                   expected_digest=invoice.digest)
                invoice.archived = True
                if copied:
                    invoice.owned_pdf = invoice.pdf
                self.ledger.update_pdf(invoice.digest, invoice.pdf, invoice.owned_pdf)
            was_owned = invoice.pdf == invoice.owned_pdf
            invoice.pdf = rename_invoice(invoice.pdf, values["person"], values["total"], values["reference"])
            if was_owned:
                invoice.owned_pdf = invoice.pdf
            self.ledger.update_pdf(invoice.digest, invoice.pdf, invoice.owned_pdf)
            for related in self.batch:
                if related.duplicate_of is invoice:
                    related.pdf = invoice.pdf
                    related.archived = invoice.archived
                    related.owned_pdf = invoice.owned_pdf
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
        invoice.state, invoice.note = "已核对", "金额已确认，可继续生成验收单。"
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
        if not self.word_enabled.get() or not invoice.editable:
            return
        try:
            fields, items = self.verified_form(invoice)
            values = invoice.values
            reference = values.get("reference")
            if reference and self.archive_enabled.get():
                if not self.rename_entry(invoice, report=not automatic):
                    invoice.note = "归档 PDF 改名失败，请核对编号或关闭已打开的 PDF 后重试。"
                    return
            folder = Path(self.acceptance_dir.get()).resolve()
            if not reference:
                stem = "非固定资产验收单-" + invoice.pdf.stem[:64].rstrip(" .")
            elif self.archive_enabled.get():
                stem = invoice.pdf.stem
            else:
                stem = invoice_stem(values["person"], values["total"], reference)
            invoice_id = f"urn:sha256:{invoice.digest}"
            target = acceptance_path(folder, stem, invoice_id, self.word_jobs.values())
            replace = stored_invoice_id(target) == invoice_id
            if replace and automatic:
                invoice.note = "已有同名验收单，请手动确认后重新生成。"
                return
            if replace and not messagebox.askyesno("文件已存在", f"是否覆盖 {target.name}？"):
                return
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

        previous = invoice.state
        invoice.state = "正在出单"
        invoice.note = "正在后台生成验收单并检查页数，可以继续核对其他发票。"
        self.word_jobs[invoice] = target
        future = WORD_POOL.submit(write_word, target, fields, items, invoice_id, replace)
        self.root.after(80, self.finish_word, invoice, previous, automatic, future)
        self.set_form_state()

    def finish_word(self, invoice, previous, automatic, future):
        if not future.done():
            self.root.after(80, self.finish_word, invoice, previous, automatic, future)
            return
        target = self.word_jobs.pop(invoice)
        error_title = ""
        try:
            future.result()
        except Exception as error:
            invoice.state = previous
            invoice.note = str(error) or "生成验收单失败，请重试。"
            error_title = "生成遇到问题"
        else:
            invoice.word = target
            invoice.state, invoice.note = "已出单", f"验收单已保存到 {target.parent}。"
            for related in self.batch:
                if related.duplicate_of is invoice:
                    related.word = target
            try:
                self.save_ledger(invoice, target)
            except (ValueError, sqlite3.Error) as error:
                invoice.note = f"Word 已保存，台账更新失败。\n{error}"
                error_title = "台账更新失败"
        if self.active is invoice:
            self.show_invoice()
            if error_title and not automatic:
                messagebox.showwarning(error_title, invoice.note, parent=self.root)
        elif self.active is not None and self.active.duplicate_of is invoice:
            self.show_invoice()
        else:
            self.set_form_state()
        self.refresh_batch()


def main():
    window = tk.Tk()
    window.withdraw()
    window.geometry("1060x790")
    App(window)
    present_window(window)
    window.mainloop()


if __name__ == "__main__":
    main()
