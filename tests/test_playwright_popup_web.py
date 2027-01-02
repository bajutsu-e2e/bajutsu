"""A popup reaches the run's evidence, and the context's mocks and observation reach the popup."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from _waits import wait_until

from bajutsu.common.drivers.playwright import PlaywrightDriver
from bajutsu.common.scenario.models.mocks import Mock

_PAGES = {
    "/": b"<a data-testid=go href='/popup?token=s3cr3t' target=_blank>go</a>",
    "/popup": (
        b"<script>alert('hello');fetch('/api').then(r=>r.text()).then(()=>{"
        b"throw new Error('boom')})</script>"
    ),
}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = _PAGES.get(self.path.partition("?")[0], b"live")
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.mark.web
def test_popup_is_noted_observed_and_mocked() -> None:
    pytest.importorskip("playwright.sync_api")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    drv = PlaywrightDriver(base + "/")
    try:
        collector = drv.network_collector(
            [Mock.model_validate({"match": {"path": "/api"}, "respond": {"body": "mocked"}})]
        )
        drv.navigate()
        drv.tap({"id": "go"})
        events: list[str] = []

        def enough() -> bool:
            drv.idle(0.05)  # lets Playwright dispatch the events this then drains
            events.extend(drv.drain_page_events())
            return len(events) >= 3

        wait_until(enough, 10, interval=0)
    finally:
        drv.close()
        server.shutdown()
    assert events == [
        f"a new page (popup or tab) opened at {base}/popup; "
        "the run keeps driving the original page",
        "JavaScript alert dialog on a new page dismissed: hello",
        "uncaught error on a new page: boom",
    ]
    exchanges = {ex.path: ex for ex in collector.snapshot()}
    assert exchanges["/popup"].status == 200
    assert exchanges["/api"].mocked is True
    assert exchanges["/api"].response_body == "mocked"
