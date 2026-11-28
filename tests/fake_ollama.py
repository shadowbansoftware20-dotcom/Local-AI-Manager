"""
A tiny fake Ollama server for testing Local AI Manager without real Ollama.

It answers the same endpoints the app uses (/api/tags, /api/ps, /api/pull,
/api/chat, /api/generate). Model names control the behaviour:

  - "good-model"      -> normal streamed download / chat reply
  - "missing-model"   -> streams an {"error": ...} line, the way Ollama
                         reports a failed pull/chat inside a 200 response
  - "slow-model"      -> download that streams slowly (for UI tests)
  - "notfound-model"  -> chat answered with HTTP 404 and an error message

Standard library only. Runs on a random free port on 127.0.0.1.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

INSTALLED = [
    {"name": "good-model", "size": 2_000_000_000, "modified_at": "2026-11-01T10:00:00Z"},
]


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test output clean
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _stream(self, lines, delay=0.0):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        for line in lines:
            self.wfile.write((json.dumps(line) + "\n").encode("utf-8"))
            self.wfile.flush()
            if delay:
                time.sleep(delay)

    def _body(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        if self.path == "/api/tags":
            self._json({"models": INSTALLED})
        elif self.path == "/api/ps":
            self._json({"models": []})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        body = self._body()
        name = body.get("name") or body.get("model") or ""
        if self.path == "/api/pull":
            if name == "missing-model":
                self._stream([
                    {"status": "pulling manifest"},
                    {"error": "pull model manifest: file does not exist"},
                ])
            elif name == "slow-model":
                self._stream([
                    {"status": "pulling manifest"},
                    {"status": "downloading", "total": 100, "completed": 10},
                    {"status": "downloading", "total": 100, "completed": 60},
                    {"status": "success"},
                ], delay=0.4)
            else:
                self._stream([
                    {"status": "pulling manifest"},
                    {"status": "downloading", "total": 100, "completed": 50},
                    {"status": "downloading", "total": 100, "completed": 100},
                    {"status": "success"},
                ])
        elif self.path == "/api/chat":
            if name == "notfound-model":
                # Real Ollama answers an unknown chat model with HTTP 404.
                self._json({"error": "model 'notfound-model' not found"}, 404)
            elif name == "missing-model":
                self._stream([{"error": "model 'missing-model' not found"}])
            else:
                self._stream([
                    {"message": {"role": "assistant", "content": "Hello "}, "done": False},
                    {"message": {"role": "assistant", "content": "there."}, "done": False},
                    {"message": {"role": "assistant", "content": ""}, "done": True},
                ])
        elif self.path == "/api/generate":
            self._json({"done": True})
        else:
            self._json({"error": "not found"}, 404)


class FakeOllama:
    """Context manager: `with FakeOllama() as url: ...`"""

    def __enter__(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address
        return f"http://{host}:{port}"

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
