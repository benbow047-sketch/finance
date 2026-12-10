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
    def __init__(self, root, ledger):
        self.ledger = ledger
        self.visible = []
        self.window = tk.Toplevel(root)
        self.window.title("发票台账与金额汇总")
        self.window.geometry("1030x530")
        frame = ttk.Frame(self.window, padding=16)
        frame.pack(fill="both", expand=True)
        filters = ttk.Frame(frame)
        filters.pack(fill="x")
        self.start, self.end = (tk.StringVar() for _ in range(2))
        self.project = tk.StringVar(value="全部")
        self.state = tk.StringVar(value="全部")
        ttk.Label(filters, text="开票日期（YYYY-MM-DD）").pack(side="left")
        ttk.Entry(filters, textvariable=self.start, width=13).pack(side="left", padx=4)
        ttk.Label(filters, text="至").pack(side="left")
        ttk.Entry(filters, textvariable=self.end, width=13).pack(side="left", padx=(4, 12))
        ttk.Label(filters, text="经费来源").pack(side="left")
        self.projects = ttk.Combobox(filters, textvariable=self.project, state="readonly", width=18)
        self.projects.pack(side="left", padx=(4, 12))
        ttk.Combobox(filters, textvariable=self.state, state="readonly", width=9,
                     values=("全部", "待核对", "已核对", "已出单")).pack(side="left")
        ttk.Button(filters, text="筛选 / 刷新", command=self.refresh).pack(side="left", padx=8)
        self.summary = tk.StringVar()
        ttk.Label(frame, textvariable=self.summary, font=("Microsoft YaHei UI", 12, "bold")).pack(
            fill="x", pady=(14, 10))
        table = ttk.Frame(frame)
        table.pack(fill="both", expand=True)
        headers = ("开票日期", "经费来源", "报销人", "编号", "发票号码", "供货单位", "含税金额", "状态")
        self.tree = ttk.Treeview(table, columns=headers, show="headings", selectmode="browse")
        for name, width in zip(headers, (92, 150, 80, 65, 150, 165, 100, 74)):
            self.tree.heading(name, text=name)
            self.tree.column(name, width=width, anchor="e" if name == "含税金额" else "w")
        scrolling = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrolling.set)
        scrolling.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        actions = ttk.Frame(frame)
        actions.pack(fill="x", pady=(10, 0))
        for label, command in (("打开发票 PDF", lambda: self.open_file("pdf")),
                               ("打开验收单", lambda: self.open_file("word")),
                               ("导出当前结果 Excel", self.export)):
            ttk.Button(actions, text=label, command=command).pack(side="left", padx=(0, 8))
        self.refresh()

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
            self.tree.insert("", "end", iid=str(index), values=(
                row["day"], row["project"], row["person"], row["reference"], row["number"],
                row["seller"], amount_text(row["cents"]), status(row)))
        confirmed, pending, missing = totals(self.visible)
        extra = f"　缺少金额 {missing} 张" if missing else ""
        self.summary.set(f"{len(self.visible)} 张　含税合计 ¥{amount_text(confirmed + pending)}"
                         f"　已核对 ¥{amount_text(confirmed)}　待核对 ¥{amount_text(pending)}{extra}")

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
