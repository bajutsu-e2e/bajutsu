"""Sending a fixture file with the `http` step: `bodyFile` and `multipart` (BE-0535 unit 2).

A stub server records what arrived, so these tests pin the bytes on the wire: a raw body sent
unchanged, a form whose parts parse back, a boundary derived from the file parts alone, and the
failures that must name the authored ref rather than a path on the machine.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from email import message_from_bytes
from email.message import Message
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest

from bajutsu.common.drivers import base
from bajutsu.common.orchestrator.actions.handlers.http import _boundary, _do_http
from bajutsu.common.orchestrator.substitution import _interp_step
from bajutsu.common.scenario import HttpRequest, Scenario, load_expanded_scenarios


@contextmanager
def _server() -> Iterator[tuple[str, list[tuple[dict[str, str], bytes]]]]:
    received: list[tuple[dict[str, str], bytes]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            received.append(({k.lower(): v for k, v in self.headers.items()}, body))
            self.send_response(201)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/upload", received
    finally:
        server.shutdown()


def _load(tmp_path: Path, http: str) -> Scenario:
    """The one scenario of a file under *tmp_path* whose single step is `http: <http>`."""
    path = tmp_path / "s.yaml"
    path.write_text(f"- name: up\n  steps:\n    - http: {http}\n", encoding="utf-8")
    [s] = load_expanded_scenarios(path, root=tmp_path, config_dir=tmp_path)
    return s


def _http(s: Scenario) -> HttpRequest:
    http = s.steps[0].http
    assert http is not None
    return http


def _parts(headers: dict[str, str], body: bytes) -> list[Message]:
    message = message_from_bytes(f"Content-Type: {headers['content-type']}\r\n\r\n".encode() + body)
    assert message.is_multipart()
    parts = message.get_payload()
    assert isinstance(parts, list)
    assert all(isinstance(p, Message) for p in parts)
    return [p for p in parts if isinstance(p, Message)]


# --- bodyFile ---


def test_a_body_file_arrives_byte_for_byte_as_octet_stream(tmp_path: Path) -> None:
    payload = bytes(range(256)) * 4
    (tmp_path / "a.bin").write_bytes(payload)
    with _server() as (url, received):
        _do_http(_http(_load(tmp_path, f"{{ method: POST, url: '{url}', bodyFile: a.bin }}")), {})
    [(headers, body)] = received
    assert body == payload and headers["content-type"] == "application/octet-stream"


def test_a_lowercase_content_type_header_sets_the_body_file_type(tmp_path: Path) -> None:
    (tmp_path / "a.wav").write_bytes(b"RIFF")
    with _server() as (url, received):
        http = f"{{ method: POST, url: '{url}', bodyFile: a.wav, headers: {{ content-type: audio/wav }} }}"
        _do_http(_http(_load(tmp_path, http)), {})
    [(headers, _)] = received
    assert headers["content-type"] == "audio/wav"


# --- multipart ---


def _form(url: str, parts: str) -> str:
    return f"{{ method: POST, url: '{url}', multipart: [{parts}] }}"


def test_a_multipart_form_parses_back_into_its_parts(tmp_path: Path) -> None:
    (tmp_path / "fixtures").mkdir()
    (tmp_path / "fixtures" / "doc.pdf").write_bytes(b"%PDF-1.7\x00\xff")
    (tmp_path / "fixtures" / "raw.dat").write_bytes(b"\x01\x02")
    parts = (
        "{ name: file, file: fixtures/doc.pdf, contentType: application/pdf }, "
        "{ name: raw, file: fixtures/raw.dat }, "
        "{ name: title, value: sample }"
    )
    with _server() as (url, received):
        _do_http(_http(_load(tmp_path, _form(url, parts))), {})
    [(headers, body)] = received
    assert headers["content-type"].startswith("multipart/form-data; boundary=")
    pdf, raw, title = _parts(headers, body)
    assert pdf.get_param("name", header="content-disposition") == "file"
    assert pdf.get_filename() == "doc.pdf" and pdf.get_content_type() == "application/pdf"
    assert pdf.get_payload(decode=True) == b"%PDF-1.7\x00\xff"
    # No `contentType`: never guessed from the extension.
    assert raw.get_content_type() == "application/octet-stream" and raw.get_filename() == "raw.dat"
    assert title.get_filename() is None and title.get_payload(decode=True) == b"sample"


def test_a_symlinked_fixture_is_sent_under_the_authored_name(tmp_path: Path) -> None:
    (tmp_path / "real-name.bin").write_bytes(b"x")
    (tmp_path / "alias.bin").symlink_to(tmp_path / "real-name.bin")
    with _server() as (url, received):
        _do_http(_http(_load(tmp_path, _form(url, "{ name: f, file: alias.bin }"))), {})
    [(headers, body)] = received
    [part] = _parts(headers, body)
    assert part.get_filename() == "alias.bin"


def _sent_boundary(tmp_path: Path, parts: str) -> str:
    with _server() as (url, received):
        _do_http(_http(_load(tmp_path, _form(url, parts))), {})
    [(headers, _)] = received
    return headers["content-type"].split("boundary=", 1)[1]


def test_the_boundary_follows_the_file_parts_alone(tmp_path: Path) -> None:
    (tmp_path / "a.bin").write_bytes(b"a")
    one = _sent_boundary(tmp_path, "{ name: f, file: a.bin }, { name: v, value: one }")
    two = _sent_boundary(tmp_path, "{ name: f, file: a.bin }, { name: v, value: two }")
    assert one == two and len(one) <= 70
    assert one == _boundary([hashlib.sha256(b"a").hexdigest()])
    (tmp_path / "a.bin").write_bytes(b"changed")
    assert _sent_boundary(tmp_path, "{ name: f, file: a.bin }") != one
    # Value parts alone hash empty input: a constant.
    assert _sent_boundary(tmp_path, "{ name: v, value: x }") == _boundary([])


def test_a_part_holding_the_boundary_fails_by_name(tmp_path: Path) -> None:
    s = _load(tmp_path, _form("http://127.0.0.1:1/", f"{{ name: v, value: 'x{_boundary([])}x' }}"))
    with pytest.raises(base.SelectorError, match="part 'v' holds the boundary"):
        _do_http(_http(s), {})


@pytest.mark.parametrize(
    "part",
    [
        "{ name: 'a\"b', value: x }",
        "{ name: 'v\\', file: a.bin }",
        '{ name: f, file: a.bin, filename: "x\\ny" }',
        '{ name: f, file: a.bin, contentType: "text/plain\\r\\nX: y" }',
    ],
)
def test_a_part_field_that_could_forge_a_header_fails(tmp_path: Path, part: str) -> None:
    (tmp_path / "a.bin").write_bytes(b"a")
    s = _load(tmp_path, _form("http://127.0.0.1:1/", part))
    with pytest.raises(base.SelectorError, match="line break, a double quote, or a backslash"):
        _do_http(_http(s), {})


# --- failures that must name the ref, not the path ---


def test_an_unresolved_step_reads_no_file_and_fails_by_name() -> None:
    http = HttpRequest.model_validate(
        {"method": "POST", "url": "http://127.0.0.1:1/", "bodyFile": "a.bin"}
    )
    with pytest.raises(base.SelectorError, match=r"'a\.bin' was not resolved"):
        _do_http(http, {})


def test_a_fixture_that_fails_to_read_at_run_time_names_the_ref(tmp_path: Path) -> None:
    (tmp_path / "a.bin").write_bytes(b"a")
    s = _load(tmp_path, "{ method: POST, url: 'http://127.0.0.1:1/', bodyFile: a.bin }")
    (tmp_path / "a.bin").unlink()
    with pytest.raises(base.SelectorError, match=r"cannot read fixture 'a\.bin'") as info:
        _do_http(_http(s), {})
    assert str(tmp_path) not in str(info.value)


def test_a_substituted_upload_step_still_reads_its_fixture(tmp_path: Path) -> None:
    (tmp_path / "a.bin").write_bytes(b"payload")
    with _server() as (url, received):
        s = _load(
            tmp_path,
            "{ method: POST, url: '${vars.base}', bodyFile: a.bin, "
            "headers: { X-Key: '${secrets.k}' } }",
        )
        step = _interp_step(s.steps[0], {"vars.base": url, "secrets.k": "k"})
        assert step.http is not None
        _do_http(step.http, {})
    [(headers, body)] = received
    assert body == b"payload" and headers["x-key"] == "k"
