from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from studio_runtime import DEFAULTS, META_PATH, MetadataProcessor, read_metadata, write_json


class MetadataPanel:
    MODES = {"Удалять метаданные": "clean", "Записывать свои теги": "rewrite", "Сохранять исходные теги": "keep"}

    def __init__(self, parent):
        self.parent = parent
        self.busy = False
        self.events = queue.Queue()
        settings = read_metadata()
        parent.columnconfigure(0, weight=1)
        card = ttk.Frame(parent, style="Card.TFrame", padding=(18, 14))
        card.grid(row=0, column=0, sticky="ew")
        card.columnconfigure(1, weight=1)
        self.mode = tk.StringVar(value=next(k for k, v in self.MODES.items() if v == settings["mode"]))
        ttk.Label(card, text="После загрузки", style="CardLabel.TLabel").grid(row=0, column=0, sticky="w")
        box = ttk.Combobox(card, values=list(self.MODES), state="readonly", textvariable=self.mode)
        box.grid(row=0, column=1, sticky="ew", pady=(0, 9))
        box.bind("<<ComboboxSelected>>", lambda _: self.refresh())
        self.fields, self.entries = {}, []
        for i, (key, label) in enumerate((("title", "Название"), ("author", "Автор"), ("comment", "Комментарий")), 1):
            ttk.Label(card, text=label, style="CardLabel.TLabel").grid(row=i, column=0, sticky="w", padx=(0, 14))
            self.fields[key] = tk.StringVar(value=settings.get(key, DEFAULTS[key]))
            entry = ttk.Entry(card, textvariable=self.fields[key])
            entry.grid(row=i, column=1, sticky="ew", pady=4)
            self.entries.append(entry)
        ttk.Label(card, text="{title} подставляет название видео.", style="CardHint.TLabel").grid(
            row=4, column=1, sticky="w")
        row = ttk.Frame(parent)
        row.grid(row=1, column=0, sticky="ew", pady=(14, 8))
        ttk.Button(row, text="Сохранить настройки", command=self.save, style="Accent.TButton").pack(side="left")
        self.process = ttk.Button(row, text="Обработать файлы…", command=self.choose, style="Ghost.TButton")
        self.process.pack(side="left", padx=8)
        self.status = tk.StringVar()
        ttk.Label(parent, textvariable=self.status, style="Status.TLabel", wraplength=650).grid(
            row=2, column=0, sticky="w")
        self.refresh()

    def refresh(self):
        mode = self.MODES[self.mode.get()]
        for entry in self.entries:
            entry.state(["!disabled"] if mode == "rewrite" else ["disabled"])
        self.process.state(["disabled"] if self.busy or mode == "keep" else ["!disabled"])

    def values(self):
        return dict(mode=self.MODES[self.mode.get()], **{k: v.get() for k, v in self.fields.items()})

    def save(self):
        try:
            write_json(META_PATH, self.values())
            self.status.set("Настройки сохранены для следующих загрузок.")
        except OSError as exc:
            messagebox.showerror("Метаданные", str(exc), parent=self.parent)

    def choose(self):
        paths = filedialog.askopenfilenames(parent=self.parent, title="Выберите видео или аудио",
                                            filetypes=(("Видео и аудио", "*.mp4 *.mov *.mkv *.webm *.mp3 *.m4a *.wav *.ogg *.flac *.opus"),
                                                       ("Все файлы", "*.*")))
        if not paths or not messagebox.askokcancel("Изменить метаданные",
                f"Записать выбранные метаданные в исходные файлы ({len(paths)})?", parent=self.parent):
            return
        self.busy = True
        self.refresh()
        self.status.set("Обработка файлов…")
        threading.Thread(target=self.worker, args=(paths, self.values()), daemon=True).start()
        self.parent.after(100, self.poll)

    def worker(self, paths, settings):
        errors = []
        for name in paths:
            try:
                MetadataProcessor(None, settings).run({"filepath": name, "title": Path(name).stem})
            except Exception as exc:
                errors.append(f"{Path(name).name}: {exc}")
        self.events.put((len(paths) - len(errors), errors))

    def poll(self):
        try:
            done, errors = self.events.get_nowait()
        except queue.Empty:
            self.parent.after(100, self.poll)
            return
        self.busy = False
        self.refresh()
        self.status.set(f"Обработано файлов: {done}. Ошибок: {len(errors)}.")
        if errors:
            messagebox.showerror("Метаданные", "\n".join(errors[:8]), parent=self.parent)
