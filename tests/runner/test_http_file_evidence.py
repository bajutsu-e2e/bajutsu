"""The files an `http` step sent, in the exchange's `requestFiles` (BE-0535 unit 3).

The record names each file, its size, its digest and its type, and never holds the bytes. A part
whose name is a `redact.fields` key is masked in both records, and a `${secrets.*}` value in a part
field stays masked in `network.json`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import pytest

from bajutsu.common.evidence.network import NetworkExchange
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.orchestrator.actions.handlers import http as http_handler
from bajutsu.common.orchestrator.step_exchanges import StepExchangeRecorder, recording
from bajutsu.common.orchestrator.types import DerivedSecrets
from bajutsu.common.scenario import HttpRequest, Redact, load_expanded_scenarios


@contextmanager
def _server(reply: bytes = b"ok") -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(201)
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/up"
    finally:
        server.shutdown()


def _send(tmp_path: Path, http: str, *, reply: bytes = b"ok") -> NetworkExchange:
    """Run the one `http` step of a scenario file under *tmp_path* and return its exchange."""
    with _server(reply) as url:
        path = tmp_path / "s.yaml"
        path.write_text(
            f"- name: up\n  steps:\n    - http: {http.replace('URL', url)}\n", encoding="utf-8"
        )
        [s] = load_expanded_scenarios(path, root=tmp_path, config_dir=tmp_path)
        assert s.steps[0].http is not None
        recorder = StepExchangeRecorder()
        with recording(recorder):
            http_handler._do_http(s.steps[0].http, {})
    [(ex, _)] = recorder.snapshot_timed()
    return ex


def _written(
    tmp_path: Path, ex: NetworkExchange, redactor: Redactor | None = None
) -> dict[str, Any]:
    entry = ex.model_dump(by_alias=True, exclude_none=True)
    RunArtifactWriter(tmp_path / "out", redactor or Redactor(None)).write_exchanges(
        "n.json", [entry]
    )
    out: dict[str, Any] = json.loads((tmp_path / "out" / "n.json").read_text(encoding="utf-8"))[0]
    return out


def test_a_body_file_records_its_name_size_digest_and_type_without_a_body(tmp_path: Path) -> None:
    (tmp_path / "fixtures").mkdir()
    payload = b"RIFF\x00\x01"
    (tmp_path / "fixtures" / "a.wav").write_bytes(payload)
    ex = _send(
        tmp_path,
        "{ method: POST, url: URL, bodyFile: fixtures/a.wav, headers: { Content-Type: audio/wav } }",
    )
    out = _written(tmp_path, ex)
    assert out["requestFiles"] == [
        {
            "filename": "a.wav",
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "contentType": "audio/wav",
        }
    ]
    assert "requestBody" not in out
    assert "fixtures" not in json.dumps(out["requestFiles"])


def test_a_multipart_keeps_values_and_stands_a_placeholder_for_each_file(tmp_path: Path) -> None:
    (tmp_path / "a.pdf").write_bytes(b"%PDF-A")
    (tmp_path / "b.txt").write_bytes(b"BEE")
    parts = (
        "{ name: one, file: a.pdf, contentType: application/pdf }, "
        "{ name: title, value: hello }, { name: two, file: b.txt }"
    )
    ex = _send(tmp_path, f"{{ method: POST, url: URL, multipart: [{parts}] }}")
    out = _written(tmp_path, ex)
    body = out["requestBody"]
    assert "hello" in body and "%PDF-A" not in body and "BEE" not in body
    # One distinct placeholder per file, numbered in the order the entries are listed.
    assert body.index("[file:0]") < body.index("[file:1]")
    assert [f["filename"] for f in out["requestFiles"]] == ["a.pdf", "b.txt"]
    assert out["requestFiles"][1]["contentType"] == "application/octet-stream"
    assert out["requestHeaders"]["Content-Type"].startswith("multipart/form-data; boundary=")


def test_a_multipart_of_values_alone_keeps_its_body_and_lists_no_file(tmp_path: Path) -> None:
    ex = _send(tmp_path, "{ method: POST, url: URL, multipart: [{ name: a, value: v1 }] }")
    out = _written(tmp_path, ex)
    assert "v1" in out["requestBody"] and out["requestFiles"] == []


def test_a_part_named_in_redact_fields_is_masked_in_both_records(tmp_path: Path) -> None:
    (tmp_path / "id.png").write_bytes(b"PNG")
    parts = "{ name: avatar, file: id.png }, { name: note, value: keep-me }"
    ex = _send(tmp_path, f"{{ method: POST, url: URL, multipart: [{parts}] }}")
    out = _written(tmp_path, ex, Redactor(Redact(fields=["avatar"])))
    assert "keep-me" in out["requestBody"] and "[file:0]" not in out["requestBody"]
    assert "id.png" not in json.dumps(out)
    assert out["requestFiles"][0]["filename"] == "[REDACTED]"
    assert out["requestFiles"][0]["contentType"] == "[REDACTED]"


def test_a_secret_in_a_part_filename_stays_masked(tmp_path: Path) -> None:
    (tmp_path / "f.bin").write_bytes(b"x")
    ex = _send(
        tmp_path,
        "{ method: POST, url: URL, multipart: [{ name: f, file: f.bin, filename: tok-s3cret.bin }] }",
    )
    out = _written(tmp_path, ex, Redactor(None).with_values(["tok-s3cret"]))
    assert "tok-s3cret" not in json.dumps(out)


def test_a_secret_in_a_multipart_value_registers_what_the_server_returned() -> None:
    http = HttpRequest.model_validate(
        {
            "url": "https://a.test/up",
            "multipart": [{"name": "k", "value": "${secrets.KEY}"}],
            "saveBody": "tok",
        }
    )
    derived = DerivedSecrets()
    ex = NetworkExchange(responseBody='{"access_token":"opaque-token"}')
    http_handler.record_http_secret(
        http, ex, {"vars.tok": ex.response_body or ""}, derived, completed=True
    )
    assert derived.values == ['{"access_token":"opaque-token"}']
    assert "tok" in derived.secret_vars


def test_a_malformed_recorded_multipart_and_file_entry_pass_through() -> None:
    boundary = "bnd"
    exchange: dict[str, Any] = {
        "requestHeaders": {"Content-Type": f"multipart/form-data; boundary={boundary}"},
        "requestBody": f'--{boundary}\r\nContent-Disposition: form-data; name="avatar"\r\n--{boundary}--',
        "requestFiles": ["not-an-object"],
    }
    out = Redactor(Redact(fields=["avatar"])).redact_exchange(exchange)
    assert out["requestFiles"] == ["not-an-object"]
    assert "avatar" in out["requestBody"]


def test_a_masked_content_type_header_still_masks_the_named_part() -> None:
    boundary = "bnd"
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="avatar"\r\n\r\nsecret-value\r\n'
        f"--{boundary}--\r\n"
    )
    exchange: dict[str, Any] = {
        "requestHeaders": {"Content-Type": f"multipart/form-data; boundary={boundary}"},
        "requestBody": body,
    }
    out = Redactor(Redact(headers=["Content-Type"], fields=["avatar"])).redact_exchange(exchange)
    assert out["requestHeaders"]["Content-Type"] == "[REDACTED]"
    assert "secret-value" not in out["requestBody"]


def test_a_stream_step_records_the_files_it_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.pdf").write_bytes(b"%PDF")
    path = tmp_path / "s.yaml"
    path.write_text(
        "- name: up\n  steps:\n    - http:\n        method: POST\n        url: http://127.0.0.1:1/x\n"
        "        multipart: [{ name: f, file: a.pdf }]\n        stream: { kind: sse, timeout: 5 }\n",
        encoding="utf-8",
    )
    [s] = load_expanded_scenarios(path, root=tmp_path, config_dir=tmp_path)
    assert s.steps[0].http is not None

    def fake_read(req: Any, stream: Any, codes: Any, outcome: Any, cancelled: Any) -> None:
        outcome.status = 200

    monkeypatch.setattr(http_handler, "read_stream", fake_read)
    recorder = StepExchangeRecorder()
    with recording(recorder):
        http_handler._do_http(s.steps[0].http, {})
    [(ex, _)] = recorder.snapshot_timed()
    assert ex.request_files is not None and ex.request_files[0].size == 4
    assert (ex.request_headers or {}).get("Content-Type", "").startswith("multipart/form-data")
