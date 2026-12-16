"""Generate a scenario from a natural-language goal — offline, no API key.

`record` (Tier 1) is Bajutsu's authoring path: an agent reads a natural-language *goal*
plus the live screen, proposes one action at a time, and the loop writes the executed
steps out as a deterministic scenario that `run` later replays with **no AI**.

In production the agent is `bajutsu.common.agents.claude.ClaudeAgent` (Claude reads the goal +
a screenshot + the accessibility tree). To keep this demo reproducible without an API
key or a Simulator, we inject a deterministic stand-in — `KeywordAgent` — that parses
the *same* natural-language goal with a few keyword rules and grounds each action in the
visible elements of an in-memory FakeDriver. The record loop, the
`Observation -> Proposal` protocol, and the emitted scenario are the real ones.

    uv run python demos/showcase/record/generate_from_nl.py
    uv run python demos/showcase/record/generate_from_nl.py "tap Horse, tap Favorite, then check the favorite shows on"
    uv run python demos/showcase/record/generate_from_nl.py "<goal>" --out generated.yaml

The mock app mirrors the showcase app's Stable -> Horse Detail flow and its accessibility ids
(a catalog row pushes detail; the Favorite toggle mirrors its state to `horse.favorite.value`),
so a scenario generated here runs as-is against the real showcase app on a Simulator
(`--target showcase-swiftui`, Stable tab). The real, open-ended generator is
`bajutsu record --goal "..."`; this folder's `goals.txt` holds the on-device A/B goals (in
Japanese, for the real Claude agent — the keyword stand-in below parses English goals).
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from bajutsu.common.agents.protocols import Observation, Proposal
from bajutsu.common.drivers import base
from bajutsu.common.drivers.fake import FakeDriver
from bajutsu.common.orchestrator import RunResult, run_scenario
from bajutsu.common.scenario import Assertion, Scenario, Step, dump_scenarios
from bajutsu.record.loop import record

DEFAULT_GOAL = "Tap Horse, tap Favorite, then check the favorite shows on"


# --- A tiny mock app: Stable catalog -> Horse Detail, scripted via FakeDriver.react ---


def _el(identifier: str, label: str, traits: list[str], value: str | None = None) -> base.Element:
    return {
        "identifier": identifier,
        "label": label,
        "traits": traits,
        "value": value,
        "frame": (0.0, 0.0, 320.0, 44.0),
        "nativeZ": None,
    }


def _stable() -> list[base.Element]:
    return [_el(f"stable.row.{n}", f"Horse {n}", ["button"]) for n in (1, 2)]


def _detail(favorite: bool) -> list[base.Element]:
    return [
        _el("horse.title", "Horse 1", ["staticText"]),
        _el("horse.favorite", "Favorite", ["button"]),
        _el(
            "horse.favorite.value",
            "Favorited" if favorite else "Not favorited",
            ["staticText"],
            value="on" if favorite else "off",
        ),
    ]


def make_app() -> FakeDriver:
    """A fresh FakeDriver on the Stable catalog whose taps push detail and toggle favorite."""
    state = {"favorite": False}

    def react(driver: FakeDriver, kind: str, arg: object) -> None:
        if kind != "tap" or not isinstance(arg, dict):
            return
        target = arg.get("id")
        if isinstance(target, str) and target.startswith("stable.row."):
            driver.screen = _detail(state["favorite"])
        elif target == "horse.favorite":
            state["favorite"] = not state["favorite"]
            driver.screen = _detail(state["favorite"])

    return FakeDriver(screen=_stable(), react=react)


# --- The deterministic stand-in for ClaudeAgent ---

_TAP_VERBS = {"tap", "press", "click", "open"}
_CHECK_VERBS = ("check", "verify", "confirm", "expect", "ensure")
_COUNTS = {"once", "twice", "thrice", "times", "time"}
_STOP = {"the", "that", "it", "a", "an"}
_TAP_FILLER = {
    "button",
    "buttons",
}  # UI-noun noise in a tap clause; the trait filter already scopes to buttons


def _clauses(goal: str) -> list[str]:
    """Split the goal on commas / `then`, dropping a leading `and` from each clause."""
    parts = re.split(r"\s*,\s*(?:then\s+)?|\s+then\s+", goal, flags=re.IGNORECASE)
    out = []
    for part in parts:
        clause = re.sub(r"^and\s+", "", part.strip(), flags=re.IGNORECASE)
        if clause:
            out.append(clause)
    return out


def _after(word: str, clause: str) -> str:
    """The token following `word` (e.g. the value in `... shows 2`)."""
    m = re.search(rf"\b{word}\s+(\S+)", clause, flags=re.IGNORECASE)
    return m.group(1).strip(" .") if m else ""


def _repeat(clause: str) -> int:
    low = clause.lower()
    if "twice" in low:
        return 2
    if "thrice" in low:
        return 3
    m = re.search(r"(\d+)\s+times", low)
    return int(m.group(1)) if m else 1


def _tap_target(clause: str) -> str:
    """The thing to tap: the clause minus a leading verb, count words, and the filler noun
    'button' (e.g. "tap get started button" -> "get started")."""
    words = clause.split()
    if words and words[0].lower() in _TAP_VERBS:
        words = words[1:]
    kept = [
        w
        for w in words
        if w.lower() not in _COUNTS and w.lower() not in _TAP_FILLER and not w.isdigit()
    ]
    return " ".join(kept).strip(" .") or clause


def _check_target(clause: str) -> str:
    """The thing being asserted in a `check ... shows/is X` clause."""
    body = re.sub(rf"^({'|'.join(_CHECK_VERBS)})\s+", "", clause, flags=re.IGNORECASE)
    body = re.split(r"\bshows\b|\bis\b|==", body, flags=re.IGNORECASE)[0]
    kept = [w for w in body.split() if w.lower() not in _STOP]
    return " ".join(kept).strip(" .")


# A planned step is ("tap", hint) or ("type", text, hint); an expect is (hint, value).
Plan = list[tuple[str, ...]]


def plan_from_goal(goal: str) -> tuple[Plan, list[tuple[str, str]]]:
    plan: Plan = []
    expects: list[tuple[str, str]] = []
    for clause in _clauses(goal):
        low = clause.lower()
        if "email" in low and "password" in low:  # a login clause -> type + type + submit
            plan.append(("type", _after("email", clause), "email"))
            plan.append(("type", _after("password", clause), "password"))
            plan.append(("tap", "log in"))
        elif low.startswith("wait"):  # "wait for X [up to Ns]" -> a condition wait
            m = re.search(r"up to (\d+)\s*s", low)
            target = re.sub(r"^wait\s+(for\s+)?", "", clause, flags=re.IGNORECASE)
            target = re.sub(r"\s+up to .*$", "", target, flags=re.IGNORECASE).strip(" .")
            plan.append(("wait", target, m.group(1) if m else "5"))
        elif low.startswith(_CHECK_VERBS):  # an expectation (recorded as `expect`)
            value = _after("shows", clause) or _after("is", clause)
            expects.append((_check_target(clause), value))
        else:  # a tap clause, possibly repeated
            target = _tap_target(clause)
            plan.extend(("tap", target) for _ in range(_repeat(clause)))
    return plan, expects


def _ground(
    screen: list[base.Element],
    hint: str,
    *,
    button: bool = False,
    field: bool = False,
    valued: bool = False,
) -> str:
    """The id of the visible element best matching `hint` (id substring, then label)."""
    hint = hint.lower().strip()

    def fits(e: base.Element) -> bool:
        traits = set(e["traits"])
        if button and "button" not in traits:
            return False
        if field and not ({"textField", "secureTextField"} & traits):
            return False
        return not (valued and e["value"] is None)

    cands = [e for e in screen if fits(e)]
    for match_label in (False, True):
        for e in cands:
            text = (e["label"] if match_label else e["identifier"]) or ""
            if hint and hint in text.lower():
                return e["identifier"] or ""
    raise LookupError(f"goal mentions {hint!r}, but no matching element is on screen")


class KeywordAgent:
    """A deterministic stand-in for ClaudeAgent: parse the goal once, emit one grounded
    step per turn (indexed by how many steps were already recorded), then finish."""

    def __init__(self, goal: str) -> None:
        self._plan, self._expects = plan_from_goal(goal)

    def plan(self, goal: str) -> list[str]:  # noqa: ARG002  # Agent shape
        # No up-front plan: the record loop treats [] as "decide step by step".
        return []

    def next_action(self, observation: Observation) -> Proposal:
        i = len(observation.history)
        if i >= len(self._plan):
            expect = [
                Assertion.model_validate(
                    {
                        "value": {
                            "sel": {"id": _ground(observation.screen, hint, valued=True)},
                            "equals": value,
                        }
                    }
                )
                for hint, value in self._expects
            ]
            return Proposal(done=True, expect=expect)
        kind, *rest = self._plan[i]
        if kind == "wait":
            hint, timeout = rest
            eid = _ground(observation.screen, hint)
            return Proposal(
                steps=[
                    Step.model_validate({"wait": {"for": {"id": eid}, "timeout": float(timeout)}})
                ]
            )
        if kind == "type":
            text, hint = rest
            eid = _ground(observation.screen, hint, field=True)
            return Proposal(
                steps=[Step.model_validate({"type": {"text": text, "into": {"id": eid}}})]
            )
        eid = _ground(observation.screen, rest[0], button=True)
        return Proposal(steps=[Step.model_validate({"tap": {"id": eid}})])


# --- Run it: goal -> record -> scenario YAML -> deterministic replay ---


def author(goal: str, name: str | None = None) -> Scenario:
    """Drive the record loop with `goal` and return the generated scenario."""
    return record(make_app(), goal, KeywordAgent(goal), name=name or goal, with_screenshot=False)


def run_verbose(goal: str, out: Path | None = None, name: str | None = None) -> bool:
    """Author one goal, print the scenario YAML (and optionally write it) + replay. Returns ok."""
    print("Natural-language goal:")
    print(f"  {goal}\n")
    try:
        scenario = author(goal, name)
    except LookupError as e:
        print(f"Could not author this goal: {e}")
        return False
    print(f"Recorded {len(scenario.steps)} steps. Generated scenario (plain YAML, no AI):\n")
    yaml = dump_scenarios([scenario])
    print(yaml)
    if out is not None:
        out.write_text(yaml, encoding="utf-8")
        print(f"wrote {out}")
    driver = make_app()
    result = run_scenario(driver, scenario)
    typed = [arg for kind, arg in driver.actions if kind == "type"]
    print(f"Deterministic replay: [{'PASS' if result.ok else 'FAIL'}] {result.failure or ''}")
    print(f"  driver received types: {typed}")
    print('\nIn production this same loop uses ClaudeAgent — `bajutsu record --goal "..."`.')
    return result.ok


def run_compact(goal: str) -> bool:
    """Author + replay one goal, printing a single-line result. Returns ok."""
    try:
        scenario = author(goal)
        result: RunResult = run_scenario(make_app(), scenario)
    except LookupError as e:
        print(f"[ERROR] {goal}\n        {e}")
        return False
    print(f"[{'PASS' if result.ok else 'FAIL'}] {len(scenario.steps)} steps — {goal}")
    return result.ok


def _read_goals(path: Path) -> list[str]:
    """One goal per line; blank lines and `#` comments are ignored."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return [s.strip() for s in lines if s.strip() and not s.lstrip().startswith("#")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a scenario from a natural-language goal (offline demo)."
    )
    parser.add_argument(
        "goal", nargs="*", help="the goal sentence (quote it); omit for the default"
    )
    parser.add_argument(
        "-f",
        "--file",
        type=Path,
        help="read goals from a text file (one per line; # comments allowed) and run each",
    )
    parser.add_argument(
        "-o", "--out", type=Path, help="write the generated scenario YAML to this file"
    )
    parser.add_argument("--name", help="scenario name in the output (default: the goal sentence)")
    args = parser.parse_args(argv)

    if args.file is not None:
        goals = _read_goals(args.file)
        print(f"Running {len(goals)} goals from {args.file}:\n")
        results = [run_compact(g) for g in goals]
        passed = sum(results)
        print(f"\n{passed}/{len(results)} passed.")
        return 0 if passed == len(results) else 1

    goal = " ".join(args.goal).strip() or DEFAULT_GOAL
    return 0 if run_verbose(goal, out=args.out, name=args.name) else 1


if __name__ == "__main__":
    raise SystemExit(main())
