#!/usr/bin/env python3
"""Score the Maestro translator against the command-form corpus, and ratchet the score (BE-0567).

Prints the share of all documented command forms that translate, and the share of the eligible
ones, listing each ineligible form with its reason so the second number stays honest. The gate fails
when the *count* of translating forms drops below ``maestro-compat-floors.json``: a newly documented
form lowers a percentage without failing it. Pure and offline, with no model.

Run it with ``make maestro-compat`` (``ARGS=--write`` rewrites the floors file).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bajutsu.common import _yaml
from bajutsu.maestro import Options, translate_flow

CORPUS = Path("tests/maestro/corpus/forms.yaml")
FLOORS = Path("maestro-compat-floors.json")
REASONS = {
    "script": "script evaluation",
    "model": "model judgment",
    "tolerance": "implicit tolerance",
}
_APP_ID = "com.example.app"
_URL = "https://example.com/"
_OPTIONS = {
    "ios": Options("ios", app_id=_APP_ID),
    "android": Options("android", app_id=_APP_ID),
    "web": Options("web", base_url=_URL),
}


@dataclass(frozen=True)
class Result:
    form: str
    ineligible: str | None
    translates: bool


def translate_form(entry: dict[str, Any], workdir: Path) -> bool:
    """Whether the corpus entry's flow translates with nothing unsupported."""
    platform = entry.get("platform", "ios")
    header = f"url: {_URL}\n" if platform == "web" else f"appId: {_APP_ID}\n"
    for name, body in entry.get("files", {}).items():
        (workdir / name).write_text(body, encoding="utf-8")
    flow = workdir / "flow.yaml"
    flow.write_text(f"{header}---\n{entry['flow']}", encoding="utf-8")
    return translate_flow(flow, _OPTIONS[platform]).scenario_file is not None


def score(corpus: Path = CORPUS) -> list[Result]:
    entries = _yaml.safe_load(corpus.read_text(encoding="utf-8"))
    names = [e["form"] for e in entries]
    if len(set(names)) != len(names):
        raise ValueError(f"{corpus}: form names must be unique")
    results = []
    for entry in entries:
        ineligible = entry.get("ineligible")
        if ineligible is not None and ineligible not in REASONS:
            raise ValueError(f"{corpus}: unknown ineligible reason {ineligible!r}")
        with tempfile.TemporaryDirectory() as work:
            results.append(Result(entry["form"], ineligible, translate_form(entry, Path(work))))
    return results


def summarize(results: Sequence[Result]) -> dict[str, Any]:
    eligible = [r for r in results if r.ineligible is None]
    translating = sum(r.translates for r in results)
    return {
        "translating": translating,
        "all_forms_percent": round(100 * translating / len(results), 1),
        "eligible_forms_percent": round(
            100 * sum(r.translates for r in eligible) / len(eligible), 1
        ),
    }


def problems(results: Sequence[Result], floor: int) -> list[str]:
    found = [
        f"ineligible form {r.form!r} translates, which breaks a prime directive"
        for r in results
        if r.ineligible and r.translates
    ]
    translating = sum(r.translates for r in results)
    if translating < floor:
        found.append(
            f"{translating} forms translate, below the floor of {floor} ({FLOORS}); "
            "restore the translation rather than lowering the floor"
        )
    return found


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="record the current scores as floors")
    args = parser.parse_args(argv)
    results = score()
    summary = summarize(results)
    eligible = [r for r in results if r.ineligible is None]
    print(
        f"all forms:      {summary['translating']}/{len(results)} ({summary['all_forms_percent']}%)"
    )
    print(
        f"eligible forms: {sum(r.translates for r in eligible)}/{len(eligible)} "
        f"({summary['eligible_forms_percent']}%)"
    )
    print("ineligible:")
    for r in results:
        if r.ineligible:
            print(f"  - {r.form}: {REASONS[r.ineligible]}")
    print("eligible, not translated yet:")
    for r in eligible:
        if not r.translates:
            print(f"  - {r.form}")
    if args.write:
        FLOORS.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        return 0
    floor = json.loads(FLOORS.read_text(encoding="utf-8"))["translating"]
    found = problems(results, floor)
    for problem in found:
        print(f"maestro-compat: {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
