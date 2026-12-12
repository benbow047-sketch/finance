from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from desktop_style import ACCENT, ACCENT_SOFT, BORDER, LEDGER, SURFACE

@dataclass(eq=False)
class BatchInvoice:
    source: Path
    number: int
    pdf: Path | None = None
    archived: bool = False
    owned_pdf: Path | None = None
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


class InvoiceList(ttk.Frame):
    def __init__(self, parent, select, remove):
        super().__init__(parent, style="Ledger.TFrame")
        self.select = select
        self.remove = remove
        self.groups = []
        self.cards = []
        self.contents = []
        self.buttons = []
        self.amounts = []
        self.close_buttons = []
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, width=212, height=165, borderwidth=0, highlightthickness=0,
                                background=LEDGER, yscrollincrement=20)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.strip = ttk.Frame(self.canvas, style="Ledger.TFrame")
        window = self.canvas.create_window(0, 0, anchor="nw", window=self.strip)
        def resize_strip(event):
            if float(self.canvas.itemcget(window, "width")) != event.width:
                self.canvas.itemconfigure(window, width=event.width)

        self.canvas.bind("<Configure>", resize_strip)
        self.strip.bind("<Configure>", lambda _event: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<MouseWheel>", self.scroll)

    def scroll(self, event):
        self.canvas.yview_scroll(-int(event.delta / 120) * 3, "units")
        return "break"

    def set_count(self, count, preserve_scroll=False):
        top = self.canvas.canvasy(0) if preserve_scroll else 0
        if count < len(self.groups):
            for child in self.strip.winfo_children():
                child.destroy()
            self.groups.clear()
            self.cards.clear()
            self.contents.clear()
            self.buttons.clear()
            self.amounts.clear()
            self.close_buttons.clear()
        for index in range(len(self.groups), count):
            group = ttk.Frame(self.strip, style="Ledger.TFrame")
            group.pack(fill="x", padx=(1, 4), pady=(0, 5))
            card = tk.Canvas(group, width=1, height=1, background=LEDGER, highlightthickness=0)
            card.place(x=0, y=0, relwidth=1, relheight=1)
            card.create_polygon(0, 0, 2, 0, 2, 2, 0, 2, fill=SURFACE, outline=BORDER,
                                smooth=True, splinesteps=12, tags="tab")
            card.bind("<Configure>", self.resize_card)
            content = ttk.Frame(group, style="Invoice.TFrame")
            content.pack(fill="x", padx=8, pady=6)
            button = ttk.Button(content, style="Invoice.TButton", command=lambda i=index: self.select(i),
                                cursor="hand2")
            close = ttk.Button(content, text="×", width=2, style="InvoiceClose.TButton",
                               command=lambda i=index: self.remove(i), state="disabled")
            amount = ttk.Label(content, style="Invoice.TLabel", cursor="hand2")
            close.pack(side="right", padx=(4, 0))
            amount.pack(side="right", padx=(1, 1))
            button.pack(side="left", fill="both", expand=True)
            for area in (card, content, amount):
                area.bind("<Button-1>", lambda _event, i=index: self.select(i))
            for control in (button, close):
                control.bind("<FocusIn>", lambda _event, c=card: self.focus_card(c, True))
                control.bind("<FocusOut>", lambda _event, c=card: self.focus_card(c, False))
                control.bind("<Return>", lambda event: event.widget.invoke())
            for widget in (button, close, amount, content, card, group):
                widget.bind("<MouseWheel>", self.scroll)
            self.groups.append(group)
            self.cards.append(card)
            self.contents.append(content)
            self.buttons.append(button)
            self.amounts.append(amount)
            self.close_buttons.append(close)
        self.strip.update_idletasks()
        self.canvas.yview_moveto(top / max(self.strip.winfo_height(), 1))

    def update_row(self, index, text, amount, selected, removable):
        prefix = "SelectedInvoice" if selected else "Invoice"
        card = self.cards[index]
        card.itemconfigure("tab", fill=ACCENT_SOFT if selected else SURFACE)
        focused = self.focus_get() in (self.buttons[index], self.close_buttons[index])
        self.focus_card(card, focused, selected)
        self.contents[index].configure(style=f"{prefix}.TFrame")
        self.buttons[index].configure(text=text, style=f"{prefix}.TButton")
        self.amounts[index].configure(text=amount, style=f"{prefix}.TLabel")
        self.close_buttons[index].configure(style=f"{prefix}Close.TButton",
                                            state="normal" if removable else "disabled")

    @staticmethod
    def resize_card(event):
        left, top, right, bottom, radius = 1, 1, event.width - 2, event.height - 2, 8
        event.widget.coords("tab",
                            left + radius, top, right - radius, top, right, top,
                            right, top + radius, right, bottom - radius, right, bottom,
                            right - radius, bottom, left + radius, bottom, left, bottom,
                            left, bottom - radius, left, top + radius, left, top)

    @staticmethod
    def focus_card(card, focused, selected=None):
        if selected is None:
            selected = card.itemcget("tab", "fill") == ACCENT_SOFT
        outline = ACCENT if focused else "#AEBFEF" if selected else BORDER
        card.itemconfigure("tab", outline=outline, width=2 if focused else 1)

    def reveal(self, index):
        self.update_idletasks()
        group = self.groups[index]
        height = max(self.strip.winfo_height(), 1)
        viewport = self.canvas.winfo_height()
        top = self.canvas.canvasy(0)
        y = group.winfo_y()
        end = y + group.winfo_height()
        if y < top:
            self.canvas.yview_moveto(y / height)
        elif end > top + viewport:
            self.canvas.yview_moveto(max(0, end - viewport + 20) / height)
