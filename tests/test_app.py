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

import gc  # noqa: E402
import logging  # noqa: E402
import threading  # noqa: E402

import app  # noqa: E402
import fake_ollama  # noqa: E402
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
        self.assertEqual(names, ["good-model", "other-model"])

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
class GuiBase(unittest.TestCase):
    """Starts the real app against the fake server. Holds no tests itself."""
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
        # Let the app's background work (downloads, chat replies, refreshes)
        # finish first. If a background thread held the last reference to
        # this window, Python would clean it up from the wrong thread and Tk
        # would crash the whole test run.
        self.win.new_chat()                     # stops any streaming reply
        deadline = time.time() + 10
        while time.time() < deadline and any(
                t.is_alive() and "(worker)" in t.name for t in threading.enumerate()):
            self.pump(0.05)
        # Cancel the app's repeating timer so closing the test window is quiet.
        for job in self.win.tk.splitlist(self.win.tk.call("after", "info")):
            self.win.after_cancel(job)
        self.win.destroy()
        del self.win
        gc.collect()                            # clean up here, on the main thread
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


@unittest.skipUnless(HAVE_GUI, "Tkinter display not available")
class GuiTests(GuiBase):
    def test_startup_connects_to_fake_ollama(self):
        self.assertEqual([m["name"] for m in self.win.models], ["good-model", "other-model"])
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

    def test_dashboard_status_online_is_green(self):
        self.assertEqual(self.win.status_value_label.cget("text"), "ONLINE")
        self.assertEqual(self.win.status_value_label.cget("fg"), self.win.GREEN)

    def test_dashboard_status_offline_is_red_not_green(self):
        self.win.events.put(("data", [], [], "connection refused"))
        self.pump(0.5)
        self.assertEqual(self.win.status_value_label.cget("text"), "OFFLINE")
        self.assertEqual(self.win.status_value_label.cget("fg"), self.win.RED)

    def test_dashboard_status_while_checking_is_not_green(self):
        self.win.ollama_state = "checking"
        self.win.show_page("Dashboard")
        self.assertEqual(self.win.status_value_label.cget("text"), "CHECKING…")
        self.assertNotEqual(self.win.status_value_label.cget("fg"), self.win.GREEN)

    def test_model_dropdown_is_dark_and_readable(self):
        style = app.ttk.Style(self.win)
        field = dict(style.map("TCombobox", "fieldbackground"))
        text = dict(style.map("TCombobox", "foreground"))
        self.assertEqual(str(field.get("readonly")), self.win.PANEL2)
        self.assertEqual(str(text.get("readonly")), self.win.TEXT)

    def test_dashboard_says_how_many_more_models(self):
        many = [{"name": f"m{i}", "size": 0} for i in range(10)]
        self.win.events.put(("data", many, [], None))
        self.pump(0.5)
        self.assertEqual(self.win.dashboard_more_label.cget("text"),
                         "+ 3 more  ·  see Models")



# --------------------------------------------------------------------------
# Chat history (v0.1.2): what's on screen must be exactly what gets sent
# --------------------------------------------------------------------------
@unittest.skipUnless(HAVE_GUI, "Tkinter display not available")
class ChatTests(GuiBase):
    def setUp(self):
        super().setUp()
        fake_ollama.CHAT_REQUESTS.clear()
        self.win.show_page("Chat")

    def say(self, text, model=None, wait=1.0):
        if model:
            self.win.model_var.set(model)
        self.win.chat_input.delete("1.0", "end")
        self.win.chat_input.insert("1.0", text)
        self.win.send_chat()
        self.pump(wait)

    def pick_model(self, model):
        """Pick a model the way a user does: through the drop-down."""
        self.win.model_var.set(model)
        self.win.model_combo.event_generate("<<ComboboxSelected>>")
        self.pump(0.2)

    def screen(self):
        return self.win.chat_text.get("1.0", "end")

    def last_sent(self):
        return [m["content"] for m in fake_ollama.CHAT_REQUESTS[-1]["messages"]]

    def test_no_blank_line_between_label_and_reply(self):
        self.say("hi", "good-model")
        self.assertIn("LOCAL MODEL  ·  good-model\nHello there.", self.screen())

    def test_conversation_still_shown_after_leaving_and_returning(self):
        self.say("first question", "good-model")
        self.win.show_page("Dashboard")
        self.win.show_page("Chat")
        self.assertIn("first question", self.screen())
        self.assertIn("Hello there.", self.screen())
        self.assertEqual(self.win.model_var.get(), "good-model")

    def test_what_is_sent_matches_the_screen(self):
        """THE v0.1.1 BUG: leave Chat, come back, and old hidden messages
        were still sent. Now everything sent must be visible."""
        self.say("message one", "good-model")
        self.win.show_page("Models")
        self.win.show_page("Chat")
        self.say("message two")
        sent = self.last_sent()
        self.assertEqual(sent, ["message one", "Hello there.", "message two"])
        for content in sent:
            self.assertIn(content, self.screen())

    def test_switching_model_starts_a_new_chat(self):
        self.say("secret for good-model", "good-model")
        self.pick_model("other-model")
        self.assertNotIn("secret for good-model", self.screen())
        self.assertIn("Switched to other-model", self.screen())
        self.say("hello other")
        self.assertEqual(fake_ollama.CHAT_REQUESTS[-1]["model"], "other-model")
        self.assertEqual(self.last_sent(), ["hello other"])

    def test_model_change_without_dropdown_event_is_still_safe(self):
        self.say("secret for good-model", "good-model")
        self.win.model_var.set("other-model")   # changed some other way
        self.say("hello other")
        self.assertEqual(self.last_sent(), ["hello other"])

    def test_new_chat_button_clears_everything(self):
        self.say("old topic", "good-model")
        self.win.new_chat()
        self.assertNotIn("old topic", self.screen())
        self.assertEqual(self.win.messages, [])
        self.say("new topic")
        self.assertEqual(self.last_sent(), ["new topic"])

    def test_new_chat_during_a_reply_throws_the_old_reply_away(self):
        self.say("long answer please", "slow-chat", wait=0.5)
        self.assertTrue(self.win.chat_busy)
        self.win.new_chat()
        self.pump(3.0)                          # old reply would still arrive
        self.assertEqual(self.win.messages, [])
        self.assertNotIn("slow part", self.screen())
        self.assertEqual(str(self.win.send_button.cget("state")), "normal")

    def test_cannot_send_again_while_reply_is_streaming(self):
        self.say("one", "slow-chat", wait=0.3)
        self.assertEqual(str(self.win.send_button.cget("state")), "disabled")
        self.say("two", wait=0.1)
        self.assertEqual(len(fake_ollama.CHAT_REQUESTS), 1)
        self.win.new_chat()

    def test_leaving_chat_while_reply_streams_keeps_the_reply(self):
        self.say("tell me", "slow-chat", wait=0.4)
        self.win.show_page("Dashboard")
        self.pump(3.0)
        self.win.show_page("Chat")
        self.assertFalse(self.win.chat_busy)
        self.assertIn("slow part 7.", self.screen())
        self.assertEqual(self.win.messages[-1]["role"], "assistant")

    def test_failed_message_is_not_resent_later(self):
        self.say("lost message", "notfound-model")
        self.assertEqual(self.win.messages, [])
        self.assertEqual(self.win.chat_input.get("1.0", "end").strip(), "lost message",
                         "Failed message should go back in the box for retrying")
        self.win.chat_input.delete("1.0", "end")
        self.say("hello", "good-model")
        self.assertEqual(self.last_sent(), ["hello"])

    def test_no_saved_history_after_restart(self):
        """We do NOT claim saved history: a new window starts empty."""
        self.say("hi", "good-model")
        settings_text = app.config_path().read_text(encoding="utf-8")
        self.assertNotIn("hi", json_values(settings_text))


@unittest.skipUnless(HAVE_GUI, "Tkinter display not available")
class PolishTests(GuiBase):
    """v0.1.3 UI polish: new controls work and nothing gets duplicated."""

    def test_header_actions_not_duplicated_by_refresh(self):
        self.win.show_page("Dashboard")
        for _ in range(3):
            self.win.events.put(("data", self.win.models, [], None))
            self.pump(0.3)
        self.assertEqual(len(self.win.header_right.winfo_children()), 1)

    def test_chat_header_has_one_picker_after_refresh(self):
        self.win.show_page("Chat")
        before = len(self.win.header_right.winfo_children())
        self.win.events.put(("data", self.win.models, [], None))
        self.pump(0.3)
        self.assertEqual(len(self.win.header_right.winfo_children()), before)

    def test_page_subtitle_changes_with_page(self):
        self.win.show_page("Models")
        self.assertIn("Manage the models", self.win.page_subtitle.cget("text"))
        self.win.show_page("Settings")
        self.assertIn("Connection", self.win.page_subtitle.cget("text"))

    def test_enter_key_sends_message(self):
        fake_ollama.CHAT_REQUESTS.clear()
        self.win.deiconify()
        self.win.show_page("Chat")
        self.win.model_var.set("good-model")
        self.win.chat_input.insert("1.0", "hello by enter")
        self.win.chat_input.focus_force()
        self.pump(0.2)
        self.win.chat_input.event_generate("<Return>")
        self.pump(1.0)
        self.assertEqual(len(fake_ollama.CHAT_REQUESTS), 1)
        self.assertEqual(fake_ollama.CHAT_REQUESTS[-1]["messages"][-1]["content"], "hello by enter")

    def test_chat_status_line(self):
        self.win.show_page("Chat")
        self.assertIn("Enter to send", self.win.chat_status.cget("text"))

    def test_download_status_is_colour_coded(self):
        self.win.show_page("Models")
        self.win.pull_entry.delete(0, "end")
        self.win.pull_entry.insert(0, "good-model")
        self.win.pull_model()
        self.pump(1.5)
        self.assertEqual(self.win.pull_status.cget("fg"), self.win.GREEN)
        self.win.pull_entry.delete(0, "end")
        self.win.pull_entry.insert(0, "missing-model")
        self.win.pull_model()
        self.pump(1.5)
        self.assertEqual(self.win.pull_status.cget("fg"), self.win.RED)

    def test_progress_bar_during_download_then_hidden(self):
        self.win.show_page("Models")
        self.win.pull_entry.delete(0, "end")
        self.win.pull_entry.insert(0, "slow-model")
        self.win.pull_model()
        self.pump(1.0)                       # fake server has sent 10% then 60%
        self.assertEqual(self.win.pull_progress.winfo_manager(), "pack")
        self.assertGreater(float(self.win.pull_progress.cget("value")), 0)
        self.pump(1.5)                       # finished
        self.assertEqual(self.win.pull_progress.winfo_manager(), "")

    def test_selection_hint_names_selected_model(self):
        self.win.show_page("Models")
        self.assertIn("Select a model", self.win.selection_hint.cget("text"))
        self.win.model_tree.selection_set(self.win.model_tree.get_children()[0])
        self.pump(0.2)
        self.assertEqual(self.win.selection_hint.cget("text"), "Selected:  good-model")

    def test_use_default_fills_address_without_saving(self):
        self.win.show_page("Settings")
        saved = app.load_settings()["ollama_url"]
        self.win.url_entry.delete(0, "end")
        self.win.url_entry.insert(0, "http://example:1")
        self.win._use_default_url()
        self.assertEqual(self.win.url_entry.get(), app.DEFAULT_URL)
        self.assertEqual(app.load_settings()["ollama_url"], saved)

    def test_no_characters_tk_cannot_draw(self):
        source = (PROJECT / "app.py").read_text(encoding="utf-8")
        self.assertEqual([c for c in source if ord(c) > 0xFFFF], [])


def json_values(text):
    import json
    return [str(v) for v in json.loads(text).values()]


@unittest.skipUnless(HAVE_GUI, "Tkinter display not available")
class IconTests(GuiBase):
    def test_icon_files_exist(self):
        self.assertTrue(app.resource_path("assets/icon.png").exists())
        self.assertTrue(app.resource_path("assets/icon.ico").exists())

    def test_window_icon_loaded(self):
        self.assertIsNotNone(self.win.icon_image)

    def test_sidebar_logo_loaded(self):
        self.assertTrue(app.resource_path("assets/logo_small.png").exists())
        self.assertIsNotNone(self.win.logo_small)

    def test_build_script_bundles_every_asset_the_app_loads(self):
        script = (app.resource_path("build_exe.bat")).read_text(encoding="utf-8")
        for name in ("icon.png", "icon.ico", "logo_small.png"):
            self.assertIn(f"assets\\{name};assets", script)


if __name__ == "__main__":
    unittest.main(verbosity=2)
