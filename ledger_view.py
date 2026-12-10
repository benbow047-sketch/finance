from collections import defaultdict
from datetime import date
import os
from pathlib import Path
import sqlite3
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ledger import amount_text, status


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


def export_workbook(path, rows):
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
        detail.write_row(3, 0, ["开票日期", "经费来源", "报销人", "编号", "发票号码", "供货单位",
                               "含税金额（元）", "状态", "归档 PDF", "验收单"], header)
        detail.set_column("A:B", 19, regular)
        detail.set_column("C:D", 14, regular)
        detail.set_column("E:F", 30, regular)
        detail.set_column("G:H", 19, regular)
        detail.set_column("I:J", 43, regular)
        detail.freeze_panes(4, 0)
        detail.autofilter(3, 0, 3 + len(rows), 9)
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
    def __init__(self, root, ledger, on_remove=None):
        self.ledger = ledger
        self.on_remove = on_remove
        self.visible = []
        self.window = tk.Toplevel(root)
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
        table.pack(fill="both", expand=True)
        headers = ("开票日期", "经费来源", "报销人", "编号", "发票号码", "供货单位", "含税金额", "状态")
        self.tree = ttk.Treeview(table, columns=headers, show="headings", selectmode="extended")
        for name, width in zip(headers, (92, 150, 80, 65, 150, 165, 100, 74)):
            self.tree.heading(name, text=name)
            self.tree.column(name, width=width, anchor="e" if name == "含税金额" else "w")
        scrolling = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrolling.set)
        scrolling.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Control-a>", self.select_all)
        self.tree.bind("<Control-A>", self.select_all)
        self.tree.tag_configure("alternate", background="#F1F7F8")
        actions = ttk.Frame(frame)
        actions.pack(fill="x", pady=(10, 0))
        for label, command in (("打开发票 PDF", lambda: self.open_file("pdf")),
                               ("打开验收单", lambda: self.open_file("word"))):
            ttk.Button(actions, text=label, command=command).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="移除所选记录", command=self.remove_selected).pack(side="right")
        self.refresh()

    def select_all(self, _event=None):
        self.tree.selection_set(self.tree.get_children())
        return "break"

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
        self.tree.delete(*self.tree.get_children())
        for index, row in enumerate(self.visible):
            self.tree.insert("", "end", iid=str(index), tags=("alternate",) if index % 2 else (), values=(
                row["day"], row["project"], row["person"], row["reference"], row["number"],
                row["seller"], amount_text(row["cents"]), status(row)))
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

    def remove_selected(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showinfo("请选择发票", "请先选中要移除的台账记录。", parent=self.window)
            return
        digests = {self.visible[int(key)]["digest"] for key in selected}
        if not messagebox.askyesno(
            "确认移除台账记录",
            f"从台账移除选中的 {len(digests)} 张发票，并重新计算汇总金额？归档的 PDF 和 Word 会保留。",
            default="no", parent=self.window,
        ):
            return
        try:
            count = self.ledger.remove(digests)
        except sqlite3.Error as error:
            messagebox.showwarning("无法移除台账记录", str(error), parent=self.window)
            return
        if self.on_remove:
            self.on_remove(digests)
        self.refresh()
        messagebox.showinfo("已移除", f"已移除 {count} 条台账记录。", parent=self.window)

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
