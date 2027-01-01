"""Tests for loading a persisted run back into the report renderer (BE-0068).

The renderer must be a pure function of data stored in the run dir, so a finished run can be
re-rendered offline. These pin the round-trip (manifest -> RunResults without loss), version
tolerance (an older manifest still loads), and that the manifest carries the render model.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bajutsu.common.assertions import AssertionResult, VisualEvidence
from bajutsu.common.drivers.actuation import Actuation
from bajutsu.common.evidence import Artifact
from bajutsu.common.orchestrator import (
    AlertEvent,
    IgnoredSetting,
    InjectedContext,
    RunResult,
    SkippedCapture,
    StepOutcome,
    SystemAlertTap,
    TargetDeviceInfo,
)
from bajutsu.common.report.load import load_run, results_from_manifest
from bajutsu.common.report.manifest import manifest_dict


def _result() -> RunResult:
    return RunResult(
        scenario="checkout",
        ok=False,
        steps=[
            StepOutcome(
                index=0,
                action="tap home.start",
                ok=True,
                duration_s=0.5,
                started_at=1_700_000_000.25,
                assertion_results=[AssertionResult(ok=True, kind="exists", detail="home.title")],
                artifacts=[Artifact("0/shot.png", "screenshot", "simctl")],
                alerts=[AlertEvent("Allow")],
                actuations=[
                    Actuation(
                        gesture="tap",
                        via="coordinate",
                        unit="point",
                        points=((60.0, 120.0),),
                        frame=(20.0, 100.0, 80.0, 40.0),
                        target="home.start",
                    ),
                    # A handle-based record: no point, and a duration — so the round trip is exercised
                    # for both shapes, including the `None`s JSON keeps as nulls.
                    Actuation(
                        gesture="longPress",
                        via="handle",
                        unit="point",
                        target="home.start",
                        duration_s=0.7,
                    ),
                ],
            ),
            StepOutcome(index=1, action="tap pay", ok=False, reason="not found"),
        ],
        expect_results=[
            AssertionResult(
                ok=False,
                kind="visual",
                detail="home",
                reason="diff 3%",
                visual=VisualEvidence("home", "1/visual-actual.png", diff_pct=3.0, missing=False),
            )
        ],
        failure="pay missing",
        artifacts=[Artifact("network.json", "network", "collector")],
        backend="xcuitest",
        device="UDID-1",
        device_name="iPhone 17 Pro",
        device_runtime="iOS 26",
        duration_s=2.5,
        video_anchor_s=1_700_000_000.0,
        # wall_offset_s is deliberately left at its default: manifest_dict excludes it (BE-0348 —
        # see test_manifest.py's test_manifest_excludes_wall_offset_s), so a non-default value here
        # would make this round-trip test fail for a reason unrelated to what it checks.
        # One of each kind, so the discriminator that tells a swiped banner from a dismissed alert
        # (BE-0416) is exercised by the round trip rather than only its default.
        expect_alerts=[
            AlertEvent("Dismiss"),
            AlertEvent("Ready for Apple Intelligence", kind="notificationBanner"),
        ],
        expect_actuations=[
            Actuation(gesture="systemAlert", via="handle", unit="point", target="alert.dismiss")
        ],
        skipped_captures=[SkippedCapture("video", "no eligible backend")],
        ignored_settings=[IgnoredSetting("device", "erase", "keeps app data")],
        injected_contexts=[InjectedContext("site", ["session"], True)],
        device_notes=["the video recording never confirmed it started"],
        expect_warnings=["uncaught page error: boom"],
    )


def test_round_trip_through_manifest_is_lossless() -> None:
    original = [_result()]
    # go through JSON the way the run dir does, then back
    data = json.loads(json.dumps(manifest_dict("r1", original)))
    assert results_from_manifest(data) == original


def test_manifest_carries_schema_version_and_source_name() -> None:
    data = manifest_dict("r1", [_result()], source_name="smoke.yaml")
    # bumped for a scenario's `expect_warnings` (v38), after an aborted run's `aborted` reason (v37), after a rerun's `rerunOf` and `notFound`
    # (v29, BE-0531), after a `while` step's run count and per-check results (v28, BE-0566), after a touch's
    # `delivery` verdict (v27, BE-0462), after a scenario's `injected_contexts`
    # (v26, BE-0529), a web target's `app.version` (v25, BE-0532), a scenario's `evidence_prefix`
    # (v24, BE-0546), the `redact.patterns` match counts (v23, BE-0539), a `press` actuation's key
    # and count (v22, BE-0527) and a `parallel` step's per-request records (v21, BE-0522)
    assert data["schemaVersion"] == 38
    assert data["sourceName"] == "smoke.yaml"


def test_loads_a_legacy_manifest_without_schema_version() -> None:
    # a run baked before versioning: no schemaVersion / sourceName, no newer fields
    legacy = {
        "runId": "old",
        "ok": True,
        "backend": "xcuitest",
        "scenarios": [{"scenario": "smoke", "ok": True, "steps": []}],
    }
    [r] = results_from_manifest(legacy)
    assert r.scenario == "smoke" and r.ok is True and r.steps == []


def test_ignores_unknown_newer_fields() -> None:
    # a manifest from a newer version with a field this code doesn't know must not crash
    data = manifest_dict("r1", [_result()])
    data["scenarios"][0]["futureField"] = "ignored"  # type: ignore[index]
    assert results_from_manifest(data)[0].scenario == "checkout"


def test_load_run_normalizes_malformed_scenario_to_valueerror(tmp_path: Path) -> None:
    # A manifest present but a corrupt scenario.yaml is "malformed" — load_run raises ValueError
    # (not a bare yaml.YAMLError), honoring its one documented malformed-input type so callers can
    # catch a single type for "can't load this run" (BE-0068 serve render-on-view falls back then).
    run = tmp_path / "r1"
    run.mkdir()
    (run / "manifest.json").write_text('{"runId": "r1", "scenarios": []}', encoding="utf-8")
    (run / "scenario.yaml").write_text("{ bad: yaml ::", encoding="utf-8")
    with pytest.raises(ValueError, match="malformed run model"):
        load_run(run)


def test_load_run_missing_file_raises_oserror(tmp_path: Path) -> None:
    # A missing run (no manifest.json) stays an OSError, distinct from malformed content.
    with pytest.raises(OSError, match="manifest"):
        load_run(tmp_path / "nope")


def test_a_malformed_actuation_record_is_dropped_whole_not_field_by_field() -> None:
    # Per-field degradation would be worse than useless here: a swipe whose second point is corrupt
    # would reconstruct as a plausible one-point gesture, and a corrupt `frame` would become None —
    # which in this schema *means* "the driver resolved no element". Dropping the record keeps every
    # surviving record trustworthy.
    data = manifest_dict("r1", [_result()])
    step = data["scenarios"][0]["steps"][0]  # type: ignore[index]
    step["actuations"] = [
        {"gesture": "swipe", "via": "coordinate", "unit": "pixel", "points": [[1, 2], ["a", "b"]]},
        {"gesture": "tap", "via": "coordinate", "unit": "pixel", "frame": [1, 2, 3]},
        {"via": "coordinate", "unit": "pixel"},  # no gesture at all
        {"gesture": "tap", "via": "coordinate", "unit": "pixel", "points": [[9, 9]]},
    ]

    [restored] = results_from_manifest(data)

    # Only the well-formed record survives; the three damaged ones are gone, not half-reconstructed.
    assert [(a.gesture, a.points) for a in restored.steps[0].actuations] == [("tap", ((9.0, 9.0),))]


def test_a_substitution_survives_the_round_trip() -> None:
    # The token is the only signal that the element actuated is not the one the selector named, so a
    # report re-rendered offline has to still carry it.
    original = [_result()]
    original[0].steps[0].actuations.append(
        Actuation(
            gesture="tap",
            via="handle",
            unit="point",
            target="log.count-Increment",
            substitution="soleHittableDescendant",
        )
    )
    data = json.loads(json.dumps(manifest_dict("r1", original)))
    assert results_from_manifest(data) == original


def test_an_older_manifest_without_substitution_loads_as_none() -> None:
    # v6 and earlier carry no such key, and its absence means exactly what a reader should conclude:
    # no substitution happened.
    data = manifest_dict("r1", [_result()])
    step = data["scenarios"][0]["steps"][0]  # type: ignore[index]
    step["actuations"] = [{"gesture": "tap", "via": "handle", "unit": "point"}]

    [restored] = results_from_manifest(data)

    assert restored.steps[0].actuations[0].substitution is None


def test_a_malformed_substitution_degrades_without_dropping_the_record() -> None:
    # Unlike geometry, a damaged token cannot make a record read as a different gesture — dropping
    # the whole record over it would lose the coordinate evidence for no gain.
    data = manifest_dict("r1", [_result()])
    step = data["scenarios"][0]["steps"][0]  # type: ignore[index]
    step["actuations"] = [
        {"gesture": "tap", "via": "handle", "unit": "point", "substitution": 7},
    ]

    [restored] = results_from_manifest(data)

    assert len(restored.steps[0].actuations) == 1
    assert restored.steps[0].actuations[0].substitution is None


def test_an_actuation_instant_survives_the_round_trip() -> None:
    # The report re-renders from the manifest on every view, so the instant a row's highlight
    # switches at has to come back from it unchanged.
    original = [_result()]
    original[0].steps[0].actuations.append(
        Actuation(gesture="tap", via="handle", unit="point", at=1_700_000_002.85)
    )
    data = json.loads(json.dumps(manifest_dict("r1", original)))
    assert results_from_manifest(data) == original


def test_an_older_or_damaged_actuation_instant_loads_as_none_and_keeps_the_record() -> None:
    # v11 and earlier carry no instant, which reads as "switch at the step's start" — and a damaged
    # one must not cost the record's geometry either.
    data = manifest_dict("r1", [_result()])
    step = data["scenarios"][0]["steps"][0]  # type: ignore[index]
    step["actuations"] = [
        {"gesture": "tap", "via": "handle", "unit": "point"},
        {"gesture": "tap", "via": "handle", "unit": "point", "at": "soon"},
    ]

    [restored] = results_from_manifest(data)

    assert [a.at for a in restored.steps[0].actuations] == [None, None]


def test_a_generated_value_survives_the_round_trip() -> None:
    # The recorded value is the run's only trace of what a `generate` step produced (BE-0377), so a
    # report re-rendered offline has to still carry it.
    original = [_result()]
    original[0].steps[0].generated = "k7fq2xzp"
    data = json.loads(json.dumps(manifest_dict("r1", original)))
    assert results_from_manifest(data) == original


def test_an_older_manifest_without_generated_loads_as_none() -> None:
    # v7 and earlier carry no such key, and its absence means what a reader should conclude: this
    # step produced no value.
    data = manifest_dict("r1", [_result()])
    step = data["scenarios"][0]["steps"][0]  # type: ignore[index]
    del step["generated"]

    [restored] = results_from_manifest(data)

    assert restored.steps[0].generated is None


def test_a_system_alert_tap_survives_the_round_trip() -> None:
    # Which button a `handleSystemAlert` step tapped and why (BE-0445): the only record of what a
    # position rule landed on under a language the label table does not cover.
    original = [_result()]
    original[0].steps[0].system_alert = SystemAlertTap(
        label="Erlauben", rule="position: button 2 of 2"
    )
    data = json.loads(json.dumps(manifest_dict("r1", original)))
    assert results_from_manifest(data) == original


@pytest.mark.parametrize(
    "stored",
    [
        "absent",
        None,
        "not-a-record",
        {},
        {"label": "Allow"},
        {"label": "", "rule": "sel"},
        {"label": 7, "rule": "sel"},
    ],
)
def test_a_manifest_without_a_system_alert_tap_loads_as_none(stored: object) -> None:
    # v11 and earlier carry no such key; a damaged value reads the same way rather than failing the load.
    data = manifest_dict("r1", [_result()])
    step = data["scenarios"][0]["steps"][0]  # type: ignore[index]
    if stored == "absent":
        del step["system_alert"]
    else:
        step["system_alert"] = stored

    [restored] = results_from_manifest(data)

    assert restored.steps[0].system_alert is None


def test_a_loader_side_drop_is_disclosed_through_dropped_actuations() -> None:
    # A truncated log discloses itself through `dropped_actuations` when a *driver* truncates it
    # (BE-0332 Unit 4's own reasoning for why a log line is not evidence). A record that instead
    # arrives damaged and is dropped by the loader must add to that same field, not vanish into a
    # warning line the run directory never keeps — the report and the trace only look at the field.
    data = manifest_dict("r1", [_result()])
    step = data["scenarios"][0]["steps"][0]  # type: ignore[index]
    step["actuations"] = [
        {"gesture": "tap", "via": "coordinate", "unit": "pixel", "points": [["a", "b"]]},
        {"gesture": "tap", "via": "coordinate", "unit": "pixel", "points": [[9, 9]]},
    ]
    step["dropped_actuations"] = 2  # the run's own truncation count, already recorded

    [restored] = results_from_manifest(data)

    # The loader's one fresh drop adds to the two the run already disclosed, rather than replacing or
    # ignoring them.
    assert restored.steps[0].dropped_actuations == 3


def test_a_wrong_typed_dropped_actuations_count_does_not_crash_the_render() -> None:
    # `dropped_actuations` is itself a disclosure mechanism: a wrong-typed value stored under it (a
    # hand-edited or corrupted manifest) must degrade to "nothing extra disclosed", not raise out of
    # `results_from_manifest` and take the whole report down with it.
    data = json.loads(json.dumps(manifest_dict("r1", [_result()])))
    step = data["scenarios"][0]["steps"][0]
    step["dropped_actuations"] = "oops"

    [restored] = results_from_manifest(data)

    assert restored.steps[0].dropped_actuations == 0


def test_a_negative_dropped_actuations_count_degrades_to_zero() -> None:
    # A count is disclosure, not just a type: a negative value is exactly as nonsensical to render
    # ("+-1 actuation(s) missing") as a wrong-typed one, so it must degrade the same way.
    data = json.loads(json.dumps(manifest_dict("r1", [_result()])))
    step = data["scenarios"][0]["steps"][0]
    step["dropped_actuations"] = -1

    [restored] = results_from_manifest(data)

    assert restored.steps[0].dropped_actuations == 0


def test_a_malformed_expect_actuation_is_disclosed_through_its_own_dropped_count() -> None:
    # `expect_actuations` is the one other place an `Actuation` list lives on the manifest (the
    # alert-guard's expect-phase dismissing tap, which belongs to no step), so a damaged record there
    # must be disclosed the same way a step's own dropped actuation already is, not silently vanish.
    data = manifest_dict("r1", [_result()])
    data["scenarios"][0]["expect_actuations"] = [  # type: ignore[index]
        {"gesture": "tap", "via": "coordinate", "unit": "point", "points": [["a", "b"]]},
        {"gesture": "tap", "via": "coordinate", "unit": "point", "points": [[9, 9]]},
    ]
    data["scenarios"][0]["dropped_expect_actuations"] = 2  # type: ignore[index]

    [restored] = results_from_manifest(data)

    # The loader's one fresh drop adds to the two the run already disclosed, rather than replacing or
    # ignoring them.
    assert len(restored.expect_actuations) == 1
    assert restored.dropped_expect_actuations == 3


def test_a_wrong_typed_scalar_field_degrades_to_none_not_a_string() -> None:
    # `target` / `accepted` / `duration_s` / `scale` / `radians` carry no runtime check of their own
    # today, so a corrupt value among them reconstructs into an `Actuation` whose field holds a string
    # where `bool | None` or `float | None` is declared — mypy accepts it because `known` is `Any`.
    # Downstream that reads as a refused attempt landing (`accepted is False` is `False` for the string
    # "no") or a bogus duration rendered verbatim. Each field must instead degrade to the same "not
    # recorded" `None` a corrupt geometry field already gets.
    data = manifest_dict("r1", [_result()])
    step = data["scenarios"][0]["steps"][0]  # type: ignore[index]
    step["actuations"] = [
        {
            "gesture": "tap",
            "via": "coordinate",
            "unit": "pixel",
            "accepted": "no",
            "duration_s": "1.5s",
        }
    ]

    [restored] = results_from_manifest(data)

    [record] = restored.steps[0].actuations
    assert (record.accepted, record.duration_s) == (None, None)


def test_one_malformed_record_does_not_fail_the_whole_render() -> None:
    # A missing required key used to raise a bare dataclass TypeError out of the loader, taking down
    # the entire run's report for one bad entry.
    data = manifest_dict("r1", [_result()])
    data["scenarios"][0]["steps"][0]["actuations"] = [{"nothing": "useful"}]  # type: ignore[index]

    [restored] = results_from_manifest(data)

    assert restored.scenario == "checkout"
    assert restored.steps[0].actuations == []


def _multi_target_result() -> RunResult:
    """A multi-target scenario's result: no singular device, one row per declared target (BE-0428)."""
    return RunResult(
        scenario="cross-target",
        ok=True,
        steps=[
            StepOutcome(index=0, action="tap post.like", target="app"),
            StepOutcome(index=1, action="assert", target="web"),
        ],
        expect_results=[AssertionResult(ok=True, kind="value", detail="1", target="web")],
        target_devices={
            "app": TargetDeviceInfo(
                backend="xcuitest",
                device="UD-1",
                device_name="iPhone 15",
                device_runtime="iOS 17.2",
            ),
            "web": TargetDeviceInfo(backend="playwright", device="web-0"),
        },
    )


def test_a_multi_target_result_round_trips_through_the_manifest() -> None:
    # `target_devices` is a mapping of sub-dataclasses, which `_kw` alone would leave as plain
    # dicts — the loader has to reconstruct it explicitly, and this is what catches a miss.
    original = [_multi_target_result()]
    data = json.loads(json.dumps(manifest_dict("r1", original)))
    assert results_from_manifest(data) == original


def test_a_step_and_an_expect_entry_keep_their_target_through_the_manifest() -> None:
    # The per-step and per-assertion labels are what let a report say which platform produced each
    # row, so they have to survive the run that wrote them.
    data = json.loads(json.dumps(manifest_dict("r1", [_multi_target_result()])))
    [r] = results_from_manifest(data)
    assert [s.target for s in r.steps] == ["app", "web"]
    assert [a.target for a in r.expect_results] == ["web"]


def test_a_legacy_manifest_with_no_target_keys_loads_with_empty_ones() -> None:
    # Version tolerance the other way: a run written before BE-0428 carries neither key, and must
    # load as "this run declared no targets" rather than failing.
    legacy = {
        "runId": "old",
        "ok": True,
        "scenarios": [{"scenario": "smoke", "ok": True, "steps": [{"index": 0, "action": "tap"}]}],
    }
    [r] = results_from_manifest(legacy)
    assert r.target_devices == {}
    assert r.steps[0].target == ""


def test_a_damaged_target_devices_entry_is_dropped_rather_than_crashing_the_render() -> None:
    # The same untrusting read the actuation records get: a manifest is re-read long after the run
    # that wrote it, so a non-object under a target name must cost that row, not the whole report.
    data = json.loads(json.dumps(manifest_dict("r1", [_multi_target_result()])))
    data["scenarios"][0]["target_devices"]["web"] = "not-an-object"
    [r] = results_from_manifest(data)
    assert sorted(r.target_devices) == ["app"]


def test_step_warnings_survive_the_round_trip() -> None:
    # A `totp` window wait's wall-clock jump note (BE-0474), shown beside a later expired-code failure.
    original = [_result()]
    original[0].steps[0].warnings = ("totp: wall clock jumped +12s during window wait; 4s left",)
    data = json.loads(json.dumps(manifest_dict("r1", original)))
    assert results_from_manifest(data) == original


@pytest.mark.parametrize("stored", ["absent", None, [], [7, None]])
def test_a_manifest_without_step_warnings_loads_as_empty(stored: object) -> None:
    # v15 and earlier carry no such key; a step without it predates the field, so it has no warnings.
    data = manifest_dict("r1", [_result()])
    step = data["scenarios"][0]["steps"][0]  # type: ignore[index]
    if stored == "absent":
        del step["warnings"]
    else:
        step["warnings"] = stored

    [restored] = results_from_manifest(data)

    assert restored.steps[0].warnings == ()
