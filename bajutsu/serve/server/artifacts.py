"""An object-storage ArtifactStore for the hosted backend (BE-0015 server phase).

`LocalArtifactStore` reads run artifacts from the filesystem. `ObjectStorageArtifactStore` keeps
the same `ArtifactStore` contract but serves them from S3-compatible object storage (Cloudflare R2,
MinIO, …): `get` hands back a **signed-URL redirect** (`Artifact.redirect`, which the handler
already 302s to) instead of inlining bytes, `open_bytes` fetches an object (e.g. a visual baseline
for Approve), and `list_runs` summarizes the runs from their stored ``manifest.json`` objects.

The object-store client is **injected** (the `ObjectStore` slice from `object_store`), so this
module imports no S3 SDK: it's unit-tested with an in-memory fake, the gate needs no boto3/bucket,
and the default path stays server-free (the import guard). Endpoint/credentials (R2 vs MinIO) live
in the injected client, so the same store serves either — what BE-0016 Tier B needs.
"""

from __future__ import annotations

import json
import logging
import tempfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from bajutsu.common.report.archive import zip_tree
from bajutsu.common.report.library import library_summary
from bajutsu.common.report.manifest import history_summary
from bajutsu.common.run_meta.files import RUN_HOLD, RUN_TOMBSTONE
from bajutsu.common.run_meta.hold import RunHold
from bajutsu.common.run_meta.object_store import content_type_for
from bajutsu.serve.artifacts import Artifact, is_attachment
from bajutsu.serve.helpers import crawl_run_summary, valid_run_id
from bajutsu.serve.server.object_store import ObjectStore
from bajutsu.serve.uploads.run_bundle import render_stored_run

_LOG = logging.getLogger(__name__)

# What a report only links, so rendering needs the file to exist and never reads it.
_MEDIA_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm"})
# The run's baked outputs, which rendering does not read.
_BAKED_OUTPUTS = frozenset({"report.html", "junit.xml", "ctrf.json"})
# What one view may pull from the store: distinct object bytes, so not the import's embed bound. A
# view holds them on disk and the logs again in memory, with no limit on concurrent views.
_MAX_MATERIALIZED_BYTES = 128 * 1024 * 1024

# A soft-deleted run is marked by a tombstone object at ``<run_id>/.deleted`` whose body is the
# deletion time (ISO-8601). Object storage has no filesystem `.trash/` to move a tree into, so the
# tombstone is the store-side "this run is trashed" signal `list_runs`/`list_crawl_runs` skip on and
# the retention sweep reads a timestamp from (BE-0239) — the mirror of `LocalArtifactStore`'s trash.
TOMBSTONE = RUN_TOMBSTONE


class ObjectStorageArtifactStore:
    """Serves run artifacts from object storage via signed-URL redirects (the ArtifactStore seam).

    *prefix* is prepended to every run-relative path (e.g. a tenant prefix ``artifacts/<org>/``),
    so one bucket can hold many projects' runs. *scratch_dir* is where a report view lays a run out;
    None uses the system's temporary directory, which on a container may be held in memory.
    """

    def __init__(
        self, store: ObjectStore, *, prefix: str = "", scratch_dir: Path | None = None
    ) -> None:
        self._store = store
        self._prefix = prefix
        self._scratch_dir = scratch_dir

    def _key(self, rel: str) -> str | None:
        """The object key for run-relative *rel*, or None if *rel* escapes the run tree.

        Matches the seam's containment (like `LocalArtifactStore`): an empty, absolute, or
        ``..``-traversing *rel* is treated as missing, so a client can't coax a signed redirect to
        a key outside the prefix."""
        if not rel or rel.startswith("/") or ".." in PurePosixPath(rel).parts:
            return None
        return self._prefix + rel

    def _readable_key(self, rel: str) -> str | None:
        """`_key` for a read: a hold is lifecycle state, not evidence, so `/runs/<id>/.hold` serves
        nothing (BE-0594), as `LocalArtifactStore` refuses it."""
        return None if rel.rsplit("/", 1)[-1] == RUN_HOLD else self._key(rel)

    def _in_trashed_run(self, rel: str) -> bool:
        """Whether *rel* names an object of a soft-deleted run (BE-0239).

        A trashed run stays restorable but must not be reachable through a read, as
        `LocalArtifactStore._resolve` refuses ``.trash/``: a soft delete removes the run from view,
        not just from the listings. One `exists` per read."""
        run_id, sep, _ = rel.partition("/")
        return bool(sep) and self._is_trashed(run_id)

    def _is_trashed(self, run_id: str) -> bool:
        """Whether a ``<run_id>/.deleted`` tombstone marks *run_id* soft-deleted (BE-0239)."""
        key = self._tombstone_key(run_id)  # None for an unsafe id: containment stays in `_key`
        return key is not None and self._store.exists(key)

    def get(self, rel: str) -> Artifact | None:
        key = self._readable_key(rel)
        if key is None or self._in_trashed_run(rel) or not self._store.exists(key):
            return None
        # A signed URL carries no header of ours, so an attached file downloads instead of opening.
        url = (
            self._store.presigned_url(key, download=True)
            if is_attachment(rel)
            else self._store.presigned_url(key)
        )
        return Artifact(content_type=content_type_for(rel), redirect=url)

    def open_bytes(self, rel: str) -> bytes | None:
        key = self._readable_key(rel)
        if key is None or self._in_trashed_run(rel):
            return None
        return self._store.get_bytes(key)

    def exists(self, rel: str) -> bool:
        key = self._readable_key(rel)
        # The tombstone stays probe-able: `serve.operations.collections` asks this seam whether a
        # member run is trashed by checking `<run>/.deleted`. `get` and `open_bytes` still refuse it.
        if key is None:
            return False
        if key == self._tombstone_key(rel.partition("/")[0]):
            return self._store.exists(key)
        return not self._in_trashed_run(rel) and self._store.exists(key)

    def render_report(self, run_id: str) -> Artifact | None:
        # Served inline rather than redirected: on a signed URL the report's relative links resolve
        # unsigned and are refused, and a worker-written page may not run its scripts. Rendering with
        # the server's template (BE-0068) keeps the page the server's own. None falls back to the
        # redirect to the baked file.
        if not valid_run_id(run_id) or self._is_trashed(run_id):
            return None
        prefix = self._prefix + f"{run_id}/"
        if not all(self._store.exists(prefix + n) for n in ("manifest.json", "scenario.yaml")):
            return None
        try:
            if self._scratch_dir is not None:
                self._scratch_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self._scratch_dir) as scratch:
                run_dir = Path(scratch) / run_id
                self._materialize(prefix, run_dir)
                html = render_stored_run(run_dir)
        except Exception:  # noqa: BLE001  # the renderer reads client data; not all its failures are documented
            # Anything: the renderer reads client data, and not every failure of it is documented.
            _LOG.warning("cannot render the report of run %s", run_id, exc_info=True)
            return None
        return Artifact(content_type="text/html; charset=utf-8", body=html.encode("utf-8"))

    def _materialize(self, prefix: str, run_dir: Path) -> None:
        """Lay out on disk what rendering reads of the run stored under *prefix*."""
        total = 0
        for key in self._store.list_keys(prefix):
            name = key[len(prefix) :]
            # A bucket can hold zero-byte directory markers; one written as a file would leave
            # every object under it unwritable.
            if not name or name.endswith("/"):
                continue
            rel = PurePosixPath(name)
            if rel.is_absolute() or ".." in rel.parts or str(rel) in _BAKED_OUTPUTS:
                continue
            data = b""
            if rel.suffix.lower() not in _MEDIA_SUFFIXES:
                data = self._store.get_bytes(key) or b""
                total += len(data)
                if total > _MAX_MATERIALIZED_BYTES:
                    raise ValueError(f"the run's files are over {_MAX_MATERIALIZED_BYTES} bytes")
            target = run_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

    def archive(self, run_id: str) -> Artifact | None:
        # Zip the run's objects on read (the same confinement as `_key`); entries are rooted under
        # `<run_id>/` exactly like the filesystem store, so the two surfaces produce the same zip.
        # A run is a single id segment, so `r1/demo` (a nested prefix) is rejected, not zipped.
        if not valid_run_id(run_id):
            return None
        prefix = self._key(f"{run_id}/")
        if prefix is None or self._is_trashed(run_id):
            return None
        # The hold stays behind: an exported run carries no `serve` lifecycle state (BE-0594).
        hold = self._key(f"{run_id}/{RUN_HOLD}")
        files = [
            (key[len(self._prefix) :], data)
            for key in self._store.list_keys(prefix)
            if key != hold and (data := self._store.get_bytes(key)) is not None
        ]
        if not files:
            return None
        return Artifact(content_type="application/zip", body=zip_tree(files))

    def list_runs(self) -> list[dict[str, Any]]:
        rels = [k[len(self._prefix) :] for k in self._store.list_keys(self._prefix)]
        present = set(rels)
        deleted = self._tombstoned(rels)  # soft-deleted runs drop out of the history (BE-0239)
        run_ids = sorted(
            {r.split("/")[0] for r in rels if "/" in r} - deleted, reverse=True
        )  # newest first
        out: list[dict[str, Any]] = []
        for run_id in run_ids:
            raw = self._store.get_bytes(f"{self._prefix}{run_id}/manifest.json")
            if raw is None:
                continue
            try:
                data = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if not isinstance(data, dict):  # a manifest that isn't a JSON object is skipped
                continue
            out.append(
                {
                    "id": run_id,
                    "ok": bool(data.get("ok")),
                    "report": f"{run_id}/report.html" in present,
                    **history_summary(data),
                    # The failing step, evidence kinds, and thumbnail the evidence library row shows (BE-0554).
                    **library_summary(data),
                }
            )
        return out

    def list_crawl_runs(self) -> list[dict[str, Any]]:
        # The crawl-history counterpart to list_runs, keyed on screenmap.json (BE-0190). The prefix is
        # this store's org prefix, so `list_keys` only ever returns this org's keys — the listing is
        # tenant-safe by construction, and no run id from another org is reachable.
        rels = [k[len(self._prefix) :] for k in self._store.list_keys(self._prefix)]
        # One pass over the keys (like list_runs' single `present` scan): collect the runs that
        # streamed a screen map, and index each run's direct crashes/*.yaml and flows/*.yaml names —
        # a nested key or a non-yaml is excluded, matching the local scan's glob (no dead links).
        crawl_ids: set[str] = set()
        deleted = self._tombstoned(rels)  # soft-deleted crawl runs drop out too (BE-0239)
        files: dict[tuple[str, str], list[str]] = {}
        for rel in rels:
            run_id, _, rest = rel.partition("/")
            if not valid_run_id(run_id) or run_id in deleted:
                continue  # a corrupt/hostile key (`../screenmap.json`, empty segment) never lists
            if rest == "screenmap.json":
                crawl_ids.add(run_id)
                continue
            sub, _, name = rest.partition("/")
            if sub in ("crashes", "flows") and name.endswith(".yaml") and "/" not in name:
                files.setdefault((run_id, sub), []).append(name)
        out: list[dict[str, Any]] = []
        for run_id in sorted(crawl_ids, reverse=True):  # ids are timestamps → newest first
            raw = self._store.get_bytes(f"{self._prefix}{run_id}/screenmap.json")
            if raw is None:
                continue
            try:
                data = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if not isinstance(data, dict):  # a screen map that isn't a JSON object is skipped
                continue
            out.append(
                crawl_run_summary(
                    run_id,
                    data,
                    sorted(files.get((run_id, "crashes"), [])),
                    sorted(files.get((run_id, "flows"), [])),
                )
            )
        return out

    def _tombstoned(self, rels: list[str]) -> set[str]:
        """The run ids soft-deleted (a ``<id>/.deleted`` tombstone present) among *rels* (BE-0239)."""
        return {
            run_id
            for rel in rels
            if (run_id := rel.split("/")[0])
            and valid_run_id(run_id)
            and rel == f"{run_id}/{TOMBSTONE}"
        }

    def _tombstone_key(self, run_id: str) -> str | None:
        """The tombstone object key for *run_id*, or None if *run_id* isn't a single safe segment."""
        return None if not valid_run_id(run_id) else self._key(f"{run_id}/{TOMBSTONE}")

    def soft_delete_run(self, run_id: str) -> bool:
        key = self._tombstone_key(run_id)
        if key is None or self._store.exists(key):  # bad id, or already trashed
            return False
        # A run exists iff it has at least one object under its prefix; refuse to tombstone a run id
        # with no bytes (a typo), matching `LocalArtifactStore` refusing an absent directory.
        prefix = self._key(f"{run_id}/")
        if prefix is None or not self._store.list_keys(prefix):
            return False
        self._store.put_bytes(
            key, datetime.now(UTC).isoformat().encode(), content_type="text/plain"
        )
        return True

    def restore_run(self, run_id: str) -> bool:
        key = self._tombstone_key(run_id)
        if key is None or not self._store.exists(key):
            return False
        self._store.delete_key(key)
        return True

    def purge_run(self, run_id: str) -> bool:
        if not valid_run_id(run_id):
            return False
        prefix = self._key(f"{run_id}/")
        if prefix is None:
            return False
        keys = self._store.list_keys(prefix)  # every object under the run — evidence + tombstone
        if not keys:
            return False
        self._store.delete_keys(keys)
        return True

    def hold_run(self, run_id: str, hold: RunHold) -> bool:
        key = self._key(f"{run_id}/{RUN_HOLD}") if valid_run_id(run_id) else None
        prefix = self._key(f"{run_id}/") if key is not None else None
        # A run exists iff it has an object under its prefix, as `soft_delete_run` decides; the key
        # sits under that prefix, so `purge_run` removes the hold with the evidence.
        if key is None or prefix is None or not self._store.list_keys(prefix):
            return False
        self._store.put_bytes(key, hold.to_json().encode(), content_type="application/json")
        return True

    def release_run(self, run_id: str) -> bool:
        key = self._key(f"{run_id}/{RUN_HOLD}") if valid_run_id(run_id) else None
        if key is None or not self._store.exists(key):
            return False
        self._store.delete_key(key)
        return True

    def run_hold(self, run_id: str) -> RunHold | None:
        key = self._key(f"{run_id}/{RUN_HOLD}") if valid_run_id(run_id) else None
        return RunHold.from_json(self._store.get_bytes(key)) if key is not None else None

    def held_runs(self) -> dict[str, RunHold]:
        # One key listing, as `_tombstoned` reads the soft-delete set; only held runs cost a read.
        out: dict[str, RunHold] = {}
        for key in self._store.list_keys(self._prefix):
            rel = key[len(self._prefix) :]
            run_id = rel.split("/")[0]
            if (
                valid_run_id(run_id)
                and rel == f"{run_id}/{RUN_HOLD}"
                and (hold := RunHold.from_json(self._store.get_bytes(key))) is not None
            ):
                out[run_id] = hold
        return out

    def list_trashed_runs(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for key in self._store.list_keys(self._prefix):
            rel = key[len(self._prefix) :]
            run_id = rel.split("/")[0]
            if not valid_run_id(run_id) or rel != f"{run_id}/{TOMBSTONE}":
                continue
            raw = self._store.get_bytes(key)
            deleted_at = raw.decode(errors="replace") if raw else None
            out.append({"id": run_id, "deletedAt": deleted_at})
        out.sort(key=lambda r: r["deletedAt"] or "", reverse=True)
        return out
