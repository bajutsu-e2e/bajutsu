"""`chooseFiles`: hand fixture files to a web `<input type=file>` (BE-0535 unit 4).

Covers the load-time fixture rules, the handler's file payloads, the capability gate, the fake
driver, and the Playwright driver's resolution over a fake page.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest
from _playwright_fakes import FakePage
from pydantic import ValidationError

from bajutsu.common.capability import capability_preflight
from bajutsu.common.config import load_config_file, resolve
from bajutsu.common.devices import errors as device_errors
from bajutsu.common.drivers import base
from bajutsu.common.drivers.dom import FILE_INPUT_QUERY_JS
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.drivers.playwright import PlaywrightDriver
from bajutsu.common.orchestrator import _action_of, run_scenario
from bajutsu.common.scenario import (
    ChooseFiles,
    Scenario,
    Step,
    load_expanded_scenarios,
)
from bajutsu.common.scenario.fixture_refs import fixture_digests, holds_fixture_ref


def _scenarios(tmp_path: Path, step: str, *, extra: str = "") -> list[Scenario]:
    path = tmp_path / "scenarios" / "s.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"- name: up\n  steps:\n    - {step}\n{extra}", encoding="utf-8")
    return load_expanded_scenarios(path, root=path.parent, config_dir=tmp_path)


def _fixture(tmp_path: Path, name: str = "sample.pdf", data: bytes = b"%PDF-1.7") -> Path:
    path = tmp_path / "scenarios" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


_STEP = "chooseFiles: { into: { id: upload }, files: [sample.pdf] }"


# --- model and load checks ---


def test_the_step_parses_as_one_action() -> None:
    step = Step.model_validate({"chooseFiles": {"into": {"id": "u"}, "files": ["a.pdf"]}})
    assert step.choose_files is not None and step.choose_files.files == ["a.pdf"]
    assert _action_of(step) == "choose_files"


def test_an_empty_files_list_fails_to_load() -> None:
    with pytest.raises(ValidationError, match="must not be empty"):
        ChooseFiles.model_validate({"into": {"id": "u"}, "files": []})


def test_a_blank_path_fails_to_load() -> None:
    with pytest.raises(ValidationError, match="empty path"):
        ChooseFiles.model_validate({"into": {"id": "u"}, "files": [" "]})


def test_a_readable_fixture_resolves_and_the_dump_keeps_the_authored_ref(tmp_path: Path) -> None:
    path = _fixture(tmp_path)
    [sc] = _scenarios(tmp_path, _STEP)
    choose = sc.steps[0].choose_files
    assert choose is not None
    assert choose.resolved_files == [path.resolve()]
    assert choose.model_dump(by_alias=True)["files"] == ["sample.pdf"]
    assert str(tmp_path) not in str(sc.model_dump(by_alias=True))


def test_a_missing_fixture_fails_to_load(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="does not name a readable file"):
        _scenarios(tmp_path, _STEP)


def test_a_path_leaving_the_suite_root_fails_to_load(tmp_path: Path) -> None:
    (tmp_path / "outside.pdf").write_bytes(b"x")
    with pytest.raises(ValueError, match=r"outside\.pdf"):
        _scenarios(tmp_path, "chooseFiles: { into: { id: u }, files: ['../outside.pdf'] }")


def test_a_vars_token_in_a_path_fails_to_load(tmp_path: Path) -> None:
    _fixture(tmp_path)
    with pytest.raises(ValueError, match=r"only .*params"):
        _scenarios(tmp_path, "chooseFiles: { into: { id: u }, files: ['${vars.f}.pdf'] }")


def test_a_fixture_in_a_cleanup_rule_resolves(tmp_path: Path) -> None:
    _fixture(tmp_path)
    extra = f"  cleanup:\n    - on: always\n      steps:\n        - {_STEP}\n"
    [sc] = _scenarios(tmp_path, _STEP, extra=extra)
    step = sc.cleanup[0].steps[0]
    assert step.choose_files is not None and step.choose_files.resolved_files


def test_changing_a_fixture_changes_the_digest(tmp_path: Path) -> None:
    path = _fixture(tmp_path)
    first = fixture_digests(_scenarios(tmp_path, _STEP))
    path.write_bytes(b"other")
    second = fixture_digests(_scenarios(tmp_path, _STEP))
    assert [r for r, _ in first] == ["sample.pdf"] and first != second


def test_enrichment_refuses_a_scenario_with_the_step(tmp_path: Path) -> None:
    _fixture(tmp_path)
    holder = holds_fixture_ref(_scenarios(tmp_path, _STEP))
    assert holder is not None and "chooseFiles" in holder


def test_a_config_hook_fixture_resolves_beside_the_config(tmp_path: Path) -> None:
    (tmp_path / "up.pdf").write_bytes(b"x")
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n  web:\n    platform: web\n    subject: { url: 'http://127.0.0.1:1/' }\n"
        "    hooks:\n      setup:\n        - chooseFiles: { into: { id: u }, files: [up.pdf] }\n",
        encoding="utf-8",
    )
    step = resolve(load_config_file(cfg), "web").run_defaults.setup[0]
    assert step.choose_files is not None
    assert step.choose_files.resolved_files == [(tmp_path / "up.pdf").resolve()]


# --- the handler and the fake driver ---


def _run(tmp_path: Path, step: str = _STEP) -> FakeDriver:
    [sc] = _scenarios(tmp_path, step)
    driver = FakeDriver([{"identifier": "upload", "label": None, "traits": ["textField"],
                          "value": None, "frame": (0.0, 0.0, 10.0, 10.0), "nativeZ": None}])  # fmt: skip
    run_scenario(driver, sc)
    return driver


def test_the_handler_hands_the_driver_each_file_under_its_ref_name(tmp_path: Path) -> None:
    _fixture(tmp_path, data=b"%PDF-1.7")
    driver = _run(tmp_path)
    assert driver.actions == [
        ("choose_files", ({"id": "upload"}, [("sample.pdf", "application/pdf", 8)]))
    ]


def test_a_symlinked_fixture_reaches_the_page_under_the_ref_name(tmp_path: Path) -> None:
    real = tmp_path / "scenarios" / "real.bin"
    real.parent.mkdir(parents=True, exist_ok=True)
    real.write_bytes(b"abc")
    (tmp_path / "scenarios" / "doc.pdf").symlink_to(real)
    driver = _run(tmp_path, "chooseFiles: { into: { id: upload }, files: [doc.pdf] }")
    payload = cast("tuple[object, list[tuple[str, str, int]]]", driver.actions[0][1])
    assert payload[1] == [("doc.pdf", "application/pdf", 3)]


def test_an_unknown_extension_is_octet_stream(tmp_path: Path) -> None:
    _fixture(tmp_path, "data.zzz", b"x")
    driver = _run(tmp_path, "chooseFiles: { into: { id: upload }, files: [data.zzz] }")
    payload = cast("tuple[object, list[tuple[str, str, int]]]", driver.actions[0][1])
    assert payload[1][0][1] == "application/octet-stream"


def test_an_unresolved_step_fails_by_name_without_reading(tmp_path: Path) -> None:
    sc = Scenario.model_validate(
        {"name": "x", "steps": [{"chooseFiles": {"into": {"id": "upload"}, "files": ["a.pdf"]}}]}
    )
    driver = FakeDriver([{"identifier": "upload", "label": None, "traits": [], "value": None,
                          "frame": (0.0, 0.0, 1.0, 1.0), "nativeZ": None}])  # fmt: skip
    result = run_scenario(driver, sc)
    assert not result.ok and "'a.pdf' was not resolved" in str(result.failure)
    assert driver.actions == []


def test_a_fixture_that_stops_reading_names_the_ref_alone(tmp_path: Path) -> None:
    path = _fixture(tmp_path)
    [sc] = _scenarios(tmp_path, _STEP)
    path.unlink()
    driver = FakeDriver([{"identifier": "upload", "label": None, "traits": [], "value": None,
                          "frame": (0.0, 0.0, 1.0, 1.0), "nativeZ": None}])  # fmt: skip
    result = run_scenario(driver, sc)
    reason = str(result.failure)
    assert "cannot read fixture 'sample.pdf'" in reason and str(tmp_path) not in reason


def test_the_fake_driver_requires_a_unique_match() -> None:
    driver = FakeDriver([])
    with pytest.raises(base.ElementNotFound):
        driver.choose_files({"id": "missing"}, [base.UploadFile("a", "x/y", b"")])


# --- the capability gate ---


def test_preflight_refuses_a_backend_without_the_capability_and_follows_web_blocks() -> None:
    sc = Scenario.model_validate(
        {
            "name": "s",
            "steps": [
                {"web": {"within": {"id": "w"}, "steps": [
                    {"chooseFiles": {"into": {"id": "u"}, "files": ["a.pdf"]}}]}}
            ],
        }
    )  # fmt: skip
    lean = {base.Capability.QUERY, base.Capability.ELEMENTS}
    reasons = capability_preflight.unsupported(sc, lean)
    assert reasons and any("chooseFiles" in r for r in reasons)
    assert capability_preflight.unsupported(sc, lean | {base.Capability.CHOOSE_FILES}) == []


def test_only_the_web_and_fake_backends_declare_the_capability() -> None:
    from bajutsu.common.backends import capabilities_for

    assert base.Capability.CHOOSE_FILES in capabilities_for("playwright")
    for actuator in ("xcuitest", "adb"):
        assert base.Capability.CHOOSE_FILES not in capabilities_for(actuator)


def test_a_mobile_driver_raises_unsupported() -> None:
    from bajutsu.common.drivers.adb.adb_driver import AdbDriver
    from bajutsu.common.drivers.webview.web_context_driver import WebContextDriver
    from bajutsu.common.drivers.xcuitest.xcuitest_driver import XcuitestDriver
    from bajutsu.common.drivers.xcuitest_live.xcuitest_live_driver import XcuitestLiveDriver

    for cls in (AdbDriver, XcuitestDriver, XcuitestLiveDriver, WebContextDriver):
        with pytest.raises(base.UnsupportedAction):
            cls.choose_files(object.__new__(cls), {"id": "u"}, [])


# --- the Playwright driver ---


class _Handle:
    def __init__(self, *, missing: bool = False) -> None:
        self.files: list[dict[str, Any]] | None = None
        self.disposed = False
        self.missing = missing

    def as_element(self) -> _Handle | None:
        return None if self.missing else self

    def set_input_files(self, files: list[dict[str, Any]], *, timeout: float | None = None) -> None:
        self.files = files

    def dispose(self) -> None:
        self.disposed = True


class _UploadPage(FakePage):
    def __init__(self, inputs: list[dict[str, Any]]) -> None:
        super().__init__([])
        self.inputs = inputs
        self.handles = [_Handle() for _ in inputs]
        self.queries: list[str] = []

    def evaluate(self, expression: str) -> Any:
        if FILE_INPUT_QUERY_JS in expression:
            self.queries.append(expression)
            return {"inputs": self.inputs}
        return super().evaluate(expression)

    def evaluate_handle(self, expression: str, arg: Any = None) -> _Handle:
        selector, index = arg
        self.queries.append(selector)
        self.picked = index
        return self.handles[index] if 0 <= index < len(self.handles) else _Handle(missing=True)


def _input(ident: str, *, multiple: bool = False, index: int = 0) -> dict[str, Any]:
    return {
        "identifier": ident, "role": "input", "label": None, "value": "",
        "secure": False, "disabled": False, "selected": False,
        "frame": [0, 0, 0, 0], "multiple": multiple, "index": index,
    }  # fmt: skip


_FILES = [base.UploadFile("a.pdf", "application/pdf", b"%PDF")]


def _upload_driver(*inputs: dict[str, Any]) -> tuple[PlaywrightDriver, _UploadPage]:
    page = _UploadPage(list(inputs))
    return PlaywrightDriver("http://app.test/", page=page), page


def test_a_hidden_input_receives_the_payload_and_the_handles_are_released() -> None:
    drv, page = _upload_driver(_input("one", index=0), _input("two", index=1))
    drv.choose_files({"id": "two"}, _FILES)
    assert page.handles[0].files is None
    assert page.handles[1].files == [
        {"name": "a.pdf", "mimeType": "application/pdf", "buffer": b"%PDF"}
    ]
    assert page.handles[1].disposed and not page.handles[0].disposed


def test_two_matching_file_inputs_are_ambiguous() -> None:
    drv, _ = _upload_driver(
        _input("dup", index=0) | {"frame": [0, 0, 5, 5]},
        _input("dup", index=1) | {"frame": [0, 9, 5, 5]},
    )
    with pytest.raises(base.AmbiguousSelector):
        drv.choose_files({"id": "dup"}, _FILES)


def test_a_selector_matching_no_file_input_names_the_selector() -> None:
    drv, _ = _upload_driver(_input("one"))
    with pytest.raises(base.ElementNotFound, match="nope"):
        drv.choose_files({"id": "nope"}, _FILES)


def test_two_files_need_the_multiple_attribute() -> None:
    drv, page = _upload_driver(_input("one"))
    two = [*_FILES, base.UploadFile("b.pdf", "application/pdf", b"x")]
    with pytest.raises(base.SelectorError, match="multiple"):
        drv.choose_files({"id": "one"}, two)
    assert page.handles[0].files is None
    drv, page = _upload_driver(_input("one", multiple=True))
    drv.choose_files({"id": "one"}, two)
    assert page.handles[0].files is not None and len(page.handles[0].files) == 2


def test_a_css_selector_counts_the_file_inputs_it_matches() -> None:
    drv, page = _upload_driver(_input("one", index=3))
    page.handles = [_Handle() for _ in range(5)]
    drv.choose_files({"css": "form .up"}, _FILES)
    assert page.handles[3].files is not None
    assert "form .up" in page.queries[0]


def test_the_driver_advertises_the_capability() -> None:
    drv, _ = _upload_driver()
    assert base.Capability.CHOOSE_FILES in drv.capabilities()


def test_a_non_object_file_read_is_a_browser_fault() -> None:
    class _Bad(_UploadPage):
        def evaluate(self, expression: str) -> Any:
            return "oops" if FILE_INPUT_QUERY_JS in expression else super().evaluate(expression)

    drv = PlaywrightDriver("http://app.test/", page=_Bad([]))
    with pytest.raises(device_errors.DeviceError, match="file input read"):
        drv.choose_files({"id": "x"}, _FILES)


def test_an_invalid_css_selector_is_a_selector_error() -> None:
    class _Err(_UploadPage):
        def evaluate(self, expression: str) -> Any:
            if FILE_INPUT_QUERY_JS in expression:
                return {"error": "bad selector"}
            return super().evaluate(expression)

    drv = PlaywrightDriver("http://app.test/", page=_Err([]))
    with pytest.raises(base.SelectorError, match="invalid css"):
        drv.choose_files({"css": "(("}, _FILES)


def test_a_css_selector_over_several_or_no_file_inputs_fails() -> None:
    drv, _ = _upload_driver(_input("a", index=0), _input("b", index=1))
    with pytest.raises(base.AmbiguousSelector):
        drv.choose_files({"css": ".up"}, _FILES)
    drv, _ = _upload_driver()
    with pytest.raises(base.ElementNotFound, match="matched no file input"):
        drv.choose_files({"css": ".up"}, _FILES)


def test_an_input_that_vanished_before_the_handle_query_is_not_found() -> None:
    drv, page = _upload_driver(_input("one", index=4))
    with pytest.raises(base.ElementNotFound, match="moved"):
        drv.choose_files({"id": "one"}, _FILES)
    assert page.handles[0].files is None


def test_two_identical_hidden_inputs_are_ambiguous_not_collapsed() -> None:
    hidden = {"frame": [0, 0, 0, 0]}
    drv, page = _upload_driver(_input("dup", index=0) | hidden, _input("dup", index=1) | hidden)
    with pytest.raises(base.AmbiguousSelector):
        drv.choose_files({"id": "dup"}, _FILES)
    assert all(h.files is None for h in page.handles)


def test_the_upload_is_recorded_as_an_input_actuation() -> None:
    drv, _ = _upload_driver(_input("one"))
    drv.choose_files({"id": "one"}, _FILES)
    assert [(r.gesture, r.via) for r in drv.drain_actuations().records] == [
        ("chooseFiles", "input")
    ]
    fake = FakeDriver([{"identifier": "u", "label": None, "traits": [], "value": None,
                        "frame": (0.0, 0.0, 10.0, 10.0), "nativeZ": None}])  # fmt: skip
    fake.choose_files({"id": "u"}, _FILES)
    assert [(r.gesture, r.via) for r in fake.drain_actuations().records] == [
        ("chooseFiles", "input")
    ]


def test_index_picks_among_identical_hidden_inputs() -> None:
    hidden = {"frame": [0, 0, 0, 0]}
    drv, page = _upload_driver(_input("dup", index=0) | hidden, _input("dup", index=1) | hidden)
    drv.choose_files({"id": "dup", "index": 1}, _FILES)
    assert page.handles[1].files is not None and page.handles[0].files is None
    with pytest.raises(base.ElementNotFound, match="out of range"):
        drv.choose_files({"id": "dup", "index": 2}, _FILES)


def test_a_tag_selector_resolves_against_the_file_inputs() -> None:
    drv, page = _upload_driver(_input("one", index=0))
    drv.choose_files({"tag": "INPUT", "id": "one"}, _FILES)
    assert page.handles[0].files is not None


def test_a_tag_that_names_no_file_input_is_a_clean_selector_failure() -> None:
    drv, _ = _upload_driver(_input("one"))
    with pytest.raises(base.ElementNotFound):
        drv.choose_files({"tag": "dialog"}, _FILES)


def test_a_tag_nested_under_within_fails_as_a_selector_error() -> None:
    drv, _ = _upload_driver(_input("one"))
    with pytest.raises(base.SelectorError):
        drv.choose_files({"id": "one", "within": {"tag": "form"}}, _FILES)
