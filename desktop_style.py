from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

BACKGROUND = "#F4F2EC"
SURFACE = "#FFFEFA"
BORDER = "#DEDDD4"
TEXT = "#182844"
MUTED = "#536073"
ACCENT = "#254EBA"
ACCENT_DARK = "#1D3A92"
ACCENT_SOFT = "#EAF0FF"
FIELD = "#FFFFFF"
LEDGER = "#FAF8F2"
FONT = "Microsoft YaHei UI"


def configure_desktop(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    root.configure(background=BACKGROUND)
    style.configure(".", background=BACKGROUND, foreground=TEXT, font=(FONT, 10))
    style.configure("TFrame", background=BACKGROUND)
    style.configure("TLabel", background=BACKGROUND, foreground=TEXT)
    style.configure("Title.TLabel", font=(FONT, 20, "bold"))
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("Card.TFrame", background=SURFACE, bordercolor=BORDER, borderwidth=1, relief="solid")
    style.configure("Surface.TFrame", background=SURFACE)
    style.configure("Card.TLabel", background=SURFACE)
    style.configure("Section.TLabel", background=SURFACE, font=(FONT, 11, "bold"))
    style.configure("CardMuted.TLabel", background=SURFACE, foreground=MUTED)
    style.configure("Amount.TLabel", background=SURFACE, foreground=ACCENT, font=(FONT, 18, "bold"))
    style.configure("TButton", background=SURFACE, bordercolor=BORDER, lightcolor=SURFACE,
                    darkcolor=SURFACE, relief="flat", borderwidth=1, width=-1, padding=(10, 5))
    style.map("TButton", background=[("disabled", FIELD), ("pressed", ACCENT_SOFT), ("active", "#F1F4FB")],
              foreground=[("disabled", "#70838A")], bordercolor=[("focus", ACCENT), ("active", "#9EADDA")])
    style.configure("Primary.TButton", background=SURFACE, foreground=SURFACE, font=(FONT, 10, "bold"))
    style.map("Primary.TButton", background=[("active", SURFACE), ("disabled", SURFACE), ("!disabled", SURFACE)],
              foreground=[("disabled", "#60747B"), ("!disabled", SURFACE)])
    style.configure("Compact.TButton", padding=(7, 4))
    style.configure("Quiet.TButton", padding=(7, 4), foreground=MUTED, borderwidth=0)
    style.configure("TEntry", fieldbackground=FIELD, bordercolor="#CFD4DF", lightcolor=FIELD,
                    darkcolor=FIELD, borderwidth=1, padding=(6, 4), insertcolor=TEXT)
    style.configure("Line.TEntry", padding=(6, 2))
    style.configure("TCombobox", fieldbackground=FIELD, background=FIELD, bordercolor=BORDER,
                    lightcolor=FIELD, darkcolor=FIELD, borderwidth=1, padding=(6, 4), arrowcolor=ACCENT)
    for name in ("TEntry", "TCombobox"):
        style.map(name, bordercolor=[("focus", ACCENT)], fieldbackground=[("readonly", FIELD), ("disabled", FIELD)])
    style.configure("TCombobox", selectbackground=ACCENT_SOFT, selectforeground=TEXT)
    style.map("TCombobox", foreground=[("disabled", MUTED), ("!disabled", TEXT)],
              selectbackground=[("readonly", "focus", ACCENT_SOFT)],
              selectforeground=[("readonly", "focus", TEXT)])
    style.configure("TCheckbutton", background=BACKGROUND)
    style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, bordercolor=BORDER,
                    borderwidth=1, rowheight=30)
    style.configure("Treeview.Heading", background="#F4F2EC", foreground=TEXT,
                    bordercolor=BORDER, padding=(8, 6), font=(FONT, 10, "bold"))
    style.map("Treeview", background=[("selected", ACCENT)],
              foreground=[("selected", FIELD)])
    style.configure("Horizontal.TScrollbar", troughcolor=FIELD, background="#C5C9D4", bordercolor=SURFACE,
                    lightcolor="#C5C9D4", darkcolor="#C5C9D4", arrowsize=11)
    style.configure("Vertical.TScrollbar", troughcolor=FIELD, background="#C5C9D4", bordercolor=SURFACE,
                    lightcolor="#C5C9D4", darkcolor="#C5C9D4", arrowsize=11)
    style.configure("Brand.TLabel", background=SURFACE, font=(FONT, 11, "bold"))
    style.configure("Mark.TLabel", background=ACCENT, foreground=FIELD, font=(FONT, 12, "bold"), padding=(5, 1))
    style.configure("TSeparator", background=BORDER)
    style.configure("Ledger.TFrame", background=LEDGER)
    style.configure("LedgerMuted.TLabel", background=LEDGER, foreground=MUTED, font=(FONT, 9))
    style.configure("LedgerHeading.TLabel", background=LEDGER, font=(FONT, 12, "bold"))
    style.configure("BatchAmount.TLabel", background=LEDGER, foreground=ACCENT, font=("Bahnschrift", 22, "bold"))
    style.configure("DetailTitle.TLabel", background=SURFACE, font=(FONT, 13, "bold"))
    style.configure("Status.TLabel", background="#FFF1D6", foreground="#6C501C", padding=(5, 1), font=(FONT, 9))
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

    def rounded(fill, outline):
        def draw_box(draw, width, height):
            if fill or outline:
                draw.rounded_rectangle((1, 1, width - 2, height - 2), radius=19,
                                       fill=fill, outline=outline, width=3)

        return photo((36, 36), draw_box)

    def frame(name, default, states):
        options = [(state, rounded(*colors)) for state, colors in states]
        style.element_create(name, "image", rounded(*default), *options,
                             border=(8, 8, 8, 8), padding=1, width=18, height=18, sticky="nsew")

    frame("RoundedButton.border", (SURFACE, "#CFD4DF"), [
        ("disabled", ("#F4F3EE", BORDER)),
        ("focus", ("#F1F4FB", ACCENT)),
        ("pressed", (ACCENT_SOFT, "#9EADDA")),
        ("active", ("#F1F4FB", "#9EADDA")),
    ])
    frame("RoundedPrimary.border", (ACCENT, ACCENT), [
        ("disabled", ("#E9EBEE", "#E9EBEE")),
        ("focus", (ACCENT_DARK, "#607BDB")),
        ("pressed", (ACCENT_DARK, ACCENT_DARK)),
        ("active", (ACCENT_DARK, ACCENT_DARK)),
    ])
    frame("RoundedQuiet.border", (None, None), [
        ("disabled", (None, None)),
        ("focus", ("#F1F4FB", ACCENT)),
        ("active", ("#F1F4FB", None)),
    ])
    for button, element in (("TButton", "RoundedButton.border"),
                            ("Primary.TButton", "RoundedPrimary.border"),
                            ("Quiet.TButton", "RoundedQuiet.border")):
        style.layout(button, [(element, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]}),
        ]})])
    root.rounded_control_images = images
