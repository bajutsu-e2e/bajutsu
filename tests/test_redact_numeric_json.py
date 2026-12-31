"""Masking a numeric secret keeps a JSON artifact parseable and the value out of it."""

from __future__ import annotations

import json
from pathlib import Path

from bajutsu.common.evidence.redaction import PLACEHOLDER, Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.scenario.models.evidence.redact import Redact

_SECRET = "12345"


def _writer(run_dir: Path) -> RunArtifactWriter:
    return RunArtifactWriter(run_dir, Redactor(None, [_SECRET]))


def test_numbers_holding_the_secret_become_strings(tmp_path: Path) -> None:
    data = {"n": 12345, "f": 123456.5, "s": "pin 12345", "12345": [12345], "ok": True, "m": 7}
    body = _writer(tmp_path).write_json("manifest.json", data).read_text(encoding="utf-8")

    assert _SECRET not in body
    assert json.loads(body) == {
        "n": PLACEHOLDER,
        "f": PLACEHOLDER,
        "s": f"pin {PLACEHOLDER}",
        PLACEHOLDER: [PLACEHOLDER],
        "ok": True,
        "m": 7,
    }


def test_redacted_document_and_its_view_agree(tmp_path: Path) -> None:
    writer = _writer(tmp_path)
    document = writer.redact_document({"durationS": 12345.25})

    view = writer.serialized_view("manifest.json", document)
    path = writer.write_redacted_document("manifest.json", document)

    assert json.loads(path.read_text(encoding="utf-8")) == view == {"durationS": PLACEHOLDER}


def test_recorded_json_stays_parseable_without_patterns(tmp_path: Path) -> None:
    (tmp_path / "appTrace.json").write_text(json.dumps([{"value": 12345}]), encoding="utf-8")

    assert _writer(tmp_path).scrub_reserved_json("appTrace.json")

    body = (tmp_path / "appTrace.json").read_text(encoding="utf-8")
    assert json.loads(body) == [{"value": PLACEHOLDER}]


def test_a_derived_value_in_a_recorded_number_is_masked(tmp_path: Path) -> None:
    (tmp_path / "appTrace.json").write_text(json.dumps([{"otp": 837261}]), encoding="utf-8")
    redactor = Redactor(None).with_values(["837261"])

    assert RunArtifactWriter(tmp_path, redactor).scrub_reserved_json("appTrace.json")

    body = (tmp_path / "appTrace.json").read_text(encoding="utf-8")
    assert json.loads(body) == [{"otp": PLACEHOLDER}]


def test_a_rebuilt_body_stays_compact_when_a_number_holds_a_secret() -> None:
    redactor = Redactor(Redact(fields=["token"]), [_SECRET])
    exchange = {"requestBody": '{"id":12345,"token":"t"}'}

    body = redactor.redact_exchange(exchange)["requestBody"]

    assert body == f'{{"id":"{PLACEHOLDER}","token":"{PLACEHOLDER}"}}'


def test_a_derived_value_inside_a_field_name_does_not_unmask_its_value(tmp_path: Path) -> None:
    (tmp_path / "appTrace.json").write_text('{"token": "s3cr3t-session"}', encoding="utf-8")
    redactor = Redactor(Redact(fields=["token"])).with_values(["o"])

    assert RunArtifactWriter(tmp_path, redactor).scrub_reserved_json("appTrace.json")

    assert "s3cr3t" not in (tmp_path / "appTrace.json").read_text(encoding="utf-8")
