from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from desktop_style import ACCENT, ACCENT_SOFT, LEDGER, SURFACE, TEXT, fit_canvas_content

CARD_BANDS = {
    "已出单": ("#A2C69A", "#D2E7C7"),
    "已核对": ("#A2C69A", "#D2E7C7"),
    "等待识别": ("#D4B35F", "#F4DF97"),
    "识别中": ("#D4B35F", "#F4DF97"),
}
DEFAULT_BAND = ("#A6AFE0", "#D4DBF8")

@dataclass(eq=False)
class BatchInvoice:
    source: Path
    number: int
    pdf: Path | None = None
    archived: bool = False
    owned_pdf: Path | None = None
    digest: str = ""
    ledger_digest: str = ""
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
        fit_canvas_content(self.canvas, self.strip, window)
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
            points = (0, 0, 2, 0, 2, 2, 0, 2)
            card.create_polygon(*points, fill=TEXT, smooth=True, splinesteps=12, tags="shadow")
            card.create_polygon(*points, fill=SURFACE, outline=TEXT,
                                smooth=True, splinesteps=12, tags="tab")
            card.create_polygon(*points, fill=DEFAULT_BAND[0], tags="band")
            card.bind("<Configure>", lambda event: self.draw_card(event.widget))
            content = ttk.Frame(group, style="Invoice.TFrame")
            content.pack(fill="x", padx=(18, 10), pady=8)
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

    def update_row(self, index, text, amount, selected, removable, state=""):
        prefix = "SelectedInvoice" if selected else "Invoice"
        card = self.cards[index]
        card.itemconfigure("tab", fill=ACCENT_SOFT if selected else SURFACE)
        band, _ = CARD_BANDS.get(state, DEFAULT_BAND)
        card.itemconfigure("band", fill=band)
        focused = self.focus_get() in (self.buttons[index], self.close_buttons[index])
        self.focus_card(card, focused)
        self.draw_card(card)
        self.contents[index].configure(style=f"{prefix}.TFrame")
        self.buttons[index].configure(text=text, style=f"{prefix}.TButton")
        self.amounts[index].configure(text=amount, style=f"{prefix}.TLabel")
        self.close_buttons[index].configure(style=f"{prefix}Close.TButton",
                                            state="normal" if removable else "disabled")

    @staticmethod
    def draw_card(card):
        width, height = card.winfo_width(), card.winfo_height()
        if width < 30 or height < 22:
            return
        selected = card.itemcget("tab", "fill") == ACCENT_SOFT
        band = card.itemcget("band", "fill")
        appearance = (width, height, selected, band)
        if getattr(card, "drawn_appearance", None) == appearance:
            return
        card.drawn_appearance = appearance
        left, top = (1, 1) if selected else (4, 3)
        right, bottom = width - left - 4, height - top - 4
        radius = 7

        def shape(x1, y1, x2, y2):
            return (x1 + radius, y1, x2 - radius, y1, x2, y1,
                    x2, y1 + radius, x2, y2 - radius, x2, y2,
                    x2 - radius, y2, x1 + radius, y2, x1, y2,
                    x1, y2 - radius, x1, y1 + radius, x1, y1)

        card.coords("shadow", *shape(left + 2, top + 3, right + 2, bottom + 3))
        card.coords("tab", *shape(left, top, right, bottom))
        band_right = left + 12
        card.coords("band", left + 1, top + 6, left + 5, top + 1, band_right, top + 1,
                    band_right, bottom - 1, left + 5, bottom - 1, left + 1, bottom - 6)
        stripe = next((light for color, light in CARD_BANDS.values() if color == band), DEFAULT_BAND[1])
        card.delete("stripe")
        for y in range(top + 11, bottom - 5, 7):
            card.create_line(left + 3, y, band_right - 1, y - 5, fill=stripe, width=2, tags="stripe")

    @staticmethod
    def focus_card(card, focused):
        card.itemconfigure("tab", outline=ACCENT if focused else TEXT, width=2 if focused else 1)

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
