"""The step hash chain: each step's hash covers the one before it (BE-0581 unit 3).

A hash covers the previous hash and one step's record. The record holds what is fixed when the step
finishes and survives the redaction a manifest goes through afterward: the step's kind, its
verdict, and the digests of the evidence it wrote. Free text such as a failure reason is left out,
because a later pass can rewrite it. Dropping, editing, or reordering a step changes every hash
from that point on.

A chain computed by one party alone proves only that a manifest and its files agree: whoever drops
a step can compute the rest again. Its value comes from a second holder of the hashes, which a
later unit adds. The record is built from a plain dict so the runner can build it from a finished
step (`dataclasses.asdict`) and a checker from the manifest, with one implementation for both.

Pure metadata about a finished run. It reads no clock, waits for nothing, and never enters the
scenario hash, a step, or an assertion, so it cannot change a verdict.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from bajutsu.common.run_identity.digest_scope import DIGEST_SUFFIXES

CHAIN_KEY = "chain"
ALGORITHM = "sha256"

# The index a restart marker is sent under, ahead of a scenario attempt's first record.
RESTART = -1

# Marks one chain hash on the run's stdout, for the worker that supervises it to lift out of the log
# and post to serve while the run executes (BE-0581). The control characters keep it from colliding
# with narration; serve drops a log line that starts with it, so a run cannot forge one into the log.
CHAIN_LINE_PREFIX = "\x1eBAJUTSU-CHAIN\x1e"

# Set by the worker that supervises a run. Off by default, so an ordinary `run` prints nothing extra.
REPORT_ENV = "BAJUTSU_REPORT_CHAIN"

_logger = logging.getLogger(__name__)

# What a file that cannot be read digests to. A missing file is recorded rather than skipped, so a
# deleted screenshot changes the hash instead of leaving it unchanged.
MISSING = "missing"

# What a file of a type an import drops digests to. Serve keeps only `DIGEST_SUFFIXES`, so the bytes
# of any other type are gone from a stored run; binding them would read an untouched run as
# tampered after an ordinary import.
NOT_RETAINED = "not-retained"

# The order a scenario's phases ran in. `expect` is chained too: a failed assertion that was edited
# out would otherwise leave the chain intact.
_PHASES = (
    ("setup", "before_outcomes"),
    ("steps", "steps"),
    ("expect", "expect_results"),
    ("cleanup", "after_outcomes"),
)


@dataclass(frozen=True)
class ScenarioChain:
    """One scenario's chain: its key, how many records it holds, and the last hash."""

    key: str
    length: int
    head: str

    def to_dict(self) -> dict[str, object]:
        return {"key": self.key, "length": self.length, "head": self.head}


@dataclass(frozen=True)
class Chain:
    """What the manifest records under `provenance.chain`: one chain per scenario run."""

    algorithm: str
    scenarios: tuple[ScenarioChain, ...]

    def to_dict(self) -> dict[str, object]:
        return {"algorithm": self.algorithm, "scenarios": [s.to_dict() for s in self.scenarios]}


@dataclass(frozen=True)
class ChainCheck:
    """The result of recomputing a chain: whether it holds, and why not.

    The recorded head alone cannot say which step differs; that needs the per-step hashes a second
    holder keeps.
    """

    ok: bool
    reason: str = ""


def scenario_key(scenario: Mapping[str, object]) -> str:
    """The key a scenario run's chain is filed under: its evidence prefix and its `sid`.

    A matrix pass repeats the same `sid` under its own prefix, so the `sid` alone is not unique.
    """
    prefix, sid = scenario.get("evidence_prefix"), scenario.get("sid")
    return f"{prefix if isinstance(prefix, str) else ''}/{sid if isinstance(sid, str) else ''}"


def seed(key: str) -> str:
    """The first hash of a scenario's chain, fixed by its key.

    Binding the key keeps one scenario's chain from standing in for another's.
    """
    return hashlib.sha256(f"bajutsu.step-chain.v2\n{key}".encode()).hexdigest()


def canonical_record(record: object) -> str:
    """The record as JSON with sorted keys and no insignificant whitespace.

    Raw newlines never appear in it (they are escaped), which is what lets `next_hash` join its
    parts with a newline unambiguously.
    """
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def file_digest(run_dir: Path, name: object) -> str:
    """`sha256:<hex>` of the evidence file *name* under *run_dir*, `NOT_RETAINED`, or `MISSING`.

    A name that leaves the run directory reads as missing: the manifest is untrusted input when a
    chain is checked, and must not make the checker read an arbitrary file.
    """
    if not isinstance(name, str) or not name:
        return MISSING
    root = run_dir.resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        return MISSING
    if path.suffix.lower() not in DIGEST_SUFFIXES:
        return NOT_RETAINED
    if not path.is_file():
        return MISSING
    h = hashlib.sha256()
    try:
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
    except OSError:
        return MISSING
    return "sha256:" + h.hexdigest()


def next_hash(previous: str, record: object) -> str:
    """The hash of one record: the previous hash and the record's canonical form."""
    return hashlib.sha256(f"{previous}\n{canonical_record(record)}".encode()).hexdigest()


def _list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _visual_names(result: object) -> list[object]:
    """The images a visual assertion names: its capture, baseline, and diff."""
    visual = result.get("visual") if isinstance(result, Mapping) else None
    if not isinstance(visual, Mapping):
        return []
    return [shot for k in ("actual", "baseline", "diff") if (shot := visual.get(k))]


def _digests(run_dir: Path, names: list[object]) -> list[str]:
    return [file_digest(run_dir, n) for n in names]


def step_record(phase: str, item: Mapping[str, object], run_dir: Path) -> dict[str, object]:
    """The record one step (or one `expect` assertion) contributes to its scenario's chain.

    *item* is a step's dict as the manifest holds it, which `dataclasses.asdict` of a finished
    `StepOutcome` also produces. Evidence is bound by content and kind, in order, and not by file
    name: a matrix pass renames files after the run, and the content is what an editor would swap.
    """
    if phase == "expect":
        return {
            "phase": phase,
            "kind": item.get("kind"),
            "target": item.get("target"),
            "ok": item.get("ok"),
            "evidence": _digests(run_dir, _visual_names(item)),
        }
    artifacts = [a for a in _list(item.get("artifacts")) if isinstance(a, Mapping)]
    results = [r for r in _list(item.get("assertion_results")) if isinstance(r, Mapping)]
    names = [a.get("name") for a in artifacts]
    for result in results:
        names += _visual_names(result)
    return {
        "phase": phase,
        "index": item.get("index"),
        "action": item.get("action"),
        "target": item.get("target"),
        "ok": item.get("ok"),
        "asserts": [[r.get("kind"), r.get("ok")] for r in results],
        "kinds": [a.get("kind") for a in artifacts],
        "evidence": _digests(run_dir, names),
    }


def closing_record(scenario: Mapping[str, object], run_dir: Path) -> dict[str, object]:
    """The last record of a scenario: its verdict and its own evidence (video, logs, capture).

    That evidence is complete only when the scenario ends, so it joins the chain at the end.
    """
    artifacts = [a for a in _list(scenario.get("artifacts")) if isinstance(a, Mapping)]
    return {
        "phase": "end",
        "ok": scenario.get("ok"),
        "kinds": [a.get("kind") for a in artifacts],
        "evidence": _digests(run_dir, [a.get("name") for a in artifacts]),
    }


def _scenario_records(scenario: Mapping[str, object], run_dir: Path) -> Iterator[dict[str, object]]:
    for phase, key in _PHASES:
        for item in _list(scenario.get(key)):
            if isinstance(item, Mapping):
                yield step_record(phase, item, run_dir)
    yield closing_record(scenario, run_dir)


def record_hashes(scenario: Mapping[str, object], run_dir: Path) -> list[str]:
    """The hash after each record of one scenario's chain, in order, the closing record last."""
    head = seed(scenario_key(scenario))
    hashes: list[str] = []
    for record in _scenario_records(scenario, run_dir):
        head = next_hash(head, record)
        hashes.append(head)
    return hashes


def scenario_chain(scenario: Mapping[str, object], run_dir: Path) -> ScenarioChain:
    """The chain of one scenario run, from its manifest entry and the files under *run_dir*."""
    key = scenario_key(scenario)
    hashes = record_hashes(scenario, run_dir)
    return ScenarioChain(key, len(hashes), hashes[-1] if hashes else seed(key))


def compute_chain(manifest: Mapping[str, object], run_dir: Path) -> Chain:
    """The chain the manifest's scenarios and evidence produce, one entry per scenario run."""
    scenarios = [s for s in _list(manifest.get("scenarios")) if isinstance(s, Mapping)]
    return Chain(ALGORITHM, tuple(scenario_chain(s, run_dir) for s in scenarios))


def check_chain(manifest: Mapping[str, object], run_dir: Path) -> ChainCheck:
    """Recompute the chain and compare it with the one `provenance.chain` records.

    Checks internal consistency only: a recorded chain a signer rebuilt over fewer steps still
    passes here. Comparing it with hashes a second party saw is serve's job.
    """
    prov = manifest.get("provenance")
    recorded = prov.get(CHAIN_KEY) if isinstance(prov, Mapping) else None
    if not isinstance(recorded, Mapping):
        return ChainCheck(False, "the manifest records no step chain")
    if recorded.get("algorithm") != ALGORITHM:
        return ChainCheck(False, f"unsupported chain algorithm {recorded.get('algorithm')!r}")
    actual = compute_chain(manifest, run_dir)
    held = _list(recorded.get("scenarios"))
    if len(held) != len(actual.scenarios):
        return ChainCheck(
            False,
            f"the chain records {len(held)} scenarios but the manifest holds {len(actual.scenarios)}",
        )
    for entry, now in zip(held, actual.scenarios, strict=True):
        if not isinstance(entry, Mapping) or entry != now.to_dict():
            return ChainCheck(
                False, f"the chain of scenario {now.key!r} does not match its steps and evidence"
            )
    return ChainCheck(True)


def first_difference(reported: Mapping[int, str], expected: list[str]) -> int | None:
    """The lowest index where what the runner reported disagrees with what the manifest yields.

    *reported* maps a record's index to the hash a second holder received while the run executed;
    *expected* is `record_hashes` of the manifest. An index the manifest no longer reaches means a
    step was dropped after the runner reported it, which reads as a difference at that index. An
    index nobody reported is not compared: a report is best effort, so a gap proves nothing.
    """
    for index in sorted(reported):
        if index >= len(expected) or expected[index] != reported[index]:
            return index
    return None


class ScenarioChainEmitter:
    """Hashes one scenario run's records as they finish and hands each to *send* (BE-0581).

    *view* returns a record's source as it will read once the run's redaction has rewritten it, the
    same view the manifest's own chain is computed over. The closing record is left to the manifest:
    the scenario's own evidence is complete only when it ends.

    A step's outcome decides nothing here, and a failure to hash or send is logged and dropped: the
    chain is metadata about a finished step and must never change its result.
    """

    def __init__(
        self,
        key: str,
        run_dir: Path,
        view: Callable[[Mapping[str, object]], Mapping[str, object]],
        send: Callable[[str, int, str], None],
    ) -> None:
        self._key = key
        self._run_dir = run_dir
        self._view = view
        self._send = send
        self._head = seed(key)
        self._index = 0
        self._broken = False
        # Tells the second holder to forget what an earlier attempt of this scenario reported.
        self._guarded(lambda: self._send(key, RESTART, self._head))

    def record(self, phase: str, item: Mapping[str, object]) -> None:
        """Chain one finished step (or one `expect` assertion) of *phase*."""

        def chain() -> None:
            head = next_hash(self._head, step_record(phase, self._view(item), self._run_dir))
            self._send(self._key, self._index, head)
            self._head = head
            self._index += 1

        self._guarded(chain)

    def _guarded(self, act: Callable[[], None]) -> None:
        """Run *act* unless the chain already broke; a failure ends it for the scenario.

        After a record that could not be hashed, every later hash would cover a head the manifest
        never had, so the chain stops and leaves a gap instead of reporting wrong hashes. Metadata
        only: nothing here reaches the step.
        """
        if self._broken:
            return
        try:
            act()
        except Exception:  # noqa: BLE001  # chain metadata must never reach the step
            self._broken = True
            _logger.warning("the step chain of %s stopped", self._key, exc_info=True)


class ChainReporter(Protocol):
    """Where a run's step hashes go while it executes."""

    def bind(self, run_id: str) -> Callable[[str, int, str], None]:
        """The sender that reports one run's records."""
        raise NotImplementedError


class StdoutChainReporter:
    """Prints each chain hash as a prefixed line for the supervising worker to relay."""

    def __init__(self, out: Callable[[str], None] | None = None) -> None:
        self._out = out or self._write
        self._lock = threading.Lock()

    @staticmethod
    def _write(line: str) -> None:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()

    def bind(self, run_id: str) -> Callable[[str, int, str], None]:  # noqa: ARG002 - a worker knows the job
        """The sender for a run. A printed line names no run, since the worker knows the job."""
        return self.send

    def send(self, key: str, index: int, digest: str) -> None:
        payload = json.dumps({"key": key, "i": index, "h": digest}, separators=(",", ":"))
        with self._lock:
            self._out(CHAIN_LINE_PREFIX + payload)


def reporter_from_env() -> ChainReporter | None:
    """The reporter the environment asks for, else None.

    A supervising worker asks for the printing one through `REPORT_ENV`; a CI job that runs
    `bajutsu run` itself names its serve and machine session instead.
    """
    if os.environ.get(REPORT_ENV) == "1":
        return StdoutChainReporter()
    from bajutsu.common.run_identity.chain_http import from_env

    return from_env()


def parse_chain_line(line: str) -> tuple[str, int, str] | None:
    """The ``(key, index, hash)`` a reporter printed, or None for any other line or a malformed one."""
    if not line.startswith(CHAIN_LINE_PREFIX):
        return None
    try:
        data = json.loads(line[len(CHAIN_LINE_PREFIX) :])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    key, index, digest = data.get("key"), data.get("i"), data.get("h")
    if (
        isinstance(key, str)
        and isinstance(index, int)
        and not isinstance(index, bool)
        and index >= RESTART
        and isinstance(digest, str)
    ):
        return key, index, digest
    return None
