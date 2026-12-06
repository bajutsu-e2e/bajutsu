"""A local Server-Sent Events server for the `http` stream tests (BE-0540), built on the stdlib."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


@dataclass
class Script:
    """What the server sends: a status, a media type, chunks with a pause before each, then an end.

    ``hold`` keeps the connection open after the chunks, sending nothing (or ``keepalive`` every
    ``keepalive_every`` seconds) until the client leaves.
    """

    chunks: list[bytes] = field(default_factory=list)
    status: int = 200
    content_type: str = "text/event-stream"
    pause: float = 0.0
    hold: bool = False
    keepalive_every: float | None = None
    requests: list[dict[str, str]] = field(default_factory=list)
    client_left: threading.Event = field(default_factory=threading.Event)


def events(*items: str) -> list[bytes]:
    """Each item as its own chunk, already in wire format."""
    return [i.encode() for i in items]


@contextmanager
def serving(script: Script) -> Iterator[str]:
    """Serve *script* on a free local port and yield the stream's URL."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def _serve(self) -> None:
            script.requests.append({k.lower(): v for k, v in self.headers.items()})
            # Closing with the body still unread resets the connection, which the client can see
            # before it has read the response.
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(script.status)
            self.send_header("Content-Type", script.content_type)
            self.end_headers()
            try:
                for chunk in script.chunks:
                    if script.pause:
                        time.sleep(script.pause)
                    self.wfile.write(chunk)
                    self.wfile.flush()
                while script.hold:
                    if script.keepalive_every is None:
                        # Probe for the client leaving without sending a byte.
                        time.sleep(0.05)
                        self.connection.settimeout(0.01)
                        try:
                            if self.connection.recv(1) == b"":
                                break
                        except TimeoutError:
                            continue
                    else:
                        time.sleep(script.keepalive_every)
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
            except OSError:
                # The client closing the stream is how a read ends; `finally` records it.
                pass
            finally:
                script.client_left.set()

        def do_GET(self) -> None:
            self._serve()

        def do_POST(self) -> None:
            self._serve()

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    ).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/stream"
    finally:
        server.shutdown()
        server.server_close()
