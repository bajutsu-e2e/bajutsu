"""A hosted-style `ServeState` and a recording executor for the Device Farm tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from bajutsu.serve.state import ServeState

SCENARIO = "- name: a\n  steps:\n    - tap: { id: x }\n"


def storage_state(
    tmp_path: Path, executor: Any, *, app_path: str = "app.apk", store: bool = True
) -> ServeState:
    """A server whose scenario store ships scenario text as materials, as the hosted store does.

    The config's directory holds the binary its `appPath` names, and the server has an object store
    to deliver it through unless *store* is False.
    """
    from unittest import mock

    from _fakes.stores import FakeObjectStore
    from _shared import queue_repository

    from bajutsu.serve.scenarios import Runnable

    cfg = tmp_path / "server" / "bajutsu.config.yaml"
    cfg.parent.mkdir()
    cfg.write_text(
        (
            "targets:\n"
            "  demo:\n"
            "    platform: android\n"
            "    runsOn: {android: {kind: device}}\n"
            f"    subject: {{id: com.example.demo, path: {app_path}}}\n"
            f"    paths: {{scenarios: scenarios}}\n"
        ),
        encoding="utf-8",
    )
    (cfg.parent / "app.apk").write_bytes(b"APK")

    class _Scope:
        def list(self) -> list[dict[str, str]]:
            return [{"file": "one.yaml"}]

        def runnable(self, name: str) -> Runnable:
            return Runnable(arg=f"scenarios/{name}", materials={f"scenarios/{name}": SCENARIO})

        def read(self, name: str) -> str:
            return SCENARIO

        def directory(self) -> None:
            return None

    class _Store:
        def scope(self, *_a: Any, **_k: Any) -> _Scope:
            return _Scope()

    state = ServeState(
        config=cfg,
        runs_dir=tmp_path / "runs",
        cwd=cfg.parent,
        executor=executor,
        repository=queue_repository(),
    )
    if store:
        state.object_store = FakeObjectStore()
    bundle = mock.MagicMock()
    bundle.scenarios = _Store()
    state.for_org = lambda *_a, **_k: bundle  # type: ignore[method-assign]
    return state


class RecordingExecutor:
    def __init__(self) -> None:
        self.jobs: list[Any] = []

    def dispatch(self, _state: ServeState, job: Any) -> None:
        self.jobs.append(job)


def recording_client(regions: list[str]) -> Callable[[str], Any]:
    """A Device Farm client factory that records the region it was asked for."""

    def make(region: str) -> Any:
        regions.append(region)
        return object()

    return make
