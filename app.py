"""
SHADOWBAN — Local AI Manager
A polished Windows desktop companion for Ollama.
Python 3.10+ | Standard library only
"""

from __future__ import annotations

import json
import logging
import os
import queue
import sys
import threading
import urllib.request
import urllib.error
from logging.handlers import RotatingFileHandler
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

APP_NAME = "Local AI Manager"
APP_VERSION = "0.1.2"
COMPANY = "SHADOWBAN"
DEFAULT_URL = "http://localhost:11434"
DEFAULT_SETTINGS = {"ollama_url": DEFAULT_URL, "last_model": ""}
DASHBOARD_MODEL_LIMIT = 7

log = logging.getLogger("shadowban")


def app_folder() -> Path:
    root = Path(os.environ.get("APPDATA", Path.home()))
    folder = root / "Shadowban" / "LocalAIManager"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def resource_path(relative: str) -> Path:
    """Find a bundled file both when run from source and inside the .exe
    (PyInstaller unpacks bundled files to sys._MEIPASS)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relative


def config_path() -> Path:
    return app_folder() / "settings.json"


def setup_logging():
    """Write errors and key events to app.log. Chat text is never logged."""
    handler = RotatingFileHandler(app_folder() / "app.log", maxBytes=1_000_000,
                                  backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.info("Starting %s %s", APP_NAME, APP_VERSION)


def load_settings():
    path = config_path()
    if not path.exists():
        return dict(DEFAULT_SETTINGS)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("settings file is not a JSON object")
    except Exception:
        # Keep the broken file for inspection instead of silently overwriting it.
        backup = path.with_name("settings.corrupt.json")
        log.exception("Could not read settings; moving it to %s", backup.name)
        try:
            path.replace(backup)
        except OSError:
            log.exception("Could not back up the broken settings file")
        return dict(DEFAULT_SETTINGS)
    return {**DEFAULT_SETTINGS, **data}


def save_settings(data):
    config_path().write_text(json.dumps(data, indent=2), encoding="utf-8")


class OllamaError(Exception):
    """An error message reported by the Ollama server itself."""


class _ChatCancelled(Exception):
    """Raised inside a chat stream to stop it when a new chat is started."""


def _error_from_http(exc: urllib.error.HTTPError) -> OllamaError:
    """Turn an HTTP error into Ollama's own message where possible."""
    try:
        message = json.loads(exc.read().decode("utf-8")).get("error")
    except Exception:
        message = None
    return OllamaError(message or f"Ollama returned HTTP {exc.code} {exc.reason}")


def describe_error(exc, url):
    """A short, honest explanation of what went wrong, for the user."""
    if isinstance(exc, OllamaError):
        return str(exc)
    if isinstance(exc, TimeoutError):
        return "Ollama took too long to respond."
    if isinstance(exc, urllib.error.URLError):
        return f"Could not reach Ollama at {url}. Check that Ollama is running."
    return str(exc) or exc.__class__.__name__


class OllamaClient:
    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")

    def _open(self, req, timeout):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            raise _error_from_http(exc) from exc

    def _stream_lines(self, endpoint, payload, timeout=3600):
        """Yield each JSON line of a streamed reply. Raises OllamaError if
        Ollama reports an error inside the stream."""
        req = urllib.request.Request(
            self.base_url + endpoint, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST"
        )
        with self._open(req, timeout) as response:
            for raw in response:
                if raw.strip():
                    item = json.loads(raw.decode("utf-8"))
                    if item.get("error"):
                        raise OllamaError(item["error"])
                    yield item

    def request(self, endpoint, payload=None, timeout=20):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + endpoint,
            data=data,
            headers={"Content-Type": "application/json"},
            method="GET" if payload is None else "POST",
        )
        with self._open(req, timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def tags(self):
        return self.request("/api/tags")

    def running(self):
        return self.request("/api/ps")

    def show(self, model):
        return self.request("/api/show", {"name": model})

    def pull(self, model, callback):
        for item in self._stream_lines("/api/pull", {"name": model, "stream": True}):
            callback(item)

    def chat_stream(self, model, messages, callback):
        payload = {"model": model, "messages": messages, "stream": True}
        for item in self._stream_lines("/api/chat", payload):
            piece = item.get("message", {}).get("content", "")
            if piece:
                callback(piece)

    def unload(self, model):
        return self.request("/api/generate", {
            "model": model, "prompt": "", "keep_alive": 0
        }, timeout=60)


class ShadowbanApp(tk.Tk):
    BG = "#0b0d12"
    PANEL = "#121620"
    PANEL2 = "#171d29"
    LINE = "#252d3b"
    TEXT = "#eef2fa"
    MUTED = "#8994a8"
    PURPLE = "#9b7cff"
    PURPLE_DARK = "#32265c"
    GREEN = "#55d6a0"
    RED = "#ff6b78"

    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} | {COMPANY}")
        self.geometry("1180x760")
        self.minsize(940, 620)
        self.configure(bg=self.BG)
        self._set_icon()
        self.settings = load_settings()
        self.client = OllamaClient(self.settings.get("ollama_url", DEFAULT_URL))
        self.models = []
        self.running_models = []
        self.current_page = "Dashboard"
        self.selected_model = self.settings.get("last_model", "")
        self.messages = []          # the current conversation (memory only)
        self.chat_model = None      # model the current conversation is with
        self.chat_id = 0            # changes on every new chat
        self.chat_busy = False      # a reply is streaming in
        self.chat_partial = ""      # reply text received so far
        self.chat_notice = None     # grey note shown at the top of the chat
        self.ollama_state = "checking"  # "checking", "online" or "offline"
        self.pull_status_text = "Enter an Ollama model name, then select Download."
        self.events = queue.Queue()
        self._build_style()
        self._build_shell()
        self.show_page("Dashboard")
        self.after(100, self._process_events)
        self.refresh_data()

    def _set_icon(self):
        """Use the SHADOWBAN icon instead of Tk's feather, on the window and
        on pop-ups. A missing icon must never stop the app from starting."""
        self.icon_image = None
        try:
            self.icon_image = tk.PhotoImage(file=str(resource_path("assets/icon.png")))
            self.iconphoto(True, self.icon_image)    # True: also new windows
        except Exception:
            log.warning("Could not load icon.png", exc_info=True)
        if sys.platform == "win32":
            try:
                # "default" makes Windows pop-ups use it too.
                self.iconbitmap(default=str(resource_path("assets/icon.ico")))
            except Exception:
                log.warning("Could not load icon.ico", exc_info=True)

    def _build_style(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Treeview", background=self.PANEL2, foreground=self.TEXT,
                        fieldbackground=self.PANEL2, borderwidth=0, rowheight=34,
                        font=("Segoe UI", 10))
        style.configure("Treeview.Heading", background=self.PANEL, foreground=self.MUTED,
                        relief="flat", font=("Segoe UI Semibold", 9))
        style.map("Treeview", background=[("selected", self.PURPLE_DARK)],
                  foreground=[("selected", self.TEXT)])
        style.configure("TCombobox", fieldbackground=self.PANEL2,
                        background=self.PANEL2, foreground=self.TEXT,
                        arrowcolor=self.TEXT)
        # A read-only drop-down otherwise turns light grey with pale text.
        style.map("TCombobox",
                  fieldbackground=[("readonly", self.PANEL2)],
                  background=[("readonly", self.PANEL2)],
                  foreground=[("readonly", self.TEXT)],
                  selectbackground=[("readonly", self.PANEL2)],
                  selectforeground=[("readonly", self.TEXT)])
        # The list that opens under the drop-down.
        self.option_add("*TCombobox*Listbox.background", self.PANEL2)
        self.option_add("*TCombobox*Listbox.foreground", self.TEXT)
        self.option_add("*TCombobox*Listbox.selectBackground", self.PURPLE_DARK)
        self.option_add("*TCombobox*Listbox.selectForeground", self.TEXT)
        self.option_add("*TCombobox*Listbox.font", ("Segoe UI", 10))

    def _build_shell(self):
        self.sidebar = tk.Frame(self, bg="#0e1118", width=225)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        brand = tk.Frame(self.sidebar, bg="#0e1118")
        brand.pack(fill="x", padx=22, pady=(26, 30))
        title_row = tk.Frame(brand, bg="#0e1118")
        title_row.pack(anchor="w")
        indent = 29
        try:
            self.logo_small = tk.PhotoImage(file=str(resource_path("assets/logo_small.png")))
            tk.Label(title_row, image=self.logo_small, bg="#0e1118").pack(side="left")
            indent = self.logo_small.width() + 8
            name = "SHADOWBAN"
        except Exception:
            log.warning("Could not load logo_small.png", exc_info=True)
            self.logo_small = None
            name = "◈  SHADOWBAN"
        tk.Label(title_row, text=name, bg="#0e1118", fg=self.TEXT,
                 font=("Segoe UI Semibold", 15)).pack(side="left",
                                                      padx=(8 if self.logo_small else 0, 0))
        tk.Label(brand, text="LOCAL AI MANAGER", bg="#0e1118", fg=self.PURPLE,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=(indent, 0), pady=(5, 0))

        tk.Label(self.sidebar, text="WORKSPACE", bg="#0e1118", fg="#606b7e",
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=22, pady=(0, 10))
        self.nav_buttons = {}
        for name, glyph in [("Dashboard", "▦"), ("Models", "◫"), ("Chat", "◉"), ("Settings", "⚙")]:
            btn = tk.Button(self.sidebar, text=f"   {glyph}    {name}", anchor="w",
                            command=lambda n=name: self.show_page(n),
                            bg="#0e1118", fg=self.MUTED, activebackground=self.PANEL2,
                            activeforeground=self.TEXT, relief="flat", bd=0,
                            font=("Segoe UI", 10), padx=12, pady=12, cursor="hand2")
            btn.pack(fill="x", padx=12, pady=2)
            self.nav_buttons[name] = btn

        bottom = tk.Frame(self.sidebar, bg="#0e1118")
        bottom.pack(side="bottom", fill="x", padx=22, pady=22)
        tk.Frame(bottom, bg=self.LINE, height=1).pack(fill="x", pady=(0, 13))
        self.connection_label = tk.Label(bottom, text="●  Checking Ollama…",
                 bg="#0e1118", fg=self.MUTED, font=("Segoe UI", 9))
        self.connection_label.pack(anchor="w")
        tk.Label(bottom, text=f"SHADOWBAN  •  BUILD {APP_VERSION}",
                 bg="#0e1118", fg="#586274", font=("Segoe UI", 7, "bold")).pack(anchor="w", pady=(9, 0))

        self.main = tk.Frame(self, bg=self.BG)
        self.main.pack(side="left", fill="both", expand=True)
        self.header = tk.Frame(self.main, bg=self.BG)
        self.header.pack(fill="x", padx=34, pady=(27, 20))
        self.page_title = tk.Label(self.header, text="", bg=self.BG, fg=self.TEXT,
                                   font=("Segoe UI Semibold", 23))
        self.page_title.pack(side="left")
        self.header_right = tk.Frame(self.header, bg=self.BG)
        self.header_right.pack(side="right")
        self.body = tk.Frame(self.main, bg=self.BG)
        self.body.pack(fill="both", expand=True, padx=34, pady=(0, 28))

    def _clear_body(self):
        for widget in self.body.winfo_children():
            widget.destroy()

    def _button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command,
                         bg=self.PURPLE if primary else self.PANEL2,
                         fg="#101018" if primary else self.TEXT,
                         activebackground="#b19cff" if primary else self.LINE,
                         activeforeground=self.TEXT if not primary else "#101018",
                         relief="flat", bd=0, padx=16, pady=9,
                         font=("Segoe UI Semibold", 9), cursor="hand2")

    def _card(self, parent, padx=18, pady=17):
        return tk.Frame(parent, bg=self.PANEL, highlightbackground=self.LINE,
                        highlightthickness=1, padx=padx, pady=pady)

    def show_page(self, name):
        self.current_page = name
        self.page_title.config(text=name)
        for key, btn in self.nav_buttons.items():
            btn.config(bg=self.PURPLE_DARK if key == name else "#0e1118",
                       fg=self.TEXT if key == name else self.MUTED)
        self._clear_body()
        for w in self.header_right.winfo_children():
            w.destroy()
        if name == "Dashboard":
            self._dashboard()
        elif name == "Models":
            self._models_page()
        elif name == "Chat":
            self._chat_page()
        else:
            self._settings_page()

    def refresh_data(self):
        def worker():
            try:
                tags = self.client.tags().get("models", [])
                running = self.client.running().get("models", [])
                self.events.put(("data", tags, running, None))
            except Exception as exc:
                log.warning("Could not reach Ollama at %s: %s", self.client.base_url, exc)
                self.events.put(("data", [], [], str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _widget_alive(self, name):
        """True if the widget stored as self.<name> still exists on screen.
        Pages are destroyed when you switch away, so always check first."""
        widget = getattr(self, name, None)
        return widget is not None and bool(widget.winfo_exists())

    def _process_events(self):
        # Runs every 100 ms on the UI thread. One bad event must never stop
        # the loop, otherwise the whole app stops updating.
        try:
            while True:
                try:
                    event = self.events.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle_event(event)
                except Exception:
                    log.exception("Error while handling UI event %r", event[0])
        finally:
            self.after(100, self._process_events)

    def _handle_event(self, event):
        kind = event[0]
        if kind == "data":
            _, self.models, self.running_models, error = event
            self.ollama_state = "offline" if error else "online"
            if error:
                self.connection_label.config(text="●  Ollama offline", fg=self.RED)
            else:
                self.connection_label.config(text="●  Ollama connected", fg=self.GREEN)
            if self.current_page == "Dashboard":
                self._dashboard()
            elif self.current_page == "Models":
                if self._widget_alive("model_tree"):
                    self._fill_model_tree()   # update in place, keep the page
                else:
                    self._models_page()
            elif self.current_page == "Chat":
                self._update_model_choices()
        elif kind == "pull":
            _, status = event
            self.pull_status_text = status    # remembered for when you come back
            if self._widget_alive("pull_status"):
                self.pull_status.config(text=status)
        elif kind == "chat_piece":
            self._on_chat_piece(event[1], event[2])
        elif kind == "chat_done":
            self._on_chat_done(event[1])
        elif kind == "chat_failed":
            self._on_chat_failed(event[1], event[2])
        elif kind == "error":
            messagebox.showerror("SHADOWBAN", event[1])

    def _dashboard(self):
        self._clear_body()
        top = tk.Frame(self.body, bg=self.BG)
        top.pack(fill="x", pady=(0, 20))
        tk.Label(top, text="Your local AI workspace, at a glance.",
                 bg=self.BG, fg=self.MUTED, font=("Segoe UI", 10)).pack(side="left")
        self._button(top, "↻  Refresh", self.refresh_data).pack(side="right")

        stats = tk.Frame(self.body, bg=self.BG)
        stats.pack(fill="x", pady=(0, 20))
        running_count = len(self.running_models)
        status_text, status_colour = {
            "checking": ("CHECKING…", self.MUTED),
            "online": ("ONLINE", self.GREEN),
            "offline": ("OFFLINE", self.RED),
        }[self.ollama_state]
        cards = [
            ("INSTALLED MODELS", str(len(self.models)), "Available in your library", self.PURPLE),
            ("CURRENTLY RUNNING", str(running_count), "Loaded in Ollama memory", self.GREEN),
            ("OLLAMA STATUS", status_text,
             self.settings.get("ollama_url", DEFAULT_URL), status_colour),
        ]
        for i, (label, value, sub, accent) in enumerate(cards):
            card = self._card(stats)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 10, 0))
            stats.grid_columnconfigure(i, weight=1)
            tk.Label(card, text=label, bg=self.PANEL, fg=self.MUTED,
                     font=("Segoe UI", 8, "bold")).pack(anchor="w")
            value_label = tk.Label(card, text=value, bg=self.PANEL, fg=accent,
                                   font=("Segoe UI Semibold", 25))
            value_label.pack(anchor="w", pady=(9, 1))
            if label == "OLLAMA STATUS":
                self.status_value_label = value_label
            tk.Label(card, text=sub, bg=self.PANEL, fg=self.MUTED,
                     font=("Segoe UI", 8)).pack(anchor="w")

        lower = tk.Frame(self.body, bg=self.BG)
        lower.pack(fill="both", expand=True)
        library = self._card(lower)
        library.pack(side="left", fill="both", expand=True, padx=(0, 10))
        tk.Label(library, text="Model library", bg=self.PANEL, fg=self.TEXT,
                 font=("Segoe UI Semibold", 13)).pack(anchor="w")
        tk.Label(library, text="Your installed Ollama models", bg=self.PANEL,
                 fg=self.MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(3, 14))
        if not self.models:
            empty_text = {
                "checking": "Connecting to Ollama…",
                "online": "No models installed yet.\nDownload one from the Models page.",
                "offline": "Can't reach Ollama.\nCheck that Ollama is running, "
                           "or change the address in Settings.",
            }[self.ollama_state]
            tk.Label(library, text=empty_text,
                     bg=self.PANEL, fg=self.MUTED, justify="left",
                     font=("Segoe UI", 10)).pack(anchor="w", pady=12)
        else:
            for model in self.models[:DASHBOARD_MODEL_LIMIT]:
                row = tk.Frame(library, bg=self.PANEL)
                row.pack(fill="x", pady=6)
                tk.Label(row, text="◉", bg=self.PANEL, fg=self.PURPLE,
                         font=("Segoe UI", 12)).pack(side="left", padx=(0, 9))
                tk.Label(row, text=model.get("name", "Unknown"), bg=self.PANEL,
                         fg=self.TEXT, font=("Segoe UI", 9)).pack(side="left")
                size = model.get("size", 0) / (1024**3)
                tk.Label(row, text=f"{size:.1f} GB", bg=self.PANEL, fg=self.MUTED,
                         font=("Segoe UI", 8)).pack(side="right")
            extra = len(self.models) - DASHBOARD_MODEL_LIMIT
            if extra > 0:
                more = tk.Label(library, text=f"+ {extra} more  ·  see Models",
                                bg=self.PANEL, fg=self.PURPLE, cursor="hand2",
                                font=("Segoe UI", 9))
                more.pack(anchor="w", pady=(8, 0))
                more.bind("<Button-1>", lambda _e: self.show_page("Models"))
                self.dashboard_more_label = more
        quick = self._card(lower, padx=18)
        quick.pack(side="left", fill="y", padx=(10, 0))
        tk.Label(quick, text="Quick actions", bg=self.PANEL, fg=self.TEXT,
                 font=("Segoe UI Semibold", 13)).pack(anchor="w", pady=(0, 13))
        self._button(quick, "Open model library", lambda: self.show_page("Models"), True).pack(fill="x", pady=5)
        self._button(quick, "Start a conversation", lambda: self.show_page("Chat")).pack(fill="x", pady=5)
        self._button(quick, "Connection settings", lambda: self.show_page("Settings")).pack(fill="x", pady=5)
        tk.Label(quick, text="Your prompts stay on your\ncomputer when using local Ollama.",
                 bg=self.PANEL, fg=self.MUTED, font=("Segoe UI", 8),
                 justify="left").pack(anchor="w", pady=(22, 0))

    def _models_page(self):
        self._clear_body()
        toolbar = tk.Frame(self.body, bg=self.BG)
        toolbar.pack(fill="x", pady=(0, 14))
        tk.Label(toolbar, text="Manage the models installed in your Ollama library.",
                 bg=self.BG, fg=self.MUTED, font=("Segoe UI", 9)).pack(side="left")
        self._button(toolbar, "↻ Refresh", self.refresh_data).pack(side="right")
        card = self._card(self.body, padx=14, pady=14)
        card.pack(fill="both", expand=True)
        cols = ("name", "size", "modified", "status")
        # A small requested height; the table still grows to fill the window,
        # but no longer pushes the download box off the bottom.
        self.model_tree = ttk.Treeview(card, columns=cols, show="headings", height=6)
        for col, title, width in [("name", "MODEL", 360), ("size", "SIZE", 120),
                                  ("modified", "LAST MODIFIED", 190), ("status", "STATUS", 130)]:
            self.model_tree.heading(col, text=title)
            self.model_tree.column(col, width=width, anchor="w")
        self.model_tree.pack(fill="both", expand=True)
        self._fill_model_tree()
        actions = tk.Frame(card, bg=self.PANEL)
        actions.pack(fill="x", pady=(13, 0))
        self._button(actions, "Use in Chat", self.use_selected_model, True).pack(side="left", padx=(0, 8))
        self._button(actions, "Unload from memory", self.unload_selected).pack(side="left")
        pull = self._card(self.body, padx=16, pady=13)
        pull.pack(fill="x", pady=(14, 0))
        tk.Label(pull, text="Download a model", bg=self.PANEL, fg=self.TEXT,
                 font=("Segoe UI Semibold", 11)).pack(anchor="w")
        row = tk.Frame(pull, bg=self.PANEL)
        row.pack(fill="x", pady=(9, 0))
        self.pull_entry = tk.Entry(row, bg=self.PANEL2, fg=self.TEXT, insertbackground=self.TEXT,
                                   relief="flat", font=("Segoe UI", 10))
        self.pull_entry.pack(side="left", fill="x", expand=True, ipady=9, padx=(0, 9))
        self.pull_entry.insert(0, "qwen3.5:4b")
        self._button(row, "Download", self.pull_model, True).pack(side="right")
        self.pull_status = tk.Label(pull, text=self.pull_status_text,
                                    bg=self.PANEL, fg=self.MUTED, font=("Segoe UI", 8))
        self.pull_status.pack(anchor="w", pady=(8, 0))

    def _fill_model_tree(self):
        """(Re)load the model table without rebuilding the page, keeping the
        user's selection."""
        selected = self.selected_tree_model()
        self.model_tree.delete(*self.model_tree.get_children())
        running_names = {m.get("name") for m in self.running_models}
        for item in self.models:
            name = item.get("name", "")
            size = item.get("size", 0) / (1024**3)
            status = "Running" if name in running_names else "Ready"
            # Ollama's /api/tags calls this field "modified_at".
            modified = item.get("modified_at") or item.get("modified") or "—"
            row = self.model_tree.insert("", "end", values=(
                name, f"{size:.2f} GB", modified[:10], status
            ))
            if name == selected:
                self.model_tree.selection_set(row)

    def selected_tree_model(self):
        if not self._widget_alive("model_tree"):
            return None
        selection = self.model_tree.selection()
        return self.model_tree.item(selection[0], "values")[0] if selection else None

    def use_selected_model(self):
        model = self.selected_tree_model()
        if not model:
            messagebox.showinfo("Select a model", "Choose a model from the list first.")
            return
        self.selected_model = model
        self.settings["last_model"] = model
        save_settings(self.settings)
        self.show_page("Chat")

    def unload_selected(self):
        model = self.selected_tree_model()
        if not model:
            messagebox.showinfo("Select a model", "Choose a model from the list first.")
            return
        if not messagebox.askyesno("Unload model", f"Unload {model} from memory?"):
            return
        def worker():
            try:
                self.client.unload(model)
                log.info("Unloaded model %s", model)
                self.events.put(("data", self.client.tags().get("models", []),
                                 self.client.running().get("models", []), None))
            except Exception as exc:
                log.exception("Unload failed for %s", model)
                self.events.put(("error", f"Could not unload {model}: "
                                          f"{describe_error(exc, self.client.base_url)}"))
        threading.Thread(target=worker, daemon=True).start()

    def pull_model(self):
        model = self.pull_entry.get().strip()
        if not model:
            return
        if not messagebox.askyesno("Download model",
                f"Download {model} using Ollama?\n\nModel downloads can be several GB and use disk space."):
            return
        self.pull_status_text = f"Starting download: {model}"
        self.pull_status.config(text=self.pull_status_text)
        def worker():
            log.info("Download started: %s", model)
            try:
                def progress(item):
                    status = item.get("status", "Downloading")
                    total = item.get("total", 0)
                    completed = item.get("completed", 0)
                    pct = f" — {completed/total*100:.0f}%" if total else ""
                    self.events.put(("pull", status + pct))
                # pull() raises if Ollama reports an error, so reaching the
                # next line means the download really finished.
                self.client.pull(model, progress)
            except Exception as exc:
                reason = describe_error(exc, self.client.base_url)
                log.exception("Download failed: %s", model)
                self.events.put(("pull", f"Download failed: {reason}"))
                self.events.put(("error", f"Could not download {model}:\n{reason}"))
                return
            log.info("Download complete: %s", model)
            self.events.put(("pull", f"Download complete: {model}"))
            self.refresh_data()
        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------ Chat
    # The conversation lives in self.messages. The chat screen is always drawn
    # from that same list, so what you see is exactly what gets sent to the
    # model. Changing model or pressing "New chat" starts a fresh conversation.

    def _chat_page(self):
        self._clear_body()
        top = tk.Frame(self.body, bg=self.BG)
        top.pack(fill="x", pady=(0, 12))
        tk.Label(top, text="Chat privately with a model running on your own machine.",
                 bg=self.BG, fg=self.MUTED, font=("Segoe UI", 9)).pack(side="left")
        start_model = self.chat_model if self.messages else self.selected_model
        self.model_var = tk.StringVar(value=start_model)
        self.model_combo = ttk.Combobox(top, textvariable=self.model_var, state="readonly", width=30)
        self.model_combo.pack(side="right")
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_selected)
        self._button(top, "+  New chat", self.new_chat).pack(side="right", padx=(0, 10))
        self._update_model_choices()
        self.chat_card = self._card(self.body, padx=14, pady=14)
        self.chat_card.pack(fill="both", expand=True)
        self.chat_text = tk.Text(self.chat_card, bg=self.PANEL2, fg=self.TEXT,
                                 insertbackground=self.TEXT, relief="flat", wrap="word",
                                 font=("Segoe UI", 10), padx=14, pady=12,
                                 state="disabled")
        self.chat_text.pack(fill="both", expand=True)
        self.chat_text.tag_configure("user", foreground=self.PURPLE, font=("Segoe UI Semibold", 10))
        self.chat_text.tag_configure("assistant", foreground=self.GREEN, font=("Segoe UI Semibold", 10))
        self.chat_text.tag_configure("body", foreground=self.TEXT)
        self.chat_text.tag_configure("note", foreground=self.MUTED, font=("Segoe UI", 9, "italic"))
        composer = tk.Frame(self.chat_card, bg=self.PANEL)
        composer.pack(fill="x", pady=(12, 0))
        self.chat_input = tk.Text(composer, height=3, bg=self.PANEL2, fg=self.TEXT,
                                  insertbackground=self.TEXT, relief="flat", wrap="word",
                                  font=("Segoe UI", 10), padx=10, pady=8)
        self.chat_input.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.send_button = self._button(composer, "Send  ➤", self.send_chat, True)
        self.send_button.config(disabledforeground="#3a3550")
        self.send_button.pack(side="right", fill="y")
        self._render_chat()
        self._update_send_state()

    def _update_model_choices(self):
        if self._widget_alive("model_combo"):
            names = [m.get("name", "") for m in self.models]
            self.model_combo["values"] = names
            if self.model_var.get() not in names and names:
                self.model_var.set(names[0])

    def _render_chat(self):
        """Redraw the whole chat screen from self.messages."""
        if not self._widget_alive("chat_text"):
            return
        t = self.chat_text
        t.config(state="normal")
        t.delete("1.0", "end")
        if self.chat_notice:
            t.insert("end", self.chat_notice + "\n\n", "note")
        if not self.messages and not self.chat_busy:
            chosen = self.model_var.get() if self._widget_alive("model_combo") else ""
            hint = (f"Send a message to start chatting with {chosen}." if chosen
                    else "Choose a model, then send a message to begin.")
            t.insert("end", "SHADOWBAN\n", "assistant")
            t.insert("end", hint + "\n\n", "body")
        model_label = f"LOCAL MODEL  ·  {self.chat_model}"
        for message in self.messages:
            if message["role"] == "user":
                t.insert("end", "YOU\n", "user")
            else:
                t.insert("end", model_label + "\n", "assistant")
            t.insert("end", message["content"] + "\n\n", "body")
        if self.chat_busy:                       # reply still streaming in
            t.insert("end", model_label + "\n", "assistant")
            t.insert("end", self.chat_partial, "body")
        t.see("end")
        t.config(state="disabled")

    def _update_send_state(self):
        if self._widget_alive("send_button"):
            if self.chat_busy:
                self.send_button.config(state="disabled", text="Replying…")
            else:
                self.send_button.config(state="normal", text="Send  ➤")

    def new_chat(self, notice=None):
        """Forget the current conversation. A reply still streaming for the
        old conversation is stopped and thrown away."""
        self.chat_id += 1
        self.messages = []
        self.chat_busy = False
        self.chat_partial = ""
        self.chat_notice = notice
        self._render_chat()
        self._update_send_state()

    def _switched_model_notice(self, model):
        return (f"Switched to {model}. New chat started, so the previous "
                f"conversation was not sent to this model.")

    def _on_model_selected(self, _event=None):
        model = self.model_var.get()
        self.selected_model = model
        self.settings["last_model"] = model
        save_settings(self.settings)
        if (self.messages or self.chat_busy) and model != self.chat_model:
            self.new_chat(notice=self._switched_model_notice(model))

    def send_chat(self):
        if self.chat_busy:
            return
        model = self.model_var.get().strip()
        prompt = self.chat_input.get("1.0", "end").strip()
        if not model:
            messagebox.showwarning("No model", "Install or select an Ollama model first.")
            return
        if not prompt:
            return
        # Safety net: never send one model's conversation to another model.
        if self.messages and model != self.chat_model:
            self.new_chat(notice=self._switched_model_notice(model))
        self.chat_model = model
        self.chat_input.delete("1.0", "end")
        self.messages.append({"role": "user", "content": prompt})
        self.chat_busy = True
        self.chat_partial = ""
        self._render_chat()
        self._update_send_state()

        history = [dict(m) for m in self.messages]   # exactly what is on screen
        chat_id = self.chat_id

        def worker():
            def on_piece(piece):
                if chat_id != self.chat_id:      # "New chat" was pressed
                    raise _ChatCancelled()
                self.events.put(("chat_piece", chat_id, piece))
            try:
                self.client.chat_stream(model, history, on_piece)
            except _ChatCancelled:
                log.info("Discarded a reply from %s: a new chat was started", model)
                return
            except Exception as exc:
                log.exception("Chat failed with model %s", model)
                self.events.put(("chat_failed", chat_id,
                                 describe_error(exc, self.client.base_url)))
                return
            self.events.put(("chat_done", chat_id))
        threading.Thread(target=worker, daemon=True).start()

    def _on_chat_piece(self, chat_id, piece):
        if chat_id != self.chat_id or not self.chat_busy:
            return
        self.chat_partial += piece
        if self._widget_alive("chat_text"):
            self.chat_text.config(state="normal")
            self.chat_text.insert("end", piece, "body")
            self.chat_text.see("end")
            self.chat_text.config(state="disabled")

    def _on_chat_done(self, chat_id):
        if chat_id != self.chat_id or not self.chat_busy:
            return
        self.messages.append({"role": "assistant", "content": self.chat_partial})
        self.chat_busy = False
        self.chat_partial = ""
        self._render_chat()
        self._update_send_state()

    def _on_chat_failed(self, chat_id, reason):
        if chat_id != self.chat_id:
            return
        # Take the unanswered message back out of the conversation so it is
        # not resent later, and put it back in the box so it can be retried.
        prompt = self.messages.pop()["content"] if self.messages else ""
        self.chat_busy = False
        self.chat_partial = ""
        self._render_chat()
        self._update_send_state()
        if prompt and self._widget_alive("chat_input") and \
                not self.chat_input.get("1.0", "end").strip():
            self.chat_input.insert("1.0", prompt)
        messagebox.showerror("SHADOWBAN", "Chat failed:\n" + reason)

    def _settings_page(self):
        self._clear_body()
        tk.Label(self.body, text="Connect Local AI Manager to your Ollama server.",
                 bg=self.BG, fg=self.MUTED, font=("Segoe UI", 10)).pack(anchor="w", pady=(0, 18))
        card = self._card(self.body)
        card.pack(fill="x")
        tk.Label(card, text="Ollama connection", bg=self.PANEL, fg=self.TEXT,
                 font=("Segoe UI Semibold", 13)).pack(anchor="w")
        tk.Label(card, text="Server address", bg=self.PANEL, fg=self.MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w", pady=(18, 7))
        self.url_entry = tk.Entry(card, bg=self.PANEL2, fg=self.TEXT, insertbackground=self.TEXT,
                                  relief="flat", font=("Segoe UI", 10))
        self.url_entry.pack(fill="x", ipady=10)
        self.url_entry.insert(0, self.settings.get("ollama_url", DEFAULT_URL))
        self._button(card, "Save connection", self.save_connection, True).pack(anchor="w", pady=(14, 0))
        info = self._card(self.body)
        info.pack(fill="x", pady=(16, 0))
        tk.Label(info, text="About Local AI Manager", bg=self.PANEL, fg=self.TEXT,
                 font=("Segoe UI Semibold", 12)).pack(anchor="w")
        tk.Label(info, text=f"SHADOWBAN Local AI Manager {APP_VERSION}\n"
                 "A local-first desktop interface for Ollama.\n"
                 "Your model files and conversations are managed by your local Ollama installation.",
                 bg=self.PANEL, fg=self.MUTED, justify="left",
                 font=("Segoe UI", 9), pady=8).pack(anchor="w")

    def save_connection(self):
        url = self.url_entry.get().strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            messagebox.showwarning("Invalid address", "Enter an address starting with http:// or https://")
            return
        self.settings["ollama_url"] = url
        save_settings(self.settings)
        self.client = OllamaClient(url)
        self.refresh_data()
        messagebox.showinfo("Saved", "Ollama connection settings saved.")

if __name__ == "__main__":
    setup_logging()
    if sys.platform == "win32":
        try:
            # Show our icon in the taskbar instead of Python's.
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "Shadowban.LocalAIManager")
        except Exception:
            log.warning("Could not set the taskbar app ID", exc_info=True)
    app = ShadowbanApp()
    # Log any unexpected error from a button or timer instead of losing it.
    app.report_callback_exception = (
        lambda exc, val, tb: log.error("Unhandled UI error", exc_info=(exc, val, tb)))
    app.mainloop()
