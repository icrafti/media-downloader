import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from conversion import Cancelled, FORMATS, QUALITIES, SIZES, convert


class Converter:
    def __init__(self, parent, settings, default_dir, save):
        self.parent = parent
        self.settings = settings
        self.save = save
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        self.rows = {}
        self.active_id = None
        self.total = self.finished = 0
        self.kind = tk.StringVar(value=settings.get("convert_kind", "Видео"))
        if self.kind.get() not in FORMATS:
            self.kind.set("Видео")
        self.fmt = tk.StringVar()
        self.quality = tk.StringVar(value=settings.get("convert_quality", QUALITIES[1]))
        self.size = tk.StringVar(value=settings.get("convert_size", "Исходный"))
        if self.quality.get() not in QUALITIES:
            self.quality.set(QUALITIES[1])
        if self.size.get() not in SIZES:
            self.size.set("Исходный")
        self.folder = tk.StringVar(value=settings.get("convert_dir") or str(Path(default_dir) / "MediaDownloader"))
        self.count = tk.StringVar()
        self.summary = tk.StringVar(value="Готов к работе")
        self.hint = tk.StringVar()
        self.detail = tk.StringVar()
        self.percent = tk.DoubleVar()
        self._layout()
        self._configure_options()
        self._controls()
        parent.after(90, self._poll)

    def _layout(self):
        page = self.parent
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        tools = ttk.Frame(page)
        tools.grid(row=0, column=0, sticky="ew", pady=(1, 8))
        ttk.Label(tools, text="Очередь файлов", style="Title.TLabel").pack(side="left")
        ttk.Label(tools, textvariable=self.count, style="Count.TLabel").pack(side="left", padx=9)
        self.add = ttk.Button(tools, text="+  Добавить файлы", style="Ghost.TButton", command=self.pick)
        self.add.pack(side="right")
        self.remove = ttk.Button(tools, text="Убрать", command=self.remove_selected)
        self.remove.pack(side="right", padx=7)
        box = ttk.Frame(page, style="Card.TFrame", padding=1)
        box.grid(row=1, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(box, columns=("name", "type", "state"), show="headings",
                                 selectmode="extended", height=5)
        for key, title, width, stretch in (("name", "Имя файла", 290, True), ("type", "Источник", 90, False),
                                            ("state", "Состояние", 155, False)):
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=width, minwidth=60, anchor="w", stretch=stretch)
        self.tree.tag_configure("done", foreground="#087755")
        self.tree.tag_configure("error", foreground="#AB3545")
        self.tree.tag_configure("working", foreground="#284CC3")
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self._show_details())
        self.tree.bind("<Delete>", lambda _: self.remove_selected())
        self.tree.bind("<Double-1>", self._open_result)
        self.empty = ttk.Frame(self.tree, style="Card.TFrame", cursor="hand2")
        symbol = tk.Label(self.empty, text="\ue8a5", font=("Segoe MDL2 Assets", 23),
                          bg="#FFFFFF", fg="#708CBF")
        symbol.pack(pady=(0, 7))
        guide = ttk.Label(self.empty, text="Выберите файлы для конвертации", style="Empty.TLabel")
        guide.pack()
        for widget in (self.empty, symbol, guide):
            widget.bind("<Button-1>", lambda _: self.pick())
        ttk.Label(page, textvariable=self.detail, style="Hint.TLabel", anchor="w",
                  wraplength=660).grid(row=2, column=0, sticky="ew", pady=(3, 5))

        card = ttk.Frame(page, style="Card.TFrame", padding=(15, 11))
        card.grid(row=3, column=0, sticky="ew")
        self.combos = []
        for i, (title, var, values, width) in enumerate((
                ("Результат", self.kind, list(FORMATS), 13), ("Формат", self.fmt, (), 7),
                ("Качество", self.quality, QUALITIES, 13), ("Длинная сторона", self.size, list(SIZES), 12))):
            card.columnconfigure(i, weight=1)
            ttk.Label(card, text=title, style="CardLabel.TLabel").grid(row=0, column=i, sticky="w")
            combo = ttk.Combobox(card, values=values, textvariable=var, state="readonly", width=width)
            combo.grid(row=1, column=i, sticky="ew", padx=(0, 7 if i < 3 else 0), pady=(3, 2))
            self.combos.append(combo)
        self.combos[0].bind("<<ComboboxSelected>>", lambda _: self._configure_options())
        self.combos[1].bind("<<ComboboxSelected>>", lambda _: self._format_changed())
        ttk.Label(card, textvariable=self.hint, style="CardHint.TLabel").grid(
            row=2, column=0, columnspan=4, sticky="w", pady=(0, 7))
        ttk.Label(card, text="Папка результата", style="CardLabel.TLabel").grid(row=3, column=0, sticky="w")
        line = ttk.Frame(card, style="Card.TFrame")
        line.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(3, 0))
        self.folder_entry = ttk.Entry(line, textvariable=self.folder)
        self.folder_entry.pack(side="left", fill="x", expand=True, ipady=3)
        self.browse = ttk.Button(line, text="Обзор…", style="Ghost.TButton", command=self.pick_folder)
        self.browse.pack(side="left", padx=(7, 0))
        self.open_btn = ttk.Button(line, text="Открыть", command=self.open_folder)
        self.open_btn.pack(side="left", padx=(7, 0))
        footer = ttk.Frame(page)
        footer.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        self.run_btn = ttk.Button(footer, text="Конвертировать", command=self.start, style="Accent.TButton")
        self.run_btn.pack(side="right")
        self.stop_btn = ttk.Button(footer, text="Остановить", command=self.stop)
        self.stop_btn.pack(side="right", padx=7)
        ttk.Label(footer, textvariable=self.summary, style="Status.TLabel").pack(anchor="w")
        ttk.Progressbar(footer, maximum=100, variable=self.percent, style="Accent.Horizontal.TProgressbar").pack(
            fill="x", expand=True, pady=(5, 0), padx=(0, 12))

    def _configure_options(self):
        kind = self.kind.get()
        formats = FORMATS[kind]
        self.combos[1].configure(values=formats)
        saved = self.settings.get(f"convert_format_{kind}")
        self.fmt.set(saved if saved in formats else formats[0])
        self._format_changed()

    def _format_changed(self):
        kind = self.kind.get()
        self.settings[f"convert_format_{kind}"] = self.fmt.get()
        self.hint.set({"Видео": "Первая видеодорожка и первая звуковая дорожка, если она есть.",
                       "Аудио": "Можно извлечь звуковую дорожку из видео.",
                       "Изображение": "Для анимаций и многостраничных изображений сохраняется первый кадр."}[kind])
        self._controls()

    def _controls(self):
        self.count.set(str(len(self.rows)))
        for widget in (self.add, self.folder_entry, self.browse):
            widget.state(["disabled"] if self.busy else ["!disabled"])
        self.remove.state(["!disabled"] if self.tree.selection() and not self.busy else ["disabled"])
        ready = any(row["state"] != "done" for row in self.rows.values())
        self.run_btn.state(["!disabled"] if ready and not self.busy else ["disabled"])
        self.stop_btn.state(["!disabled"] if self.busy and not self.cancel.is_set() else ["disabled"])
        for index, combo in enumerate(self.combos):
            fixed = (index == 2 and self.fmt.get() in ("PNG", "BMP", "TIFF", "WAV", "FLAC")
                     or index == 3 and self.kind.get() == "Аудио")
            combo.configure(state="disabled" if self.busy or fixed else "readonly")
        if self.rows:
            self.empty.place_forget()
        else:
            self.empty.place(relx=0.5, rely=0.6, anchor="center")

    def pick(self):
        if self.busy:
            return
        masks = {"Видео": "*.mp4 *.mkv *.webm *.mov *.avi *.m4v *.mts *.m2ts *.ts *.wmv *.flv *.mpg *.mpeg",
                 "Аудио": "*.mp3 *.m4a *.aac *.wav *.flac *.ogg *.opus *.aiff *.wma *.mp4 *.mkv *.webm *.mov *.avi",
                 "Изображение": "*.jpg *.jpeg *.jfif *.png *.webp *.bmp *.tif *.tiff *.gif *.avif *.ico"}
        paths = filedialog.askopenfilenames(parent=self.parent, title="Добавить файлы",
                                            filetypes=(("Медиафайлы", masks[self.kind.get()]), ("Все файлы", "*.*")))
        self.add_paths(paths)

    def add_paths(self, paths):
        existing = {row["path"] for row in self.rows.values() if row["state"] != "done"}
        for path in map(Path, paths):
            if path in existing:
                continue
            existing.add(path)
            iid = self.tree.insert("", "end", values=(path.name, path.suffix[1:].upper(), "В очереди"))
            self.rows[iid] = {"path": path, "state": "pending", "detail": str(path), "output": None}
        self._controls()

    def remove_selected(self):
        if not self.busy:
            for iid in self.tree.selection():
                self.tree.delete(iid)
                self.rows.pop(iid)
            self._show_details()

    def pick_folder(self):
        current = Path(self.folder.get()).expanduser()
        folder = filedialog.askdirectory(parent=self.parent, title="Папка результата",
                                         initialdir=str(current) if current.is_dir() else None)
        if folder:
            self.folder.set(os.path.normpath(folder))

    def open_folder(self):
        folder = Path(self.folder.get().strip()).expanduser()
        if self.folder.get().strip() and folder.is_dir():
            try:
                os.startfile(folder)
            except OSError as exc:
                messagebox.showerror("Папка результата", str(exc), parent=self.parent)
        else:
            self.summary.set("Папка появится после конвертации.")

    def _open_result(self, event):
        iid = self.tree.identify_row(event.y)
        row = self.rows.get(iid)
        if row and row["state"] in ("done", "error"):
            messagebox.showinfo("Результат конвертации", row["detail"], parent=self.parent)

    def _show_details(self):
        selected = self.tree.selection()
        detail = self.rows[selected[0]]["detail"] if selected else ""
        self.detail.set(detail.replace("\n", " ")[:125])
        self._controls()

    def start(self):
        if self.busy:
            return
        tasks = [(iid, row["path"]) for iid, row in self.rows.items() if row["state"] != "done"]
        if not tasks:
            return
        if not self.folder.get().strip():
            messagebox.showwarning("Папка результата", "Выберите папку для сохранения файлов.", parent=self.parent)
            return
        folder = Path(self.folder.get().strip()).expanduser()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("Папка результата", str(exc), parent=self.parent)
            return
        params = self.kind.get(), self.fmt.get(), self.quality.get(), self.size.get()
        self.settings.update(convert_kind=params[0], convert_quality=params[2],
                             convert_size=params[3], convert_dir=str(folder))
        self.save(self.settings)
        for iid, path in tasks:
            self._state(iid, "pending", "В очереди", str(path))
        self.busy = True
        self.cancel.clear()
        self.finished = 0
        self.total = len(tasks)
        self.percent.set(0)
        self.summary.set("Подготовка файлов…")
        self._controls()
        threading.Thread(target=self._worker, args=(tasks, folder, params), daemon=True).start()

    def stop(self):
        self.cancel.set()
        self.summary.set("Останавливаем конвертацию…")
        self._controls()

    def _worker(self, tasks, folder, params):
        try:
            for iid, path in tasks:
                if self.cancel.is_set():
                    break
                self.events.put(("begin", iid, None))
                try:
                    output = convert(path, folder, *params, self.cancel,
                                     lambda pct, key=iid: self.events.put(("progress", key, pct)))
                except Cancelled:
                    self.events.put(("stopped", iid, None))
                    break
                except Exception as exc:
                    self.events.put(("error", iid, str(exc)))
                else:
                    self.events.put(("done", iid, output))
        finally:
            self.events.put(("end", None, None))

    def _state(self, iid, state, text, detail):
        self.rows[iid].update(state=state, detail=detail)
        self.tree.set(iid, "state", text)
        self.tree.item(iid, tags=(state,))

    def _poll(self):
        while True:
            try:
                event, iid, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "begin":
                self.active_id = iid
                self.tree.see(iid)
                self._state(iid, "working", "Обработка…", str(self.rows[iid]["path"]))
                self.summary.set(f"Обработка файла {self.finished + 1} из {self.total}")
            elif event == "progress":
                self.tree.set(iid, "state", f"Обработка · {value:.0f}%")
                self.percent.set((100 * self.finished + value) / self.total)
            elif event in ("error", "done"):
                self.finished += 1
                self.percent.set(100 * self.finished / self.total)
                self.rows[iid]["output"] = value if event == "done" else None
                self._state(iid, event, "Готово" if event == "done" else "Ошибка", str(value))
            elif event == "stopped":
                self._state(iid, "pending", "Остановлено", str(self.rows[iid]["path"]))
            elif event == "end":
                self.busy = False
                self.active_id = None
                errors = sum(r["state"] == "error" for r in self.rows.values())
                summary = "Остановлено" if self.cancel.is_set() else "Завершено"
                self.summary.set(f"{summary} · готово {self.finished - errors} из {self.total}"
                                 + (f" · ошибок {errors}" if errors else ""))
                if errors:
                    first = next(k for k, r in self.rows.items() if r["state"] == "error")
                    self.tree.selection_set(first)
                self._show_details()
        self.parent.after(90, self._poll)
