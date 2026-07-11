"""
ReName - Detailing
Watches one or more folders for new detailer export files (.tflx / .csv / .dwg / .dxf)
and prompts for standardized renaming.

Naming convention (DG):  Building-Level-Area-Service[-Purpose]-MMDDYY[-FinalTag].ext
Naming convention (SSB): Building-Level-Service[-Purpose]-MMDDYY[-FinalTag].ext
    (SSB drops Area from both the name and the destination path.)

After rename, moves file to:
    DG :  DumpFolder/Building/Level/Area/Service/
    SSB:  DumpFolder/Building/Level/Service/

Config saved to rename_detailing_config.json next to this script.
Separate from the tablet ReName tool's config so the two never clash.
"""

import sys
import json
import shutil
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
from datetime import datetime
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

VERSION = "v2"

DEFAULT_WATCH_FOLDERS = [r"C:\DetailExports"]
DEFAULT_DUMP_FOLDER   = r"C:\DetailDump"
FILE_EXTENSIONS       = {".tflx", ".csv", ".dwg", ".dxf"}
COPY_SETTLE_DELAY     = 2.0
CONFIG_FILE           = Path(__file__).parent / "rename_detailing_config.json"

LEVELS    = ["UG"] + [f"{n:02d}" for n in range(1, 24)]
BUILDINGS = ["DG", "SSB"]
AREAS     = ["Tower", "Podium"]
SERVICES  = ["Mech", "Plumb", "Med", "Custom"]
PURPOSES  = ["None", "Hangers", "Wall Penetrations", "Floor Penetrations", "Equipment", "Custom"]


# -- Config helpers ------------------------------------------------------------

def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text())
            if "watch_folder" in data and "watch_folders" not in data:
                data["watch_folders"] = [data.pop("watch_folder")]
            return data
        except Exception:
            pass
    return {"watch_folders": DEFAULT_WATCH_FOLDERS, "dump_folder": DEFAULT_DUMP_FOLDER,
            "prompt_repeats": True}


def save_config(cfg: dict):
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2))
    except Exception as e:
        print(f"[Config] Could not save: {e}")


# -- Watchdog handler ---------------------------------------------------------

class DetailHandler(FileSystemEventHandler):
    """
    Posts directly to the Tkinter main thread via root.after(0, ...) --
    which IS thread-safe in Tkinter.  No queue, no polling loop.
    Multiple events for the same file are debounced: only the last event
    within COPY_SETTLE_DELAY fires, so at most one _try_show call per file.
    WatcherApp._try_show deduplicates via _shown as a second safety net.
    """
    def __init__(self, root, try_show_fn):
        super().__init__()
        self._root         = root
        self._try_show_fn  = try_show_fn
        self._timers       = {}   # filename.lower() -> Timer (debounce)
        self._timers_lock  = threading.Lock()

    def _schedule(self, path: Path):
        if path.suffix.lower() in FILE_EXTENSIONS:
            key = path.name.lower()
            with self._timers_lock:
                old = self._timers.pop(key, None)
                if old:
                    old.cancel()
                t = threading.Timer(
                    COPY_SETTLE_DELAY,
                    lambda p=path: self._root.after(0, self._try_show_fn, p)
                )
                self._timers[key] = t
                t.start()

    def on_created(self, event):
        if not event.is_directory:
            self._schedule(Path(event.src_path))

    def on_modified(self, event):
        if not event.is_directory:
            self._schedule(Path(event.src_path))

    def on_moved(self, event):
        if not event.is_directory:
            self._schedule(Path(event.dest_path))


# -- Launcher / config window -------------------------------------------------

class LauncherWindow:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("ReName - Detailing -- Setup")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        cfg = load_config()
        self._folders        = list(cfg.get("watch_folders", DEFAULT_WATCH_FOLDERS))
        self._dump_folder    = tk.StringVar(value=cfg.get("dump_folder", DEFAULT_DUMP_FOLDER))
        self._prompt_repeats = tk.BooleanVar(value=cfg.get("prompt_repeats", True))

        self._build_ui()
        self._refresh_list()
        self._center()
        self.root.deiconify()

    def _build_ui(self):
        hdr = tk.Frame(self.root, bg="#2d5c3a")
        hdr.pack(fill="x")
        tk.Label(hdr, text="  ReName - Detailing",
                 bg="#2d5c3a", fg="white",
                 font=("Segoe UI", 13, "bold"),
                 pady=12, padx=12).pack(anchor="w")
        tk.Label(hdr, text="  Configure folders to watch for new detailer exports",
                 bg="#2d5c3a", fg="#b8dcc4",
                 font=("Segoe UI", 9), pady=0, padx=12).pack(anchor="w")
        tk.Label(hdr, text="", bg="#2d5c3a").pack()

        body = tk.Frame(self.root, padx=16, pady=14)
        body.pack(fill="both", expand=True)

        # -- Watch Folders --
        tk.Label(body, text="Watch Folders",
                 font=("Segoe UI", 9, "bold"), anchor="w").pack(anchor="w")
        tk.Label(body,
                 text="New .tflx / .csv / .dwg / .dxf files in any of these folders "
                      "(and subfolders) will trigger the popup.",
                 font=("Segoe UI", 8), fg="#666", anchor="w").pack(anchor="w", pady=(0, 8))

        list_frame = tk.Frame(body)
        list_frame.pack(fill="x")
        scrollbar = tk.Scrollbar(list_frame, orient="vertical")
        self.listbox = tk.Listbox(
            list_frame, font=("Consolas", 9),
            height=4, width=55,
            selectmode="single",
            yscrollcommand=scrollbar.set,
            activestyle="none",
            relief="solid", bd=1
        )
        scrollbar.config(command=self.listbox.yview)
        self.listbox.pack(side="left", fill="x", expand=True)
        scrollbar.pack(side="left", fill="y")

        watch_btns = tk.Frame(body)
        watch_btns.pack(anchor="w", pady=(6, 0))
        tk.Button(watch_btns, text="+ Add Folder",
                  font=("Segoe UI", 9), relief="flat", bg="#e8f0ea",
                  cursor="hand2", padx=8, pady=3,
                  command=self._add_folder).pack(side="left", padx=(0, 6))
        tk.Button(watch_btns, text="- Remove Selected",
                  font=("Segoe UI", 9), relief="flat", bg="#e8f0ea",
                  cursor="hand2", padx=8, pady=3,
                  command=self._remove_folder).pack(side="left")

        self.watch_status_var = tk.StringVar()
        self.watch_status_lbl = tk.Label(body, textvariable=self.watch_status_var,
                                         font=("Segoe UI", 8), anchor="w")
        self.watch_status_lbl.pack(anchor="w", pady=(4, 0))

        ttk.Separator(body, orient="horizontal").pack(fill="x", pady=12)

        # -- Dump Folder --
        tk.Label(body, text="Dump Folder",
                 font=("Segoe UI", 9, "bold"), anchor="w").pack(anchor="w")
        tk.Label(body,
                 text="Renamed files are moved here under Building \\ Level \\ Area \\ Service "
                      "(Area dropped for SSB).",
                 font=("Segoe UI", 8), fg="#666", anchor="w").pack(anchor="w", pady=(0, 8))

        dump_row = tk.Frame(body)
        dump_row.pack(fill="x")
        self.dump_entry = tk.Entry(dump_row, textvariable=self._dump_folder,
                                   font=("Consolas", 9), width=44)
        self.dump_entry.pack(side="left", fill="x", expand=True, ipady=4)
        tk.Button(dump_row, text="Browse...",
                  font=("Segoe UI", 9), relief="flat", bg="#e8f0ea",
                  cursor="hand2", padx=8, pady=4,
                  command=self._browse_dump).pack(side="left", padx=(6, 0))

        self.dump_status_var = tk.StringVar()
        self.dump_status_lbl = tk.Label(body, textvariable=self.dump_status_var,
                                        font=("Segoe UI", 8), anchor="w")
        self.dump_status_lbl.pack(anchor="w", pady=(4, 0))
        self._dump_folder.trace_add("write", lambda *_: self._check_dump_folder())
        self._check_dump_folder()

        ttk.Separator(body, orient="horizontal").pack(fill="x", pady=12)

        # -- Repeat files --
        tk.Checkbutton(body, text="Ask again when the same filename appears",
                       variable=self._prompt_repeats,
                       font=("Segoe UI", 9)).pack(anchor="w")
        tk.Label(body,
                 text="On: re-exporting a file with the same name prompts again. "
                      "Off: each filename is only prompted once per session.",
                 font=("Segoe UI", 8), fg="#666", anchor="w").pack(anchor="w", pady=(0, 4))

        ttk.Separator(body, orient="horizontal").pack(fill="x", pady=12)

        bottom_row = tk.Frame(body)
        bottom_row.pack(fill="x")
        tk.Button(bottom_row, text="About",
                  font=("Segoe UI", 9), relief="flat", bg="#e8f0ea",
                  cursor="hand2", padx=8, pady=3,
                  command=self._show_about).pack(side="left")
        tk.Button(bottom_row, text="  Start Watching  ",
                  font=("Segoe UI", 11, "bold"),
                  bg="#2d5c3a", fg="white",
                  activebackground="#3d7c4a", activeforeground="white",
                  relief="flat", cursor="hand2", padx=12, pady=6,
                  command=self._start).pack(side="right")

    def _refresh_list(self):
        self.listbox.delete(0, tk.END)
        for f in self._folders:
            self.listbox.insert(tk.END, f"  {f}")
        self._update_watch_status()

    def _update_watch_status(self):
        if not self._folders:
            self.watch_status_var.set("Warning: No folders configured")
            self.watch_status_lbl.config(fg="#b87a00")
            return
        missing = [f for f in self._folders if not Path(f).exists()]
        if missing:
            self.watch_status_var.set(f"Warning: {len(missing)} folder(s) not found -- will be created on start")
            self.watch_status_lbl.config(fg="#b87a00")
        else:
            self.watch_status_var.set(f"OK: {len(self._folders)} folder(s) configured")
            self.watch_status_lbl.config(fg="#2a7a2a")

    def _check_dump_folder(self):
        path = Path(self._dump_folder.get())
        if path.exists():
            self.dump_status_var.set("OK: Folder exists")
            self.dump_status_lbl.config(fg="#2a7a2a")
        else:
            self.dump_status_var.set("Warning: Folder not found -- will be created automatically")
            self.dump_status_lbl.config(fg="#b87a00")

    def _add_folder(self):
        initial = self._folders[-1] if self._folders else str(Path.home())
        if not Path(initial).exists():
            initial = str(Path.home())
        chosen = filedialog.askdirectory(title="Select Watch Folder",
                                         initialdir=initial, parent=self.root)
        if chosen:
            path = chosen.replace("/", "\\")
            if path not in self._folders:
                self._folders.append(path)
                self._refresh_list()

    def _remove_folder(self):
        sel = self.listbox.curselection()
        if not sel:
            messagebox.showinfo("Nothing Selected", "Click a folder in the list first.", parent=self.root)
            return
        idx = sel[0]
        folder = self._folders[idx]
        if messagebox.askyesno("Remove Folder", f"Remove this folder?\n\n{folder}", parent=self.root):
            self._folders.pop(idx)
            self._refresh_list()

    def _browse_dump(self):
        current = self._dump_folder.get()
        initial = current if Path(current).exists() else str(Path.home())
        chosen = filedialog.askdirectory(title="Select Dump Folder",
                                         initialdir=initial, parent=self.root)
        if chosen:
            self._dump_folder.set(chosen.replace("/", "\\"))

    def _start(self):
        if not self._folders:
            messagebox.showwarning("No Folders", "Add at least one watch folder.", parent=self.root)
            return
        dump = self._dump_folder.get().strip()
        if not dump:
            messagebox.showwarning("No Dump Folder", "Please set a dump folder.", parent=self.root)
            return
        prompt_repeats = self._prompt_repeats.get()
        save_config({"watch_folders": self._folders, "dump_folder": dump,
                     "prompt_repeats": prompt_repeats})
        self.root.withdraw()
        WatcherApp(self.root, self._folders, dump, prompt_repeats).run()

    def _show_about(self):
        about = tk.Toplevel(self.root)
        about.title("About")
        about.resizable(False, False)
        about.attributes("-topmost", True)
        about.grab_set()

        hdr = tk.Frame(about, bg="#2d5c3a")
        hdr.pack(fill="x")
        tk.Label(hdr, text="  ReName - Detailing",
                 bg="#2d5c3a", fg="white",
                 font=("Segoe UI", 13, "bold"),
                 pady=12, padx=12).pack(anchor="w")

        body = tk.Frame(about, padx=20, pady=14)
        body.pack(fill="both", expand=True)
        tk.Label(body, text=f"Version: {VERSION}",
                 font=("Segoe UI", 10, "bold")).pack(anchor="w")
        tk.Label(body, text="Watches folders for new detailer export files\n"
                            "(.tflx / .csv / .dwg / .dxf) and prompts for\n"
                            "standardized renaming, then files them by service.",
                 font=("Segoe UI", 9), fg="#555",
                 justify="left").pack(anchor="w", pady=(8, 12))
        tk.Button(body, text="  OK  ",
                  font=("Segoe UI", 9), relief="flat", bg="#e8f0ea",
                  cursor="hand2", padx=8, pady=3,
                  command=about.destroy).pack(anchor="e")

        about.update_idletasks()
        w, h = about.winfo_width(), about.winfo_height()
        sw, sh = about.winfo_screenwidth(), about.winfo_screenheight()
        about.geometry(f"{w}x{h}+{(sw-w)//2}+{(sh-h)//2}")

    def _center(self):
        self.root.update_idletasks()
        w, h = self.root.winfo_width(), self.root.winfo_height()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{w}x{h}+{(sw-w)//2}+{(sh-h)//2}")


# -- Collision dialog (Overwrite / Change name / Cancel) -----------------------

class CollisionDialog(tk.Toplevel):
    """Three-way modal shown when the target filename already exists.
    Result is stored in self.result: 'overwrite', 'change', or 'cancel'.
    Closing with the X behaves like 'change' (return to naming).
    """
    def __init__(self, parent, filename):
        super().__init__(parent)
        self.result = "change"
        self.title("File Already Exists")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", lambda: self._set("change"))

        hdr = tk.Frame(self, bg="#8b6a00")
        hdr.pack(fill="x")
        tk.Label(hdr, text="  Filename Collision",
                 bg="#8b6a00", fg="white",
                 font=("Segoe UI", 11, "bold"),
                 pady=10, padx=12).pack(anchor="w")

        body = tk.Frame(self, padx=20, pady=14)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="A file with this name already exists at the destination:",
                 font=("Segoe UI", 10)).pack(anchor="w")
        tk.Label(body, text=filename,
                 font=("Consolas", 10, "bold"), fg="#333",
                 wraplength=420).pack(anchor="w", pady=(6, 14))

        btn_row = tk.Frame(body)
        btn_row.pack(anchor="e")
        tk.Button(btn_row, text="  Overwrite  ",
                  font=("Segoe UI", 10, "bold"),
                  bg="#8b0000", fg="white",
                  activebackground="#a00000", activeforeground="white",
                  relief="flat", cursor="hand2", padx=10, pady=4,
                  command=lambda: self._set("overwrite")).pack(side="left", padx=(0, 8))
        tk.Button(btn_row, text="  Change name  ",
                  font=("Segoe UI", 10, "bold"),
                  bg="#2d5c3a", fg="white",
                  activebackground="#3d7c4a", activeforeground="white",
                  relief="flat", cursor="hand2", padx=10, pady=4,
                  command=lambda: self._set("change")).pack(side="left", padx=(0, 8))
        tk.Button(btn_row, text="  Cancel  ",
                  font=("Segoe UI", 10),
                  relief="flat", cursor="hand2", padx=10, pady=4,
                  command=lambda: self._set("cancel")).pack(side="left")

        self.update_idletasks()
        self.grab_set()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw-w)//2}+{(sh-h)//2}")
        self.focus_force()

    def _set(self, value):
        self.result = value
        self.grab_release()
        self.destroy()


# -- Rename popup --------------------------------------------------------------

class RenamePopup(tk.Toplevel):
    def __init__(self, parent, filepath, dump_folder, prefill, on_done):
        super().__init__(parent)
        self.filepath    = filepath
        self.dump_folder = Path(dump_folder)
        self.prefill     = prefill          # shared, mutable dict on WatcherApp
        self.on_done     = on_done
        self.ext         = filepath.suffix   # preserve original extension exactly
        self._date       = datetime.now().strftime("%m%d%y")

        self.title("Detailer File Detected")
        self.resizable(False, False)
        self.grab_set()
        self.attributes("-topmost", True)
        self.focus_force()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Pre-fill from last-used selections where available
        self.building_var       = tk.StringVar(value=prefill.get("building", "DG"))
        self.level_var          = tk.StringVar(value=prefill.get("level", "UG"))
        self.area_var           = tk.StringVar(value=prefill.get("area", "Tower"))
        self.service_var        = tk.StringVar(value=prefill.get("service", "Mech"))
        self.custom_service_var = tk.StringVar(value=prefill.get("custom_service", ""))
        self.purpose_var        = tk.StringVar(value="None")
        self.custom_purpose_var = tk.StringVar()
        self.finaltag_on_var    = tk.BooleanVar(value=False)
        self.finaltag_var       = tk.StringVar()
        self.preview_var        = tk.StringVar()
        self.dest_path_var      = tk.StringVar()

        self._build_ui()
        # Restore custom-service entry visibility if prefill was Custom
        self._on_service_change()
        self._on_building_change()
        self._update_preview()

        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw-w)//2}+{(sh-h)//2}")

    def _build_ui(self):
        hdr = tk.Frame(self, bg="#2d5c3a")
        hdr.pack(fill="x")
        tk.Label(hdr, text="  New Detailer File Detected",
                 bg="#2d5c3a", fg="white",
                 font=("Segoe UI", 11, "bold"),
                 pady=10, padx=12).pack(anchor="w")

        body = tk.Frame(self, padx=14, pady=10)
        body.pack(fill="both", expand=True)

        tk.Label(body, text="Detected file:", font=("Segoe UI", 9, "bold"),
                 anchor="w").grid(row=0, column=0, columnspan=5, sticky="w")
        tk.Label(body, text=self.filepath.name,
                 font=("Consolas", 9), fg="#555",
                 wraplength=440, anchor="w").grid(
                 row=1, column=0, columnspan=5, sticky="w", pady=(0, 10))

        ttk.Separator(body, orient="horizontal").grid(
            row=2, column=0, columnspan=5, sticky="ew", pady=(0, 10))

        for col, label in enumerate(["Building", "Level", "Area", "Service"]):
            tk.Label(body, text=label, font=("Segoe UI", 9, "bold"),
                     anchor="w").grid(row=3, column=col, sticky="w",
                                      padx=(0 if col == 0 else 14, 0))
        tk.Label(body, text="Purpose", font=("Segoe UI", 9, "bold"),
                 anchor="w").grid(row=3, column=4, sticky="w", padx=(14, 0))

        # Building
        bld_frame = tk.Frame(body)
        bld_frame.grid(row=4, column=0, sticky="nw", pady=(4, 0))
        for b in BUILDINGS:
            tk.Radiobutton(bld_frame, text=b, variable=self.building_var,
                           value=b, font=("Segoe UI", 10),
                           command=self._on_building_change).pack(anchor="w")

        # Level
        self.level_cb = ttk.Combobox(body, textvariable=self.level_var,
                                     values=LEVELS, state="readonly", width=7)
        self.level_cb.grid(row=4, column=1, sticky="nw", padx=(14, 0), pady=(4, 0))
        self.level_cb.bind("<<ComboboxSelected>>", lambda _: self._update_preview())

        # Area
        self.area_cb = ttk.Combobox(body, textvariable=self.area_var,
                                    values=AREAS, state="readonly", width=9)
        self.area_cb.grid(row=4, column=2, sticky="nw", padx=(14, 0), pady=(4, 0))
        self.area_cb.bind("<<ComboboxSelected>>", lambda _: self._update_preview())

        # Service (radio + custom entry)
        svc_frame = tk.Frame(body)
        svc_frame.grid(row=4, column=3, sticky="nw", padx=(14, 0), pady=(4, 0))
        for s in SERVICES:
            tk.Radiobutton(svc_frame, text=s, variable=self.service_var,
                           value=s, font=("Segoe UI", 10),
                           command=self._on_service_change).pack(anchor="w")
        self.custom_service_entry = tk.Entry(svc_frame, textvariable=self.custom_service_var,
                                             font=("Consolas", 9), width=14)
        self.custom_service_entry.pack(anchor="w", pady=(2, 0))
        self.custom_service_entry.pack_forget()
        self.custom_service_var.trace_add("write", lambda *_: self._update_preview())

        # Purpose (combobox + custom entry)
        purpose_frame = tk.Frame(body)
        purpose_frame.grid(row=4, column=4, sticky="nw", padx=(14, 0), pady=(4, 0))
        self.purpose_cb = ttk.Combobox(purpose_frame, textvariable=self.purpose_var,
                                       values=PURPOSES, state="readonly", width=17)
        self.purpose_cb.pack(anchor="w")
        self.purpose_cb.bind("<<ComboboxSelected>>", lambda _: self._on_purpose_change())
        self.custom_purpose_entry = tk.Entry(purpose_frame, textvariable=self.custom_purpose_var,
                                             font=("Consolas", 9), width=18)
        self.custom_purpose_entry.pack(anchor="w", pady=(6, 0))
        self.custom_purpose_entry.pack_forget()
        self.custom_purpose_var.trace_add("write", lambda *_: self._update_preview())

        # Date + optional final tag
        ttk.Separator(body, orient="horizontal").grid(
            row=5, column=0, columnspan=5, sticky="ew", pady=(14, 8))
        date_row = tk.Frame(body)
        date_row.grid(row=6, column=0, columnspan=5, sticky="w")
        tk.Label(date_row, text="Date:",
                 font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Label(date_row, text=f"  {self._date}  (captured at popup open)",
                 font=("Consolas", 9), fg="#555").pack(side="left")

        tag_row = tk.Frame(body)
        tag_row.grid(row=7, column=0, columnspan=5, sticky="w", pady=(6, 0))
        tk.Checkbutton(tag_row, text="Add final tag after date",
                       variable=self.finaltag_on_var,
                       font=("Segoe UI", 9),
                       command=self._on_finaltag_toggle).pack(side="left")
        self.finaltag_entry = tk.Entry(tag_row, textvariable=self.finaltag_var,
                                       font=("Consolas", 9), width=16)
        self.finaltag_entry.pack(side="left", padx=(8, 0))
        self.finaltag_entry.pack_forget()
        self.finaltag_var.trace_add("write", lambda *_: self._update_preview())

        # Preview filename
        ttk.Separator(body, orient="horizontal").grid(
            row=8, column=0, columnspan=5, sticky="ew", pady=(10, 6))
        tk.Label(body, text="New filename:", font=("Segoe UI", 9, "bold"),
                 anchor="w").grid(row=9, column=0, columnspan=5, sticky="w")
        tk.Label(body, textvariable=self.preview_var,
                 font=("Consolas", 11, "bold"), fg="#2d5c3a").grid(
                 row=10, column=0, columnspan=5, sticky="w", pady=(2, 6))

        # Destination path
        tk.Label(body, text="Destination:", font=("Segoe UI", 9, "bold"),
                 anchor="w").grid(row=11, column=0, columnspan=5, sticky="w")
        tk.Label(body, textvariable=self.dest_path_var,
                 font=("Consolas", 8), fg="#555",
                 wraplength=440, anchor="w").grid(
                 row=12, column=0, columnspan=5, sticky="w", pady=(2, 10))

        # Buttons
        btn_frame = tk.Frame(body)
        btn_frame.grid(row=13, column=0, columnspan=5, sticky="e", pady=(4, 0))
        tk.Button(btn_frame, text="  Rename & Move  ",
                  font=("Segoe UI", 10, "bold"),
                  bg="#2d5c3a", fg="white",
                  activebackground="#3d7c4a", activeforeground="white",
                  relief="flat", cursor="hand2", padx=10, pady=4,
                  command=self._rename).pack(side="left", padx=(0, 8))
        tk.Button(btn_frame, text="  Cancel  ",
                  font=("Segoe UI", 10, "bold"),
                  bg="#8b0000", fg="white",
                  activebackground="#a00000", activeforeground="white",
                  relief="flat", cursor="hand2", padx=10, pady=4,
                  command=self._cancel).pack(side="left")

    # -- UI reactions ----------------------------------------------------------

    def _on_service_change(self):
        if self.service_var.get() == "Custom":
            self.custom_service_entry.pack(anchor="w", pady=(2, 0))
            self.custom_service_entry.focus_set()
        else:
            self.custom_service_entry.pack_forget()
            self.custom_service_var.set("")
        self._update_preview()

    def _on_purpose_change(self):
        if self.purpose_var.get() == "Custom":
            self.custom_purpose_entry.pack(anchor="w", pady=(6, 0))
            self.custom_purpose_entry.focus_set()
        else:
            self.custom_purpose_entry.pack_forget()
            self.custom_purpose_var.set("")
        self._update_preview()

    def _on_finaltag_toggle(self):
        if self.finaltag_on_var.get():
            self.finaltag_entry.pack(side="left", padx=(8, 0))
            self.finaltag_entry.focus_set()
        else:
            self.finaltag_entry.pack_forget()
            self.finaltag_var.set("")
        self._update_preview()

    def _on_building_change(self):
        if self.building_var.get() == "SSB":
            self.area_cb.configure(state="disabled")
            self.area_var.set("")
        else:
            self.area_cb.configure(state="readonly")
            if not self.area_var.get():
                self.area_var.set("Tower")
        self._update_preview()

    # -- Name / path assembly --------------------------------------------------

    @staticmethod
    def _sanitize(text: str) -> str:
        return text.strip().replace(" ", "_")

    def _get_service_tag(self):
        svc = self.service_var.get()
        if svc == "Custom":
            return self._sanitize(self.custom_service_var.get())
        return svc

    def _get_purpose_tag(self):
        purpose = self.purpose_var.get()
        if purpose == "None":
            return ""
        if purpose == "Custom":
            return self._sanitize(self.custom_purpose_var.get())
        return self._sanitize(purpose)

    def _get_finaltag(self):
        if not self.finaltag_on_var.get():
            return ""
        return self._sanitize(self.finaltag_var.get())

    def _build_new_name(self):
        building = self.building_var.get()
        level    = self.level_var.get()
        area     = self.area_var.get()
        service  = self._get_service_tag()
        purpose  = self._get_purpose_tag()
        finaltag = self._get_finaltag()

        if building == "DG" and area:
            parts = [building, level, area, service]
        else:  # SSB drops Area
            parts = [building, level, service]
        if purpose:
            parts.append(purpose)
        parts.append(self._date)
        if finaltag:
            parts.append(finaltag)
        return "-".join(parts) + self.ext

    def _build_dest_path(self):
        """Full destination folder in the dump directory."""
        building = self.building_var.get()
        level    = self.level_var.get()
        area     = self.area_var.get()
        service  = self._get_service_tag() or "UnnamedService"
        if building == "DG" and area:
            return self.dump_folder / building / level / area / service
        return self.dump_folder / building / level / service

    def _update_preview(self):
        new_name  = self._build_new_name()
        dest_dir  = self._build_dest_path()
        self.preview_var.set(new_name)
        self.dest_path_var.set(str(dest_dir / new_name))

    def _save_prefill(self):
        """Remember selections for the next file this session."""
        self.prefill["building"]       = self.building_var.get()
        self.prefill["level"]          = self.level_var.get()
        self.prefill["area"]           = self.area_var.get()
        self.prefill["service"]        = self.service_var.get()
        self.prefill["custom_service"] = self.custom_service_var.get()

    # -- Actions ---------------------------------------------------------------

    def _rename(self):
        # Guard: Custom service selected but empty
        if self.service_var.get() == "Custom" and not self._get_service_tag():
            messagebox.showwarning("Missing Service",
                "Enter a value for the custom service.", parent=self)
            return

        new_name  = self._build_new_name()
        dest_dir  = self._build_dest_path()
        dest_path = dest_dir / new_name

        if dest_path.exists():
            dlg = CollisionDialog(self, new_name)
            self.wait_window(dlg)
            choice = dlg.result
            if choice == "change":
                return          # stay on the popup, fields intact
            if choice == "cancel":
                # Abort: leave the source file untouched in the watch folder
                self.on_done(renamed=False)
                self.destroy()
                return
            # choice == "overwrite" -> fall through

        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            messagebox.showerror("Folder Error",
                f"Could not create destination folder:\n{dest_dir}\n\n{e}", parent=self)
            return

        try:
            shutil.move(str(self.filepath), str(dest_path))
            print(f"[Moved]    {self.filepath.name}  ->  {dest_path}")
        except OSError as e:
            messagebox.showerror("Move Failed", str(e), parent=self)
            return

        self._save_prefill()
        messagebox.showinfo("Done",
            f"File moved to:\n\n{dest_path}", parent=self)

        self.on_done(renamed=True)
        self.destroy()

    def _cancel(self):
        if messagebox.askyesno("Confirm Delete",
                f"Are you sure you want to delete this file?\n\n{self.filepath.name}",
                parent=self):
            try:
                self.filepath.unlink()
                print(f"[Deleted]  {self.filepath.name}")
            except OSError as e:
                messagebox.showerror("Delete Failed", str(e), parent=self)
                return
        self.on_done(renamed=False)
        self.destroy()

    def _on_close(self):
        """Window X-button -- treat as skip (file stays, watcher unlocks)."""
        self.on_done(renamed=False)
        self.destroy()


# -- Detection prompt ----------------------------------------------------------

class DetectedPrompt(tk.Toplevel):
    """Non-blocking 'New file detected -- rename now?' prompt."""
    def __init__(self, parent, filename, on_yes, on_no):
        super().__init__(parent)
        self.on_yes = on_yes
        self.on_no  = on_no

        self.title("New File Detected")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.grab_set()
        self.focus_force()
        self.protocol("WM_DELETE_WINDOW", self._decline)

        hdr = tk.Frame(self, bg="#2d5c3a")
        hdr.pack(fill="x")
        tk.Label(hdr, text="  New Detailer File Detected",
                 bg="#2d5c3a", fg="white",
                 font=("Segoe UI", 11, "bold"),
                 pady=10, padx=12).pack(anchor="w")

        body = tk.Frame(self, padx=20, pady=14)
        body.pack(fill="both", expand=True)

        tk.Label(body, text=filename,
                 font=("Consolas", 10), fg="#333",
                 wraplength=380).pack(pady=(0, 14))

        tk.Label(body, text="Would you like to rename this file?",
                 font=("Segoe UI", 10)).pack(pady=(0, 14))

        btn_row = tk.Frame(body)
        btn_row.pack()
        tk.Button(btn_row, text="  Yes -- Rename  ",
                  font=("Segoe UI", 10, "bold"),
                  bg="#2d5c3a", fg="white",
                  activebackground="#3d7c4a", activeforeground="white",
                  relief="flat", cursor="hand2", padx=10, pady=4,
                  command=self._accept).pack(side="left", padx=(0, 10))
        tk.Button(btn_row, text="  No -- Skip  ",
                  font=("Segoe UI", 10),
                  relief="flat", cursor="hand2", padx=10, pady=4,
                  command=self._decline).pack(side="left")

        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw-w)//2}+{(sh-h)//2}")

    def _accept(self):
        self.grab_release()
        self.destroy()
        self.on_yes()

    def _decline(self):
        self.grab_release()
        self.destroy()
        self.on_no()


# -- Main watcher app ---------------------------------------------------------

class WatcherApp:
    def __init__(self, root: tk.Tk, watch_folders: list, dump_folder: str,
                 prompt_repeats: bool = True):
        self.root            = root
        self.watch_folders   = watch_folders
        self.dump_folder     = dump_folder
        self.prompt_repeats  = prompt_repeats  # re-prompt when same filename reappears
        self._popup_open     = False
        self._shown          = set()   # filenames already shown (in-flight dedup;
                                       # cleared per-file after handling if prompt_repeats)
        self._pending        = []      # paths that arrived while popup was open
        self._observers      = []
        self._prefill        = {}      # remembered Building/Level/Area/Service
        self._start_observers()
        self.root.protocol("WM_DELETE_WINDOW", self._on_quit)

    def _start_observers(self):
        print(f"[Version]  {VERSION}")
        handler = DetailHandler(self.root, self._try_show)
        for folder in self.watch_folders:
            watch_path = Path(folder)
            watch_path.mkdir(parents=True, exist_ok=True)
            observer = Observer()
            observer.schedule(handler, str(watch_path), recursive=True)
            observer.daemon = True
            observer.start()
            self._observers.append(observer)
            print(f"[Watching] {watch_path}")

    def _on_quit(self):
        print("[Shutdown] Stopping observers...")
        for obs in self._observers:
            obs.stop()
        for obs in self._observers:
            obs.join(timeout=3)
        self.root.destroy()

    def _try_show(self, path: Path):
        if not path.exists():
            print(f"[Skip]     {path.name} -- file no longer exists")
            return
        key = path.name.lower()
        if key in self._shown:
            print(f"[Skip]     {path.name} -- already shown")
            return
        if self._popup_open:
            print(f"[Defer]    {path.name} -- popup open, queuing")
            self._pending.append(path)
            return
        self._shown.add(key)
        self._popup_open = True
        print(f"[Prompt]   asking about {path.name}")
        self.root.after(1, lambda: DetectedPrompt(self.root, path.name,
            on_yes=lambda: self._open_rename(path),
            on_no=lambda: self._decline_rename(path)))

    def _open_rename(self, path):
        print(f"[Popup]    opening for {path.name}")
        self.root.after(1, lambda: RenamePopup(self.root, path, self.dump_folder,
                    self._prefill,
                    on_done=lambda renamed: self._on_popup_done(path)))

    def _decline_rename(self, path):
        print(f"[Skip]     {path.name} -- user declined")
        self._on_popup_done(path)

    def _on_popup_done(self, path):
        self._popup_open = False
        if self.prompt_repeats:
            # Forget this filename so a re-export with the same name prompts again
            self._shown.discard(path.name.lower())
        print(f"[Done]     popup closed")
        while self._pending:
            nxt = self._pending.pop(0)
            if nxt.name.lower() not in self._shown:
                self.root.after(100, self._try_show, nxt)
                break

    def run(self):
        self.root.mainloop()


# -- Entry point ---------------------------------------------------------------

def check_dependencies():
    try:
        import watchdog  # noqa: F401
    except ImportError:
        print("watchdog is not installed.\nRun:  pip install watchdog")
        sys.exit(1)


if __name__ == "__main__":
    check_dependencies()
    root = tk.Tk()
    root.withdraw()
    LauncherWindow(root)
    root.mainloop()
