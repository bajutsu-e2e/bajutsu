"""Pack a collection's runs into one zip: `<slug>/collection.json`, `index.html`, `<runId>/…`."""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Mapping
from html import escape
from typing import Any

from bajutsu.common.report.archive import zip_tree

from ._functions import RUN


def _run_files(blob: bytes) -> list[tuple[str, bytes]]:
    """Every file of one run's own zip (`BE-0060` layout), as `(entry name, bytes)`."""
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return [(i.filename, zf.read(i)) for i in zf.infolist() if not i.is_dir()]


def _wanted(run: str, name: str, whole: bool, dirs: set[str]) -> bool:
    if whole:
        return True
    # A scenario or step member keeps that scenario's evidence directory, the run's manifest, and its
    # report, which the index links to.
    rel = name[len(run) + 1 :]
    return rel in ("manifest.json", "report.html") or any(rel.startswith(d + "/") for d in dirs)


def _index(view: Mapping[str, Any], held: set[str]) -> str:
    items = []
    for m in view["members"]:
        label = f"{m['kind']}: {m['run']}" + (f" / {m['scenario']}" if m.get("scenario") else "")
        label += f" / {m['step']}" if m.get("step") else ""
        link = f'<a href="{escape(m["run"])}/report.html">{escape(label)}</a>'
        missing = "" if m["run"] in held and not m["missing"] else " (missing)"
        items.append(f"<li>{link}{missing}</li>")
    return (
        '<!doctype html><meta charset="utf-8">'
        f"<title>{escape(str(view['title']))}</title>"
        f"<h1>{escape(str(view['title']))}</h1><p>{escape(str(view['note']))}</p>"
        f"<p>consistency: {escape(view['consistency']['state'])}</p>"
        f"<ul>{''.join(items)}</ul>"
    )


def build_archive(
    slug: str, view: Mapping[str, Any], run_zips: Mapping[str, bytes | None]
) -> bytes:
    """The collection zip from its resolved *view* and each run's own archive bytes.

    A run whose archive is None (trashed or purged) is skipped, and `collection.json` still lists
    its members, marked missing, so the archive says what it lacks.
    """
    whole = {m["run"] for m in view["members"] if m["kind"] == RUN}
    dirs: dict[str, set[str]] = {}
    for chain in view["chains"]:
        for cell in chain["cells"]:
            # An earlier outcome is evidence a member pinned too, so its directory stays.
            for run, folder in [(cell["run"], cell["dir"])] + [
                (h["run"], h["dir"]) for h in cell["history"]
            ]:
                if folder:
                    dirs.setdefault(run, set()).add(folder)
    files: list[tuple[str, bytes]] = []
    held: set[str] = set()
    for run, blob in sorted(run_zips.items()):
        if blob is None:
            continue
        held.add(run)
        files.extend(
            (f"{slug}/{name}", data)
            for name, data in _run_files(blob)
            if _wanted(run, name, run in whole, dirs.get(run, set()))
        )
    # A protection is serve's lifecycle state, not evidence, so no export carries it (BE-0594).
    exported = {k: v for k, v in view.items() if k != "protection"}
    files.append((f"{slug}/collection.json", json.dumps(exported, indent=2).encode("utf-8")))
    files.append((f"{slug}/index.html", _index(view, held).encode("utf-8")))
    return zip_tree(files)
