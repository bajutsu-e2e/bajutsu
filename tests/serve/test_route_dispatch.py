"""A job names the route it runs on, and a `kind: any` job any one of several (BE-0518 unit 4).

Pure: the tokens come from a config file and a scenario text, and the verdicts from `can_serve` over
advertised token sets, so no device is read.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import Engine

from bajutsu.common.capability.route_tokens import (
    ROUTE_SET_PREFIX,
    cap_token,
    route_set_alternatives,
    route_set_token,
    route_tokens,
    setting_token,
    token_route,
)
from bajutsu.common.capability.worker_capability import RUNNER_RESOLVE_TOKEN
from bajutsu.serve.capabilities import (
    can_serve,
    claim_refusal,
    route_refusal,
    unchecked_lease,
)
from bajutsu.serve.helpers import group_capabilities, scenario_route_needs, target_capabilities
from bajutsu.serve.server.db import SqlRepository
from bajutsu.serve.server.models import Base

_CONFIG = """\
targets:
  emu:
    platform: android
    subject: {id: com.x}
  phone:
    platform: android
    subject: {id: com.x}
    runsOn: {android: {kind: device}}
  either:
    platform: android
    subject: {id: com.x}
    runsOn: {android: {kind: any}}
  both:
    platform: android
    subject: {id: com.x}
    runsOn: {android: {kind: [emulator, device]}}
  ios-any:
    platform: ios
    subject: {id: com.x}
    runsOn: {ios: {kind: any, family: ipad}}
  ios-sim:
    platform: ios
    subject: {id: com.x}
"""

_PLAIN = """\
- name: plain
  steps:
    - wait: { for: { id: a }, timeout: 1 }
"""

_ERASE = """\
- name: erase
  preconditions: {subject: {reinstall: erase}}
  steps:
    - wait: { for: { id: a }, timeout: 1 }
"""


@pytest.fixture
def cfg(tmp_path: Path) -> Path:
    path = tmp_path / "bajutsu.config.yaml"
    path.write_text(_CONFIG, encoding="utf-8")
    return path


def _needs(
    cfg: Path, target: str, text: str = _PLAIN, *, fan_out: bool = False
) -> dict[str, list[str]]:
    return scenario_route_needs(cfg, target, "", text, None, fan_out=fan_out)


def _worker(*routes: str, extra: tuple[str, ...] = ()) -> set[str]:
    out = {"platform:android", "platform:ios", "host:darwin", *extra}
    for route in routes:
        out |= route_tokens(route)  # type: ignore[arg-type]
    return out


def _required(cfg: Path, target: str, text: str = _PLAIN) -> list[str]:
    return sorted({*target_capabilities(cfg, target), *_needs(cfg, target, text)})


# --- a fixed kind names its route ---


def test_a_scenario_with_no_capability_still_names_its_route(cfg: Path) -> None:
    assert "route:android-emulator" in _needs(cfg, "emu")
    assert "route:android-device" in _needs(cfg, "phone")
    assert "route:ios-simulator" in _needs(cfg, "ios-sim")


def test_a_device_job_stays_queued_while_the_workers_hold_emulators_alone(cfg: Path) -> None:
    required = _required(cfg, "phone")
    emulator = _worker("android-emulator")
    assert not can_serve(required, emulator)
    # No live worker drives the device route, so the job queues rather than being refused.
    assert route_refusal(required, [emulator]) is None
    assert can_serve(required, _worker("android-device"))
    assert can_serve(required, _worker("android-emulator", "android-device"))


def test_a_list_of_kinds_needs_every_listed_route_on_one_worker(cfg: Path) -> None:
    required = _required(cfg, "both")
    assert not can_serve(required, _worker("android-emulator"))
    assert not can_serve(required, _worker("android-device"))
    assert can_serve(required, _worker("android-emulator", "android-device"))


def test_the_route_token_is_never_dropped_for_a_worker_that_checks_no_routes(cfg: Path) -> None:
    required = _required(cfg, "phone")
    # A worker from before BE-0467 advertises no `cap:` or `setting:` token, and no `route:` one.
    legacy = {"platform:android", "host:darwin"}
    assert not can_serve(required, legacy)
    # A Device Farm worker names the route and advertises no `cap:` or `setting:` token.
    assert can_serve(required, {*legacy, "route:android-device"})


# --- kind: any ---


def test_an_any_target_takes_a_worker_of_either_kind(cfg: Path) -> None:
    needs = _needs(cfg, "either")
    (group,) = [t for t in needs if t.startswith(ROUTE_SET_PREFIX)]
    sets = route_set_alternatives(group)
    assert sets is not None and len(sets) == 2
    assert {token_route(t) for s in sets for t in s} == {"android-emulator", "android-device"}
    required = _required(cfg, "either")
    assert can_serve(required, _worker("android-emulator"))
    assert can_serve(required, _worker("android-device"))
    assert not can_serve(required, _worker("web"))


def test_an_any_job_cannot_mix_two_routes_tokens(cfg: Path) -> None:
    (group,) = [t for t in _needs(cfg, "either") if t.startswith(ROUTE_SET_PREFIX)]
    emulator = route_tokens("android-emulator")
    device = route_tokens("android-device")
    # The route token of one route and a capability of the other do not make one route.
    route = "route:android-emulator"
    mixed = {route} | {t for t in device if not t.startswith("route:")}
    assert not can_serve([group], mixed)
    assert can_serve([group], emulator)
    assert can_serve([group], device)


def test_an_any_target_with_one_candidate_route_needs_plain_tokens(cfg: Path) -> None:
    # `erase` is unsupported on a real iPhone, so only the Simulator is a candidate.
    needs = _needs(cfg, "ios-any", _ERASE)
    assert not [t for t in needs if t.startswith(ROUTE_SET_PREFIX)]
    assert "route:ios-simulator" in needs
    assert setting_token("ios-simulator", "erase") in needs


def test_an_ios_any_device_set_needs_a_worker_that_resolves_the_runner(cfg: Path) -> None:
    needs = _needs(cfg, "ios-any", fan_out=True)
    (group,) = [t for t in needs if t.startswith(ROUTE_SET_PREFIX)]
    by_route = {
        next(token_route(t) for t in s if t.startswith("route:")): s
        for s in route_set_alternatives(group) or []
    }
    device, simulator = by_route["ios-device"], by_route["ios-simulator"]
    assert RUNNER_RESOLVE_TOKEN in device and RUNNER_RESOLVE_TOKEN not in simulator
    # A fan-out job adds the kind token of each route, and the family tokens follow the kind.
    assert {"kind:device", "device:ipad"} <= device
    assert {"kind:simulator", "ipad"} <= simulator


def test_a_device_cloud_never_takes_an_ios_any_job(cfg: Path) -> None:
    required = [*target_capabilities(cfg, "ios-any"), *_needs(cfg, "ios-any", fan_out=True)]
    cloud = {"environment:devicefarm", "kind:device", "platform:ios", "route:ios-device"}
    assert not can_serve([*required, "job:run-intent"], {*cloud, "job:run-intent"})


def test_an_any_target_adds_no_kind_token_to_the_group_base(cfg: Path) -> None:
    assert group_capabilities(cfg, "ios-any") == ["platform:ios"]


# --- the stored token ---


def test_a_route_set_token_is_canonical() -> None:
    a = route_set_token([{"x", "a"}, {"b"}])
    assert a == route_set_token([["b"], ["a", "x"]])
    assert sorted(map(sorted, route_set_alternatives(a) or [])) == [["a", "x"], ["b"]]
    assert route_set_alternatives("platform:ios") is None


def test_a_legacy_worker_drops_cap_tokens_inside_a_set_and_keeps_route_tokens() -> None:
    token = route_set_token(
        [
            {"route:android-emulator", cap_token("android-emulator", "query")},
            {"route:android-device", cap_token("android-device", "query")},
        ]
    )
    assert can_serve([token], {"route:android-device"})
    assert not can_serve([token], {"platform:android"})
    assert unchecked_lease([token], {"route:android-device"})


# --- the claim recheck ---


def test_a_claim_refuses_a_job_whose_route_the_worker_no_longer_drives(cfg: Path) -> None:
    required = _required(cfg, "phone")
    assert claim_refusal(required, route_tokens("android-device")) is None
    assert "route:android-device" in (
        claim_refusal(required, route_tokens("android-emulator")) or ""
    )


def test_a_claim_accepts_an_any_job_when_one_route_remains(cfg: Path) -> None:
    required = _required(cfg, "either")
    assert claim_refusal(required, route_tokens("android-device")) is None
    assert claim_refusal(required, route_tokens("web")) is not None


def test_an_any_job_no_live_driver_can_serve_names_the_nearest_gap(cfg: Path) -> None:
    required = _required(cfg, "either")
    emulator = _worker("android-emulator") - {cap_token("android-emulator", "query")}
    missing = route_refusal(required, [emulator])
    assert missing == [cap_token("android-emulator", "query")]


# --- a job queued before the route split ---


def test_the_server_retires_a_queued_job_that_waits_on_the_old_android_route(
    serve_engine: Callable[..., Engine],
) -> None:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.enqueue_job("old", "o", {}, capabilities=["platform:android", "cap:android:query"])
    repo.enqueue_job("old-setting", "o", {}, capabilities=["setting:android:erase"])
    repo.enqueue_job(
        "new", "o", {}, capabilities=["platform:android", "cap:android-emulator:query"]
    )

    assert sorted(repo.retire_stale_route_jobs()) == ["old", "old-setting"]

    job = repo.get_job("old")
    assert job is not None and job["status"] == "failed"
    assert "BE-0518" in job["result"]["error"] and "submit it again" in job["result"]["error"]
    # A job on a new route token is left to wait for a worker, and a second pass finds nothing.
    queued = repo.get_job("new")
    assert queued is not None and queued["status"] == "queued"
    assert repo.retire_stale_route_jobs() == []


def test_start_logs_each_job_it_retires_and_tolerates_no_database(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from bajutsu.serve.bootstrap import _retiring_stale_routes

    class _Repo:
        def retire_stale_route_jobs(self) -> list[str]:
            return ["j1", "j2"]

    assert _retiring_stale_routes(None) is None
    repo = _Repo()
    with caplog.at_level("WARNING"):
        assert _retiring_stale_routes(repo) is repo
    assert "failed 2 queued Android job(s)" in caplog.text and "j1, j2" in caplog.text


def test_an_unmigrated_database_retires_nothing(serve_engine: Callable[..., Engine]) -> None:
    # The operator migrates a configured database, so a start may precede it: no jobs table.
    assert SqlRepository(serve_engine()).retire_stale_route_jobs() == []


def test_a_missing_group_table_leaves_the_job_queued_and_says_so(
    serve_engine: Callable[..., Engine], caplog: pytest.LogCaptureFixture
) -> None:
    from bajutsu.serve.server.db import QueuedJob

    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.register_job_group(
        "g1",
        org_id="default",
        key="k1",
        digest="d",
        compat_key=None,
        jobs=[
            QueuedJob(id="old", spec={}, capabilities=["cap:android:query"]),
            QueuedJob(id="old-setting", spec={}, capabilities=["setting:android:erase"]),
        ],
        fail_fast=True,
    )
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE job_groups")

    with caplog.at_level("WARNING"):
        assert repo.retire_stale_route_jobs() == []

    # One warning for both: the first failure stops the pass and counts every job it leaves.
    assert caplog.text.count("could not retire") == 1
    assert "could not retire 2 queued Android job(s)" in caplog.text
    for job_id in ("old", "old-setting"):
        job = repo.get_job(job_id)
        assert job is not None and job["status"] == "queued"


def test_retiring_a_job_of_a_fail_fast_group_stops_its_siblings(
    serve_engine: Callable[..., Engine],
) -> None:
    from bajutsu.serve.server.db import QueuedJob

    engine = serve_engine()
    Base.metadata.create_all(engine)
    repo = SqlRepository(engine)
    repo.register_job_group(
        "g1",
        org_id="default",
        key="k1",
        digest="d",
        compat_key=None,
        jobs=[
            QueuedJob(id="old", spec={}, capabilities=["cap:android:query"]),
            QueuedJob(id="sibling", spec={}, capabilities=["route:android-emulator"]),
        ],
        fail_fast=True,
    )

    assert repo.retire_stale_route_jobs() == ["old"]

    status = {j: (repo.get_job(j) or {}).get("status") for j in ("old", "sibling")}
    assert status == {"old": "failed", "sibling": "cancelled"}


def test_a_worker_that_checks_no_routes_is_no_driver_that_could_refuse_a_job(cfg: Path) -> None:
    # A Device Farm worker names its device route and advertises no `cap:` or `setting:` token, so
    # a gap on those tokens must not turn a submission it cannot take anyway into a refusal.
    required = _required(cfg, "phone")
    cloud = {"environment:devicefarm", "platform:android", "route:android-device"}
    assert route_refusal(required, [cloud]) is None


def test_a_refusal_names_why_the_route_set_that_holds_a_token_is_needed(cfg: Path) -> None:
    from bajutsu.serve.operations.dispatch import _needed_by

    needs = _needs(cfg, "either")
    (group,) = [t for t in needs if t.startswith(ROUTE_SET_PREFIX)]
    inner = next(iter(route_set_alternatives(group) or []))
    assert _needed_by(needs, next(iter(inner))) == needs[group]
    assert _needed_by({"a": ["x"]}, "a") == ["x"]
    assert _needed_by({}, "missing") == []
