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
import tkinter.font as tkfont

APP_NAME = "Local AI Manager"
APP_VERSION = "0.1.3"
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


# ------------------------------------------------------------- rounded widgets
# Tkinter only draws square boxes, so cards, buttons and inputs are drawn on a
# Canvas as rounded shapes. Plain standard library, no extra packages.

def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


class RoundedBox(tk.Canvas):
    """A rounded panel. Put widgets inside `.inner`."""

    def __init__(self, parent, fill, outline=None, radius=14, padx=18, pady=16,
                 width=None, height=None):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, bd=0)
        if width:
            self.configure(width=width)
        if height:
            self.configure(height=height)
        self._fill, self._outline, self._radius = fill, outline, radius
        self.inner = _BoxInner(self, bg=fill)
        tk.Frame.pack_configure(self.inner, fill="both", expand=True, padx=padx, pady=pady)
        self.bind("<Configure>", lambda _e: self._redraw())

    def _redraw(self):
        self.delete("shape")
        w, h = self.winfo_width(), self.winfo_height()
        if w > 2 and h > 2:
            _round_rect(self, 0, 0, w - 1, h - 1, self._radius, fill=self._fill,
                        outline=self._outline or self._fill, width=1, tags="shape")
            self.tag_lower("shape")

    def set_outline(self, colour):
        self._outline = colour
        self._redraw()


class _BoxInner(tk.Frame):
    """The inside of a RoundedBox. Placing it (pack/grid) places the whole box,
    so existing layout code keeps working unchanged."""

    def __init__(self, box, **kw):
        super().__init__(box, **kw)
        self.box = box

    def pack(self, *a, **kw):
        return self.box.pack(*a, **kw)
    pack_configure = pack

    def grid(self, *a, **kw):
        return self.box.grid(*a, **kw)
    grid_configure = grid

    def pack_forget(self):
        return self.box.pack_forget()

    def pack_propagate(self, flag=None):
        return self.box.pack_propagate(flag)

    def destroy(self):
        box = self.box
        super().destroy()
        if box.winfo_exists():
            box.destroy()


class RoundButton(tk.Canvas):
    """A rounded button that behaves like tk.Button for the options this app
    uses (text, bg, fg, state, width, font, command, disabledforeground)."""

    _OWN = ("text", "bg", "background", "fg", "foreground", "state", "width", "font",
            "command", "disabledforeground", "hover", "activebackground",
            "activeforeground", "anchor")

    def __init__(self, parent, text, command, bg, fg, hover, font,
                 padx=16, pady=8, radius=11, anchor="center", width=None):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, bd=0,
                         cursor="hand2")
        self._o = {"text": text, "command": command, "bg": bg, "fg": fg, "hover": hover,
                   "font": font, "state": "normal", "width": width, "anchor": anchor,
                   "disabledforeground": fg}
        self._padx, self._pady, self._radius = padx, pady, radius
        self._inside = False
        self._resize()
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", lambda _e: self._hover(True))
        self.bind("<Leave>", lambda _e: self._hover(False))
        self.bind("<ButtonRelease-1>", self._release)

    def _resize(self):
        f = tkfont.Font(font=self._o["font"])
        if self._o["width"]:
            text_w = f.measure("0") * int(self._o["width"])
        else:
            text_w = f.measure(self._o["text"])
        super().configure(width=text_w + 2 * self._padx,
                          height=f.metrics("linespace") + 2 * self._pady)

    def _redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 4:
            return
        o = self._o
        disabled = o["state"] == "disabled"
        colour = o["hover"] if (self._inside and not disabled) else o["bg"]
        _round_rect(self, 0, 0, w - 1, h - 1, self._radius, fill=colour, outline=colour)
        x = self._padx if o["anchor"] == "w" else w / 2
        self.create_text(x, h / 2, text=o["text"], font=o["font"],
                         anchor="w" if o["anchor"] == "w" else "center",
                         fill=o["disabledforeground"] if disabled else o["fg"])

    def _hover(self, inside):
        self._inside = inside
        self.configure(cursor="arrow" if self._o["state"] == "disabled" else "hand2")
        self._redraw()

    def _release(self, event):
        inside = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        if inside and self._o["state"] == "normal" and self._o["command"]:
            self._o["command"]()

    def invoke(self):
        if self._o["state"] == "normal" and self._o["command"]:
            return self._o["command"]()

    def configure(self, cnf=None, **kw):
        if cnf:
            kw.update(cnf)
        resize = False
        for key in list(kw):
            if key in self._OWN:
                value = kw.pop(key)
                key = {"background": "bg", "foreground": "fg",
                       "activebackground": "hover"}.get(key, key)
                if key == "activeforeground":
                    continue
                self._o[key] = str(value) if key == "state" else value
                resize |= key in ("text", "width", "font")
        if kw:
            super().configure(**kw)
        if resize:
            self._resize()
        self._redraw()
    config = configure

    def cget(self, key):
        key = {"background": "bg", "foreground": "fg"}.get(key, key)
        if key in self._o:
            return self._o[key]
        return super().cget(key)

    def __getitem__(self, key):
        return self.cget(key)

    def __setitem__(self, key, value):
        self.configure(**{key: value})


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
    SIDEBAR = "#0e1118"
    BUTTON = "#1d2432"        # secondary buttons: a step lighter than cards
    HOVER = "#262f40"
    PURPLE_HOVER = "#b29dff"
    DIM = "#717c90"           # small section labels (readable, but quiet)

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
        self.pull_pct = None        # download progress (0-100) while downloading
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
        # Model table: no bright frame, quiet headings, comfortable rows.
        style.configure("Treeview", background=self.PANEL2, foreground=self.TEXT,
                        fieldbackground=self.PANEL2, borderwidth=0, rowheight=34,
                        font=("Segoe UI", 10), bordercolor=self.PANEL2,
                        lightcolor=self.PANEL2, darkcolor=self.PANEL2)
        style.configure("Treeview.Heading", background=self.PANEL, foreground=self.MUTED,
                        relief="flat", borderwidth=0, font=("Segoe UI Semibold", 9),
                        padding=(8, 7), bordercolor=self.PANEL, lightcolor=self.PANEL,
                        darkcolor=self.PANEL)
        style.map("Treeview.Heading", background=[("active", self.PANEL)],
                  foreground=[("active", self.TEXT)])
        style.map("Treeview", background=[("selected", self.PURPLE_DARK)],
                  foreground=[("selected", self.TEXT)])
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("TCombobox", fieldbackground=self.PANEL2,
                        background=self.PANEL2, foreground=self.TEXT,
                        arrowcolor=self.TEXT, bordercolor=self.LINE,
                        lightcolor=self.PANEL2, darkcolor=self.PANEL2, padding=(8, 6))
        # A read-only drop-down otherwise turns light grey with pale text.
        style.map("TCombobox",
                  fieldbackground=[("readonly", self.PANEL2)],
                  background=[("readonly", self.PANEL2)],
                  foreground=[("readonly", self.TEXT)],
                  selectbackground=[("readonly", self.PANEL2)],
                  selectforeground=[("readonly", self.TEXT)],
                  bordercolor=[("focus", self.PURPLE)])
        # The list that opens under the drop-down.
        self.option_add("*TCombobox*Listbox.background", self.PANEL2)
        self.option_add("*TCombobox*Listbox.foreground", self.TEXT)
        self.option_add("*TCombobox*Listbox.selectBackground", self.PURPLE_DARK)
        self.option_add("*TCombobox*Listbox.selectForeground", self.TEXT)
        self.option_add("*TCombobox*Listbox.font", ("Segoe UI", 10))
        # Slim purple download progress bar.
        style.configure("Shadow.Horizontal.TProgressbar", troughcolor=self.PANEL2,
                        background=self.PURPLE, bordercolor=self.PANEL2,
                        lightcolor=self.PURPLE, darkcolor=self.PURPLE, thickness=6)

    def _build_shell(self):
        side = self.SIDEBAR
        self.sidebar = tk.Frame(self, bg=side, width=225)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        tk.Frame(self, bg=self.LINE, width=1).pack(side="left", fill="y")   # divider

        brand = tk.Frame(self.sidebar, bg=side)
        brand.pack(fill="x", padx=22, pady=(26, 30))
        title_row = tk.Frame(brand, bg=side)
        title_row.pack(anchor="w")
        indent = 29
        try:
            self.logo_small = tk.PhotoImage(file=str(resource_path("assets/logo_small.png")))
            tk.Label(title_row, image=self.logo_small, bg=side).pack(side="left")
            indent = self.logo_small.width() + 8
            name = "SHADOWBAN"
        except Exception:
            log.warning("Could not load logo_small.png", exc_info=True)
            self.logo_small = None
            name = "◈  SHADOWBAN"
        tk.Label(title_row, text=name, bg=side, fg=self.TEXT,
                 font=("Segoe UI Semibold", 15)).pack(side="left",
                                                      padx=(8 if self.logo_small else 0, 0))
        tk.Label(brand, text="LOCAL AI MANAGER", bg=side, fg=self.PURPLE,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=(indent, 0), pady=(5, 0))

        tk.Label(self.sidebar, text="WORKSPACE", bg=side, fg=self.DIM,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=24, pady=(0, 8))
        self.nav_buttons = {}
        for name in ("Dashboard", "Models", "Chat", "Settings"):
            btn = RoundButton(self.sidebar, name, lambda n=name: self.show_page(n),
                              bg=side, fg=self.MUTED, hover=self.HOVER,
                              font=("Segoe UI", 10), padx=16, pady=10, radius=10,
                              anchor="w")
            btn.pack(fill="x", padx=12, pady=2)
            self.nav_buttons[name] = btn

        bottom = tk.Frame(self.sidebar, bg=side)
        bottom.pack(side="bottom", fill="x", padx=22, pady=22)
        tk.Frame(bottom, bg=self.LINE, height=1).pack(fill="x", pady=(0, 13))
        self.connection_label = tk.Label(bottom, text="●  Checking Ollama…",
                 bg=side, fg=self.MUTED, font=("Segoe UI", 9))
        self.connection_label.pack(anchor="w")
        tk.Label(bottom, text=f"SHADOWBAN  •  BETA {APP_VERSION}",
                 bg=side, fg=self.DIM, font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(8, 0))

        self.main = tk.Frame(self, bg=self.BG)
        self.main.pack(side="left", fill="both", expand=True)
        self.header = tk.Frame(self.main, bg=self.BG)
        self.header.pack(fill="x", padx=34, pady=(26, 20))
        titles = tk.Frame(self.header, bg=self.BG)
        titles.pack(side="left")
        self.page_title = tk.Label(titles, text="", bg=self.BG, fg=self.TEXT,
                                   font=("Segoe UI Semibold", 22))
        self.page_title.pack(anchor="w")
        self.page_subtitle = tk.Label(titles, text="", bg=self.BG, fg=self.MUTED,
                                      font=("Segoe UI", 10))
        self.page_subtitle.pack(anchor="w", pady=(2, 0))
        self.header_right = tk.Frame(self.header, bg=self.BG)
        self.header_right.pack(side="right", anchor="s")
        self.body = tk.Frame(self.main, bg=self.BG)
        self.body.pack(fill="both", expand=True, padx=34, pady=(0, 26))

    def _clear_body(self):
        for widget in self.body.winfo_children():
            widget.destroy()

    def _header_actions(self):
        """Empty the header's right-hand area and return it for page actions."""
        for widget in self.header_right.winfo_children():
            widget.destroy()
        return self.header_right

    def _button(self, parent, text, command, primary=False):
        """One rounded button style everywhere: same height, hover feedback."""
        return RoundButton(parent, text, command,
                           bg=self.PURPLE if primary else self.BUTTON,
                           fg="#0d0b18" if primary else self.TEXT,
                           hover=self.PURPLE_HOVER if primary else self.HOVER,
                           font=("Segoe UI Semibold", 9))

    def _rounded_input(self, parent, padx=12, pady=8, radius=11):
        """Rounded box for text input; its outline turns purple when focused."""
        return RoundedBox(parent, fill=self.PANEL2, outline=self.LINE, radius=radius,
                          padx=padx, pady=pady)

    def _entry(self, parent):
        """Rounded text box. Returns (box_to_place, entry)."""
        box = self._rounded_input(parent)
        entry = tk.Entry(box.inner, bg=self.PANEL2, fg=self.TEXT, insertbackground=self.TEXT,
                         relief="flat", font=("Segoe UI", 10), highlightthickness=0, bd=0)
        entry.pack(fill="x", expand=True)
        entry.bind("<FocusIn>", lambda _e: box.set_outline(self.PURPLE), add="+")
        entry.bind("<FocusOut>", lambda _e: box.set_outline(self.LINE), add="+")
        return box, entry

    def _card(self, parent, padx=20, pady=18, width=None):
        """Rounded card. Returns the inside; placing it places the card."""
        return RoundedBox(parent, fill=self.PANEL, outline=self.LINE, radius=18,
                          padx=padx, pady=pady, width=width).inner

    def _pill(self, parent, text, fg, bg):
        """Small rounded badge, e.g. RUNNING."""
        f = tkfont.Font(font=("Segoe UI", 7, "bold"))
        w, h = f.measure(text) + 14, f.metrics("linespace") + 6
        c = tk.Canvas(parent, width=w, height=h, bg=parent.cget("bg"),
                      highlightthickness=0, bd=0)
        _round_rect(c, 0, 0, w - 1, h - 1, h / 2, fill=bg, outline=bg)
        c.create_text(w / 2, h / 2, text=text, fill=fg, font=f)
        return c

    def _card_title(self, card, title, subtitle=None):
        tk.Label(card, text=title, bg=self.PANEL, fg=self.TEXT,
                 font=("Segoe UI Semibold", 12)).pack(anchor="w")
        if subtitle:
            tk.Label(card, text=subtitle, bg=self.PANEL, fg=self.MUTED,
                     font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 0))

    SUBTITLES = {
        "Dashboard": "Your local AI workspace, at a glance.",
        "Models": "Manage the models installed in your Ollama library.",
        "Chat": "Chat privately with a model on your own PC.",
        "Settings": "Connection, privacy and app information.",
    }

    def show_page(self, name):
        self.current_page = name
        self.page_title.config(text=name)
        self.page_subtitle.config(text=self.SUBTITLES.get(name, ""))
        for key, btn in self.nav_buttons.items():
            active = key == name
            btn.config(bg=self.PURPLE_DARK if active else self.SIDEBAR,
                       hover=self.PURPLE_DARK if active else self.HOVER,
                       fg=self.TEXT if active else self.MUTED,
                       font=("Segoe UI Semibold", 10) if active else ("Segoe UI", 10))
        self._clear_body()
        self._header_actions()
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
                self.pull_status.config(text=status, fg=self._pull_colour(status))
            if status.startswith(("Download complete", "Download failed")):
                self._set_pull_progress(None)
        elif kind == "pull_pct":
            self._set_pull_progress(event[1])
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
        self._button(self._header_actions(), "↻  Refresh", self.refresh_data).pack(side="right")

        stats = tk.Frame(self.body, bg=self.BG)
        stats.pack(fill="x", pady=(0, 18))
        running_count = len(self.running_models)
        status_text, status_colour = {
            "checking": ("CHECKING…", self.MUTED),
            "online": ("ONLINE", self.GREEN),
            "offline": ("OFFLINE", self.RED),
        }[self.ollama_state]
        address = self.settings.get("ollama_url", DEFAULT_URL).replace("http://", "")
        status_sub = {"checking": f"Contacting {address}",
                      "online": f"Connected  ·  {address}",
                      "offline": f"Not reachable  ·  {address}"}[self.ollama_state]
        cards = [
            ("INSTALLED MODELS", str(len(self.models)), "In your Ollama library", self.PURPLE),
            ("CURRENTLY RUNNING", str(running_count), "Loaded in memory now", self.GREEN),
            ("OLLAMA STATUS", status_text, status_sub, status_colour),
        ]
        for i, (label, value, sub, accent) in enumerate(cards):
            card = self._card(stats)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 12, 0))
            stats.grid_columnconfigure(i, weight=1, uniform="stat")
            tk.Label(card, text=label, bg=self.PANEL, fg=self.MUTED,
                     font=("Segoe UI", 8, "bold")).pack(anchor="w")
            value_row = tk.Frame(card, bg=self.PANEL)
            value_row.pack(anchor="w", pady=(8, 2))
            if label == "OLLAMA STATUS":           # coloured dot makes state obvious
                tk.Label(value_row, text="●", bg=self.PANEL, fg=accent,
                         font=("Segoe UI", 14)).pack(side="left", padx=(0, 8))
            value_label = tk.Label(value_row, text=value, bg=self.PANEL, fg=accent,
                                   font=("Segoe UI Semibold", 24))
            value_label.pack(side="left")
            if label == "OLLAMA STATUS":
                self.status_value_label = value_label
            sub_label = tk.Label(card, text=sub, bg=self.PANEL, fg=self.MUTED, anchor="w",
                                 justify="left", font=("Segoe UI", 9))
            sub_label.pack(anchor="w", fill="x")
            card.bind("<Configure>", lambda e, lab=sub_label: lab.config(
                wraplength=max(120, e.width - 4)))

        lower = tk.Frame(self.body, bg=self.BG)
        lower.pack(fill="both", expand=True)
        library = self._card(lower)
        library.pack(side="left", fill="both", expand=True, padx=(0, 12))
        head = tk.Frame(library, bg=self.PANEL)
        head.pack(fill="x", pady=(0, 10))
        tk.Label(head, text="Model library", bg=self.PANEL, fg=self.TEXT,
                 font=("Segoe UI Semibold", 12)).pack(side="left")
        if self.models:
            tk.Label(head, text=f"{len(self.models)} installed", bg=self.PANEL, fg=self.MUTED,
                     font=("Segoe UI", 9)).pack(side="right")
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
            running_names = {m.get("name") for m in self.running_models}
            for n, model in enumerate(self.models[:DASHBOARD_MODEL_LIMIT]):
                if n:
                    tk.Frame(library, bg=self.LINE, height=1).pack(fill="x")
                row = tk.Frame(library, bg=self.PANEL)
                row.pack(fill="x", pady=7)
                name = model.get("name", "Unknown")
                tk.Label(row, text=name, bg=self.PANEL, fg=self.TEXT,
                         font=("Segoe UI", 10)).pack(side="left")
                if name in running_names:
                    self._pill(row, "RUNNING", self.GREEN, "#163528").pack(side="left", padx=(10, 0))
                size = model.get("size", 0) / (1024**3)
                tk.Label(row, text=f"{size:.1f} GB", bg=self.PANEL, fg=self.MUTED,
                         font=("Segoe UI", 9)).pack(side="right")
            extra = len(self.models) - DASHBOARD_MODEL_LIMIT
            if extra > 0:
                more = tk.Label(library, text=f"+ {extra} more  ·  see Models",
                                bg=self.PANEL, fg=self.PURPLE, cursor="hand2",
                                font=("Segoe UI Semibold", 9))
                more.pack(anchor="w", pady=(10, 0))
                more.bind("<Button-1>", lambda _e: self.show_page("Models"))
                self.dashboard_more_label = more
        quick = self._card(lower, width=270)
        quick.pack(side="left", fill="y")
        quick.pack_propagate(False)
        tk.Label(quick, text="Quick actions", bg=self.PANEL, fg=self.TEXT,
                 font=("Segoe UI Semibold", 12)).pack(anchor="w", pady=(0, 12))
        self._button(quick, "Open model library", lambda: self.show_page("Models"), True).pack(fill="x", pady=4)
        self._button(quick, "Start a conversation", lambda: self.show_page("Chat")).pack(fill="x", pady=4)
        self._button(quick, "Connection settings", lambda: self.show_page("Settings")).pack(fill="x", pady=4)
        note = RoundedBox(quick, fill=self.PANEL2, radius=10, padx=12, pady=10).inner
        note.pack(fill="x", side="bottom")
        tk.Label(note, text="Private by default", bg=self.PANEL2, fg=self.TEXT,
                 font=("Segoe UI Semibold", 9)).pack(anchor="w")
        tk.Label(note, text="Prompts stay on your computer\nwhen Ollama runs locally.",
                 bg=self.PANEL2, fg=self.MUTED, font=("Segoe UI", 9),
                 justify="left").pack(anchor="w", pady=(3, 0))

    def _models_page(self):
        self._clear_body()
        self._button(self._header_actions(), "↻  Refresh", self.refresh_data).pack(side="right")
        card = self._card(self.body, padx=16, pady=16)
        card.pack(fill="both", expand=True)
        table = RoundedBox(card, fill=self.PANEL2, outline=self.LINE, radius=10,
                           padx=6, pady=6).inner
        table.pack(fill="both", expand=True)
        cols = ("name", "size", "modified", "status")
        # A small requested height; the table still grows to fill the window,
        # but never pushes the download box off the bottom.
        self.model_tree = ttk.Treeview(table, columns=cols, show="headings", height=3)
        for col, title, width, anchor in [("name", "MODEL", 250, "w"), ("size", "SIZE", 95, "e"),
                                          ("modified", "LAST MODIFIED", 140, "center"),
                                          ("status", "STATUS", 115, "w")]:
            self.model_tree.heading(col, text=title, anchor=anchor)
            self.model_tree.column(col, width=width, anchor=anchor)
        self.model_tree.tag_configure("odd", background="#141924")
        self.model_tree.tag_configure("running", foreground=self.GREEN)
        self.model_tree.pack(fill="both", expand=True)
        self.model_tree.bind("<<TreeviewSelect>>", lambda _e: self._update_selection_hint())
        self._fill_model_tree()
        actions = tk.Frame(card, bg=self.PANEL)
        actions.pack(fill="x", pady=(14, 0))
        self._button(actions, "Use in Chat", self.use_selected_model, True).pack(side="left", padx=(0, 8))
        self._button(actions, "Unload from memory", self.unload_selected).pack(side="left")
        self.selection_hint = tk.Label(actions, text="", bg=self.PANEL, fg=self.MUTED,
                                       font=("Segoe UI", 9))
        self.selection_hint.pack(side="right")
        self._update_selection_hint()

        pull = self._card(self.body, padx=20, pady=16)
        pull.pack(fill="x", pady=(14, 0))
        self._card_title(pull, "Download a model",
                         "Type a model name from ollama.com/library, for example qwen3.5:4b or llama3.2:3b.")
        row = tk.Frame(pull, bg=self.PANEL)
        row.pack(fill="x", pady=(10, 0))
        box, self.pull_entry = self._entry(row)
        box.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.pull_entry.insert(0, "qwen3.5:4b")
        self.pull_entry.bind("<Return>", lambda _e: self.pull_model())
        self._button(row, "Download", self.pull_model, True).pack(side="right", fill="y")
        status_row = tk.Frame(pull, bg=self.PANEL)
        status_row.pack(fill="x", pady=(9, 0))
        self.pull_status = tk.Label(status_row, text=self.pull_status_text, bg=self.PANEL,
                                    fg=self._pull_colour(self.pull_status_text),
                                    font=("Segoe UI", 9))
        self.pull_status.pack(side="left")
        self.pull_progress = ttk.Progressbar(status_row, style="Shadow.Horizontal.TProgressbar",
                                             length=200, maximum=100, value=self.pull_pct)
        if self.pull_pct is not None and 0 < self.pull_pct < 100:
            self.pull_progress.pack(side="right")

    def _pull_colour(self, text):
        if text.startswith("Download complete"):
            return self.GREEN
        if text.startswith("Download failed"):
            return self.RED
        if text.startswith(("Starting", "pulling", "downloading", "verifying", "writing")):
            return self.PURPLE
        return self.MUTED

    def _set_pull_progress(self, pct):
        self.pull_pct = pct
        if not self._widget_alive("pull_progress"):
            return
        if pct is not None and 0 < pct < 100:
            self.pull_progress.config(value=pct)
            if not self.pull_progress.winfo_manager():   # not placed yet
                self.pull_progress.pack(side="right")
        else:
            self.pull_progress.pack_forget()

    def _update_selection_hint(self):
        if not self._widget_alive("selection_hint"):
            return
        model = self.selected_tree_model()
        self.selection_hint.config(
            text=f"Selected:  {model}" if model else "Select a model to use it in Chat or unload it.",
            fg=self.TEXT if model else self.MUTED)

    def _fill_model_tree(self):
        """(Re)load the model table without rebuilding the page, keeping the
        user's selection."""
        selected = self.selected_tree_model()
        self.model_tree.delete(*self.model_tree.get_children())
        running_names = {m.get("name") for m in self.running_models}
        for n, item in enumerate(self.models):
            name = item.get("name", "")
            size = item.get("size", 0) / (1024**3)
            running = name in running_names
            status = "●  Running" if running else "Ready"
            # Ollama's /api/tags calls this field "modified_at".
            modified = item.get("modified_at") or item.get("modified") or "—"
            tags = (["odd"] if n % 2 else []) + (["running"] if running else [])
            row = self.model_tree.insert("", "end", tags=tags, values=(
                name, f"{size:.2f} GB", modified[:10], status
            ))
            if name == selected:
                self.model_tree.selection_set(row)
        self._update_selection_hint()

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
        self.pull_status.config(text=self.pull_status_text, fg=self.PURPLE)
        def worker():
            log.info("Download started: %s", model)
            try:
                def progress(item):
                    status = item.get("status", "Downloading")
                    total = item.get("total", 0)
                    completed = item.get("completed", 0)
                    pct = f" — {completed/total*100:.0f}%" if total else ""
                    self.events.put(("pull", status + pct))
                    if total:
                        self.events.put(("pull_pct", completed / total * 100))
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
        actions = self._header_actions()
        start_model = self.chat_model if self.messages else self.selected_model
        self.model_var = tk.StringVar(value=start_model)
        self._button(actions, "+  New chat", self.new_chat).pack(side="right")
        self.model_combo = ttk.Combobox(actions, textvariable=self.model_var, state="readonly",
                                        width=24, font=("Segoe UI", 10))
        self.model_combo.pack(side="right", padx=(0, 10), ipady=2)
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_selected)
        tk.Label(actions, text="MODEL", bg=self.BG, fg=self.DIM,
                 font=("Segoe UI", 8, "bold")).pack(side="right", padx=(0, 8))
        self._update_model_choices()
        self.chat_card = self._card(self.body, padx=16, pady=16)
        self.chat_card.pack(fill="both", expand=True)
        convo = RoundedBox(self.chat_card, fill=self.PANEL2, radius=12, padx=6, pady=6).inner
        convo.pack(fill="both", expand=True)
        self.chat_text = tk.Text(convo, bg=self.PANEL2, fg=self.TEXT,
                                 insertbackground=self.TEXT, relief="flat", wrap="word",
                                 font=("Segoe UI", 10), padx=20, pady=16, height=6,
                                 highlightthickness=0, state="disabled")
        self.chat_text.pack(fill="both", expand=True)
        # Labels sit a little above each message; long replies get line spacing.
        self.chat_text.tag_configure("user", foreground=self.PURPLE,
                                     font=("Segoe UI Semibold", 9), spacing1=6, spacing3=3)
        self.chat_text.tag_configure("assistant", foreground=self.GREEN,
                                     font=("Segoe UI Semibold", 9), spacing1=6, spacing3=3)
        self.chat_text.tag_configure("body", foreground=self.TEXT, spacing2=4,
                                     rmargin=40, font=("Segoe UI", 10))
        self.chat_text.tag_configure("note", foreground=self.MUTED, font=("Segoe UI", 9, "italic"))
        composer = tk.Frame(self.chat_card, bg=self.PANEL)
        composer.pack(fill="x", pady=(14, 0))
        self.send_button = self._button(composer, "Send  ➤", self.send_chat, True)
        self.send_button.config(disabledforeground="#8a82b0", width=9)
        self.send_button.pack(side="right", fill="y")
        input_box = self._rounded_input(composer, padx=10, pady=8, radius=12)
        self.chat_input = tk.Text(input_box.inner, height=3, bg=self.PANEL2, fg=self.TEXT,
                                  insertbackground=self.TEXT, relief="flat", wrap="word",
                                  font=("Segoe UI", 10), padx=4, pady=2, bd=0,
                                  highlightthickness=0)
        self.chat_input.pack(fill="both", expand=True)
        self.chat_input.bind("<FocusIn>", lambda _e: input_box.set_outline(self.PURPLE), add="+")
        self.chat_input.bind("<FocusOut>", lambda _e: input_box.set_outline(self.LINE), add="+")
        input_box.pack(side="left", fill="x", expand=True, padx=(0, 10))
        # Enter sends; Shift+Enter adds a new line.
        self.chat_input.bind("<Return>", lambda _e: (self.send_chat(), "break")[1])
        self.chat_input.bind("<Shift-Return>", lambda _e: None)
        self.chat_status = tk.Label(self.chat_card, text="", bg=self.PANEL, fg=self.DIM,
                                    font=("Segoe UI", 9))
        self.chat_status.pack(anchor="w", pady=(8, 0))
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
                self.send_button.config(state="disabled", text="Replying…", bg=self.PURPLE_DARK)
            else:
                self.send_button.config(state="normal", text="Send  ➤", bg=self.PURPLE,
                                        hover=self.PURPLE_HOVER)
        if self._widget_alive("chat_status"):
            if self.chat_busy:
                self.chat_status.config(text=f"●  {self.chat_model} is replying…", fg=self.PURPLE)
            else:
                self.chat_status.config(text="Enter to send  ·  Shift+Enter for a new line",
                                        fg=self.DIM)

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
        conn = self._card(self.body, padx=22, pady=20)
        conn.pack(fill="x")
        self._card_title(conn, "Ollama connection",
                         "Where Local AI Manager finds your Ollama server.")
        tk.Label(conn, text="SERVER ADDRESS", bg=self.PANEL, fg=self.DIM,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(16, 6))
        box, self.url_entry = self._entry(conn)
        box.pack(fill="x")
        self.url_entry.insert(0, self.settings.get("ollama_url", DEFAULT_URL))
        tk.Label(conn, text=f"Default for Ollama on this PC: {DEFAULT_URL}",
                 bg=self.PANEL, fg=self.MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(6, 0))
        buttons = tk.Frame(conn, bg=self.PANEL)
        buttons.pack(anchor="w", pady=(14, 0))
        self._button(buttons, "Save connection", self.save_connection, True).pack(side="left")
        self._button(buttons, "Use default", self._use_default_url).pack(side="left", padx=(8, 0))

        lower = tk.Frame(self.body, bg=self.BG)
        lower.pack(fill="x", pady=(14, 0))
        lower.grid_columnconfigure(0, weight=1, uniform="settings")
        lower.grid_columnconfigure(1, weight=1, uniform="settings")
        privacy = self._card(lower, padx=22, pady=20)
        privacy.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        self._card_title(privacy, "Privacy & data")
        folder = str(app_folder())
        wrapping = []
        for line in ("Chats run through your own Ollama. No accounts, no tracking.",
                     "Chat history is not saved when you close the app.",
                     "The error log never contains your chat messages."):
            lab = tk.Label(privacy, text="•  " + line, bg=self.PANEL, fg=self.MUTED,
                           justify="left", anchor="w", font=("Segoe UI", 9))
            lab.pack(anchor="w", fill="x", pady=(6, 0))
            wrapping.append(lab)
        tk.Label(privacy, text="APP DATA FOLDER", bg=self.PANEL, fg=self.DIM,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(14, 4))
        lab = tk.Label(privacy, text=folder, bg=self.PANEL, fg=self.TEXT, justify="left",
                       anchor="w", font=("Segoe UI", 9))
        lab.pack(anchor="w", fill="x")
        wrapping.append(lab)
        privacy.bind("<Configure>", lambda e: [w.config(wraplength=max(150, e.width - 6))
                                               for w in wrapping])
        about = self._card(lower, padx=22, pady=20)
        about.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        self._card_title(about, "About")
        tk.Label(about, text=f"Local AI Manager  {APP_VERSION}  (beta)", anchor="w",
                 bg=self.PANEL, fg=self.TEXT, font=("Segoe UI Semibold", 10)).pack(anchor="w", fill="x", pady=(10, 0))
        desc = tk.Label(about, text="A local-first Windows app for managing and chatting "
                        "with AI models through Ollama.", bg=self.PANEL, fg=self.MUTED,
                        justify="left", anchor="w", font=("Segoe UI", 9))
        desc.pack(anchor="w", fill="x", pady=(4, 0))
        about.bind("<Configure>", lambda e: desc.config(wraplength=max(150, e.width - 6)))
        tk.Label(about, text="Report bugs or get updates:", bg=self.PANEL, fg=self.MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w", pady=(14, 0))
        tk.Label(about, text="github.com/shadowbansoftware20-dotcom/\nLocal-AI-Manager",
                 bg=self.PANEL, fg=self.PURPLE, font=("Segoe UI", 9),
                 justify="left").pack(anchor="w", pady=(2, 0))

    def _use_default_url(self):
        self.url_entry.delete(0, "end")
        self.url_entry.insert(0, DEFAULT_URL)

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
