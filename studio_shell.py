"""Navigation and visual styles shared by all desktop tools."""
import tkinter as tk
from tkinter import ttk

BG, RAIL, INK, MUTED = "#F2F4F8", "#172238", "#172238", "#53637A"
WHITE, ACCENT, LINE = "#FFFFFF", "#3155BE", "#D5DCE7"
PAGES = (
    ("Конвертер", "\ue8ab", "Преобразование локальных видео, аудио и изображений."),
    ("Загрузки", "\ue896", "Скачивание видео и аудио по ссылке."),
    ("Торренты", "\ue968", "Загрузка по magnet-ссылке или из файла .torrent."),
    ("Метаданные", "\ue8ec", "Настройка тегов для загрузок и файлов на диске."),
)


def styles(root):
    s = ttk.Style(root)
    s.configure("TButton", background=BG, foreground=INK, padding=(10, 6), borderwidth=0)
    s.map("TButton", background=[("active", "#E1E7F1")], foreground=[("disabled", "#8390A3")])
    s.configure("Card.TFrame", background=WHITE)
    s.configure("Title.TLabel", foreground=INK, font=("Segoe UI", 13, "bold"))
    s.configure("CardLabel.TLabel", background=WHITE, foreground=MUTED, font=("Segoe UI", 9, "bold"))
    s.configure("CardHint.TLabel", background=WHITE, foreground=MUTED, font=("Segoe UI", 9))
    s.configure("Count.TLabel", foreground=ACCENT, font=("Segoe UI", 10, "bold"))
    s.configure("Empty.TLabel", background=WHITE, foreground=MUTED, font=("Segoe UI", 11))
    s.configure("Hint.TLabel", foreground=MUTED, font=("Segoe UI", 9))
    s.configure("TEntry", fieldbackground=WHITE, foreground=INK, bordercolor=LINE,
                lightcolor=LINE, darkcolor=LINE, padding=4)
    s.configure("TCombobox", fieldbackground="#EAF0F8", padding=(7, 5))
    s.map("TCombobox", fieldbackground=[("disabled", "#F2F3F6"), ("readonly", "#EAF0F8")],
          foreground=[("disabled", "#808B98"), ("readonly", INK)])
    s.configure("Treeview", background=WHITE, fieldbackground=WHITE, foreground=INK,
                rowheight=32, borderwidth=0, font=("Segoe UI", 10))
    s.configure("Treeview.Heading", background="#E5EBF3", foreground=MUTED,
                relief="flat", padding=(6, 5), font=("Segoe UI", 9, "bold"))
    s.map("Treeview", background=[("selected", "#DCE7FD")], foreground=[("selected", INK)])
    s.configure("Accent.TButton", background=ACCENT, foreground=WHITE)
    s.map("Accent.TButton", background=[("disabled", "#DCE2EF"), ("pressed", "#274497"), ("active", "#3B62D3")],
          foreground=[("disabled", "#64738B"), ("!disabled", WHITE)])
    s.map("Seg.TButton", background=[("active", "#3B62D3")], foreground=[("!disabled", WHITE)])
    s.configure("Studio.TNotebook", background=BG, borderwidth=0, bordercolor=BG,
                lightcolor=BG, darkcolor=BG, relief="flat")
    s.layout("Studio.TNotebook.Tab", [])


class Shell:
    def __init__(self, root):
        styles(root)
        rail = tk.Frame(root, bg=RAIL, width=190)
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)
        brand = tk.Frame(rail, bg=RAIL)
        brand.pack(fill="x", padx=13, pady=(23, 24))
        mark = tk.Canvas(brand, width=33, height=33, bg=RAIL, highlightthickness=0)
        mark.pack(side="left")
        mark.create_polygon(2, 4, 17, 4, 30, 17, 17, 29, 2, 29, 15, 17, fill="#94ACFF", outline="")
        mark.create_polygon(4, 10, 12, 17, 4, 24, fill="white", outline="")
        tk.Label(brand, text="Media Studio", bg=RAIL, fg=WHITE, font=("Segoe UI", 12, "bold")).pack(side="left", padx=5)
        self.buttons = []
        for i, (name, glyph, _) in enumerate(PAGES):
            item = tk.Frame(rail, bg=RAIL, takefocus=True, cursor="hand2", highlightthickness=1,
                            highlightcolor="#94ACFF", highlightbackground=RAIL)
            item.pack(fill="x", padx=8, pady=2)
            icon = tk.Label(item, text=glyph, bg=RAIL, fg="#ACB9D2", font=("Segoe MDL2 Assets", 13))
            label = tk.Label(item, text=name, bg=RAIL, fg="#DBE2F2", font=("Segoe UI", 10), anchor="w")
            icon.pack(side="left", padx=(10, 8), pady=8)
            label.pack(side="left")
            for widget in (item, icon, label):
                widget.bind("<Button-1>", lambda _, index=i: self.show(index))
            item.bind("<Return>", lambda _, index=i: self.show(index))
            item.bind("<space>", lambda _, index=i: self.show(index))
            self.buttons.append((item, icon, label))
        body = ttk.Frame(root, padding=(20, 15, 20, 13))
        body.pack(side="left", fill="both", expand=True)
        self.title = tk.StringVar()
        self.subtitle = tk.StringVar()
        ttk.Label(body, textvariable=self.title, font=("Segoe UI", 24, "bold"), foreground=INK).pack(anchor="w")
        ttk.Label(body, textvariable=self.subtitle, foreground=MUTED).pack(anchor="w", pady=(1, 13))
        self.notebook = ttk.Notebook(body, style="Studio.TNotebook", takefocus=False)
        self.notebook.pack(fill="both", expand=True)
        self.notebook.bind("<<NotebookTabChanged>>", self.sync)

    def show(self, index):
        if index < len(self.notebook.tabs()):
            self.notebook.select(index)
            self.sync()

    def sync(self, event=None):
        if not self.notebook.select():
            return
        selected = self.notebook.index("current")
        name, _, hint = PAGES[selected]
        self.title.set(name)
        self.subtitle.set(hint)
        for i, (item, icon, label) in enumerate(self.buttons):
            bg = "#31466F" if i == selected else RAIL
            item.configure(bg=bg, highlightbackground=bg)
            icon.configure(bg=bg, fg="#ECF1FF" if i == selected else "#ADBDD8")
            label.configure(bg=bg, fg=WHITE if i == selected else "#D2DBEA")
