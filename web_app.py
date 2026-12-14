"""Loopback browser UI for the existing invoice workflow."""

import argparse
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import logging
import msvcrt
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
from threading import Thread
from time import sleep
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener
import webbrowser

ROOT = Path(__file__).resolve().parent
for dependency_directory in (ROOT / "ocr-deps", ROOT.parent / "ocr-deps"):
    if dependency_directory.is_dir():
        sys.path.insert(0, str(dependency_directory))
        break

import app
from archive import copy_reimbursement_files, read_settings, save_output_dirs, save_print_printer, write_settings
from ledger import amount_cents, amount_text, status
from ledger_view import SYSTEM_PRINTER, export_workbook, totals
from printing import printer_names, submit_print_jobs

DATA = Path(os.environ["LOCALAPPDATA"]) / "非固定资产验收单工具-网页版"
SETTINGS_KEYS = {
    "archivePath": "archive_dir", "wordPath": "acceptance_dir", "inbox": "inbox_dir",
    "archiveToggle": "archive_enabled", "wordToggle": "word_enabled", "recursive": "inbox_recursive",
    "fund": "fund", "unit": "unit", "storage": "storage", "auto": "auto",
}


class Value:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Control:
    def __init__(self):
        self.state = "normal"

    def configure(self, *, state=None, **_):
        if state is not None:
            self.state = state

    def instate(self, states):
        return self.state in states

    def focus_set(self):
        pass

    def pack_forget(self):
        pass


class BrowserRows:
    def __init__(self):
        self.rows = []

    def set_count(self, count, **_):
        self.rows = (self.rows + [None] * count)[:count]

    def update_row(self, index, text, amount, selected, removable, state=""):
        self.rows[index] = {"amount": amount, "selected": selected, "removable": removable}

    def reveal(self, _):
        pass


class EventClock:
    def __init__(self, loop):
        self.loop = loop

    def after(self, milliseconds, callback, *args):
        return self.loop.call_later(milliseconds / 1000, callback, *args)

    @staticmethod
    def after_cancel(handle):
        if handle is not None:
            handle.cancel()


class BrowserWorkflow(app.App):
    def __init__(self, loop, directory):
        self.directory = directory
        settings = directory / "归档设置.json"
        if not settings.is_file():
            save_output_dirs(settings, directory / "发票归档", directory / "非固定资产验收单")
        self.initialize_workflow(EventClock(loop), settings, Value, lambda value=False: Value(value))
        self.tabs = BrowserRows()
        self.notices = []
        self.notice_id = 0
        self.question = None
        self.confirmed = ""
        self.print_job = None
        self.print_revision = 0
        self.packaging = set()
        self.pickers = 0
        self.print_executor = ThreadPoolExecutor(max_workers=1)
        self.presence = TabPresence(loop, self.finish_when_last_tab_closes)
        for name in ("fund_entry", "select_inbox", "recursive_inbox", "select_archive", "select_acceptance",
                     "watch_button", "clear_button", "detail_state"):
            setattr(self, name, Control())
        # Native dialogs are exposed as explicit browser actions so OCR and Word timers can keep running.
        app.messagebox = self
        self.refresh_batch()

    def showinfo(self, title, text, **_):
        self.notice_id += 1
        self.notices = (self.notices + [{"id": self.notice_id, "text": f"{title} · {text}"}])[-12:]

    showwarning = showinfo

    def askyesno(self, title, text, **_):
        prompt = f"{title}\n{text}"
        if self.confirmed == prompt:
            return True
        self.question = prompt
        return False

    def set_form_state(self):
        pass

    def change_mode(self, _event=None):
        pass

    def choose_directory(self, label, _):
        self.showinfo("请选择目录", f"请先设置{label}。")

    def show_invoice(self):
        invoice = self.active
        if invoice is None:
            return
        for name, variable in self.form_variables().items():
            variable.set(invoice.values.get(name, app.CATEGORIES[0] if name == "mode" else ""))
        for index, row in enumerate(self.entries):
            values = invoice.lines[index] if index < len(invoice.lines) else ("", "", "")
            for variable, value in zip(row, values):
                variable.set(value)
        self.status.set(invoice.note or invoice.state)

    def reset_batch(self, note):
        super().reset_batch(note)
        self.fund_entry.configure(state="normal")

    def open_file(self, path):
        if not path or not Path(path).is_file():
            raise ValueError("找不到对应文件。")
        os.startfile(path)

    def snapshot(self):
        current = self.active
        rows = [
            {"number": invoice.number, "state": invoice.state, "person": invoice.values.get("person", ""),
             "filename": (invoice.pdf or invoice.source).name, **row}
            for invoice, row in zip(self.batch, self.tabs.rows)
        ]
        return {
            "settings": {key: getattr(self, attribute).get() for key, attribute in SETTINGS_KEYS.items()},
            "funds": self.fund_history, "fundLocked": self.fund_entry.instate(["disabled"]),
            "monitor": bool(self.monitor), "monitorStatus": self.monitor_status.get(),
            "archiveLocked": self.select_archive.instate(["disabled"]),
            "rows": rows, "count": len(self.batch), "total": self.summary.get(), "progress": self.batch_progress.get(),
            "clearable": bool(self.batch and not self.reading and not self.word_jobs),
            "note": self.status.get(), "notices": self.notices, "capacity": app.CAPACITY,
            "printRevision": self.print_revision,
            "draft": {"person": self.person.get(), "reference": self.invoice_number.get()},
            "detail": None if current is None else {
                "number": current.number, "state": current.state, "editable": current.editable,
                "filename": (current.pdf or current.source).name, "word": bool(current.word),
                "fields": {key: var.get() for key, var in self.form_variables().items()},
                "items": [[cell.get() for cell in row] for row in self.entries],
            },
        }

    def update_form(self, number, fields, lines):
        if not self.active:
            if number is None:
                for key in ("person", "reference"):
                    if isinstance(fields.get(key), str):
                        self.form_variables()[key].set(fields[key].strip())
            return
        if self.active.number != number or not self.active.editable:
            return
        for key, variable in self.form_variables().items():
            if key in fields:
                value = fields[key]
                if isinstance(value, str) and (key != "mode" or value in app.CATEGORIES):
                    variable.set(value)
        for row, values in zip(self.entries, lines):
            for variable, value in zip(row, values):
                if isinstance(value, str):
                    variable.set(value)
        self.capture_form()
        self.refresh_batch()

    def update_setting(self, key, value):
        if key not in SETTINGS_KEYS:
            raise ValueError("未知的报销设置。")
        if key == "fund" and self.fund_entry.instate(["disabled"]):
            return
        if ((key == "archivePath" and self.select_archive.instate(["disabled"])) or
                (key in {"wordPath", "inbox", "recursive"} and self.monitor)):
            raise ValueError("请先暂停监控或等待当前归档完成。")
        variable = getattr(self, SETTINGS_KEYS[key])
        if not isinstance(value, type(variable.get())):
            raise ValueError("设置值无效。")
        if key in {"archivePath", "wordPath", "inbox"}:
            value = value.strip()
            if (value or key != "inbox") and not Path(value).is_absolute():
                raise ValueError("请输入完整目录路径。")
        variable.set(value)
        if key not in {"fund", "unit", "storage", "auto"}:
            self.save_settings()

    def ledger_rows(self, filters):
        def date_range(keys, label):
            values = tuple(filters.get(key, "").strip() for key in keys)
            try:
                start, end = (date.fromisoformat(value).isoformat() if value else "" for value in values)
            except ValueError:
                raise ValueError(f"请输入有效的{label}。") from None
            if start and end and start > end:
                raise ValueError(f"{label}的开始日期须早于或等于结束日期。")
            return start, end

        def parse_amount(key):
            value = filters.get(key, "").strip()
            if value:
                cents = amount_cents(value)
                if cents is None:
                    raise ValueError("金额须为有效数字，最多两位小数。")
                return cents
            return None

        start, end = date_range(("start", "end"), "开票日期")
        processed_start, processed_end = date_range(("processedStart", "processedEnd"), "处理日期")
        minimum, maximum = parse_amount("minimum"), parse_amount("maximum")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError("最低金额须小于或等于最高金额。")
        rows = self.ledger.rows(issued_only=True)
        project, state = filters.get("project", ""), filters.get("state", "")
        keywords = filters.get("keyword", "").casefold().split()
        selected = []
        for row in rows:
            processed_day = (row["processed_at"] or "")[:10]
            if (start and row["day"] < start or end and not (row["day"] and row["day"] <= end) or
                    processed_start and processed_day < processed_start or
                    processed_end and not (processed_day and processed_day <= processed_end)):
                continue
            cents = row["cents"]
            if (minimum is not None and (cents is None or cents < minimum) or
                    maximum is not None and (cents is None or cents > maximum)):
                continue
            if project and row["project"] != project:
                continue
            if state and state not in {"已处理", "已出单"}:
                continue
            if keywords:
                content = " ".join(row[key] for key in ("project", "person", "reference", "number", "seller")).casefold()
                if not all(word in content for word in keywords):
                    continue
            selected.append(row)
        if processed_start or processed_end or state == "已处理":
            selected.sort(key=lambda row: row["processed_at"] or "", reverse=True)
        return rows, selected

    def ledger_snapshot(self, filters):
        rows, visible = self.ledger_rows(filters)
        confirmed, pending, missing = totals(visible)
        settings = read_settings(self.settings)
        current_numbers = {}
        for invoice in self.batch:
            primary = invoice.duplicate_of or invoice
            if primary.ledger_digest:
                current_numbers.setdefault(primary.ledger_digest, []).append(invoice.number)
        return {"projects": sorted({r["project"] for r in rows if r["project"]}),
                "rows": [self.ledger_record(row, current_numbers.get(row["digest"])) for row in visible],
                "totals": [amount_text(confirmed + pending), amount_text(confirmed), amount_text(pending), len(visible)],
                "missing": missing, "printer": settings.get("print_printer") or SYSTEM_PRINTER,
                "printing": self.print_job is not None}

    @staticmethod
    def ledger_record(row, current_numbers):
        numbers = current_numbers or ([row["batch_number"]] if row["batch_number"] is not None else [])
        pdf_print, word_print = row["pdf_printed_at"], row["word_printed_at"]
        return {
            "id": row["digest"], "pdf": bool(row["pdf"]), "word": bool(row["word"]),
            "printedAt": [pdf_print, word_print],
            "cells": (
                "、".join(f"{number} 号" for number in numbers), amount_text(row["cents"]),
                "已提交" if pdf_print else "未记录",
                "已提交" if word_print else ("未记录" if row["word"] else "无验收单"),
                row["day"], row["project"], row["person"], row["reference"], row["number"], row["seller"],
                status(row), (row["processed_at"] or "")[:19].replace("T", " "),
            ),
        }

    def selected_ledger_rows(self, ids):
        rows = [row for row in self.ledger.rows(issued_only=True) if row["digest"] in ids]
        if not rows:
            raise ValueError("请选中至少一条已出单的台账记录。")
        return rows

    async def package_ledger(self, data):
        if self.packaging:
            raise ValueError("正在打包上一批材料。")
        ids = set(data.get("ids", ()))
        chosen = self.selected_ledger_rows(ids)
        if len(chosen) != len(ids):
            raise ValueError("部分所选台账记录已变化，请刷新后重新选择。")
        directory = Path(data["path"])
        if not directory.is_absolute():
            raise ValueError("请选择打包文件夹。")
        for row in chosen:
            for column, suffix, label in (("pdf", ".pdf", "发票 PDF"), ("word", ".docx", "验收单 Word")):
                if not row[column] or Path(row[column]).suffix.lower() != suffix:
                    raise ValueError(f"记录 {row['number'] or row['reference'] or row['day']} 缺少{label}。")
        pairs = [(Path(row["pdf"]), Path(row["word"])) for row in chosen]

        self.packaging = ids
        try:
            copied = await asyncio.to_thread(copy_reimbursement_files, pairs, directory)
        finally:
            self.packaging.clear()
        try:
            os.startfile(directory, "explore")
        except OSError:
            pass
        return {"invoices": len(chosen), "copied": copied, "path": str(directory)}

    def ledger_action(self, action, data):
        column = data.get("column")
        if action == "ledger":
            return self.ledger_snapshot(data)
        if action == "xlsx":
            _, rows = self.ledger_rows(data)
            target = BytesIO()
            export_workbook(target, rows, include_processed_at=True)
            return target.getvalue()
        if action == "printers":
            return [SYSTEM_PRINTER, *printer_names()]
        if action == "printer":
            selected = data.get("value")
            if selected != SYSTEM_PRINTER and selected not in printer_names():
                raise ValueError("请选择 Windows 已配置的打印机。")
            save_print_printer(self.settings, None if selected == SYSTEM_PRINTER else selected)
            return None
        chosen = self.selected_ledger_rows(set(data.get("ids", ())))
        if action == "ledger_open" and column in {"pdf", "word"}:
            self.open_file(chosen[0][column])
        elif action == "ledger_print" and column in {"pdf", "word"}:
            if self.print_job:
                raise ValueError("正在提交上一批打印任务。")
            printer = read_settings(self.settings).get("print_printer")
            records = [(row["number"] or f"选中记录 {index}", row[column]) for index, row in enumerate(chosen, 1)]
            self.print_job = self.print_executor.submit(submit_print_jobs, records, column, printer=printer)
            self.root.after(100, self.finish_print, column, [row["digest"] for row in chosen])
        elif action == "ledger_remove":
            ids = {row["digest"] for row in chosen}
            if ids & self.packaging:
                raise ValueError("请等所选材料打包后再移除。")
            if ids & self.word_jobs_digests():
                raise ValueError("请等所选发票生成验收单后再移除。")
            clean = data.get("clean") is True
            effect = ("同时永久删除能确认由本软件生成的 PDF 和 Word 文件。" if clean else "保留归档 PDF 和 Word 文件。")
            if self.askyesno("确认移除台账", f"移除选中的 {len(chosen)} 条记录？{effect}"):
                if clean:
                    removed, deleted, preserved, failed = self.ledger.remove_with_files(ids)
                    self.showinfo("清理结果", f"移除 {len(removed)} 条，删除 {deleted} 个文件，保留 {preserved} 个文件。"
                                  + ("\n" + "\n".join(failed[:5]) if failed else ""))
                else:
                    count = self.ledger.remove(ids)
                    removed = ids
                    self.showinfo("已移除", f"已移除 {count} 条台账记录。")
                self.on_ledger_removed(removed)
        else:
            raise ValueError("未知的台账操作。")
        return None

    def finish_print(self, column, digests):
        if not self.print_job.done():
            self.root.after(100, self.finish_print, column, digests)
            return
        job, self.print_job = self.print_job, None
        try:
            submitted, failed = job.result()
            if submitted:
                try:
                    self.ledger.record_print_submissions(column, [digests[index] for index in submitted])
                except (OSError, sqlite3.Error) as error:
                    self.showwarning("无法记录打印状态", f"已提交 {len(submitted)} 份，台账状态保存失败。{error}")
                    return
                self.print_revision += 1
            self.showinfo("打印提交结果", f"已提交 {len(submitted)} 份，未提交 {len(failed)} 份。"
                          + ("\n" + "\n".join(failed[:8]) if failed else ""))
        except Exception as error:
            self.showwarning("打印失败", str(error))

    def busy(self):
        return bool(self.word_jobs or self.reading or self.print_job or self.pickers or self.packaging)

    def finish_when_last_tab_closes(self):
        if self.monitor is not None:
            self.toggle_monitor()
        if self.busy():
            return False
        self.root.loop.stop()
        return True

    def run_action(self, action, data):
        if action in {"tab_open", "tab_close"}:
            self.presence.update(data.get("id"), data.get("sequence"), action == "tab_open")
            return {"ok": True}
        self.question = None
        self.confirmed = data.get("confirmed", "")
        try:
            if action in {"ledger", "xlsx", "printers", "printer", "ledger_open", "ledger_print", "ledger_remove"}:
                result = self.ledger_action(action, data)
            else:
                result = None
                if "form" in data:
                    form = data["form"]
                    self.update_form(form.get("number"), form.get("fields", {}), form.get("items", []))
                if action == "setting":
                    self.update_setting(data["key"], data["value"])
                elif action == "import":
                    if not self.fund.get().strip():
                        raise ValueError("请先填写本次经费来源。")
                    self.start_import([Path(path) for path in data["paths"]])
                elif action in {"select", "remove"}:
                    index = next((i for i, invoice in enumerate(self.batch) if invoice.number == data["number"]), None)
                    if index is not None:
                        (self.select_invoice if action == "select" else self.remove_invoice)(index)
                elif action == "directory":
                    key = data.get("key")
                    if key not in {"archivePath", "wordPath", "inbox"}:
                        raise ValueError("未知目录。")
                    folder = getattr(self, SETTINGS_KEYS[key])
                    if not folder.get():
                        raise ValueError("请先选择目录。")
                    self.open_directory(folder)
                elif action == "fund_remove":
                    self.remove_funds(set(data.get("funds", ())) & set(self.fund_history))
                elif action == "stop":
                    if self.busy():
                        raise ValueError("请等当前识别、出单或打印结束。")
                    if self.monitor:
                        self.monitor.stop()
                    self.root.after(350, self.root.loop.stop)
                elif action in {"clear", "monitor", "rename", "original", "word", "confirm", "generate"}:
                    callbacks = {"clear": self.clear_batch, "monitor": self.toggle_monitor, "rename": self.rename_pdf,
                                 "original": self.open_original, "word": self.open_word, "confirm": self.confirm_amount,
                                 "generate": self.export}
                    callbacks[action]()
                elif action != "state":
                    raise ValueError("未知操作。")
            return result if isinstance(result, bytes) else {"state": self.snapshot(), "result": result, "question": self.question}
        finally:
            self.confirmed = ""


class TabPresence:
    grace_seconds = 8
    heartbeat_timeout = 150

    def __init__(self, loop, stop):
        self.loop = loop
        self.stop = stop
        self.tabs = {}
        self.sequences = {}
        self.timer = None

    def update(self, tab, sequence, opened):
        if not isinstance(tab, str) or not 1 <= len(tab) <= 64 or type(sequence) is not int:
            raise ValueError("无效的页面状态。")
        if sequence <= self.sequences.get(tab, 0):
            return
        self.sequences[tab] = sequence
        if opened:
            self.tabs[tab] = self.loop.time() + self.heartbeat_timeout
        else:
            self.tabs.pop(tab, None)
        self.schedule(self.grace_seconds)

    def expire_tabs(self):
        now = self.loop.time()
        self.tabs = {tab: until for tab, until in self.tabs.items() if until > now}

    def schedule(self, delay):
        if self.timer is not None:
            self.timer.cancel()
        self.expire_tabs()
        if self.tabs:
            self.timer = self.loop.call_at(max(self.tabs.values()), self.check)
        else:
            self.timer = self.loop.call_later(delay, self.check)

    def check(self):
        self.timer = None
        self.expire_tabs()
        if self.tabs or not self.stop():
            self.schedule(1)


PICKER = r"""
Add-Type -AssemblyName System.Windows.Forms
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$data = ConvertFrom-Json ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__DATA__')))
$window = New-Object Windows.Forms.Form
$window.ShowInTaskbar = $false
$window.TopMost = $true
$window.StartPosition = 'CenterScreen'
$window.Size = [Drawing.Size]::new(1,1)
$window.Opacity = 0
$window.Show()
try {
  if ($data.kind -eq 'files') {
    $dialog = New-Object Windows.Forms.OpenFileDialog
    $dialog.Title = '选择发票 PDF，可多选'
    $dialog.Filter = 'PDF (*.pdf)|*.pdf'
    $dialog.Multiselect = $true
    if ($dialog.ShowDialog($window) -eq 'OK') { ConvertTo-Json -Compress -InputObject @($dialog.FileNames) }
  } else {
    $dialog = New-Object Windows.Forms.FolderBrowserDialog
    $dialog.Description = '选择用于网页版的目录'
    $dialog.ShowNewFolderButton = $true
    if ($data.path -and (Test-Path -LiteralPath $data.path -PathType Container)) { $dialog.SelectedPath = $data.path }
    if ($dialog.ShowDialog($window) -eq 'OK') { ConvertTo-Json -Compress -InputObject @($dialog.SelectedPath) }
  }
} finally { $window.Dispose() }
"""


def pick_paths(kind, path=""):
    payload = base64.b64encode(json.dumps({"kind": kind, "path": path}).encode()).decode()
    script = PICKER.replace("__DATA__", payload)
    encoded = base64.b64encode(script.encode("utf-16le")).decode()
    result = subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-EncodedCommand", encoded],
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    return json.loads(result.stdout) if result.stdout.strip() else []


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, workflow, token):
        super().__init__(("127.0.0.1", 0), LocalRequest)
        self.workflow = workflow
        self.token = token
        self.host = f"127.0.0.1:{self.server_port}"
        self.url = f"http://{self.host}"

    async def dispatch(self, action, data):
        if action == "ledger_package":
            return await self.workflow.package_ledger(data)
        return self.workflow.run_action(action, data)

    async def note_picker(self, change):
        self.workflow.pickers += change


class LocalRequest(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def same_host(self):
        return self.headers.get("Host") == self.server.host

    def send_content(self, code, content, mime, filename=None):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, code, value):
        self.send_content(code, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def authorized(self):
        return (self.same_host() and self.headers.get("Origin") in (None, self.server.url)
                and secrets.compare_digest(self.headers.get("Authorization", ""), f"Bearer {self.server.token}"))

    def do_GET(self):
        assets = {"/": ("web.html", "text/html; charset=utf-8"), "/web.js": ("web.js", "text/javascript; charset=utf-8"),
                  "/favicon.ico": ("finance.ico", "image/x-icon")}
        if self.same_host() and self.path in assets:
            path, mime = assets[self.path]
            self.send_content(200, (ROOT / path).read_bytes(), mime)
        elif self.path == "/health" and self.authorized():
            self.send_json(200, {"ok": True})
        else:
            self.send_json(404, {"error": "页面不可用。"})

    def do_POST(self):
        if not self.authorized():
            self.send_json(403, {"error": "请从桌面快捷方式重新打开网页版。"})
            return
        if self.path != "/api":
            self.send_json(404, {"error": "接口不存在。"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length < 1024 * 1024:
                raise ValueError("请求数据无效。")
            data = json.loads(self.rfile.read(length))
            action = data.pop("action")
            loop = self.server.workflow.root.loop
            if action in {"pick_files", "pick_directory"}:
                asyncio.run_coroutine_threadsafe(self.server.note_picker(1), loop).result()
                try:
                    paths = pick_paths("files" if action == "pick_files" else "folder", data.get("path", ""))
                finally:
                    asyncio.run_coroutine_threadsafe(self.server.note_picker(-1), loop).result()
                self.send_json(200, {"paths": paths})
                return
            future = asyncio.run_coroutine_threadsafe(self.server.dispatch(action, data), loop)
            result = future.result()
            if isinstance(result, bytes):
                self.send_content(200, result, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  "invoice-ledger.xlsx")
            else:
                self.send_json(200, result)
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error, subprocess.SubprocessError) as error:
            self.send_json(400, {"error": str(error)})


def existing_session(directory):
    session = read_settings(directory / "server.json")
    try:
        port, token = int(session["port"]), session["token"]
        if not isinstance(token, str) or not token or not 1 <= port <= 65535:
            return None
        url = f"http://127.0.0.1:{port}"
        request = Request(url + "/health", headers={"Authorization": f"Bearer {token}"})
        with build_opener(ProxyHandler({})).open(request, timeout=1) as response:
            if json.load(response).get("ok"):
                return f"{url}/#{token}"
    except (KeyError, ValueError, URLError, OSError):
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    directory = args.data_dir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=directory / "启动日志.txt", encoding="utf-8", level=logging.ERROR)
    with open(directory / "server.lock", "a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            for _ in range(30):
                if url := existing_session(directory):
                    if not args.no_browser:
                        webbrowser.open(url)
                    return
                sleep(0.1)
            raise
        loop = asyncio.new_event_loop()
        workflow = BrowserWorkflow(loop, directory)
        token = secrets.token_urlsafe(32)
        server = LocalServer(workflow, token)
        state_file = directory / "server.json"
        write_settings(state_file, {"port": server.server_port, "token": token})
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            if not args.no_browser:
                Thread(target=webbrowser.open, args=(f"{server.url}/#{token}",), daemon=True).start()
            loop.run_forever()
        finally:
            server.shutdown()
            server.server_close()
            loop.close()
            state_file.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("网页版启动失败")
        raise
