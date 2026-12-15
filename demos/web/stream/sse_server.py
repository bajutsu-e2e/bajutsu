"""A local Server-Sent Events server for the web demo's `stream` scenario (BE-0540).

`POST /v1/chat` answers with a scripted chat stream: a `start` event, three `delta` events whose
`seq` rises, one `result`, and a `done` that carries the final answer, with a keepalive comment
between them. The connection then stays open until the client leaves, so a scenario passes only by
stopping at `done` with `until`. `GET /health` answers 200 for the Makefile's readiness poll. Stdlib
only, so the demo needs no extra dependency.

Usage: `python demos/web/stream/sse_server.py [port]` (default 8789).
"""

from __future__ import annotations

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# A short pause between events so their offsets in events.json differ visibly; the scenario's own
# waits are condition waits on the stream, never on this pacing.
_PACE = 0.05


def _event(name: str, data: object) -> bytes:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n".encode()


def _chat(message: str) -> list[bytes]:
    words = ["Hello", "from", "the stream"]
    return [
        _event("start", {"echo": message}),
        b": keepalive\n\n",
        *(_event("delta", {"seq": i, "text": w}) for i, w in enumerate(words, start=1)),
        _event("result", {"tool": "lookup", "ok": True}),
        _event("done", {"answer": " ".join(words)}),
    ]


class Handler(BaseHTTPRequestHandler):
    """Serve the health check and the scripted chat stream."""

    protocol_version = "HTTP/1.0"

    def do_GET(self) -> None:
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()

    def do_POST(self) -> None:
        if self.path != "/v1/chat":
            self.send_response(404)
            self.end_headers()
            return
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        message = str(json.loads(body or b"{}").get("message", ""))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            for chunk in _chat(message):
                time.sleep(_PACE)
                self.wfile.write(chunk)
                self.wfile.flush()
            # Hold the stream open, as a live API does, until the client closes it.
            while True:
                time.sleep(1.0)
                self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
        except OSError:
            return

    def log_message(self, format: str, *args: object) -> None:
        pass


def main() -> None:
    """Serve until interrupted."""
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8789
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
