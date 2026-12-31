# -*- coding: utf-8 -*-
"""
Bild-Video-Katalog
==================
Katalogisiert Bild- und Videodateien in untergeordneten Verzeichnissen –
bevorzugt solchen, deren Namen mit einer Jahreszahl beginnen
(z. B. "2023_Sommerfest", "1999-Urlaub") – in einer SQLite-Datenbank und
erlaubt die Suche nach Jahrgang und Titel.

- Katalogisiert wird entweder ein übergeordnetes Verzeichnis (Dialog; dessen
  Unterordner der ersten Ebene) oder ein ganzes Laufwerk (Auswahlfeld
  "Laufwerk"; dort wird der gesamte Laufwerksbaum nach Jahresordnern
  durchsucht, Systemordner wie Windows / Programme werden übersprungen).
- Ordner der ersten Ebene werden immer erfasst: Beginnt der Name mit vier
  Ziffern, sind das der Jahrgang und der Titel = Text dahinter. Sonst bleibt
  der Jahrgang leer und der ganze Ordnername wird zum Titel.
- Titel: Bindestriche, Unterstriche und Leerzeichen werden für die Anzeige
  durch einfache Leerzeichen ersetzt ("2023-Sommer_Fest" -> "Sommer Fest"),
  Groß-/Kleinschreibung bleibt. Bei der Titelsuche werden diese Zeichen
  zusätzlich ignoriert.
- Die Ordnerliste lässt sich durch Klick auf die Spaltenköpfe "Jahr" bzw.
  "Titel" auf- und absteigend sortieren (Jahr numerisch, Titel alphabetisch).
- Markierte Ordner lassen sich über "Auswahl aus Katalog entfernen" einzeln
  aus der Datenbank löschen (nach Rückfrage).
- "Stop" bricht einen laufenden Katalogisierungsvorgang ab; bereits erfasste
  Ordner bleiben im Katalog erhalten.
- "Datenbank löschen" entfernt nach Rückfrage die komplette Datenbank.
- Fenstergröße und -position werden beim Beenden gespeichert und beim
  nächsten Start wiederhergestellt.
- Datenbank und Einstellungen: %LOCALAPPDATA%\\BildVideoKatalog\\
  (bzw. ~/.local/share/BildVideoKatalog/); ein vorhandener alter Ordner
  "Bildkatalog" wird beim ersten Start automatisch umbenannt.

Voraussetzung: Python 3.9+ (nur Standardbibliothek, kein pip nötig).
Start:  python bildkatalog.py
"""

import json
import os
import queue
import re
import sqlite3
import sys
import threading
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# --------------------------------------------------------------------------
# Konstanten / Hilfsfunktionen
# --------------------------------------------------------------------------

# Endung -> Typ
MEDIA_EXTENSIONS = {}
for _ext in (".jpg", ".jpeg", ".jfif", ".png", ".gif", ".bmp",
             ".tif", ".tiff", ".webp", ".heic", ".heif", ".avif"):
    MEDIA_EXTENSIONS[_ext] = "image"
for _ext in (".mp4", ".m4v", ".mov", ".avi", ".mkv", ".wmv", ".mpg", ".mpeg",
             ".webm", ".flv", ".3gp", ".mts", ".m2ts", ".ts", ".ogv", ".vob"):
    MEDIA_EXTENSIONS[_ext] = "video"

KIND_LABEL = {"image": "Bild", "video": "Video"}

APP_DIR_NAME = "BildVideoKatalog"
OLD_APP_DIR_NAME = "Bildkatalog"

# Ordner, die bei der Laufwerkssuche nicht betreten werden
SYSTEM_DIRS = {
    "$recycle.bin", "system volume information", "windows",
    "program files", "program files (x86)", "programdata", "perflogs",
    "recovery", "documents and settings", "$windows.~bt", "$windows.~ws",
    "msocache", "config.msi", "intel", "amd", "nvidia",
}

YEAR_RE = re.compile(r"^(\d{4})(.*)$", re.DOTALL)
NORM_RE = re.compile(r"[\s\-_]+")


def clean_title(text: str) -> str:
    """Titel für die Anzeige aufbereiten: - _ und Leerraum -> einzelne Leerzeichen."""
    return NORM_RE.sub(" ", text or "").strip()


def normalize(text: str) -> str:
    """Titel für die Suche normalisieren: Kleinschreibung, ohne - _ und Leerzeichen."""
    return NORM_RE.sub("", (text or "").casefold())


def year_sort_key(year: str) -> int:
    """Jahr als Zahl für die Sortierung; leerer Jahrgang (Ordner ohne Jahr) -> 0."""
    try:
        return int(str(year).strip())
    except (TypeError, ValueError):
        return 0


def list_drives() -> list[str]:
    """Verfügbare Laufwerke ermitteln (Windows: C:\\, D:\\ ...)."""
    drives: list[str] = []
    if os.name == "nt":
        try:
            import ctypes
            bitmask = ctypes.windll.kernel32.GetLogicalDrives()
            for i in range(26):
                if bitmask & (1 << i):
                    drives.append(f"{chr(65 + i)}:\\")
        except Exception:  # noqa: BLE001
            for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
                if os.path.exists(f"{letter}:\\"):
                    drives.append(f"{letter}:\\")
    else:
        drives.append("/")
    return drives


def get_data_dir() -> Path:
    """Datenordner ermitteln; alten Ordner 'Bildkatalog' einmalig umbenennen."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    folder = Path(base) / APP_DIR_NAME
    old = Path(base) / OLD_APP_DIR_NAME
    if old.is_dir() and not folder.exists():
        try:
            old.rename(folder)
        except OSError:
            pass
    folder.mkdir(parents=True, exist_ok=True)
    return folder


DATA_DIR = get_data_dir()
DB_PATH = DATA_DIR / "katalog.db"
SETTINGS_PATH = DATA_DIR / "settings.json"


def load_settings() -> dict:
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data: dict) -> None:
    try:
        tmp = Path(str(SETTINGS_PATH) + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_PATH)
    except OSError:
        pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    root       TEXT    NOT NULL,
    year       TEXT    NOT NULL,
    title      TEXT    NOT NULL,
    title_norm TEXT    NOT NULL,
    path       TEXT    NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS media (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
    name      TEXT    NOT NULL,
    path      TEXT    NOT NULL,
    kind      TEXT    NOT NULL DEFAULT 'image',
    size      INTEGER NOT NULL DEFAULT 0,
    mtime     REAL    NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_media_folder ON media(folder_id);
CREATE INDEX IF NOT EXISTS idx_folders_year ON folders(year);
"""


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(str(DB_PATH), timeout=30)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init_db() -> None:
    con = connect()
    try:
        tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        # Migration: alte Tabelle "images" (nur Bilder) -> "media" (Bild/Video)
        if "images" in tables and "media" not in tables:
            con.execute("ALTER TABLE images RENAME TO media")
            cols = {r[1] for r in con.execute("PRAGMA table_info(media)")}
            if "kind" not in cols:
                con.execute(
                    "ALTER TABLE media ADD COLUMN kind TEXT NOT NULL DEFAULT 'image'")
            con.execute("DROP INDEX IF EXISTS idx_images_folder")
        con.executescript(SCHEMA)
        con.commit()
    finally:
        con.close()


def open_path(path: str) -> None:
    """Ordner/Datei mit dem Standardprogramm öffnen (Windows: Explorer)."""
    if hasattr(os, "startfile"):
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        os.system(f'open "{path}"')
    else:
        os.system(f'xdg-open "{path}"')


def format_size(size: int) -> str:
    if size >= 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024 * 1024):.2f} GB"
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size} B"


# --------------------------------------------------------------------------
# Scanner (läuft im Hintergrund-Thread)
# --------------------------------------------------------------------------

def split_folder_name(name: str) -> tuple[str, str]:
    """Ordnername zerlegen: (Jahr, Titel). Kein Jahr -> ("", ganzer Name)."""
    m = YEAR_RE.match(name)
    if m:
        return m.group(1), clean_title(m.group(2))
    return "", clean_title(name)


def find_year_folders(root: str, recursive: bool, progress: "queue.Queue",
                      cancel: threading.Event):
    """Zu katalogisierende Ordner ermitteln.

    recursive=False: alle direkten Unterordner von `root` (mit oder ohne
                     Jahreszahl am Namensanfang).
    recursive=True : gesamter Baum unter `root`; erfasst werden Ordner, die
                     mit vier Ziffern beginnen. Ordner ohne Jahreszahl werden
                     nur durchsucht, nicht selbst aufgenommen. In gefundene
                     Jahresordner wird nicht weiter abgestiegen.

    Rückgabe: Liste von (path, year, title)
    """
    candidates: list[tuple[str, str, str]] = []

    if not recursive:
        entries = []
        with os.scandir(root) as it:
            for entry in it:
                try:
                    if entry.is_dir():
                        entries.append(entry)
                except OSError:
                    continue
        entries.sort(key=lambda e: e.name)
        for entry in entries:
            if cancel.is_set():
                break
            year, title = split_folder_name(entry.name)
            candidates.append((entry.path, year, title))
        return candidates

    # Rekursive Suche (Laufwerk)
    def onerror(_exc) -> None:  # keine Berechtigung o. Ä. -> überspringen
        return None

    for dirpath, dirnames, _filenames in os.walk(root, topdown=True,
                                                 onerror=onerror,
                                                 followlinks=False):
        if cancel.is_set():
            break
        dirnames.sort()
        progress.put(("progress", dirpath))
        keep = []
        for d in dirnames:
            low = d.lower()
            if low in SYSTEM_DIRS or low.startswith("."):
                continue
            m = YEAR_RE.match(d)
            if m:
                candidates.append((os.path.join(dirpath, d), m.group(1),
                                   clean_title(m.group(2))))
            else:
                keep.append(d)
        dirnames[:] = keep          # in Jahresordner nicht weiter absteigen

    candidates.sort(key=lambda c: c[0].lower())
    return candidates


def scan_directory(root: str, progress: "queue.Queue",
                   recursive: bool = False,
                   cancel: threading.Event | None = None) -> dict:
    """Alle zu erfassenden Ordner unter `root` in die DB schreiben."""
    if cancel is None:
        cancel = threading.Event()
    result = {"root": root, "folders": 0, "images": 0, "videos": 0,
              "error": None, "cancelled": False}
    con = connect()
    try:
        cur = con.cursor()

        # Frühere Einträge dieses Wurzelverzeichnisses entfernen
        cur.execute(
            "DELETE FROM media WHERE folder_id IN "
            "(SELECT id FROM folders WHERE root = ?)", (root,))
        cur.execute("DELETE FROM folders WHERE root = ?", (root,))
        con.commit()

        progress.put(("progress", f"suche Ordner in {root} …"))
        candidates = find_year_folders(root, recursive, progress, cancel)

        total = len(candidates)
        for idx, (folder_path, year, title) in enumerate(candidates, 1):
            if cancel.is_set():
                result["cancelled"] = True
                break

            rel = os.path.relpath(folder_path, root)
            progress.put(("progress", f"{rel}  ({idx}/{total})"))

            # Ordner evtl. aus einem anderen Scan entfernen (Pfad ist UNIQUE)
            cur.execute(
                "DELETE FROM media WHERE folder_id IN "
                "(SELECT id FROM folders WHERE path = ?)", (folder_path,))
            cur.execute("DELETE FROM folders WHERE path = ?", (folder_path,))

            cur.execute(
                "INSERT INTO folders (root, year, title, title_norm, path) "
                "VALUES (?, ?, ?, ?, ?)",
                (root, year, title, normalize(title), folder_path),
            )
            folder_id = cur.lastrowid
            result["folders"] += 1

            batch = []
            for dirpath, dirnames, filenames in os.walk(
                    folder_path, onerror=lambda e: None):
                if cancel.is_set():
                    break
                dirnames.sort()
                for name in sorted(filenames):
                    kind = MEDIA_EXTENSIONS.get(os.path.splitext(name)[1].lower())
                    if not kind:
                        continue
                    full = os.path.join(dirpath, name)
                    try:
                        st = os.stat(full)
                    except OSError:
                        continue
                    batch.append((folder_id, name, full, kind,
                                  st.st_size, st.st_mtime))
                    if kind == "video":
                        result["videos"] += 1
                    else:
                        result["images"] += 1

            if batch:
                cur.executemany(
                    "INSERT INTO media (folder_id, name, path, kind, size, mtime) "
                    "VALUES (?, ?, ?, ?, ?, ?)", batch)
            con.commit()

            if cancel.is_set():
                result["cancelled"] = True
                break
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
    finally:
        con.close()
    return result


# --------------------------------------------------------------------------
# Oberfläche
# --------------------------------------------------------------------------

class CatalogApp(tk.Tk):

    def __init__(self):
        super().__init__()
        self.title("Bild-Video-Katalog")
        self.minsize(840, 540)

        self._queue: "queue.Queue" = queue.Queue()
        self._busy = False
        self._cancel = threading.Event()
        self._folder_paths: dict[str, str] = {}
        self._media_paths: dict[str, str] = {}

        # Sortierzustand der Ordnerliste
        self._sort_col = "year"
        self._sort_desc = True
        self._folder_rows: list[tuple] = []

        self._restore_geometry()
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll_queue)
        self.reload()

    # ---- Fenstergröße / -position --------------------------------------

    def _restore_geometry(self) -> None:
        settings = load_settings()
        geom = settings.get("geometry")
        if isinstance(geom, str) and re.match(r"^\d+x\d+[+-]-?\d+[+-]-?\d+$", geom):
            try:
                self.geometry(geom)
                return
            except tk.TclError:
                pass
        self.geometry("1120x740")

    def _on_close(self) -> None:
        self._cancel.set()          # laufenden Scan beenden
        self._save_geometry()
        self.destroy()

    def _save_geometry(self) -> None:
        try:
            state = self.state()
            geom = self.geometry()
            if state == "zoomed":
                try:
                    geom = self.winfo_geometry()
                except tk.TclError:
                    pass
            settings = load_settings()
            settings["geometry"] = geom
            settings["zoomed"] = (state == "zoomed")
            save_settings(settings)
        except tk.TclError:
            pass

    # ---- Aufbau ---------------------------------------------------------

    def _build_ui(self) -> None:
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")

        # Laufwerkauswahl
        ttk.Label(top, text="Laufwerk:").pack(side="left")
        self.drive_var = tk.StringVar()
        drives = list_drives()
        self.drive_combo = ttk.Combobox(
            top, textvariable=self.drive_var, width=6, state="readonly",
            values=drives)
        if drives:
            self.drive_var.set(drives[0])
        self.drive_combo.pack(side="left", padx=(6, 6))

        self.drive_btn = ttk.Button(
            top, text="Laufwerk katalogisieren", command=self.scan_drive)
        self.drive_btn.pack(side="left")

        ttk.Separator(top, orient="vertical").pack(side="left", fill="y",
                                                    padx=10, pady=2)

        self.scan_btn = ttk.Button(
            top, text="Verzeichnis wählen und katalogisieren …",
            command=self.choose_directory)
        self.scan_btn.pack(side="left")

        self.stop_btn = ttk.Button(
            top, text="Stop", command=self.stop_scan, state="disabled")
        self.stop_btn.pack(side="left", padx=(8, 0))

        self.delete_btn = ttk.Button(
            top, text="Datenbank löschen …", command=self.delete_database)
        self.delete_btn.pack(side="left", padx=(8, 0))

        self.status_var = tk.StringVar(value="Bereit.")
        status_row = ttk.Frame(self, padding=(10, 0, 10, 6))
        status_row.pack(fill="x")
        ttk.Label(status_row, textvariable=self.status_var).pack(side="left")

        # Suchbereich
        search = ttk.LabelFrame(self, text="Suche", padding=10)
        search.pack(fill="x", padx=10, pady=(0, 10))

        ttk.Label(search, text="Jahrgang:").grid(row=0, column=0, sticky="w")
        self.year_var = tk.StringVar()
        year_entry = ttk.Entry(search, textvariable=self.year_var, width=8)
        year_entry.grid(row=0, column=1, padx=(6, 20), sticky="w")

        ttk.Label(search, text="Titel:").grid(row=0, column=2, sticky="w")
        self.title_var = tk.StringVar()
        title_entry = ttk.Entry(search, textvariable=self.title_var, width=40)
        title_entry.grid(row=0, column=3, padx=(6, 20), sticky="w")

        ttk.Button(search, text="Suchen", command=self.reload).grid(row=0, column=4)
        ttk.Button(search, text="Felder leeren", command=self.clear_search).grid(
            row=0, column=5, padx=(6, 0))

        self.result_var = tk.StringVar(value="")
        ttk.Label(search, textvariable=self.result_var, foreground="#555").grid(
            row=0, column=6, padx=(20, 0), sticky="e")
        search.columnconfigure(6, weight=1)

        ttk.Label(
            search,
            text="Bindestriche, Unterstriche und Leerzeichen werden bei der "
                 "Titelsuche ignoriert. Klick auf die Spaltenköpfe Jahr / Titel "
                 "sortiert auf- oder absteigend.",
            foreground="gray",
        ).grid(row=1, column=0, columnspan=7, sticky="w", pady=(8, 0))

        year_entry.bind("<Return>", lambda e: self.reload())
        title_entry.bind("<Return>", lambda e: self.reload())

        # Ergebnisbereich (oben Ordner, unten Dateien)
        paned = ttk.PanedWindow(self, orient="vertical")
        paned.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        folder_frame = ttk.Frame(paned)
        cols = ("year", "title", "n_img", "n_vid", "path")
        self._headings = {"year": "Jahr", "title": "Titel", "n_img": "Bilder",
                          "n_vid": "Videos", "path": "Pfad"}
        widths = {"year": 70, "title": 300, "n_img": 70, "n_vid": 70, "path": 500}
        self.folder_tree = ttk.Treeview(
            folder_frame, columns=cols, show="headings", selectmode="extended")
        for c in cols:
            if c in ("year", "title"):
                self.folder_tree.heading(
                    c, text=self._headings[c], command=lambda col=c: self.sort_by(col))
            else:
                self.folder_tree.heading(c, text=self._headings[c])
            self.folder_tree.column(
                c, width=widths[c],
                anchor="e" if c in ("n_img", "n_vid") else "w",
                stretch=(c in ("title", "path")))
        vsb = ttk.Scrollbar(folder_frame, orient="vertical",
                            command=self.folder_tree.yview)
        self.folder_tree.configure(yscrollcommand=vsb.set)
        self.folder_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.folder_tree.bind("<<TreeviewSelect>>", self.on_folder_select)
        self.folder_tree.bind("<Double-1>", self.open_selected_folder)
        bar = ttk.Frame(folder_frame)
        bar.place(relx=1.0, rely=0.0, x=-8, y=8, anchor="ne")
        self.remove_btn = ttk.Button(
            bar, text="Auswahl aus Katalog entfernen",
            command=self.remove_selected_folders, state="disabled")
        self.remove_btn.pack()
        paned.add(folder_frame, weight=3)

        media_frame = ttk.Frame(paned)
        mcols = ("name", "kind", "size", "mtime")
        mhead = {"name": "Datei", "kind": "Typ", "size": "Größe",
                 "mtime": "Geändert"}
        mwidth = {"name": 460, "kind": 70, "size": 100, "mtime": 160}
        self.media_tree = ttk.Treeview(
            media_frame, columns=mcols, show="headings", selectmode="browse")
        for c in mcols:
            self.media_tree.heading(c, text=mhead[c])
            self.media_tree.column(
                c, width=mwidth[c],
                anchor="e" if c == "size" else "w",
                stretch=(c == "name"))
        ivsb = ttk.Scrollbar(media_frame, orient="vertical",
                             command=self.media_tree.yview)
        self.media_tree.configure(yscrollcommand=ivsb.set)
        self.media_tree.pack(side="left", fill="both", expand=True)
        ivsb.pack(side="right", fill="y")
        self.media_tree.bind("<Double-1>", self.open_selected_media)
        paned.add(media_frame, weight=2)

        self._update_headings()

    # ---- Laufwerk / Katalogisieren --------------------------------------

    def scan_drive(self) -> None:
        if self._busy:
            return
        drive = self.drive_var.get().strip()
        if not drive:
            messagebox.showinfo("Laufwerk katalogisieren",
                                "Bitte zuerst ein Laufwerk auswählen.")
            return
        if not os.path.isdir(drive):
            messagebox.showerror("Laufwerk katalogisieren",
                                 f"Das Laufwerk {drive} ist nicht verfügbar.")
            self.drive_combo["values"] = list_drives()
            return
        # Auf einem Laufwerk liegen die Jahresordner selten direkt im
        # Wurzelverzeichnis -> gesamten Baum durchsuchen.
        self._start_scan(os.path.normpath(drive), recursive=True)

    def choose_directory(self) -> None:
        if self._busy:
            return
        root = filedialog.askdirectory(title="Übergeordnetes Verzeichnis auswählen")
        if not root:
            return
        self._start_scan(os.path.normpath(root), recursive=False)

    def _start_scan(self, root: str, recursive: bool) -> None:
        self._busy = True
        self._cancel.clear()
        self.scan_btn.state(["disabled"])
        self.drive_btn.state(["disabled"])
        self.drive_combo.configure(state="disabled")
        self.delete_btn.state(["disabled"])
        self.remove_btn.state(["disabled"])
        self.stop_btn.state(["!disabled"])
        self.status_var.set(f"Katalogisiere {root} …")

        cancel = self._cancel

        def work() -> None:
            res = scan_directory(root, self._queue, recursive=recursive,
                                 cancel=cancel)
            self._queue.put(("done", res))

        threading.Thread(target=work, daemon=True).start()

    def stop_scan(self) -> None:
        if not self._busy:
            return
        self._cancel.set()
        self.stop_btn.state(["disabled"])
        self.status_var.set("Wird abgebrochen …")

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "progress":
                    if not self._cancel.is_set():
                        self.status_var.set("Katalogisiere: " + payload)
                elif kind == "done":
                    self._finish_scan(payload)
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    def _finish_scan(self, res: dict) -> None:
        self._busy = False
        self._cancel.clear()
        self.scan_btn.state(["!disabled"])
        self.drive_btn.state(["!disabled"])
        self.drive_combo.configure(state="readonly")
        self.delete_btn.state(["!disabled"])
        self.remove_btn.state(["!disabled"])
        self.stop_btn.state(["disabled"])

        if res.get("error"):
            messagebox.showerror("Fehler beim Katalogisieren", res["error"])
            self.status_var.set("Fehler beim Katalogisieren.")
            return

        prefix = "Abgebrochen – " if res.get("cancelled") else ""
        msg = (f"{prefix}{res['root']}: {res['folders']} Ordner, "
               f"{res['images']} Bilder, {res['videos']} Videos katalogisiert.")
        if res["folders"] == 0 and not res.get("cancelled"):
            msg += (" Keine geeigneten Ordner gefunden.")
        if res.get("cancelled"):
            msg += " Bereits erfasste Ordner bleiben im Katalog."
        self.status_var.set(msg)
        self.reload()

    # ---- Datenbank löschen ---------------------------------------------

    def delete_database(self) -> None:
        if self._busy:
            return

        try:
            con = connect()
            try:
                folders = con.execute("SELECT COUNT(*) FROM folders").fetchone()[0]
                total = con.execute("SELECT COUNT(*) FROM media").fetchone()[0]
                images = con.execute(
                    "SELECT COUNT(*) FROM media WHERE kind = 'image'").fetchone()[0]
                videos = total - images
            finally:
                con.close()
        except sqlite3.Error:
            folders = images = videos = 0

        if folders == 0 and images == 0 and videos == 0:
            messagebox.showinfo(
                "Datenbank löschen",
                "Die Datenbank enthält derzeit keine Einträge.")
            return

        answer = messagebox.askyesno(
            "Datenbank löschen – Warnung",
            "Achtung: Es werden alle katalogisierten Einträge unwiderruflich "
            "gelöscht!\n\n"
            f"Betroffen: {folders} Ordner mit {images} Bildern und "
            f"{videos} Videos.\n\n"
            "Die Dateien und Ordner auf der Festplatte bleiben unberührt, "
            "es wird nur der Katalog entfernt.\n\n"
            "Möchten Sie die Datenbank wirklich löschen?",
            icon="warning",
            default="no",
        )
        if not answer:
            return

        try:
            for suffix in ("", "-journal", "-wal", "-shm"):
                p = Path(str(DB_PATH) + suffix)
                if p.exists():
                    p.unlink()
            init_db()
        except OSError as exc:
            messagebox.showerror(
                "Datenbank löschen",
                f"Die Datenbank konnte nicht gelöscht werden:\n{exc}\n\n"
                f"Pfad: {DB_PATH}\n"
                "Bitte schließen Sie ggf. andere Programme, die darauf zugreifen.")
            return

        self.year_var.set("")
        self.title_var.set("")
        self.reload()
        self.status_var.set("Datenbank gelöscht. Es sind keine Einträge mehr vorhanden.")

    # ---- Auswahl aus dem Katalog entfernen -------------------------------

    def remove_selected_folders(self) -> None:
        if self._busy:
            return
        sel = self.folder_tree.selection()
        if not sel:
            messagebox.showinfo(
                "Auswahl entfernen",
                "Bitte zuerst einen oder mehrere Ordner in der Liste markieren "
                "(Mehrfachauswahl mit Strg- bzw. Umschalt-Klick möglich).")
            return

        entries: list[tuple[str, str, int, int]] = []
        for iid in sel:
            path = self._folder_paths.get(iid, "")
            row = self._folder_row_by_path.get(path)
            if row:
                _fid, year, title, _path, n_img, n_vid = row
                entries.append((path, title, n_img, n_vid))

        if not entries:
            return

        n_img_total = sum(e[2] for e in entries)
        n_vid_total = sum(e[3] for e in entries)
        preview = "\n".join(f"• {e[1]}" for e in entries[:8])
        more = f"\n… und {len(entries) - 8} weitere" if len(entries) > 8 else ""

        answer = messagebox.askyesno(
            "Auswahl aus Katalog entfernen",
            f"{len(entries)} Ordner mit zusammen {n_img_total} Bildern und "
            f"{n_vid_total} Videos werden aus dem Katalog entfernt:\n\n"
            f"{preview}{more}\n\n"
            "Die Dateien und Ordner auf der Festplatte bleiben unberührt.\n\n"
            "Fortfahren?",
            icon="warning",
            default="no",
        )
        if not answer:
            return

        try:
            con = connect()
            try:
                cur = con.cursor()
                removed = 0
                for path, *_ in entries:
                    cur.execute(
                        "DELETE FROM media WHERE folder_id IN "
                        "(SELECT id FROM folders WHERE path = ?)", (path,))
                    cur.execute("DELETE FROM folders WHERE path = ?", (path,))
                    removed += cur.rowcount if cur.rowcount > 0 else 0
                con.commit()
            finally:
                con.close()
        except sqlite3.Error as exc:
            messagebox.showerror("Datenbankfehler", str(exc))
            return

        self.status_var.set(
            f"{len(entries)} Ordner aus dem Katalog entfernt "
            "(Dateien auf der Festplatte unverändert).")
        self.reload()

    # ---- Suche / Anzeige ------------------------------------------------

    def clear_search(self) -> None:
        self.year_var.set("")
        self.title_var.set("")
        self.reload()

    def reload(self) -> None:
        year = self.year_var.get().strip()
        title_norm = normalize(self.title_var.get())

        try:
            con = connect()
        except sqlite3.Error as exc:
            messagebox.showerror("Datenbankfehler", str(exc))
            return

        try:
            cur = con.cursor()
            sql = "SELECT id, year, title, title_norm, path FROM folders"
            params: tuple = ()
            if year:
                if year.isdigit() and len(year) == 4:
                    sql += " WHERE year = ?"
                    params = (year,)
                else:
                    sql += " WHERE year LIKE ?"
                    params = (year + "%",)
            cur.execute(sql, params)
            rows = cur.fetchall()
            stats: dict[int, dict] = {}
            for fid, kind, cnt in cur.execute(
                    "SELECT folder_id, kind, COUNT(*) FROM media "
                    "GROUP BY folder_id, kind"):
                stats.setdefault(fid, {})[kind] = cnt
        finally:
            con.close()

        if title_norm:
            rows = [r for r in rows if title_norm in r[3]]

        self._folder_rows = [
            (fid, fyear or "", ftitle, path,
             stats.get(fid, {}).get("image", 0),
             stats.get(fid, {}).get("video", 0))
            for fid, fyear, ftitle, _norm, path in rows
        ]
        self._folder_row_by_path = {r[3]: r for r in self._folder_rows}
        self.result_var.set(f"{len(self._folder_rows)} Ordner gefunden")
        self._render_folders()

    def _render_folders(self) -> None:
        """Ordnerliste gemäß aktuellem Sortierzustand neu aufbauen."""
        rows = list(self._folder_rows)

        if self._sort_col == "title":
            # Alphabetisch nach Titel, Jahr als Zweitkriterium
            rows.sort(key=lambda r: year_sort_key(r[1]))
            rows.sort(key=lambda r: (r[2] or "").casefold(), reverse=self._sort_desc)
        else:
            # Numerisch nach Jahr (ohne Jahr = 0), Titel als Zweitkriterium
            rows.sort(key=lambda r: (r[2] or "").casefold())
            rows.sort(key=lambda r: year_sort_key(r[1]), reverse=self._sort_desc)

        self.folder_tree.delete(*self.folder_tree.get_children())
        self.media_tree.delete(*self.media_tree.get_children())
        self._folder_paths.clear()
        self._media_paths.clear()

        for fid, fyear, ftitle, path, n_img, n_vid in rows:
            iid = self.folder_tree.insert(
                "", "end",
                values=(fyear, ftitle or "(ohne Titel)", n_img, n_vid, path))
            self._folder_paths[iid] = path

    def sort_by(self, col: str) -> None:
        """Klick auf Spaltenkopf: gleiche Spalte kehrt Richtung um, sonst aufsteigend."""
        if col == self._sort_col:
            self._sort_desc = not self._sort_desc
        else:
            self._sort_col = col
            self._sort_desc = False
        self._update_headings()
        self._render_folders()

    def _update_headings(self) -> None:
        for c, text in self._headings.items():
            if c == self._sort_col:
                text = text + (" ▼" if self._sort_desc else " ▲")
            self.folder_tree.heading(c, text=text)

    def on_folder_select(self, _event=None) -> None:
        sel = self.folder_tree.selection()
        self.remove_btn.state(["!disabled"] if sel else ["disabled"])
        self.media_tree.delete(*self.media_tree.get_children())
        self._media_paths.clear()
        if len(sel) != 1:
            return

        # Pfad über interne Zuordnung holen (Spaltenindex wäre fehleranfällig)
        path = self._folder_paths.get(sel[0], "")
        if not path:
            return

        try:
            con = connect()
            try:
                rows = con.execute(
                    "SELECT m.name, m.kind, m.size, m.mtime, m.path FROM media m "
                    "JOIN folders f ON f.id = m.folder_id "
                    "WHERE f.path = ? ORDER BY m.kind, m.name COLLATE NOCASE",
                    (path,)).fetchall()
            finally:
                con.close()
        except sqlite3.Error as exc:
            messagebox.showerror("Datenbankfehler", str(exc))
            return

        for name, kind, size, mtime, mpath in rows:
            stamp = datetime.fromtimestamp(mtime).strftime("%d.%m.%Y %H:%M") if mtime else ""
            iid = self.media_tree.insert(
                "", "end",
                values=(name, KIND_LABEL.get(kind, kind), format_size(size), stamp))
            self._media_paths[iid] = mpath

    def open_selected_folder(self, _event=None) -> None:
        sel = self.folder_tree.selection()
        if len(sel) != 1:
            return
        path = self._folder_paths.get(sel[0])
        if path and os.path.isdir(path):
            open_path(path)

    def open_selected_media(self, _event=None) -> None:
        sel = self.media_tree.selection()
        if not sel:
            return
        path = self._media_paths.get(sel[0])
        if path and os.path.isfile(path):
            open_path(path)


# --------------------------------------------------------------------------

def main() -> None:
    init_db()
    app = CatalogApp()
    app.mainloop()


if __name__ == "__main__":
    main()
