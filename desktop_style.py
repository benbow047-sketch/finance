from tkinter import ttk


BACKGROUND = "#EEF3F5"
SURFACE = "#FFFFFF"
BORDER = "#D6E1E5"
TEXT = "#19323B"
MUTED = "#506872"
TEAL = "#12645D"
TEAL_DARK = "#0C514B"
TEAL_SOFT = "#DEEFEC"
FIELD = "#F7FAFB"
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
    style.configure("Amount.TLabel", background=SURFACE, foreground=TEAL, font=(FONT, 18, "bold"))
    style.configure("TButton", background=SURFACE, bordercolor=BORDER, lightcolor=SURFACE,
                    darkcolor=SURFACE, relief="flat", borderwidth=1, padding=(10, 5))
    style.map("TButton", background=[("disabled", FIELD), ("pressed", TEAL_SOFT), ("active", "#EDF6F5")],
              foreground=[("disabled", "#70838A")], bordercolor=[("focus", TEAL), ("active", "#A9C7C5")])
    style.configure("Primary.TButton", background=TEAL, foreground=SURFACE,
                    lightcolor=TEAL, darkcolor=TEAL, bordercolor=TEAL, font=(FONT, 10, "bold"))
    style.map("Primary.TButton", background=[("disabled", "#E4ECEE"), ("pressed", TEAL_DARK), ("active", TEAL_DARK)],
              foreground=[("disabled", "#60747B"), ("!disabled", SURFACE)])
    style.configure("Compact.TButton", padding=(7, 4))
    style.configure("Quiet.TButton", padding=(7, 4), foreground=MUTED)
    style.configure("TEntry", fieldbackground=FIELD, bordercolor=BORDER, lightcolor=FIELD,
                    darkcolor=FIELD, borderwidth=1, padding=(6, 4), insertcolor=TEXT)
    style.configure("Line.TEntry", padding=(6, 2))
    style.configure("TCombobox", fieldbackground=FIELD, background=FIELD, bordercolor=BORDER,
                    lightcolor=FIELD, darkcolor=FIELD, borderwidth=1, padding=(6, 4), arrowcolor=TEAL)
    for name in ("TEntry", "TCombobox"):
        style.map(name, bordercolor=[("focus", TEAL)], fieldbackground=[("readonly", FIELD), ("disabled", FIELD)])
    style.configure("TCheckbutton", background=BACKGROUND)
    style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, bordercolor=BORDER,
                    borderwidth=1, rowheight=30)
    style.configure("Treeview.Heading", background="#E8F1F2", foreground=TEXT,
                    bordercolor=BORDER, padding=(8, 6), font=(FONT, 10, "bold"))
    style.map("Treeview", background=[("selected", "#CDE7E3")],
              foreground=[("selected", "#133D39")])
    style.configure("Horizontal.TScrollbar", troughcolor=FIELD, background="#B9CDD1", bordercolor=SURFACE,
                    lightcolor="#B9CDD1", darkcolor="#B9CDD1", arrowsize=11)
    style.configure("Vertical.TScrollbar", troughcolor=FIELD, background="#B9CDD1", bordercolor=SURFACE,
                    lightcolor="#B9CDD1", darkcolor="#B9CDD1", arrowsize=11)
    style.configure("InvoiceTab.TButton", background="#F3F7F8", padding=(6, 4), foreground=TEXT)
    style.configure("InvoiceSelected.TButton", background=TEAL_SOFT, bordercolor="#83B9B1",
                    padding=(6, 4), foreground=TEAL_DARK, font=(FONT, 10, "bold"))
    style.map("InvoiceSelected.TButton", background=[("active", "#CDE7E3"), ("!disabled", TEAL_SOFT)])
    style.configure("InvoiceClose.TButton", padding=(3, 4), foreground=MUTED)
    style.map("InvoiceClose.TButton", background=[("active", "#FCEAE8")],
              foreground=[("active", "#962C27"), ("disabled", "#70838A")])
