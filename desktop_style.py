import sys
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

BACKGROUND = "#F6F3E9"
SURFACE = "#FFFEFA"
BORDER = "#CBC6B7"
TEXT = "#202322"
MUTED = "#524E45"
ACCENT = "#454D9E"
ACCENT_DARK = "#383F89"
ACCENT_SOFT = "#E4E9FC"
FIELD = "#FFFEFA"
LINE_FIELD = "#F7F6EF"
LEDGER = SURFACE
SETTINGS_SURFACE = "#F8F5EC"
SETTINGS_FIELD = "#E7E1D5"
SETTINGS_BORDER = "#625E52"
SETTINGS_FOCUS = "#F3EFE5"
TOTAL_SURFACE = "#F7E599"
FONT = "Microsoft YaHei UI"


def present_window(window):
    window.update_idletasks()
    if sys.platform == "win32":
        repaint_after_resize(window)
    window.deiconify()


def repaint_after_resize(window):
    from ctypes import POINTER, WinDLL
    from ctypes.wintypes import BOOL, HANDLE, HWND, RECT, UINT

    win = WinDLL("user32")
    win.GetAncestor.argtypes = (HWND, UINT)
    win.GetAncestor.restype = HWND
    win.RedrawWindow.argtypes = (HWND, POINTER(RECT), HANDLE, UINT)
    win.RedrawWindow.restype = BOOL
    ga_root = 2
    invalidate, no_erase, all_children = 0x0001, 0x0020, 0x0080
    size = None
    pending = None

    def repaint():
        nonlocal pending
        pending = None
        if window.winfo_viewable():
            wrapper = win.GetAncestor(window.winfo_id(), ga_root)
            if wrapper:
                win.RedrawWindow(wrapper, None, None, invalidate | no_erase | all_children)

    def schedule(event):
        nonlocal size, pending
        if event.widget is window and (event.width, event.height) != size:
            size = (event.width, event.height)
            if pending is not None:
                window.after_cancel(pending)
            pending = window.after(45, repaint)

    def cancel(event):
        if event.widget is window and pending is not None:
            window.after_cancel(pending)

    window.bind("<Configure>", schedule, add=True)
    window.bind("<Destroy>", cancel, add=True)


def fit_canvas_content(canvas, content, item):
    pending = None
    width = None
    region = None

    def update_scroll_region():
        nonlocal pending, region
        pending = None
        bounds = canvas.bbox(item)
        if bounds and bounds != region:
            canvas.configure(scrollregion=bounds)
            region = bounds

    def schedule(_event):
        nonlocal pending
        if pending is None:
            pending = canvas.after_idle(update_scroll_region)

    def resize(event):
        nonlocal width
        if event.width > 1 and event.width != width:
            width = event.width
            canvas.itemconfigure(item, width=width)
        schedule(event)

    def cancel(_event):
        if pending is not None:
            canvas.after_cancel(pending)

    canvas.bind("<Configure>", resize, add=True)
    content.bind("<Configure>", schedule, add=True)
    canvas.bind("<Destroy>", cancel, add=True)


def configure_desktop(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    root.configure(background=BACKGROUND)
    style.configure(".", background=BACKGROUND, foreground=TEXT, font=(FONT, 10))
    style.configure("TFrame", background=BACKGROUND)
    style.configure("TLabel", background=BACKGROUND, foreground=TEXT)
    style.configure("Title.TLabel", font=(FONT, 25, "bold"))
    style.configure("Muted.TLabel", foreground=MUTED)
    # Large panels use the native solid frame instead of repeated photo tiles.
    for name, fill in (("Card", SURFACE), ("SettingsCard", SETTINGS_SURFACE), ("Total", TOTAL_SURFACE)):
        style.configure(f"{name}.TFrame", background=fill, bordercolor=TEXT, lightcolor=TEXT,
                        darkcolor=TEXT, borderwidth=1, relief="solid")
    style.configure("Settings.TFrame", background=SETTINGS_SURFACE)
    style.configure("Settings.TLabel", background=SETTINGS_SURFACE, foreground=TEXT, font=(FONT, 9))
    style.configure("Settings.TCheckbutton", background=SETTINGS_SURFACE)
    style.configure("Surface.TFrame", background=SURFACE)
    style.configure("Card.TLabel", background=SURFACE)
    style.configure("Section.TLabel", background=SURFACE, font=(FONT, 11, "bold"))
    style.configure("CardMuted.TLabel", background=SURFACE, foreground=MUTED)
    style.configure("Amount.TLabel", background=SURFACE, foreground=ACCENT, font=(FONT, 18, "bold"))
    style.configure("TButton", background=SURFACE, bordercolor=BORDER, lightcolor=SURFACE,
                    darkcolor=SURFACE, relief="flat", borderwidth=1, width=-1, shiftrelief=0)
    style.map("TButton", background=[("disabled", FIELD), ("pressed", ACCENT_SOFT), ("active", "#F1F4FB")],
              foreground=[("disabled", "#70838A")], bordercolor=[("focus", ACCENT), ("active", "#9EADDA")])
    style.configure("Primary.TButton", background=SURFACE, foreground=SURFACE, font=(FONT, 10, "bold"))
    style.map("Primary.TButton", background=[("active", SURFACE), ("disabled", SURFACE), ("!disabled", SURFACE)],
              foreground=[("disabled", "#60747B"), ("!disabled", SURFACE)])
    style.configure("Quiet.TButton", padding=(7, 4), foreground=MUTED, borderwidth=0)
    style.configure("Switch.TButton", background=SETTINGS_SURFACE, foreground=MUTED, padding=(2, 4))
    style.configure("TEntry", fieldbackground=FIELD, bordercolor="#CFD4DF", lightcolor=FIELD,
                    darkcolor=FIELD, borderwidth=1, padding=(6, 4), insertcolor=TEXT)
    style.configure("Field.TEntry", padding=(8, 5))
    style.configure("Settings.TEntry", padding=(4, 5, 8, 5))
    style.configure("Line.TEntry", padding=(7, 2))
    style.configure("TCombobox", fieldbackground=FIELD, background=FIELD, bordercolor=BORDER,
                    lightcolor=FIELD, darkcolor=FIELD, borderwidth=1, padding=(6, 4), arrowcolor=ACCENT)
    for name in ("TEntry", "TCombobox"):
        style.map(name, bordercolor=[("focus", ACCENT)], fieldbackground=[("readonly", FIELD), ("disabled", FIELD)])
    style.configure("TCombobox", selectbackground=ACCENT_SOFT, selectforeground=TEXT)
    style.map("TCombobox", foreground=[("disabled", MUTED), ("!disabled", TEXT)],
              selectbackground=[("readonly", "focus", ACCENT_SOFT)],
              selectforeground=[("readonly", "focus", TEXT)])
    style.configure("Settings.TCombobox", fieldbackground=SETTINGS_FIELD, background=SETTINGS_FIELD,
                    bordercolor=SETTINGS_BORDER, lightcolor=SETTINGS_FIELD, darkcolor=SETTINGS_FIELD,
                    padding=(4, 5, 6, 5))
    style.map("Settings.TCombobox", fieldbackground=[("focus", SETTINGS_FOCUS)])
    style.configure("TCheckbutton", background=BACKGROUND)
    style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, bordercolor=BORDER,
                    borderwidth=1, rowheight=30)
    style.configure("Treeview.Heading", background="#EEEDE4", foreground=TEXT,
                    bordercolor=BORDER, padding=(8, 6), font=(FONT, 10, "bold"))
    style.map("Treeview", background=[("selected", ACCENT)],
              foreground=[("selected", FIELD)])
    style.configure("Horizontal.TScrollbar", troughcolor=FIELD, background="#C5C9D4", bordercolor=SURFACE,
                    lightcolor="#C5C9D4", darkcolor="#C5C9D4", arrowsize=11)
    style.configure("Vertical.TScrollbar", troughcolor=FIELD, background="#C5C9D4", bordercolor=SURFACE,
                    lightcolor="#C5C9D4", darkcolor="#C5C9D4", arrowsize=11)
    style.configure("Brand.TLabel", background=SURFACE, font=(FONT, 11, "bold"))
    style.configure("TSeparator", background=BORDER)
    style.configure("Ledger.TFrame", background=LEDGER)
    style.configure("LedgerMuted.TLabel", background=LEDGER, foreground=MUTED, font=(FONT, 9))
    style.configure("LedgerHeading.TLabel", background=LEDGER, font=(FONT, 12, "bold"))
    style.configure("Total.TLabel", background=TOTAL_SURFACE, foreground=TEXT, font=(FONT, 9))
    style.configure("BatchAmount.TLabel", background=TOTAL_SURFACE, foreground=TEXT, font=("Bahnschrift", 22, "bold"))
    style.configure("DetailTitle.TLabel", background=SURFACE, font=(FONT, 13, "bold"))
    style.configure("Status.TLabel", background=TOTAL_SURFACE, foreground="#594016", padding=(5, 1), font=(FONT, 9))
    style.configure("Confirmed.Status.TLabel", background="#E8EDF7", foreground="#334F7E")
    style.configure("Issued.Status.TLabel", background="#E2F1E9", foreground="#1C623E")
    style.configure("Neutral.Status.TLabel", background="#EDEEEA", foreground=MUTED)
    style.configure("TableHeading.TLabel", background=BACKGROUND, foreground=MUTED, padding=(5, 4))
    style.configure("Surface.TCheckbutton", background=SURFACE, foreground=MUTED, font=(FONT, 9))
    configure_rounded_controls(root, style)
    for prefix, background in (("Invoice", SURFACE), ("SelectedInvoice", ACCENT_SOFT)):
        style.configure(f"{prefix}.TFrame", background=background)
        style.configure(f"{prefix}.TLabel", background=background, font=("Bahnschrift", 11, "bold"))
        style.configure(f"{prefix}.TButton", background=background, lightcolor=background, darkcolor=background,
                        borderwidth=0, padding=(3, 0), anchor="w", justify="left")
        style.map(f"{prefix}.TButton", background=[("!disabled", background)],
                  foreground=[("active", ACCENT), ("!disabled", TEXT)])
        close = f"{prefix}Close.TButton"
        style.configure(close, background=background, foreground=MUTED, padding=(3, 1),
                        font=("Segoe UI", 12), anchor="center")
        style.map(close, background=[("!disabled", background)],
                  foreground=[("disabled", "#9BA2AC"), ("active", "#8C3524"), ("focus", ACCENT)])
        for button in (f"{prefix}.TButton", close):
            style.layout(button, [
                ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]}),
            ])


def configure_rounded_controls(root, style):
    images = []

    def photo(size, draw):
        width, height = size
        image = Image.new("RGBA", (width * 3, height * 3))
        draw(ImageDraw.Draw(image), width * 3, height * 3)
        picture = ImageTk.PhotoImage(image.resize(size, Image.Resampling.LANCZOS), master=root)
        images.append(picture)
        return picture

    def rounded(fill, outline, *, shadow=(0, 0), offset=(0, 0), stroke=1, radius=7, inset=None, size=(36, 36)):
        def draw_box(draw, width, height):
            dx, dy = (value * 3 for value in shadow)
            sx, sy = (value * 3 for value in offset)
            if dx or dy:
                draw.rounded_rectangle((1 + dx, 1 + dy, width - 2, height - 2),
                                       radius=radius * 3, fill=TEXT)
            if fill or outline:
                box = (1 + sx, 1 + sy, width - 2 - dx, height - 2 - dy)
                draw.rounded_rectangle(box, radius=radius * 3, fill=fill, outline=outline,
                                       width=round(stroke * 3))
                if inset:
                    inner = (box[0] + 4, box[1] + 4, box[2] - 4, box[3] - 4)
                    draw.rounded_rectangle(inner, radius=radius * 3 - 4, outline=inset, width=2)

        return photo(size, draw_box)

    def frame(name, default, states=(), *, padding=1, slice_size=11, **design):
        options = []
        for state, colors in states:
            appearance = design
            if state == "pressed" and "shadow" in design:
                appearance = {**design, "offset": design["shadow"], "shadow": (0, 0)}
            options.append((state, rounded(*colors, **appearance)))
        style.element_create(name, "image", rounded(*default, **design), *options,
                             border=(slice_size,) * 4, padding=padding, width=18, height=18, sticky="nsew")

    # Keep the hit area and layout fixed as the face and label move into the shadow.
    button_sizes = {
        "TButton": ((10, 5), (1, 2)),
        "Compact.TButton": ((7, 4), (1, 2)),
        "Primary.TButton": ((12, 5), (3, 4)),
    }
    for name, ((horizontal, vertical), (dx, dy)) in button_sizes.items():
        padding = (horizontal, vertical, horizontal, vertical)
        pressed = (horizontal + dx, vertical + dy, horizontal - dx, vertical - dy)
        style.configure(name, padding=padding)
        style.map(name, padding=[("pressed", "!disabled", pressed)])

    frame("RoundedButton.border", (SURFACE, TEXT), [
        ("disabled", ("#F4F3EE", BORDER)),
        ("pressed", (ACCENT_SOFT, ACCENT)),
        ("focus", ("#F1F0FC", ACCENT)),
        ("active", ("#EEEDF9", TEXT)),
    ], padding=(1, 1, 2, 3), shadow=(1, 2), size=(144, 36))
    frame("RoundedPrimary.border", (ACCENT, TEXT), [
        ("disabled", ("#E9E6DE", BORDER)),
        ("pressed", (ACCENT_DARK, TEXT)),
        ("focus", (ACCENT_DARK, "#908FDC")),
        ("active", (ACCENT_DARK, TEXT)),
    ], padding=(1, 1, 4, 5), shadow=(3, 4), slice_size=12, size=(144, 36))
    frame("RoundedQuiet.border", (None, None), [
        ("disabled", (None, None)),
        ("focus", ("#F1F4FB", ACCENT)),
        ("active", ("#F1F4FB", None)),
    ], size=(144, 36))
    for button, element in (("TButton", "RoundedButton.border"),
                            ("Primary.TButton", "RoundedPrimary.border"),
                            ("Quiet.TButton", "RoundedQuiet.border"),
                            ("Switch.TButton", "RoundedQuiet.border")):
        style.layout(button, [(element, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]}),
        ]})])
    def entry_layout(border, icon=None):
        children = [("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})]
        if icon:
            children.insert(0, (icon, {"side": "left", "sticky": "w"}))
        return [(border, {"sticky": "nsew", "children": children})]

    for name, fill, outline, stroke, radius in (
        ("Field", FIELD, "#41413B", 1.5, 8),
        ("Settings", SETTINGS_FIELD, SETTINGS_BORDER, 1, 8),
        ("Line", LINE_FIELD, "#A5A398", 1, 5),
    ):
        element = f"{name}Entry.border"
        focused_fill = SETTINGS_FOCUS if name == "Settings" else "#F7F6FF"
        frame(element, (fill, outline), [
            ("disabled", (fill, BORDER)),
            ("focus", (focused_fill, ACCENT)),
        ], padding=(2, 2, 2, 2), stroke=stroke, radius=radius,
              inset="#F6F2E8" if name == "Settings" else None, size=(240, 36))
        style.layout(f"{name}.TEntry", entry_layout(element))
        style.configure(f"{name}.TEntry", fieldbackground=fill)
        style.map(f"{name}.TEntry", fieldbackground=[("focus", focused_fill), ("!focus", fill)])

    def field_icon(kind):
        def draw_icon(draw, _width, _height):
            draw.rounded_rectangle((8, 3, 60, 53), radius=12, fill="#F7F3E8", outline="#AAA18D", width=2)
            if kind == "Folder":
                draw.polygon(((20, 22), (29, 22), (34, 18), (47, 18), (47, 38), (20, 38)),
                             fill="#EFE5CC", outline=MUTED, width=2)
                draw.line((20, 25, 47, 25), fill=MUTED, width=2)
            elif kind == "Unit":
                draw.rectangle((24, 14, 45, 41), outline=MUTED, width=2)
                for x in (29, 38):
                    for y in (20, 28):
                        draw.rectangle((x, y, x + 3, y + 3), fill=MUTED)
                draw.line((34, 41, 34, 34), fill=MUTED, width=3)
            else:
                draw.line(((27, 17), (34, 25), (41, 17)), fill=MUTED, width=3)
                draw.line((34, 25, 34, 40), fill=MUTED, width=3)
                for y in (28, 33):
                    draw.line((26, y, 42, y), fill=MUTED, width=2)
        return photo((22, 19), draw_icon)

    for kind in ("Folder", "Unit", "Fund"):
        style.element_create(f"Settings{kind}.icon", "image", field_icon(kind))
    for kind in ("Folder", "Unit"):
        style.layout(f"{kind}.Settings.TEntry", entry_layout("SettingsEntry.border", f"Settings{kind}.icon"))

    def draw_arrow(draw, width, height):
        x, y = width // 2, height // 2 - 3
        draw.line(((x - 7, y), (x, y + 6), (x + 7, y)), fill=MUTED, width=3, joint="curve")

    style.element_create("SettingsCombo.downarrow", "image", photo((19, 17), draw_arrow))
    style.layout("Settings.TCombobox", [("SettingsEntry.border", {"sticky": "nsew", "children": [
        ("SettingsCombo.downarrow", {"side": "right", "sticky": "e"}),
        ("SettingsFund.icon", {"side": "left", "sticky": "w"}),
        ("Combobox.padding", {"sticky": "nsew", "children": [("Combobox.textarea", {"sticky": "nsew"})]}),
    ]})])

    def switch_art(enabled):
        def draw_switch(draw, width, height):
            draw.rounded_rectangle((2, 3, width - 3, height - 3), radius=14, outline=TEXT,
                                   width=3, fill="#C3CEFF" if enabled else "#E9E6DD")
            left = width - 37 if enabled else 10
            draw.rounded_rectangle((left, 11, left + 27, height - 12), radius=7,
                                   fill=SURFACE, outline=TEXT, width=2)
        return photo((29, 17), draw_switch)

    root.switch_images = {enabled: switch_art(enabled) for enabled in (False, True)}
    root.rounded_control_images = images
