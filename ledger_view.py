from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime
from io import StringIO
import os
from pathlib import Path
import sqlite3
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from archive import read_settings, save_print_printer
from desktop_style import present_window
from ledger import amount_text, status
from printing import print_batch, printer_names

PRINT_POOL = ThreadPoolExecutor(max_workers=1)
SYSTEM_PRINTER = "跟随 Windows 默认打印机"


def ledger_values(row):
    return (row["day"], row["project"], row["person"], row["reference"], row["number"],
            row["seller"], amount_text(row["cents"]), status(row))


def totals(rows):
    confirmed = pending = missing = 0
    for row in rows:
        if row["cents"] is None:
            missing += 1
        elif row["confirmed"]:
            confirmed += row["cents"]
        else:
            pending += row["cents"]
    return confirmed, pending, missing


def export_workbook(path, rows, *, include_processed_at=False):
    from xlsxwriter import Workbook

    with Workbook(path, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        summary = book.add_worksheet("金额汇总")
        detail = book.add_worksheet("发票明细")
        title = book.add_format({"bold": True, "font_size": 14, "font_name": "Microsoft YaHei"})
        header = book.add_format({"bold": True, "bg_color": "#EDF2F7", "font_name": "Microsoft YaHei"})
        currency = book.add_format({"num_format": "#,##0.00", "font_name": "Microsoft YaHei"})
        regular = book.add_format({"font_name": "Microsoft YaHei"})
        dates = book.add_format({"num_format": "yyyy-mm-dd", "font_name": "Microsoft YaHei"})
        detail.write(1, 0, "发票明细", title)
        columns = ["开票日期", "经费来源", "报销人", "编号", "发票号码", "供货单位",
                   "含税金额（元）", "状态", "归档 PDF", "验收单"]
        if include_processed_at:
            columns.append("处理时间")
            detail.set_column("K:K", 23, regular)
            timestamps = book.add_format({"num_format": "yyyy-mm-dd hh:mm:ss", "font_name": "Microsoft YaHei"})
        detail.write_row(3, 0, columns, header)
        detail.set_column("A:B", 19, regular)
        detail.set_column("C:D", 14, regular)
        detail.set_column("E:F", 30, regular)
        detail.set_column("G:H", 19, regular)
        detail.set_column("I:J", 43, regular)
        detail.freeze_panes(4, 0)
        detail.autofilter(3, 0, 3 + len(rows), len(columns) - 1)
        projects = defaultdict(list)
        for r, row in enumerate(rows, 4):
            if row["day"]:
                detail.write_datetime(r, 0, date.fromisoformat(row["day"]), dates)
            detail.write_row(r, 1, [row["project"], row["person"], row["reference"],
                                   row["number"], row["seller"]])
            if row["cents"] is not None:
                detail.write_number(r, 6, row["cents"] / 100, currency)
            detail.write_row(r, 7, [status(row), Path(row["pdf"]).name,
                                   Path(row["word"]).name if row["word"] else ""])
            if include_processed_at and row["processed_at"]:
                detail.write_datetime(r, 10, datetime.fromisoformat(row["processed_at"]).replace(tzinfo=None), timestamps)
            projects[row["project"]].append(row)

        summary.write(1, 0, "发票金额汇总", title)
        summary.write_row(3, 0, ["经费来源", "发票张数", "已核对（元）", "待核对（元）",
                                "合计（元）", "缺少金额张数"], header)
        summary.set_column("A:A", 30, regular)
        summary.set_column("B:F", 19, regular)
        summary.freeze_panes(4, 0)
        confirmed, pending, missing = totals(rows)
        last_row = max(5, 4 + len(rows))
        project_column = f"'发票明细'!$B$5:$B${last_row}"
        amount_column = f"'发票明细'!$G$5:$G${last_row}"
        status_column = f"'发票明细'!$H$5:$H${last_row}"
        for r, (project, items) in enumerate(sorted(projects.items()), 5):
            yes, no, unknown = totals(items)
            summary.write_row(r, 0, [project, len(items)])
            match = f"--EXACT({project_column},A{r + 1})"
            summary.write_formula(r, 2, f'=SUMPRODUCT({match},--({status_column}<>"待核对"),{amount_column})',
                                  currency, yes / 100)
            summary.write_formula(r, 3, f'=SUMPRODUCT({match},--({status_column}="待核对"),{amount_column})',
                                  currency, no / 100)
            summary.write_formula(r, 4, f"=SUM(C{r + 1}:D{r + 1})", currency, (yes + no) / 100)
            summary.write_number(r, 5, unknown)
        summary.write_row(4, 0, ["全部", len(rows)])
        end = max(6, 5 + len(projects))
        summary.write_formula(4, 2, f"=SUM(C6:C{end})", currency, confirmed / 100)
        summary.write_formula(4, 3, f"=SUM(D6:D{end})", currency, pending / 100)
        summary.write_formula(4, 4, "=SUM(C5:D5)", currency, (confirmed + pending) / 100)
        summary.write_number(4, 5, missing)


class LedgerWindow:
    def __init__(self, root, ledger, on_remove=None, protected_digests=None, *, settings=None):
        self.ledger = ledger
        self.on_remove = on_remove
        self.protected_digests = protected_digests
        self.settings = settings
        self.visible = []
        self.print_callback = None
        self.drag_anchor = None
        self.drag_callback = None
        self.drag_y = 0
        self.drag_end = None
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.title("发票台账与金额汇总")
        self.window.geometry("1050x600")
        self.window.minsize(900, 475)
        frame = ttk.Frame(self.window, padding=(20, 16))
        frame.pack(fill="both", expand=True)
        title = ttk.Frame(frame)
        title.pack(fill="x", pady=(0, 12))
        ttk.Label(title, text="发票台账", style="Title.TLabel").pack(side="left")
        ttk.Button(title, text="导出当前结果 Excel", command=self.export,
                   style="Primary.TButton").pack(side="right")
        metrics = ttk.Frame(frame)
        metrics.pack(fill="x", pady=(0, 10))
        self.metrics = {}
        for col, name in enumerate(("含税合计", "已核对", "待核对", "发票张数")):
            metrics.columnconfigure(col, weight=1, uniform="metrics")
            card = ttk.Frame(metrics, style="Card.TFrame", padding=(12, 8))
            card.grid(row=0, column=col, sticky="nsew", padx=(0, 7 if col < 3 else 0))
            ttk.Label(card, text=name, style="CardMuted.TLabel").pack(anchor="w")
            self.metrics[name] = tk.StringVar()
            ttk.Label(card, textvariable=self.metrics[name], style="Amount.TLabel").pack(anchor="w")
        filters = ttk.Frame(frame, style="Card.TFrame", padding=(10, 6))
        filters.pack(fill="x", pady=(0, 8))
        self.start, self.end = (tk.StringVar() for _ in range(2))
        self.project = tk.StringVar(value="全部")
        self.state = tk.StringVar(value="全部")
        ttk.Label(filters, text="开票日期", style="Card.TLabel").pack(side="left")
        ttk.Entry(filters, textvariable=self.start, width=12).pack(side="left", padx=5)
        ttk.Label(filters, text="至", style="Card.TLabel").pack(side="left")
        ttk.Entry(filters, textvariable=self.end, width=12).pack(side="left", padx=(5, 10))
        ttk.Label(filters, text="经费来源", style="Card.TLabel").pack(side="left")
        self.projects = ttk.Combobox(filters, textvariable=self.project, state="readonly", width=15)
        self.projects.pack(side="left", padx=(5, 10))
        ttk.Label(filters, text="状态", style="Card.TLabel").pack(side="left", padx=(0, 5))
        ttk.Combobox(filters, textvariable=self.state, state="readonly", width=9,
                     values=("全部", "待核对", "已核对", "已出单")).pack(side="left")
        ttk.Button(filters, text="筛选 / 刷新", command=self.refresh, style="Compact.TButton").pack(side="left", padx=8)
        self.missing_note = ttk.Label(frame, style="Muted.TLabel")
        table = ttk.Frame(frame, style="Card.TFrame")
        self.table = table
        headers = ("开票日期", "经费来源", "报销人", "编号", "发票号码", "供货单位", "含税金额", "状态")
        self.tree = ttk.Treeview(table, columns=headers, show="headings", selectmode="extended")
        for name, width in zip(headers, (92, 145, 75, 59, 147, 153, 96, 69)):
            self.tree.heading(name, text=name)
            self.tree.column(name, width=width, anchor="e" if name == "含税金额" else "w")
        scrolling = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrolling.set)
        scrolling.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Control-a>", self.select_all)
        self.tree.bind("<Control-A>", self.select_all)
        self.tree.bind("<Control-c>", self.copy_selected)
        self.tree.bind("<Control-C>", self.copy_selected)
        self.tree.bind("<Button-3>", self.show_copy_menu)
        self.tree.bind("<Button-1>", self.start_drag_selection)
        self.tree.bind("<B1-Motion>", self.drag_selection)
        self.tree.bind("<ButtonRelease-1>", self.stop_drag_selection)
        self.copy_menu = tk.Menu(self.window, tearoff=False)
        self.copy_menu.add_command(label="复制此字段")
        self.copy_menu.add_command(label="复制所选行", command=self.copy_selected)
        self.tree.tag_configure("alternate", background="#F6F3EB")
        printer_bar = ttk.Frame(frame)
        ttk.Label(printer_bar, text="打印机").pack(side="left", padx=(0, 6))
        saved = read_settings(settings).get("print_printer") if settings else None
        self.printer = tk.StringVar(value=saved if isinstance(saved, str) and saved else SYSTEM_PRINTER)
        self.printer_picker = ttk.Combobox(printer_bar, textvariable=self.printer, width=46,
                                           state="readonly", postcommand=self.refresh_printers)
        self.printer_picker.pack(side="left", fill="x")
        self.printer_picker.bind("<<ComboboxSelected>>", self.save_printer_choice)
        actions = ttk.Frame(frame)
        actions.pack(side="bottom", fill="x", pady=(8, 0))
        self.print_buttons = []
        for column, label in (("pdf", "发票"), ("word", "验收单")):
            open_label = "打开发票 PDF" if column == "pdf" else "打开验收单"
            ttk.Button(actions, text=open_label, command=lambda key=column: self.open_file(key)).pack(
                side="left", padx=(0, 5))
            button = ttk.Button(actions, text=f"打印{label}", command=lambda key=column: self.print_selected(key))
            button.pack(side="left", padx=(0, 12))
            self.print_buttons.append(button)
        ttk.Button(actions, text="移除所选记录", command=self.remove_selected).pack(side="right")
        ttk.Button(actions, text="全选当前结果", command=self.select_all).pack(side="right", padx=(0, 6))
        self.remove_files = tk.BooleanVar(value=False)
        ttk.Checkbutton(actions, text="同时清理对应文件", variable=self.remove_files).pack(side="right", padx=(0, 6))
        self.copy_hint = tk.StringVar(value="右键复制字段 · Ctrl+C 复制所选行")
        ttk.Label(printer_bar, textvariable=self.copy_hint, style="Muted.TLabel").pack(side="left", padx=(10, 0))
        printer_bar.pack(side="bottom", fill="x", pady=(8, 0))
        table.pack(fill="both", expand=True)
        self.window.bind("<Destroy>", self.cancel_print_callback)
        self.tree.bind("<Destroy>", self.stop_drag_selection)
        self.refresh()
        present_window(self.window)

    def select_all(self, _event=None):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def start_drag_selection(self, event):
        self.stop_drag_selection()
        if event.state & (0x1 | 0x4):  # Shift or Ctrl retain their normal selection behavior.
            return
        region = self.tree.identify_region(event.x, event.y)
        if region == "cell":
            self.drag_anchor = self.tree.identify_row(event.y)
        elif region == "nothing":
            rows = self.tree.get_children()
            last = self.tree.bbox(rows[-1]) if rows else ()
            if last and event.y >= last[1] + last[3]:
                self.drag_anchor = rows[-1]

    def drag_selection(self, event):
        if self.drag_anchor is None:
            return
        self.drag_y = event.y
        if self.drag_callback is not None:
            self.tree.after_cancel(self.drag_callback)
        self.extend_drag_selection()
        return "break"

    def extend_drag_selection(self):
        self.drag_callback = None
        rows = self.tree.get_children()
        height = self.tree.winfo_height()
        scroll = -1 if self.drag_y < 0 else 1 if self.drag_y >= height else 0
        if scroll:
            self.tree.yview_scroll(scroll, "units")
        top, bottom = self.tree.yview()
        y = min(max(self.drag_y, 0), height - 2)
        target = self.tree.identify_row(y)
        if not target:
            at_top = scroll < 0 or self.tree.identify_region(4, y) in {"heading", "separator"}
            index = round(top * len(rows)) if at_top else round(bottom * len(rows)) - 1
            target = rows[max(0, min(len(rows) - 1, index))]
        if target != self.drag_end:
            first, last = sorted((int(self.drag_anchor), int(target)))
            self.tree.selection_set(rows[first:last + 1])
            self.drag_end = target
        if (scroll < 0 and top > 0) or (scroll > 0 and bottom < 1):
            self.drag_callback = self.tree.after(55, self.extend_drag_selection)

    def stop_drag_selection(self, _event=None):
        if self.drag_callback is not None:
            self.tree.after_cancel(self.drag_callback)
            self.drag_callback = None
        self.drag_anchor = self.drag_end = None

    def show_copy_menu(self, event):
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        item = self.tree.identify_row(event.y)
        column = int(self.tree.identify_column(event.x)[1:]) - 1
        if item not in self.tree.selection():
            self.tree.selection_set(item)
        self.tree.focus(item)
        self.tree.focus_set()
        value = ledger_values(self.visible[int(item)])[column]
        name = self.tree["columns"][column]
        self.copy_menu.entryconfigure(0, label=f"复制{name}", command=lambda: self.copy_text(value, name))
        try:
            self.copy_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.copy_menu.grab_release()

    def copy_selected(self, _event=None):
        selected = sorted(map(int, self.tree.selection()))
        if selected:
            contents = StringIO()
            csv.writer(contents, dialect="excel-tab").writerows(ledger_values(self.visible[i]) for i in selected)
            self.copy_text(contents.getvalue().removesuffix("\r\n"), f"{len(selected)} 行")
        return "break"

    def copy_text(self, value, label):
        self.window.clipboard_clear()
        self.window.clipboard_append(value)
        self.copy_hint.set(f"已复制{label}")

    def refresh(self):
        try:
            start, end = (date.fromisoformat(field.get().strip()).isoformat() if field.get().strip()
                          else "" for field in (self.start, self.end))
            if start and end and start > end:
                raise ValueError("开始日期须早于或等于结束日期。")
            rows = self.ledger.rows()
        except ValueError:
            messagebox.showwarning("日期范围无效", "请输入有效且顺序正确的 YYYY-MM-DD 日期。", parent=self.window)
            return
        except sqlite3.Error as error:
            messagebox.showwarning("无法读取台账", str(error), parent=self.window)
            return
        self.projects.configure(values=("全部", *sorted({r["project"] for r in rows if r["project"] != "全部"})))
        self.visible = [row for row in rows
                        if (not start or row["day"] >= start)
                        and (not end or (row["day"] and row["day"] <= end))
                        and (self.project.get() == "全部" or row["project"] == self.project.get())
                        and (self.state.get() == "全部" or status(row) == self.state.get())]
        self.stop_drag_selection()
        self.tree.delete(*self.tree.get_children())
        for index, row in enumerate(self.visible):
            self.tree.insert("", "end", iid=str(index), tags=("alternate",) if index % 2 else (),
                             values=ledger_values(row))
        confirmed, pending, missing = totals(self.visible)
        self.metrics["含税合计"].set(f"¥{amount_text(confirmed + pending)}")
        self.metrics["已核对"].set(f"¥{amount_text(confirmed)}")
        self.metrics["待核对"].set(f"¥{amount_text(pending)}")
        self.metrics["发票张数"].set(str(len(self.visible)))
        if missing:
            self.missing_note.configure(text=f"缺少金额 {missing} 张")
            self.missing_note.pack(anchor="w", before=self.table, pady=(0, 6))
        else:
            self.missing_note.pack_forget()

    def open_file(self, column):
        selections = self.tree.selection()
        if not selections:
            messagebox.showinfo("请选择发票", "请先选中一条台账记录。", parent=self.window)
            return
        path = self.visible[int(selections[0])][column]
        try:
            if not path:
                raise OSError("这条记录还没有对应文件。")
            os.startfile(path)
        except OSError as error:
            messagebox.showwarning("无法打开文件", str(error), parent=self.window)

    def refresh_printers(self):
        try:
            names = printer_names()
        except OSError as error:
            messagebox.showwarning("无法获取打印机列表", str(error), parent=self.window)
            names = []
        self.printer_picker.configure(values=(SYSTEM_PRINTER, *names))

    def save_printer_choice(self, _event=None):
        if self.settings:
            try:
                save_print_printer(self.settings, self.selected_printer())
            except OSError as error:
                messagebox.showwarning("打印机选择仅本次有效", str(error), parent=self.window)

    def selected_printer(self):
        value = self.printer.get()
        return None if value == SYSTEM_PRINTER else value

    def print_selected(self, column):
        if self.print_callback is not None:
            return
        selected = sorted(map(int, self.tree.selection()))
        if not selected:
            messagebox.showinfo("请选择发票", "请先选中一条或多条台账记录。", parent=self.window)
            return
        records = [(self.visible[index]["number"] or f"表格第 {index + 1} 行", self.visible[index][column])
                   for index in selected]
        for button in self.print_buttons:
            button.state(["disabled"])
        self.printer_picker.configure(state="disabled")
        self.copy_hint.set(f"正在提交 {len(records)} 份打印作业…")
        future = PRINT_POOL.submit(print_batch, records, column, printer=self.selected_printer())
        self.print_callback = self.window.after(100, self.finish_print, future)

    def finish_print(self, future):
        if not future.done():
            self.print_callback = self.window.after(100, self.finish_print, future)
            return
        self.print_callback = None
        for button in self.print_buttons:
            button.state(["!disabled"])
        self.printer_picker.configure(state="readonly")
        submitted, failed = future.result()
        message = f"已提交 {submitted} 份到打印队列"
        self.copy_hint.set(message if not failed else f"{message}，未提交 {len(failed)} 份")
        if failed:
            examples = failed[:8]
            if len(failed) > len(examples):
                examples.append(f"另有 {len(failed) - len(examples)} 份未提交。")
            messagebox.showwarning("打印提交结果", "\n".join([self.copy_hint.get(), *examples]), parent=self.window)

    def cancel_print_callback(self, event):
        if event.widget is self.window and self.print_callback is not None:
            self.window.after_cancel(self.print_callback)

    def remove_selected(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showinfo("请选择发票", "请先选中要移除的台账记录。", parent=self.window)
            return
        digests = {self.visible[int(key)]["digest"] for key in selected}
        if self.removal_pending(digests):
            return
        clean_files = self.remove_files.get()
        effect = ("同时永久删除能确认由软件归档的 PDF 和生成的验收单。原始发票及无法确认来源的文件会保留。"
                  if clean_files else "归档的 PDF 和 Word 会保留。")
        if not messagebox.askyesno(
            "确认移除台账记录",
            f"从台账移除选中的 {len(digests)} 张发票，并重新计算汇总金额？\n{effect}",
            default="no", parent=self.window,
        ):
            return
        if self.removal_pending(digests):
            return
        try:
            if clean_files:
                removed, deleted, preserved, failed = self.ledger.remove_with_files(digests)
                count = len(removed)
            else:
                count = self.ledger.remove(digests)
                removed, deleted, preserved, failed = digests, 0, 0, []
        except sqlite3.Error as error:
            messagebox.showwarning("无法移除台账记录", str(error), parent=self.window)
            return
        if self.on_remove and removed:
            self.on_remove(removed)
        self.refresh()
        result = f"已移除 {count} 条台账记录。"
        if clean_files:
            result += f"已清理 {deleted} 个文件。"
        if preserved:
            result += f"保留 {preserved} 个原件或来源无法确认的文件。"
        if failed:
            details = "\n".join(failed[:5])
            messagebox.showwarning("部分记录未移除", f"{result}\n有 {len(failed)} 条记录因文件删除失败而保留。\n{details}",
                                   parent=self.window)
        else:
            messagebox.showinfo("已移除", result, parent=self.window)

    def removal_pending(self, digests):
        if self.protected_digests is not None and digests & self.protected_digests():
            messagebox.showinfo("正在生成验收单", "请等所选发票生成验收单后再移除。", parent=self.window)
            return True
        return False

    def export(self):
        target = filedialog.asksaveasfilename(parent=self.window, title="导出发票台账",
                                             defaultextension=".xlsx", initialfile="发票台账.xlsx",
                                             filetypes=[("Excel 工作簿", "*.xlsx")])
        if target:
            try:
                export_workbook(target, self.visible)
            except Exception as error:
                messagebox.showwarning("Excel 导出失败", str(error), parent=self.window)
                return
            messagebox.showinfo("已导出", target, parent=self.window)
