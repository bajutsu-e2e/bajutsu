"""The step hash chain: each step's hash covers the one before it (BE-0581 unit 3).

A hash covers the previous hash, the canonical step record, and the digest of every evidence file
the step wrote, so dropping, editing, or reordering a step changes every hash from that point on.
Alone, a chain the signer computed proves internal consistency only: whoever drops a step can
recompute the rest. Its value comes from a second holder of the hashes, which a later unit adds.

Pure metadata about a finished run. It reads no clock, waits for nothing, and never enters the
scenario hash, a step, or an assertion, so it cannot change a verdict.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from bajutsu.common.run_identity.digest_scope import DIGEST_SUFFIXES

CHAIN_KEY = "chain"
ALGORITHM = "sha256"

# Fixed, so the first record of every run starts from the same value and an empty run's head is
# this seed rather than an absent field.
SEED = hashlib.sha256(b"bajutsu.step-chain.v1").hexdigest()

# What a file that cannot be read digests to. A missing file is recorded rather than skipped, so a
# deleted screenshot changes the hash instead of leaving it unchanged.
MISSING = "missing"

# What a file of a type an import drops digests to. Serve keeps only `DIGEST_SUFFIXES`, so the bytes
# of any other type are gone from a stored run; binding them would read an untouched run as
# tampered after an ordinary import. The name stays in the record, which the hash still covers.
NOT_RETAINED = "not-retained"

# The order a scenario's phases ran in, then its own evidence. `expect` is chained too: a step that vanished or a failed
# assertion that was edited out would otherwise leave the chain intact.
_PHASES = (
    ("setup", "before_outcomes"),
    ("steps", "steps"),
    ("expect", "expect_results"),
    ("cleanup", "after_outcomes"),
)


@dataclass(frozen=True)
class Chain:
    """What the manifest records under `provenance.chain`."""

    algorithm: str
    length: int
    head: str

    def to_dict(self) -> dict[str, object]:
        return {"algorithm": self.algorithm, "length": self.length, "head": self.head}


@dataclass(frozen=True)
class ChainCheck:
    """The result of recomputing a chain: whether it holds, and why not.

    The recorded head alone cannot say which step differs; that needs the per-step hashes a second
    holder keeps.
    """

    ok: bool
    reason: str = ""


def canonical_record(record: object) -> str:
    """The record as JSON with sorted keys and no insignificant whitespace.

    Raw newlines never appear in it (they are escaped), which is what lets `next_hash` join its
    three parts with newlines unambiguously.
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


def next_hash(previous: str, record: object, evidence: list[str]) -> str:
    """The hash of one step: the previous hash, its canonical record, and its evidence digests."""
    body = "\n".join((previous, canonical_record(record), ",".join(evidence)))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _names(artifacts: object) -> list[object]:
    """The evidence names in an `artifacts` list."""
    if not isinstance(artifacts, list):
        return []
    return [a.get("name") for a in artifacts if isinstance(a, Mapping)]


def _visual_names(record: object) -> list[object]:
    """The images a visual assertion names outside `artifacts`: its capture, baseline, and diff."""
    visual = record.get("visual") if isinstance(record, Mapping) else None
    if not isinstance(visual, Mapping):
        return []
    return [shot for k in ("actual", "baseline", "diff") if (shot := visual.get(k))]


def _records(manifest: Mapping[str, object]) -> Iterator[tuple[dict[str, object], list[object]]]:
    """Each chained record in run order, with the evidence names it wrote."""
    scenarios = manifest.get("scenarios")
    for index, scenario in enumerate(scenarios if isinstance(scenarios, list) else []):
        if not isinstance(scenario, Mapping):
            continue
        for phase, key in _PHASES:
            items = scenario.get(key)
            for item in items if isinstance(items, list) else []:
                record = item if isinstance(item, Mapping) else {}
                names = _names(record.get("artifacts"))
                names += _visual_names(record)
                asserted = record.get("assertion_results")
                for result in asserted if isinstance(asserted, list) else ():
                    names += _visual_names(result)
                yield {"scenario": index, "phase": phase, "record": item}, names
        # The scenario's own evidence (its video, logs, network capture) belongs to no step.
        if own := scenario.get("artifacts"):
            yield {"scenario": index, "phase": "artifacts", "record": own}, _names(own)


def step_hashes(manifest: Mapping[str, object], run_dir: Path) -> list[str]:
    """Every step's hash in run order, computed from the manifest and the files under *run_dir*."""
    hashes: list[str] = []
    previous = SEED
    for record, names in _records(manifest):
        previous = next_hash(previous, record, [file_digest(run_dir, n) for n in names])
        hashes.append(previous)
    return hashes


def compute_chain(manifest: Mapping[str, object], run_dir: Path) -> Chain:
    """The chain the manifest's steps and evidence produce."""
    hashes = step_hashes(manifest, run_dir)
    return Chain(ALGORITHM, len(hashes), hashes[-1] if hashes else SEED)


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
    if recorded.get("length") != actual.length:
        return ChainCheck(
            False,
            f"the chain records {recorded.get('length')} steps but the manifest holds {actual.length}",
        )
    if recorded.get("head") != actual.head:
        return ChainCheck(False, "the head hash does not match the steps and evidence")
    return ChainCheck(True)
