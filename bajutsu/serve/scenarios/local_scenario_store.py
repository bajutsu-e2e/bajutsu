"""The on-disk scenario store: resolve an app to its directory, then scope to it."""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from .local_scenario_scope import LocalScenarioScope
from .scenario_scope import ScenarioScope


class LocalScenarioStore:
    """Resolves an app to its on-disk scenarios dir, then scopes operations to it.

    The dir is resolved through a callable rather than captured, so a config opened from the UI
    after construction is reflected (the resolver reads the live serve state). The resolver takes the
    requesting session and acting org along with the app, because which configuration is bound is a
    per-session question (BE-0393 unit 2).
    """

    def __init__(self, resolve_dir: Callable[[str | None, str | None, str], Path | None]) -> None:
        self._resolve_dir = resolve_dir
        # Held here, not on the per-request scope: a record job writes its file only when it
        # finishes, so the paths handed out at dispatch must outlive the request. Keyed by dir
        # because one store serves several scenario dirs.
        self._reserved: defaultdict[Path, set[Path]] = defaultdict(set)
        self._reserve_lock = threading.Lock()

    def scope(
        self, app: str | None, *, session: str | None = None, org: str = ""
    ) -> ScenarioScope | None:
        scn_dir = self._resolve_dir(app, session, org)
        if scn_dir is None:
            return None
        return LocalScenarioScope(scn_dir, self._reserved[scn_dir], self._reserve_lock)
