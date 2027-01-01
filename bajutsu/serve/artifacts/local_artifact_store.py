"""The filesystem artifact store, confined to the runs directory — serve's default."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.evidence.sink import RunArtifactWriter
from bajutsu.common.report.archive import archive_run_dir
from bajutsu.common.report.load import rerender_html
from bajutsu.common.run_meta.files import RUN_HOLD
from bajutsu.common.run_meta.hold import RunHold
from bajutsu.common.run_meta.object_store import content_type_for
from bajutsu.serve.helpers import list_crawl_runs, list_runs, valid_run_id

from .artifact import Artifact
from .report_cache import ReportCache

# Where a soft-deleted run's tree is parked, relative to ``runs_dir`` (BE-0239). A single hidden
# segment under ``runs_dir`` keeps trashed runs inside the same path-containment guarantee as live
# ones, and out of `list_runs`/`list_crawl_runs` (which scan only ``runs_dir``'s direct children).
_TRASH = ".trash"
# A deletion-time marker written inside a trashed run's dir at soft-delete time — the retention
# clock's start, read back by `list_trashed_runs` (BE-0239). Mirrors `ObjectStorageArtifactStore`'s
# ``.deleted`` tombstone. It replaces the directory's mtime, which a rename into ``.trash/`` does NOT
# update (mtime reflects the last *content* change — when the run wrote its files, not when it was
# trashed), so a long-finished run would otherwise read as instantly past the retention window.
_DELETED_MARKER = ".deleted"


class LocalArtifactStore:
    """Reads run artifacts from the filesystem, confined to ``runs_dir`` — the default for serve."""

    def __init__(self, runs_dir: Path) -> None:
        self._runs_dir = runs_dir
        self._trash_dir = runs_dir / _TRASH
        self._reports = ReportCache()

    def _confined(self, rel: str) -> Path | None:
        """Resolve *rel* under ``runs_dir`` to an existing file, or None if it escapes / is absent."""
        target = self._resolve(rel)
        # A hold is lifecycle state, not evidence, so `/runs/<id>/.hold` serves nothing (BE-0594).
        if target is None or target.name == RUN_HOLD:
            return None
        return target if target.is_file() else None

    def _confined_dir(self, rel: str) -> Path | None:
        """Resolve *rel* under ``runs_dir`` to an existing directory, or None if it escapes / is absent."""
        target = self._resolve(rel)
        return target if target is not None and target.is_dir() else None

    def _resolve(self, rel: str) -> Path | None:
        """Resolve *rel* under ``runs_dir``, or None if it escapes the tree (containment in one place)."""
        base = self._runs_dir.resolve()
        target = (self._runs_dir / rel).resolve()
        if base not in target.parents:
            return None
        # A trashed run stays restorable but must not be reachable through `/runs/<rel>`: keep the
        # ``.trash/`` subtree out of every read path (get / archive / render), so soft-delete really
        # removes the run from view, not just from the listings (BE-0239).
        trash = self._trash_dir.resolve()
        return None if target == trash or trash in target.parents else target

    def open_bytes(self, rel: str) -> bytes | None:
        target = self._confined(rel)
        return target.read_bytes() if target is not None else None

    def exists(self, rel: str) -> bool:
        return self._confined(rel) is not None

    def get(self, rel: str) -> Artifact | None:
        target = self._confined(rel)
        if target is None:
            return None
        return Artifact(content_type=content_type_for(target.name), body=target.read_bytes())

    def render_report(self, run_id: str) -> Artifact | None:
        # Render from the stored model (manifest.json + scenario.yaml) with the current template, so
        # serving the report reflects template/feature changes without a re-bake (BE-0068). The page is
        # kept until the run's model changes; a new template arrives with a new process. A run is a
        # single id segment (reject `r1/sub`), confined to runs_dir; a dir with no manifest → None.
        if not valid_run_id(run_id):
            return None
        run_dir = self._confined_dir(run_id)
        if run_dir is None or not (run_dir / "manifest.json").is_file():
            return None
        try:
            body = self._reports.get(run_dir, rerender_html)
        except (OSError, ValueError):
            return None  # a manifest with a missing/corrupt scenario.yaml — fall back to the baked file
        return Artifact(content_type="text/html", body=body)

    def list_runs(self) -> list[dict[str, Any]]:
        return list_runs(self._runs_dir)

    def list_crawl_runs(self) -> list[dict[str, Any]]:
        return list_crawl_runs(self._runs_dir)

    def archive(self, run_id: str) -> Artifact | None:
        # A run is a single id segment, so reject `r1/demo` (a subdir) — it would otherwise zip the
        # subtree rather than a whole run, diverging from how run ids are used elsewhere in serve.
        if not valid_run_id(run_id):
            return None
        target = self._confined_dir(run_id)
        if target is None:  # missing or escapes runs_dir
            return None
        return Artifact(content_type="application/zip", body=archive_run_dir(target))

    def soft_delete_run(self, run_id: str) -> bool:
        if not valid_run_id(run_id):  # a single safe segment; ``.trash`` itself never qualifies
            return False
        live = self._confined_dir(run_id)
        if live is None:  # no such live run (already trashed, or a bad id)
            return False
        self._trash_dir.mkdir(parents=True, exist_ok=True)
        trashed = self._trash_dir / run_id
        if trashed.exists():
            # A prior trashed copy under this id (restored, re-run, re-deleted): the newest delete
            # wins, so drop the stale copy rather than letting `move` nest it inside the old dir.
            shutil.rmtree(trashed, ignore_errors=True)
        shutil.move(str(live), str(trashed))
        # Stamp the real deletion time so the retention sweep doesn't key off the dir's mtime, which
        # a rename doesn't touch (see `_DELETED_MARKER`). Through the sink like every other write
        # into a run directory (BE-0331); the timestamp carries nothing to mask, but the boundary is
        # the location's property rather than this caller's judgement.
        RunArtifactWriter(trashed, Redactor(None)).write_text(
            _DELETED_MARKER, datetime.now(UTC).isoformat()
        )
        return True

    def restore_run(self, run_id: str) -> bool:
        if not valid_run_id(run_id):
            return False
        trashed = self._trash_dir / run_id
        if not trashed.is_dir():
            return False
        live = self._runs_dir / run_id
        if live.exists():  # a live run already holds the id — don't clobber it
            return False
        shutil.move(str(trashed), str(live))
        # The deletion marker travelled back inside the tree; drop it so a restored run is pristine
        # (and never serves a stray ``.deleted`` file).
        (live / _DELETED_MARKER).unlink(missing_ok=True)
        return True

    def purge_run(self, run_id: str) -> bool:
        if not valid_run_id(run_id):
            return False
        # Remove whichever copies exist: the ``?purge=true`` path purges a live run outright, while
        # the retention sweep purges an already-trashed one — either way the bytes are gone.
        removed = False
        for path in (self._trash_dir / run_id, self._runs_dir / run_id):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
                removed = True
        return removed

    def list_trashed_runs(self) -> list[dict[str, Any]]:
        if not self._trash_dir.is_dir():
            return []
        out: list[dict[str, Any]] = []
        for d in self._trash_dir.iterdir():
            if not (d.is_dir() and valid_run_id(d.name)):
                continue
            out.append({"id": d.name, "deletedAt": self._deleted_at(d)})
        out.sort(key=lambda r: r["deletedAt"], reverse=True)
        return out

    def _run_dir(self, run_id: str) -> Path | None:
        """*run_id*'s tree, live first and then trashed, or None when neither exists."""
        if not valid_run_id(run_id):
            return None
        for path in (self._runs_dir / run_id, self._trash_dir / run_id):
            if path.is_dir():
                return path
        return None

    def hold_run(self, run_id: str, hold: RunHold) -> bool:
        run_dir = self._run_dir(run_id)
        if run_dir is None:
            return False
        # Inside the run's own tree, so the hold moves into and out of ``.trash/`` with the run and
        # a purge removes it with the rest.
        RunArtifactWriter(run_dir, Redactor(None)).write_text(RUN_HOLD, hold.to_json())
        return True

    def release_run(self, run_id: str) -> bool:
        run_dir = self._run_dir(run_id)
        if run_dir is None or not (run_dir / RUN_HOLD).is_file():
            return False
        (run_dir / RUN_HOLD).unlink()
        return True

    def run_hold(self, run_id: str) -> RunHold | None:
        run_dir = self._run_dir(run_id)
        if run_dir is None:
            return None
        try:
            raw = (run_dir / RUN_HOLD).read_text(encoding="utf-8")
        except OSError:
            return None
        return RunHold.from_json(raw)

    def held_runs(self) -> dict[str, RunHold]:
        out: dict[str, RunHold] = {}
        # Trashed first, so a live run's hold wins for an id that has both trees.
        for base in (self._trash_dir, self._runs_dir):
            if not base.is_dir():
                continue
            for marker in base.glob(f"*/{RUN_HOLD}"):
                if valid_run_id(marker.parent.name) and marker.is_file():
                    try:
                        raw = marker.read_text(encoding="utf-8")
                    except OSError:
                        continue
                    if (hold := RunHold.from_json(raw)) is not None:
                        out[marker.parent.name] = hold
        return out

    def _deleted_at(self, trashed: Path) -> str:
        """The run's soft-delete time (ISO-8601 UTC): the `_DELETED_MARKER` written at delete time,
        or the dir mtime as a fallback for a run trashed by a serve that predates the marker."""
        try:
            stamp = (trashed / _DELETED_MARKER).read_text(encoding="utf-8").strip()
            if stamp:
                return stamp
        except OSError:
            pass  # marker missing/unreadable (older serve, or a manual trash) — use the mtime below
        return datetime.fromtimestamp(trashed.stat().st_mtime, tz=UTC).isoformat()
