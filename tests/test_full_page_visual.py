"""The full-page `visual` assertion (BE-0536): the schema and every gate in front of capture.

Each gate refuses `fullPage: true` before a run would quietly compare the viewport capture instead.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import typer
from PIL import Image
from pydantic import ValidationError

from bajutsu.common import backends
from bajutsu.common.assertions import EvalContext, VisualContext, evaluate_one
from bajutsu.common.capability import capability_preflight
from bajutsu.common.config import Effective, load_config, resolve
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.drivers.playwright import PlaywrightDriver
from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.scenario import Assertion, Scenario
from bajutsu.run import checks as run_checks
from bajutsu.run.device_matrix import apply_engine

_TOKEN = base.Capability.FULL_PAGE_SCREENSHOT
_FULL = {"visual": {"baseline": "page.png", "fullPage": True}}
_VIEWPORT = {"visual": {"baseline": "page.png"}}
_BASE_CAPS = frozenset(
    {base.Capability.QUERY, base.Capability.ELEMENTS, base.Capability.SCREENSHOT}
)


def _sc(**body: object) -> Scenario:
    return Scenario.model_validate({"name": "s", "steps": [], **body})


# --- The scenario surface ----------------------------------------------------------------------


def test_full_page_defaults_off_and_loads_in_camel_case() -> None:
    off = Assertion.model_validate(_VIEWPORT).visual
    on = Assertion.model_validate(_FULL).visual
    assert off is not None and not off.full_page
    assert on is not None and on.full_page


def test_full_page_combines_with_the_other_options() -> None:
    v = Assertion.model_validate(
        {
            "visual": {
                "baseline": "page.png",
                "fullPage": True,
                "element": {"id": "form"},
                "compare": "pixelmatch",
                "threshold": 0.2,
                "exclude": [{"selector": {"id": "clock"}}],
            }
        }
    ).visual
    assert v is not None and v.full_page and v.element is not None


# --- The capability preflight ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "path"),
    [
        ({"expect": [_FULL]}, "expect[0]"),
        ({"steps": [{"assert": [_FULL]}]}, "step 1 > assert[0]"),
        ({"setup": [{"assert": [_FULL]}]}, "setup [0] > assert[0]"),
        (
            {"steps": [{"if": {"condition": _FULL, "then": [{"tap": {"id": "a"}}]}}]},
            "if > condition",
        ),
        (
            {
                "steps": [
                    {"if": {"condition": {"exists": {"id": "a"}}, "then": [{"assert": [_FULL]}]}}
                ]
            },
            "if > then",
        ),
        (
            {"steps": [{"web": {"within": {"id": "wv"}, "steps": [{"assert": [_FULL]}]}}]},
            "step 1 > web",
        ),
        (
            {"steps": [{"app": {"bundleId": "com.example.other", "steps": [{"assert": [_FULL]}]}}]},
            "step 1 > app",
        ),
        (
            {"interrupts": [{"condition": _FULL, "steps": [{"tap": {"id": "a"}}]}]},
            "interrupts[0] > condition",
        ),
        (
            {
                "interrupts": [
                    {"condition": {"exists": {"id": "a"}}, "steps": [{"assert": [_FULL]}]}
                ]
            },
            "interrupts[0]",
        ),
    ],
)
def test_preflight_refuses_full_page_without_the_token(body: dict[str, object], path: str) -> None:
    sc = _sc(**body)
    reasons = [r for r in capability_preflight.unsupported(sc, _BASE_CAPS) if _TOKEN in r]
    assert len(reasons) == 1
    assert path in reasons[0] and "fullPage" in reasons[0]
    assert capability_preflight.full_page_locations(sc) != []
    with_token = capability_preflight.unsupported(sc, _BASE_CAPS | {_TOKEN})
    assert not [r for r in with_token if _TOKEN in r]


def test_a_viewport_visual_needs_no_full_page_token() -> None:
    sc = _sc(expect=[_VIEWPORT], steps=[{"assert": [_VIEWPORT]}])
    assert capability_preflight.unsupported(sc, _BASE_CAPS) == []
    assert capability_preflight.full_page_locations(sc) == []
    assert _TOKEN not in capability_preflight.requirements(sc)


def test_requirements_name_the_token_for_serve_dispatch() -> None:
    assert _TOKEN in capability_preflight.requirements(_sc(expect=[_FULL]))


def test_only_the_web_backend_declares_the_token_statically() -> None:
    declared = {a for a in backends.IMPLEMENTED if _TOKEN in backends.capabilities_for(a)}
    assert declared == {"playwright"}
    # The fake driver holds back: it has no full-page capture to back the promise.
    assert _TOKEN not in FakeDriver.CAPABILITIES


def test_the_route_advertises_the_token_for_every_kind_but_a_run_keeps_it_for_the_measured_kinds() -> (
    None
):
    # The route advertises it, so a `fullPage` job reaches a worker instead of sitting queued as
    # unroutable; the per-kind table then makes a worker whose kind is unmeasured refuse it.
    assert _TOKEN in backends.capabilities_for_route("web")
    for kind in ("chromium", "firefox", "webkit", "chrome", "edge"):
        caps = backends.capabilities_for_run("playwright", _web_eff(f"{{kind: {kind}}}"))
        assert (_TOKEN in caps) is (kind in ("chromium", "webkit", "firefox")), kind
        refused = bool(capability_preflight.unsupported(_sc(expect=[_FULL]), caps))
        assert refused is (kind not in ("chromium", "webkit", "firefox")), kind


# --- Per browser kind --------------------------------------------------------------------------


def _web_eff(kind: str) -> Effective:
    text = (
        "targets:\n"
        "  web:\n"
        "    platform: web\n"
        "    subject: {url: 'http://127.0.0.1:8787/'}\n"
        f"    runsOn: {{browser: {kind}}}\n"
    )
    return resolve(load_config(text), "web")


def test_the_kind_table_lists_only_a_measured_engine_and_never_a_system_build() -> None:
    kinds = PlaywrightDriver.FULL_PAGE_SCREENSHOT_KINDS
    # Chromium, WebKit, and Firefox have run the relayout and lazy-load fixture
    # (`test_full_page_web.py`).
    assert kinds == frozenset({"chromium", "webkit", "firefox"})
    assert not kinds & {"chrome", "edge"}


@pytest.mark.parametrize(
    ("kind", "kept"),
    [("chromium", True), ("webkit", False), ("chrome", False), ("edge", False)],
)
def test_capabilities_for_run_narrows_the_token_per_kind(
    monkeypatch: pytest.MonkeyPatch, kind: str, kept: bool
) -> None:
    monkeypatch.setattr(PlaywrightDriver, "FULL_PAGE_SCREENSHOT_KINDS", frozenset({"chromium"}))
    caps = backends.capabilities_for_run("playwright", _web_eff(f"{{kind: {kind}}}"))
    assert (_TOKEN in caps) is kept


# --- A run across browser kinds ----------------------------------------------------------------


def test_full_page_is_refused_across_browsers_flag_kinds() -> None:
    eff = _web_eff("{kind: chromium}")
    with pytest.raises(typer.Exit) as exc:
        run_checks._reject_full_page_across_kinds(
            [_sc(expect=[_FULL])], {"web": eff}, ["chromium", "chrome"]
        )
    assert exc.value.exit_code == 2


def test_full_page_is_refused_across_a_listed_kind() -> None:
    eff = _web_eff("{kind: [chromium, webkit]}")
    with pytest.raises(typer.Exit):
        run_checks._reject_full_page_across_kinds(
            [_sc(steps=[{"assert": [_FULL]}])], {"web": eff}, []
        )


def test_one_kind_proceeds() -> None:
    listed = _web_eff("{kind: [chromium, webkit]}")
    # `--browser chromium` replaces the list with one kind.
    narrowed = apply_engine(listed, "chromium")
    run_checks._reject_full_page_across_kinds([_sc(expect=[_FULL])], {"web": narrowed}, [])
    run_checks._reject_full_page_across_kinds(
        [_sc(expect=[_FULL])], {"web": _web_eff("{kind: chrome}")}, ["chrome"]
    )


def test_many_kinds_without_full_page_proceed() -> None:
    eff = _web_eff("{kind: [chromium, webkit]}")
    run_checks._reject_full_page_across_kinds(
        [_sc(expect=[_VIEWPORT])], {"web": eff}, ["chromium", "chrome"]
    )


# --- A target's hooks.interrupts ---------------------------------------------------------------

_CONFIG = """\
targets:
  myapp:
    platform: {platform}
    subject: {app}
    hooks:
      interrupts:
      - condition: {condition}
        steps:
        - {step}
"""
_PLATFORMS = [
    ("web", "{url: 'http://x'}"),
    ("ios", "{id: com.example.app}"),
    ("android", "{id: com.example.app}"),
]
_FULL_YAML = "{visual: {baseline: page.png, fullPage: true}}"


@pytest.mark.parametrize(("platform", "app"), _PLATFORMS)
def test_config_refuses_full_page_in_an_interrupt_condition(platform: str, app: str) -> None:
    text = _CONFIG.format(
        platform=platform, app=app, condition=_FULL_YAML, step="tap: {id: banner.close}"
    )
    with pytest.raises(ValidationError, match="fullPage"):
        load_config(text)


@pytest.mark.parametrize(("platform", "app"), _PLATFORMS)
def test_config_refuses_full_page_in_interrupt_recovery(platform: str, app: str) -> None:
    text = _CONFIG.format(
        platform=platform, app=app, condition="{exists: {id: b}}", step=f"assert: [{_FULL_YAML}]"
    )
    with pytest.raises(ValidationError, match="fullPage"):
        load_config(text)


def test_config_accepts_a_viewport_visual_in_an_interrupt() -> None:
    text = _CONFIG.format(
        platform="web",
        app="{url: 'http://x'}",
        condition="{exists: {id: b}}",
        step="assert: [{visual: {baseline: page.png}}]",
    )
    assert load_config(text) is not None


# --- The evaluation-time backstop --------------------------------------------------------------


def test_evaluation_fails_full_page_without_a_capture_instead_of_comparing_the_viewport(
    tmp_path: Path,
) -> None:
    baselines = tmp_path / "baselines"
    baselines.mkdir()
    img = Image.new("RGBA", (10, 10), (255, 0, 0, 255))
    img.save(baselines / "page.png")
    (tmp_path / "00-s").mkdir()
    shot = tmp_path / "00-s" / "screenshot.png"
    img.save(shot)  # identical to the baseline, so a viewport comparison would pass
    vc = VisualContext(
        screenshot_path=shot,
        baselines_dir=baselines,
        writer=RunArtifactWriter(tmp_path, Redactor(None)),
        prefix="00-s",
    )
    viewport = evaluate_one([], Assertion.model_validate(_VIEWPORT), ctx=EvalContext(visual=vc))
    assert viewport.ok
    full = evaluate_one([], Assertion.model_validate(_FULL), ctx=EvalContext(visual=vc))
    assert not full.ok
    assert "no full-page capture" in full.reason


# --- The `run` command reaches the refusal -----------------------------------------------------


def _cli_config(tmp_path: Path, kinds: str) -> Path:
    scenario = tmp_path / "s.yaml"
    scenario.write_text(
        "scenarios:\n  - name: s\n    steps: []\n    expect:\n"
        "      - visual: {baseline: page.png, fullPage: true}\n",
        encoding="utf-8",
    )
    cfg = tmp_path / "bajutsu.config.yaml"
    cfg.write_text(
        "targets:\n"
        f"  site: {{ platform: web, subject: {{ url: 'http://x/' }}, runsOn: {{browser: {kinds}}} }}\n",
        encoding="utf-8",
    )
    return cfg


@pytest.mark.parametrize(
    ("kinds", "extra"),
    [
        ("{kind: chromium}", ["--browsers", "chromium,chrome"]),
        ("{kind: [chromium, webkit]}", []),
    ],
    ids=["browsers-flag", "listed-kinds"],
)
def test_run_stops_before_the_run_on_full_page_across_kinds(
    tmp_path: Path, kinds: str, extra: list[str]
) -> None:
    from run_cli import invoke
    from typer.testing import CliRunner

    from bajutsu.cli import app

    cfg = _cli_config(tmp_path, kinds)
    argv = ["run", "--target", "site", "--scenario", str(tmp_path / "s.yaml"), *extra]
    r = invoke(CliRunner(), app, [*argv, "--config", str(cfg)])
    assert r.exit_code == 2, r.output
    assert "cannot run across browser kinds" in r.output
