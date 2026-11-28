"""
Tests for SHADOWBAN Local AI Manager.

Run from the project folder:
    python -m unittest discover -s tests -v

No real Ollama needed: tests talk to tests/fake_ollama.py.
Settings are written to a temporary folder, never your real %APPDATA%.

Tests marked "BUG" describe the CORRECT behaviour. They are expected to
FAIL on v0.1.0 and PASS once the bug is fixed.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

# Keep settings out of the real %APPDATA% before importing the app.
_TMP = tempfile.mkdtemp(prefix="shadowban_test_")
os.environ["APPDATA"] = _TMP

import logging  # noqa: E402

import app  # noqa: E402
from fake_ollama import FakeOllama  # noqa: E402

# Tests trigger errors on purpose; keep the app's error log out of the output.
app.log.addHandler(logging.NullHandler())
app.log.propagate = False

try:
    import tkinter as tk
    tk.Tk().destroy()
    HAVE_GUI = True
except Exception:
    HAVE_GUI = False


# --------------------------------------------------------------------------
# Client-level tests (no window needed)
# --------------------------------------------------------------------------
class ClientTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeOllama()
        self.url = self.fake.__enter__()
        self.client = app.OllamaClient(self.url)

    def tearDown(self):
        self.fake.__exit__(None, None, None)

    def test_tags_lists_installed_models(self):
        names = [m["name"] for m in self.client.tags()["models"]]
        self.assertEqual(names, ["good-model"])

    def test_good_pull_reports_progress(self):
        seen = []
        self.client.pull("good-model", seen.append)
        self.assertEqual(seen[-1].get("status"), "success")

    def test_good_chat_streams_reply(self):
        pieces = []
        self.client.chat_stream("good-model", [{"role": "user", "content": "hi"}],
                                pieces.append)
        self.assertEqual("".join(pieces), "Hello there.")

    def test_BUG2_failed_pull_raises(self):
        """A pull that streams an error line must raise, not finish quietly."""
        with self.assertRaises(Exception):
            self.client.pull("missing-model", lambda item: None)

    def test_BUG2b_failed_chat_raises(self):
        """A chat that streams an error line must raise, not return an empty reply."""
        with self.assertRaises(Exception):
            self.client.chat_stream("missing-model",
                                    [{"role": "user", "content": "hi"}],
                                    lambda piece: None)

    def test_failed_pull_carries_ollamas_message(self):
        with self.assertRaises(app.OllamaError) as ctx:
            self.client.pull("missing-model", lambda item: None)
        self.assertIn("file does not exist", str(ctx.exception))

    def test_http_404_chat_gives_ollamas_message(self):
        with self.assertRaises(app.OllamaError) as ctx:
            self.client.chat_stream("notfound-model",
                                    [{"role": "user", "content": "hi"}],
                                    lambda piece: None)
        self.assertIn("not found", str(ctx.exception))

    def test_offline_server_explained_clearly(self):
        dead = app.OllamaClient("http://127.0.0.1:9")  # nothing listens here
        with self.assertRaises(Exception) as ctx:
            dead.tags()
        msg = app.describe_error(ctx.exception, dead.base_url)
        self.assertIn("Could not reach Ollama", msg)


# --------------------------------------------------------------------------
# Privacy: the log file must never contain chat text
# --------------------------------------------------------------------------
class LogPrivacyTests(unittest.TestCase):
    def test_chat_text_never_written_to_log(self):
        before = list(app.log.handlers)
        app.setup_logging()
        file_handler = [h for h in app.log.handlers if h not in before][0]
        secret = "my-private-message-12345"
        try:
            with FakeOllama() as url:
                client = app.OllamaClient(url)
                for model in ("good-model", "notfound-model"):
                    try:
                        client.chat_stream(model, [{"role": "user", "content": secret}],
                                           lambda piece: None)
                    except app.OllamaError as exc:
                        app.log.exception("Chat failed with model %s", model)
        finally:
            app.log.removeHandler(file_handler)
            file_handler.close()
        text = (app.app_folder() / "app.log").read_text(encoding="utf-8")
        self.assertIn("Starting Local AI Manager", text)
        self.assertNotIn(secret, text)


# --------------------------------------------------------------------------
# Settings tests
# --------------------------------------------------------------------------
class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.path = app.config_path()
        self.backup = self.path.with_name("settings.corrupt.json")
        for p in (self.path, self.backup):
            if p.exists():
                p.unlink()

    def test_missing_file_gives_defaults(self):
        self.assertEqual(app.load_settings(), app.DEFAULT_SETTINGS)

    def test_save_then_load_round_trip(self):
        app.save_settings({"ollama_url": "http://example:1", "last_model": "m"})
        self.assertEqual(app.load_settings()["last_model"], "m")

    def test_corrupt_file_is_backed_up_not_lost(self):
        self.path.write_text("{ this is not json", encoding="utf-8")
        self.assertEqual(app.load_settings(), app.DEFAULT_SETTINGS)
        self.assertTrue(self.backup.exists())
        self.assertEqual(self.backup.read_text(encoding="utf-8"), "{ this is not json")

    def test_old_file_missing_keys_gets_defaults_filled_in(self):
        self.path.write_text('{"ollama_url": "http://example:1"}', encoding="utf-8")
        loaded = app.load_settings()
        self.assertEqual(loaded["ollama_url"], "http://example:1")
        self.assertEqual(loaded["last_model"], "")


# --------------------------------------------------------------------------
# GUI tests (real ShadowbanApp window, unchanged app.py)
# --------------------------------------------------------------------------
@unittest.skipUnless(HAVE_GUI, "Tkinter display not available")
class GuiTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeOllama()
        self.url = self.fake.__enter__()
        app.save_settings({"ollama_url": self.url, "last_model": ""})
        # Auto-answer "Yes" to confirmations and record pop-ups instead of
        # blocking on them.
        self.popups = []
        self._orig = (app.messagebox.askyesno, app.messagebox.showerror,
                      app.messagebox.showinfo)
        app.messagebox.askyesno = lambda *a, **k: True
        app.messagebox.showerror = lambda *a, **k: self.popups.append(("error", a))
        app.messagebox.showinfo = lambda *a, **k: self.popups.append(("info", a))

        self.win = app.ShadowbanApp()
        self.win.withdraw()
        # Record exceptions Tk would normally just print.
        self.callback_errors = []
        self.win.report_callback_exception = (
            lambda exc, val, tb: self.callback_errors.append(repr(val)))
        self.pump(1.0)  # let the initial refresh finish

    def tearDown(self):
        (app.messagebox.askyesno, app.messagebox.showerror,
         app.messagebox.showinfo) = self._orig
        # Cancel the app's repeating timer so closing the test window is quiet.
        for job in self.win.tk.splitlist(self.win.tk.call("after", "info")):
            self.win.after_cancel(job)
        self.win.destroy()
        self.fake.__exit__(None, None, None)

    def pump(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.win.update()
            time.sleep(0.02)

    def event_loop_alive(self):
        """Send a harmless marker event and check the app processes it."""
        marker = [{"name": "__marker__", "size": 0}]
        self.win.events.put(("data", marker, [], None))
        self.pump(0.5)
        return any(m.get("name") == "__marker__" for m in self.win.models)

    def test_startup_connects_to_fake_ollama(self):
        self.assertEqual([m["name"] for m in self.win.models], ["good-model"])
        self.assertIn("connected", self.win.connection_label.cget("text"))

    def test_event_loop_alive_normally(self):
        self.assertTrue(self.event_loop_alive())

    def test_BUG1_leaving_models_page_during_download_keeps_app_alive(self):
        """Start a download, switch page mid-download: the app must keep working."""
        self.win.show_page("Models")
        self.win.pull_entry.delete(0, "end")
        self.win.pull_entry.insert(0, "slow-model")
        self.win.pull_model()
        self.pump(0.2)
        self.win.show_page("Dashboard")      # user navigates away
        self.pump(2.5)                       # download keeps streaming
        alive = self.event_loop_alive()
        self.assertTrue(alive, "Event loop stopped. Tk errors: %s" % self.callback_errors)

    def test_BUG2_failed_download_not_reported_complete(self):
        """A failed download must not show 'Download complete'."""
        # Record every status message the app posts. (Checking the label
        # afterwards is not enough: a page refresh resets it a moment later.)
        posted = []
        original_put = self.win.events.put
        def recording_put(event):
            if event[0] == "pull":
                posted.append(event[1])
            original_put(event)
        self.win.events.put = recording_put

        self.win.show_page("Models")
        self.win.pull_entry.delete(0, "end")
        self.win.pull_entry.insert(0, "missing-model")
        self.win.pull_model()
        self.pump(1.5)
        said_complete = [s for s in posted if "complete" in s.lower()]
        self.assertEqual(said_complete, [],
                         "App reported success after a failed download. "
                         "Statuses posted: %r" % posted)

    def start_download(self, name, seconds):
        self.win.show_page("Models")
        self.win.pull_entry.delete(0, "end")
        self.win.pull_entry.insert(0, name)
        self.win.pull_model()
        self.pump(seconds)

    def test_failed_download_tells_user_why(self):
        self.start_download("missing-model", 1.5)
        self.assertIn("Download failed", self.win.pull_status.cget("text"))
        errors = [p for p in self.popups if p[0] == "error"]
        self.assertTrue(errors, "No error pop-up shown")
        self.assertIn("file does not exist", errors[-1][1][1])

    def test_good_download_reports_complete(self):
        self.start_download("good-model", 1.5)
        self.assertEqual(self.win.pull_status.cget("text"), "Download complete: good-model")
        self.assertEqual([p for p in self.popups if p[0] == "error"], [])

    def test_models_refresh_keeps_selection_and_typed_name(self):
        self.win.show_page("Models")
        first = self.win.model_tree.get_children()[0]
        self.win.model_tree.selection_set(first)
        self.win.pull_entry.delete(0, "end")
        self.win.pull_entry.insert(0, "my-typed-model")
        self.win.refresh_data()
        self.pump(1.0)
        self.assertEqual(self.win.selected_tree_model(), "good-model")
        self.assertEqual(self.win.pull_entry.get(), "my-typed-model")

    def test_download_status_survives_leaving_and_returning(self):
        self.start_download("slow-model", 0.3)
        self.win.show_page("Chat")
        self.pump(2.5)
        self.win.show_page("Models")
        self.assertEqual(self.win.pull_status.cget("text"), "Download complete: slow-model")

    def test_chat_reply_appears(self):
        self.win.show_page("Chat")
        self.win.model_var.set("good-model")
        self.win.chat_input.insert("1.0", "hi")
        self.win.send_chat()
        self.pump(1.0)
        self.assertIn("Hello there.", self.win.chat_text.get("1.0", "end"))

    def test_chat_with_missing_model_shows_real_reason(self):
        self.win.show_page("Chat")
        self.win.model_var.set("notfound-model")
        self.win.chat_input.insert("1.0", "hi")
        self.win.send_chat()
        self.pump(1.0)
        errors = [p for p in self.popups if p[0] == "error"]
        self.assertTrue(errors, "No error pop-up shown")
        self.assertIn("not found", errors[-1][1][1])

    def test_models_table_shows_modified_date(self):
        self.win.show_page("Models")
        first = self.win.model_tree.get_children()[0]
        self.assertEqual(self.win.model_tree.item(first, "values")[2], "2026-11-01")

    def test_download_status_visible_at_default_window_size(self):
        self.win.deiconify()
        self.win.geometry("1180x760")
        self.win.show_page("Models")
        self.pump(0.5)
        status = self.win.pull_status
        bottom = status.winfo_rooty() + status.winfo_height()
        window_bottom = self.win.winfo_rooty() + self.win.winfo_height()
        self.assertTrue(status.winfo_ismapped())
        self.assertLessEqual(bottom, window_bottom, "Download status is cut off")

    def test_dashboard_says_how_many_more_models(self):
        many = [{"name": f"m{i}", "size": 0} for i in range(10)]
        self.win.events.put(("data", many, [], None))
        self.pump(0.5)
        self.assertEqual(self.win.dashboard_more_label.cget("text"),
                         "+ 3 more  ·  see Models")


if __name__ == "__main__":
    unittest.main(verbosity=2)
