from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from desktop_style import SURFACE

@dataclass(eq=False)
class BatchInvoice:
    source: Path
    number: int
    pdf: Path | None = None
    digest: str = ""
    values: dict = field(default_factory=dict)
    lines: tuple = ()
    state: str = "等待识别"
    note: str = ""
    duplicate_of: BatchInvoice | None = None
    word: Path | None = None
    countable: bool = True

    @property
    def editable(self):
        return bool(self.digest) and self.state in {"待核对", "已核对", "识别失败"}


class InvoiceTabs(ttk.Frame):
    def __init__(self, parent, select, remove):
        super().__init__(parent, style="Surface.TFrame")
        self.select = select
        self.remove = remove
        self.groups = []
        self.buttons = []
        self.close_buttons = []
        self.columnconfigure(1, weight=1)
        ttk.Button(self, text="‹", width=3, style="Compact.TButton",
                   command=lambda: self.canvas.xview_scroll(-4, "units")).grid(row=0, column=0)
        self.canvas = tk.Canvas(self, height=37, borderwidth=0, highlightthickness=0,
                                background=SURFACE, xscrollincrement=26)
        self.canvas.grid(row=0, column=1, sticky="ew", padx=5)
        ttk.Button(self, text="›", width=3, style="Compact.TButton",
                   command=lambda: self.canvas.xview_scroll(4, "units")).grid(row=0, column=2)
        scrollbar = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        scrollbar.grid(row=1, column=1, sticky="ew", padx=5)
        self.canvas.configure(xscrollcommand=scrollbar.set)
        self.strip = ttk.Frame(self.canvas, style="Surface.TFrame")
        self.canvas.create_window(0, 0, anchor="nw", window=self.strip)
        self.strip.bind("<Configure>", lambda _event: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<MouseWheel>", self.scroll)

    def scroll(self, event):
        self.canvas.xview_scroll(-int(event.delta / 120) * 3, "units")
        return "break"

    def set_count(self, count, preserve_scroll=False):
        left = self.canvas.canvasx(0) if preserve_scroll else 0
        for group in self.groups:
            group.destroy()
        self.groups.clear()
        self.buttons.clear()
        self.close_buttons.clear()
        for index in range(count):
            group = ttk.Frame(self.strip, style="Surface.TFrame")
            group.pack(side="left", padx=(0, 7), pady=3)
            button = ttk.Button(group, width=18, command=lambda i=index: self.select(i))
            button.pack(side="left")
            close = ttk.Button(group, text="×", width=2, style="InvoiceClose.TButton",
                               command=lambda i=index: self.remove(i), state="disabled")
            close.pack(side="left", fill="y")
            button.bind("<MouseWheel>", self.scroll)
            close.bind("<MouseWheel>", self.scroll)
            self.groups.append(group)
            self.buttons.append(button)
            self.close_buttons.append(close)
        if preserve_scroll:
            self.strip.update_idletasks()
        self.canvas.xview_moveto(left / max(self.strip.winfo_width(), 1))

    def update_tab(self, index, text, selected, removable):
        self.buttons[index].configure(text=text,
                                      style="InvoiceSelected.TButton" if selected else "InvoiceTab.TButton")
        self.close_buttons[index].configure(state="normal" if removable else "disabled")

    def reveal(self, index):
        self.update_idletasks()
        group = self.groups[index]
        width = max(self.strip.winfo_width(), 1)
        viewport = self.canvas.winfo_width()
        left = self.canvas.canvasx(0)
        x = group.winfo_x()
        end = x + group.winfo_width()
        if x < left:
            self.canvas.xview_moveto(x / width)
        elif end > left + viewport:
            self.canvas.xview_moveto(max(0, end - viewport + 26) / width)
