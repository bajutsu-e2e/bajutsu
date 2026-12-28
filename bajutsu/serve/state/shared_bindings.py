"""Config bindings held in the database, so every replica answers with the same one (BE-0521)."""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from .config_binding import BindingOrigin, ConfigBinding

if TYPE_CHECKING:
    from bajutsu.serve.server.db import Repository

# The fallback's key: no session and no org, neither of which a real slot leaves empty.
_FALLBACK = ("", "")


class ConfigUnavailable(RuntimeError):
    """A bound configuration this replica cannot materialize.

    Raised rather than falling back: the request would otherwise run a configuration nobody chose.
    """


def binding_record(binding: ConfigBinding, org: str) -> dict[str, Any] | None:
    """What another replica needs to materialize *binding*, or None for a local file.

    A Git source is pinned to the commit this replica resolved, so two replicas never serve two
    commits of one moving branch.
    """
    owner = binding.org or org
    if (upload := binding.upload) is not None:
        if upload.artifact_shas is not None:
            return {
                "kind": "upload",
                "org": owner,
                "artifacts": dict(upload.artifact_shas),
                "filename": upload.filename,
                "scenariosName": upload.scenarios_name,
            }
        return {
            "kind": "upload",
            "org": owner,
            "sha256": upload.sha256,
            "filename": upload.filename,
            "size": upload.size,
        }
    if (provenance := binding.provenance) is not None and "sha" in provenance:
        locator = {k: provenance[k] for k in ("host", "owner", "repo", "path", "ref")}
        return {"kind": "git", "org": owner, "locator": locator, "sha": provenance["sha"]}
    return None


def launch_digest(config: Path | None) -> str:
    """The launch configuration's content digest, empty when there is none to read."""
    if config is None or not config.is_file():
        return ""
    return hashlib.sha256(config.read_bytes()).hexdigest()


class SharedBindings:
    """The database's bindings, with each materialized one cached until its row changes.

    A slot is ``(session, org)``; a session of None names the deployment's fallback, which counts
    only while the launch configuration it was written over is still the one deployed.
    """

    def __init__(
        self,
        repository: Repository,
        materialize: Callable[[str, dict[str, Any]], ConfigBinding],
        *,
        launch: str,
        capacity: int,
    ) -> None:
        self._repo = repository
        self._materialize = materialize
        self._launch = launch
        self._capacity = capacity
        self._cache: OrderedDict[tuple[str, str], tuple[str, ConfigBinding]] = OrderedDict()
        self._lock = threading.Lock()
        # A fallback written over another launch configuration is discarded, not just ignored, or
        # redeploying that configuration would bring it back.
        row = repository.get_config_binding(*_FALLBACK)
        if row is not None and row["launch"] != launch:
            repository.delete_config_binding(*_FALLBACK)

    def read(self, session: str | None, org: str) -> tuple[bool, ConfigBinding | None]:
        """Whether the slot has a row, and its binding — None when it reads the fallback.

        Raises:
            ConfigUnavailable: the row names a configuration this replica cannot materialize.
        """
        key = _FALLBACK if session is None else (session, org)
        row = self._repo.get_config_binding(*key)
        if row is None or (session is None and row["launch"] != self._launch):
            return False, None
        source = row["source"]
        if source is None:
            return True, None
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None and cached[0] == row["version"]:
            return True, cached[1]
        # Outside the lock: materializing fetches from Git or the object store.
        binding = replace(
            self._materialize(source["org"], source), origin=cast("BindingOrigin", row["origin"])
        )
        self._keep(key, row["version"], binding)
        return True, binding

    def write(
        self,
        session: str | None,
        org: str,
        binding: ConfigBinding | None,
        *,
        inherited: bool = False,
    ) -> None:
        """Make *binding* the slot's, or mark the slot as reading the fallback when None.

        An *inherited* write yields to a row already there: a member who bound while the restore
        was fetching keeps what they chose.
        """
        key = _FALLBACK if session is None else (session, org)
        record = None if binding is None else binding_record(binding, org)
        origin: BindingOrigin = (
            "deployment" if session is None else "inherited" if inherited else "session"
        )
        version = self._repo.put_config_binding(
            *key,
            source=record,
            origin=origin,
            launch=self._launch if session is None else "",
            if_absent=inherited,
        )
        if version is not None and binding is not None:
            self._keep(key, version, replace(binding, origin=origin))

    def forget(self, session: str | None, org: str) -> None:
        """Drop the slot's row, for a binding only this process can hold."""
        self._repo.delete_config_binding(*(_FALLBACK if session is None else (session, org)))

    def _keep(self, key: tuple[str, str], version: str, binding: ConfigBinding) -> None:
        with self._lock:
            self._cache[key] = (version, binding)
            self._cache.move_to_end(key)
            while len(self._cache) > self._capacity:
                self._cache.popitem(last=False)
