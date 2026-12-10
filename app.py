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
from forms import CAPACITY, PROJECT_UNIT, STORAGE, acceptance_path, render_single_page, stored_invoice_id
from invoice import Item, Invoice, ZERO, decimal, invoice_image, money, parse_invoice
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
        self.pending = []
        self.path = None
        self.original_path = None
        self.current_digest = None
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
        self.entries = [[tk.StringVar() for _ in range(3)] for _ in range(CAPACITY)]
        root.title("非固定资产验收单")
        root.minsize(770, 705)
        root.option_add("*Font", ("Microsoft YaHei UI", 10))
        frame = ttk.Frame(root, padding=22)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text="非固定资产验收单", font=("Microsoft YaHei UI", 19, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))
        self.fund_entry = self.field(frame, 1, "本次经费来源", self.fund)
        self.fund_entry.focus_set()
        self.field(frame, 2, "使用单位", self.unit)
        self.field(frame, 3, "存放地点或使用人", self.storage)

        archive_bar = ttk.Frame(frame)
        archive_bar.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        archive_bar.columnconfigure(1, weight=1)
        self.select_archive = self.directory_row(archive_bar, 0, "发票归档路径", self.archive_dir)
        self.directory_row(archive_bar, 1, "非固定资产验收单路径", self.acceptance_dir)

        bar = ttk.Frame(frame)
        bar.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(12, 2))
        self.select = ttk.Button(bar, text="选择发票 PDF", command=self.choose)
        self.select.pack(side="left")
        self.original = ttk.Button(bar, text="查看原发票", command=self.open_original, state="disabled")
        self.original.pack(side="left", padx=8)
        self.skip = ttk.Button(bar, text="跳过本张", command=self.next, state="disabled")
        self.skip.pack(side="left")
        ttk.Checkbutton(bar, text="字段齐全时自动生成", variable=self.auto).pack(side="left", padx=12)
        ttk.Button(bar, text="发票台账", command=lambda: LedgerWindow(root, self.ledger)).pack(side="right")
        ttk.Label(frame, textvariable=self.filename).grid(row=6, column=0, columnspan=3, sticky="w", pady=(2, 8))
        self.field(frame, 7, "报销人姓名", self.person)
        ttk.Label(frame, text="编号").grid(row=8, column=0, sticky="w")
        ttk.Entry(frame, textvariable=self.invoice_number).grid(row=8, column=1, sticky="ew", pady=3)
        self.rename_button = ttk.Button(frame, text="重命名 PDF", command=self.rename_pdf, state="disabled")
        self.rename_button.grid(row=8, column=2, sticky="w", padx=(8, 0))
        self.field(frame, 9, "购置日期", self.bought, "YYYY-MM-DD")
        self.field(frame, 10, "供货单位", self.seller)
        self.field(frame, 11, "价税合计（元）", self.total)
        ttk.Label(frame, text="物资填写方式").grid(row=12, column=0, sticky="w")
        pick = ttk.Combobox(frame, textvariable=self.mode, values=CATEGORIES, state="readonly")
        pick.grid(row=12, column=1, columnspan=2, sticky="ew", pady=3)
        pick.bind("<<ComboboxSelected>>", self.change_mode)
        self.group_label = ttk.Label(frame, text="合并物资名称")
        self.group_label.grid(row=13, column=0, sticky="w")
        self.group_entry = ttk.Entry(frame, textvariable=self.group)
        self.group_entry.grid(row=13, column=1, columnspan=2, sticky="ew", pady=3)

        self.table = ttk.Frame(frame)
        self.table.grid(row=14, column=0, columnspan=3, sticky="ew", pady=(6, 8))
        self.table.columnconfigure(0, weight=1)
        for col, name in enumerate(("物资名称", "数量", "含税总价（元）")):
            ttk.Label(self.table, text=name).grid(row=0, column=col, sticky="w", padx=(0, 6))
        for i, values in enumerate(self.entries, 1):
            for col, value in enumerate(values):
                ttk.Entry(self.table, textvariable=value, width=(14 if col else 38)).grid(
                    row=i, column=col, sticky="ew", padx=(0, 6), pady=2)
        self.change_mode()
        self.save = ttk.Button(frame, text="核对并生成 Word", command=self.export, state="disabled")
        self.save.grid(row=15, column=0, sticky="w", pady=(6, 4))
        self.confirm_button = ttk.Button(frame, text="只确认金额", command=self.confirm_amount, state="disabled")
        self.confirm_button.grid(row=15, column=1, sticky="w", padx=(8, 0))
        ttk.Label(frame, textvariable=self.status, wraplength=650).grid(
            row=16, column=0, columnspan=3, sticky="w", pady=(5, 0))

    @staticmethod
    def field(frame, row, label, variable, hint=""):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=(0, 16))
        entry = ttk.Entry(frame, textvariable=variable)
        entry.grid(row=row, column=1, columnspan=1 if hint else 2, sticky="ew", pady=3)
        if hint:
            ttk.Label(frame, text=hint).grid(row=row, column=2, sticky="w", padx=(8, 0))
        return entry

    def change_mode(self, _event=None):
        mode = self.mode.get()
        if mode == CATEGORIES[0]:
            self.group_entry.grid_remove()
            self.group_label.grid_remove()
            self.table.grid()
        else:
            self.table.grid_remove()
            self.group_entry.grid()
            self.group_label.grid()
            self.group.set("" if mode == "其他合并" else mode)
            self.group_entry.configure(state="normal" if mode == "其他合并" else "readonly")

    def directory_row(self, frame, row, label, variable):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12))
        ttk.Entry(frame, textvariable=variable, state="readonly").grid(
            row=row, column=1, sticky="ew", pady=3)
        select = ttk.Button(frame, text="选择目录", command=lambda: self.choose_directory(label, variable))
        select.grid(row=row, column=2, padx=6)
        ttk.Button(frame, text="打开目录", command=lambda: self.open_directory(variable)).grid(row=row, column=3)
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

    def choose(self):
        if not self.fund.get().strip():
            messagebox.showinfo("经费来源", "请先输入本次使用的经费来源。")
            self.fund_entry.focus_set()
            return
        paths = filedialog.askopenfilenames(title="选择发票，可多选", filetypes=[("PDF 发票", "*.pdf")])
        if not paths:
            return
        saved = {}
        failures = []
        for path in map(Path, paths):
            try:
                archived = archive_invoice(path, Path(self.archive_dir.get()))
                saved.setdefault(archived, path)
            except OSError as error:
                failures.append(f"{path.name}：{error}")
        if failures:
            messagebox.showwarning("部分发票未归档", "\n".join(failures))
        if saved:
            self.fund_entry.configure(state="readonly")
            self.batch_name = self.person.get().strip()
            self.batch_number = self.invoice_number.get().strip()
            self.pending = list(saved.items())
            self.next()

    def next(self):
        for variable in (self.seller, self.bought, self.total, *(v for row in self.entries for v in row)):
            variable.set("")
        self.mode.set(CATEGORIES[0])
        self.change_mode()
        self.path, self.original_path = self.pending.pop(0) if self.pending else (None, None)
        self.current_digest = None
        active = "normal" if self.path else "disabled"
        self.original.configure(state=active)
        self.select_archive.configure(state="disabled" if self.path else "normal")
        self.skip.configure(state="disabled")
        self.save.configure(state="disabled")
        self.confirm_button.configure(state="disabled")
        self.rename_button.configure(state="disabled")
        named_number = number_from_filename(self.path) if self.path else ""
        self.invoice_number.set(named_number or self.batch_number)
        if not self.path:
            self.person.set(self.batch_name)
            self.select.configure(state="normal")
            self.filename.set("尚未选择发票")
            return
        self.select.configure(state="disabled")
        self.person.set(name_from_filename(self.path) or name_from_filename(self.original_path) or self.batch_name)
        self.filename.set(f"{self.path.name}　剩余 {len(self.pending)} 张")
        self.status.set("正在本机识别发票……")
        pending = POOL.submit(recognize, self.path)
        self.root.after(80, self.apply_result, pending)

    def apply_result(self, future):
        if not future.done():
            self.root.after(80, self.apply_result, future)
            return
        try:
            data = future.result()
            tip = "请核对供货单位、购置日期、含税金额和物资。"
        except ValueError as error:
            data = Invoice()
            tip = str(error)
        except Exception:
            data = Invoice()
            tip = "无法识别此发票。请查看原票后手动补录，或跳过本张。"
        try:
            digest = digest_file(self.path)
            recorded, known = self.ledger.register(
                digest, data, self.fund.get().strip(), self.person.get().strip(),
                self.invoice_number.get().strip(), self.path,
            )
        except (OSError, sqlite3.Error) as error:
            messagebox.showwarning("台账写入失败", str(error))
            self.skip.configure(state="normal")
            return
        label = recorded["number"] or self.path.name
        if recorded["digest"] != digest or (recorded["word"] and Path(recorded["word"]).is_file()):
            messagebox.showinfo(
                "重复发票",
                f"{label} 已在台账中，状态：{status(recorded)}。本次不会重复计入金额。",
            )
            self.next()
            if not self.path:
                self.status.set("已跳过重复发票，汇总金额保持不变。")
            return
        if known and not messagebox.askyesno(
            "发票已在台账", f"{label} 已记录为「{status(recorded)}」。是否继续处理这条记录？",
            default="no",
        ):
            self.next()
            if not self.path:
                self.status.set("已跳过重复导入。")
            return
        self.current_digest = digest
        if recorded["confirmed"]:
            data.date, data.seller = recorded["day"], recorded["seller"]
            data.gross = amount_text(recorded["cents"]).replace(",", "")
            if recorded["project"] != self.fund.get().strip():
                tip = f"这张发票已在「{recorded['project']}」核对。再次确认将使用本次经费来源。"
        self.seller.set(data.seller)
        self.bought.set(data.date)
        self.total.set(data.gross)
        for row, item in zip(self.entries, data.items):
            row[0].set(item.name)
            row[1].set(format(item.qty, "f"))
            row[2].set(f"{item.gross:.2f}")
        if data.suggestion:
            self.mode.set(data.suggestion)
            self.change_mode()
        if len(data.items) > CAPACITY and not data.suggestion:
            tip = "明细超过模板的一页容量，请选合并方式，或将所有物资归并到六行以内。"
        elif not data.items and not data.suggestion and data.gross:
            tip = f"已读取票面价税合计 {data.gross} 元。明细尚未核对，请补录或选择适用的归并方式。"
        named = False
        if data.gross and self.person.get().strip() and self.invoice_number.get().strip():
            named = self.rename_pdf(report=False)
            if not named:
                tip += " 归档 PDF 改名失败，请检查姓名、编号或关闭已打开的 PDF 后重试。"
        elif not self.person.get().strip():
            tip += " 填写报销人姓名和编号后，可重命名归档 PDF。"
        elif not self.invoice_number.get().strip():
            tip += " 请填写编号，再重命名 PDF 或生成 Word。"
        self.status.set(tip)
        self.skip.configure(state="normal")
        self.save.configure(state="normal")
        self.confirm_button.configure(state="normal")
        self.rename_button.configure(state="normal")
        if self.auto.get() and named and data.date and data.seller and data.gross and data.items:
            if data.suggestion or len(data.items) <= CAPACITY:
                self.export()

    def rename_pdf(self, report=True):
        try:
            self.path = rename_invoice(self.path, self.person.get(), self.total.get(), self.invoice_number.get())
            if self.current_digest:
                self.ledger.update_pdf(self.current_digest, self.path)
        except (ValueError, OSError, InvalidOperation, sqlite3.Error) as error:
            if report:
                message = "请填写有效的发票价税合计。" if isinstance(error, InvalidOperation) else str(error)
                messagebox.showwarning("PDF 未改名", message)
            return False
        self.filename.set(f"{self.path.name}　剩余 {len(self.pending)} 张")
        if report:
            self.status.set(f"归档 PDF 已命名为 {self.path.name}。")
        return True

    def open_original(self):
        if self.path:
            os.startfile(self.path)

    def save_ledger(self, word=None):
        day = date.fromisoformat(self.bought.get().strip()).isoformat()
        cents = amount_cents(self.total.get())
        if cents is None:
            raise ValueError("请填写发票上的价税合计，金额须精确到分。")
        self.ledger.confirm(
            self.current_digest, day, self.fund.get().strip(), self.person.get().strip(),
            self.invoice_number.get().strip(), self.seller.get().strip(), cents, self.path, word,
        )

    def confirm_amount(self):
        try:
            self.save_ledger()
        except (ValueError, sqlite3.Error) as error:
            messagebox.showwarning("无法确认金额", str(error))
            return
        self.status.set("金额已确认，可在发票台账查看汇总。")

    def verified_form(self):
        values = {key: variable.get().strip() for key, variable in (
            ("date", self.bought), ("seller", self.seller), ("unit", self.unit),
            ("storage", self.storage), ("fund", self.fund))}
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", values["date"]):
            raise ValueError("请将购置日期填写为 YYYY-MM-DD。")
        try:
            date.fromisoformat(values["date"])
        except ValueError:
            raise ValueError("请检查购置日期是否有效。") from None
        if not values["seller"]:
            raise ValueError("请按发票填写供货单位。")
        total = decimal(self.total.get())
        if total <= ZERO or money(total) != total:
            raise ValueError("请填写大于零且精确到分的发票价税合计。")
        if self.mode.get() == CATEGORIES[0]:
            items = []
            for row in self.entries:
                name, qty, gross = (cell.get().strip() for cell in row)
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
            name = self.group.get().strip()
            if not name:
                raise ValueError("请填写合并后的物资名称。")
            items = [Item(name, decimal("1"), total)]
        return values, items

    def export(self):
        try:
            fields, items = self.verified_form()
            if self.invoice_number.get().strip() and not self.rename_pdf():
                return
            folder = Path(self.acceptance_dir.get())
            stem = self.path.stem[:64].rstrip(" .")
            invoice_id = f"urn:sha256:{self.current_digest}"
            target = acceptance_path(folder, stem, invoice_id)
            replace = stored_invoice_id(target) == invoice_id
            if replace and not messagebox.askyesno("文件已存在", f"是否覆盖 {target.name}？"):
                return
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
            messagebox.showwarning("请检查金额和数量", "金额和数量请使用阿拉伯数字。")
            return
        except (ValueError, OSError, TimeoutExpired) as error:
            messagebox.showwarning("生成遇到问题", str(error))
            return
        try:
            self.save_ledger(target)
        except (ValueError, sqlite3.Error) as error:
            messagebox.showwarning("Word 已保存，台账更新失败", f"{target}\n{error}")
            return
        self.next()
        if not self.path:
            self.status.set(f"发票已归档。验收单已保存到 {target.parent}。")


def main():
    window = tk.Tk()
    App(window)
    window.mainloop()


if __name__ == "__main__":
    main()
