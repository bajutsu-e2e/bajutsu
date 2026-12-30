"""Tests for the object-storage-backed ScenarioStorage (BE-0015 server phase).

`ObjectScenarioStorage` is the real backing for `StorageScenarioStore`'s `ScenarioStorage` slice:
scenarios live in S3-compatible object storage (R2) at ``<prefix>scenarios/<app>/<name>.yaml``. The
object-store client is injected, so an in-memory fake drives the contract here. The known projects
come from the control plane's configured apps (no Postgres registry in the single-tenant path), and
*prefix* is parameterized so a tenant prefix can scope a shared bucket later without a contract
change.
"""

from __future__ import annotations

from _shared import FakeObjectStore

from bajutsu.serve.server.scenarios import ObjectScenarioStorage, StorageScenarioStore

SCENARIO = "description: smoke\nscenarios:\n  - name: alpha\n    steps: []\n    expect:\n      - exists:\n          id: none\n          negate: true\n"


def test_has_app_comes_from_the_configured_apps() -> None:
    storage = ObjectScenarioStorage(FakeObjectStore(), lambda _session, _org: {"demo", "other"})
    assert storage.has_app("demo") is True
    assert storage.has_app("ghost") is False


def test_save_then_read_round_trips_under_the_app_prefix() -> None:
    store = FakeObjectStore()
    storage = ObjectScenarioStorage(store, lambda _session, _org: {"demo"})
    assert storage.save("demo", "smoke.yaml", SCENARIO) == "smoke.yaml"
    assert store.objects["scenarios/demo/smoke.yaml"] == SCENARIO.encode()
    assert storage.read("demo", "smoke.yaml") == SCENARIO
    assert storage.read("demo", "missing.yaml") is None
    assert storage.read("demo", None) is None
    assert storage.save("demo", None, "x") is None


def test_list_summarizes_only_the_apps_direct_yaml_children() -> None:
    store = FakeObjectStore(
        {
            "scenarios/demo/smoke.yaml": SCENARIO.encode(),
            "scenarios/demo/sub/nested.yaml": b"- name: x\n  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n",  # not a direct child
            "scenarios/demo/notes.txt": b"x",  # not a *.yaml
            "scenarios/other/theirs.yaml": b"- name: y\n  steps: []\n  expect:\n    - exists:\n        id: none\n        negate: true\n",  # a different app
        }
    )
    storage = ObjectScenarioStorage(store, lambda _session, _org: {"demo", "other"})
    listed = storage.list("demo")
    assert [s["file"] for s in listed] == ["smoke.yaml"]
    assert listed[0]["names"] == ["alpha"] and listed[0]["description"] == "smoke"
    assert listed[0]["path"] == "smoke.yaml"  # the ref the run/read commands take


def test_list_and_read_degrade_non_utf8_and_skip_unsafe_keys() -> None:
    # A non-UTF-8 object must not 500 the listing/read, and list must only surface keys that
    # read/save would accept (a safe *.yaml ref), so it never shows an unreadable/unrunnable entry.
    store = FakeObjectStore(
        {
            "scenarios/demo/smoke.yaml": SCENARIO.encode(),
            "scenarios/demo/bad.yaml": b"\xff\xfe not utf-8",
            "scenarios/demo/notes.txt": b"x",  # not a *.yaml -> rejected by valid_scenario_ref
        }
    )
    storage = ObjectScenarioStorage(store, lambda _session, _org: {"demo"})
    files = {s["file"] for s in storage.list("demo")}
    assert files == {"smoke.yaml", "bad.yaml"}  # the .txt is filtered out
    assert storage.read("demo", "bad.yaml") is not None  # lenient decode, no crash


def test_prefix_scopes_a_shared_bucket() -> None:
    store = FakeObjectStore()
    storage = ObjectScenarioStorage(store, lambda _session, _org: {"demo"}, prefix="org1/")
    storage.save("demo", "smoke.yaml", SCENARIO)
    assert "org1/scenarios/demo/smoke.yaml" in store.objects
    assert storage.read("demo", "smoke.yaml") == SCENARIO


def test_drives_the_scenario_store_seam() -> None:
    # The object backing satisfies the ScenarioStorage slice StorageScenarioStore consumes.
    store = FakeObjectStore({"scenarios/demo/smoke.yaml": SCENARIO.encode()})
    scope = StorageScenarioStore(
        ObjectScenarioStorage(store, lambda _session, _org: {"demo"})
    ).scope("demo")
    assert scope is not None
    assert scope.read("smoke.yaml") == SCENARIO
    assert (
        StorageScenarioStore(ObjectScenarioStorage(store, lambda _session, _org: {"demo"})).scope(
            "ghost"
        )
        is None
    )
