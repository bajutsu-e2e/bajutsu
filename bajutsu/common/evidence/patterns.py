"""The `redact.patterns` pass: user-defined regular expressions over evidence text (BE-0539).

Rules compile with RE2, which matches in time linear in the input, so no rule can make a run's
duration unpredictable. No model is consulted and no verdict reads the result.
"""

from __future__ import annotations

import dataclasses
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from bajutsu.common.scenario import RedactPattern, compile_redact_regex


class PatternCounter:
    """How often each rule matched in one run's artifacts; never what it matched.

    One object is shared by every redactor of a run, across worker threads.
    """

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()

    def register(self, names: Iterable[str]) -> None:
        """List *names* even before they match, so a loaded rule with no match reads as `0`."""
        with self._lock:
            for name in names:
                self._counts.setdefault(name, 0)

    def add(self, name: str, hits: int) -> None:
        with self._lock:
            self._counts[name] = self._counts.get(name, 0) + hits

    def snapshot(self) -> dict[str, int]:
        """A copy of the counts so far."""
        with self._lock:
            return dict(self._counts)


class PlaceholderTable:
    """The numbered placeholders an AI authoring path sends in place of matched text.

    A selector on a masked label could not resolve on the device, so the model sees
    `[masked:<name>#N]`, one number per distinct value, and `restore` puts the value back into what
    the model returns. The table lives in memory only; it reaches neither evidence nor the model.
    """

    def __init__(self) -> None:
        self._by_value: dict[tuple[str, str], str] = {}
        self._seen: dict[str, int] = {}
        self._lock = threading.Lock()

    def placeholder(self, name: str, value: str) -> str:
        with self._lock:
            known = self._by_value.get((name, value))
            if known is None:
                self._seen[name] = self._seen.get(name, 0) + 1
                known = f"[masked:{name}#{self._seen[name]}]"
                self._by_value[(name, value)] = known
            return known

    def restore(self, data: Any) -> Any:
        """*data* (a JSON-shaped value) with every placeholder replaced by the value it stands for."""
        if isinstance(data, str):
            with self._lock:
                # Newest first: a later rule's match can itself contain an earlier placeholder.
                pairs = list(reversed(self._by_value.items()))
            for (_, value), placeholder in pairs:
                data = data.replace(placeholder, value)
            return data
        if isinstance(data, dict):
            return {self.restore(k): self.restore(v) for k, v in data.items()}
        if isinstance(data, list):
            return [self.restore(v) for v in data]
        return data


class PatternMasker:
    """Applies a list of rules to text, one line at a time."""

    def __init__(self, patterns: Sequence[RedactPattern]) -> None:
        self.names: list[str] = [p.name for p in patterns]
        self._rules = [(p.name, compile_redact_regex(p.regex), p.replace) for p in patterns]

    def __bool__(self) -> bool:
        return bool(self._rules)

    def mask(
        self,
        text: str,
        *,
        counter: PatternCounter | None = None,
        table: PlaceholderTable | None = None,
    ) -> str:
        """*text* with every rule's matches replaced.

        No rule spans lines. *table*, when given, numbers the placeholders instead of writing each
        rule's `replace`.
        """
        if not self._rules:
            return text
        return "\n".join(self._line(line, counter, table) for line in text.split("\n"))

    def _line(
        self, line: str, counter: PatternCounter | None, table: PlaceholderTable | None
    ) -> str:
        # A lone surrogate (legal in a JSON string) has no UTF-8 form for RE2 to read.
        line = line.encode("utf-8", "replace").decode("utf-8")
        for name, compiled, replacement in self._rules:
            hits = 0

            def substitute(match: Any, name: str = name, replacement: str = replacement) -> str:
                nonlocal hits
                # The load-time check cannot see a position-dependent empty match (`\b`), so this
                # skip is the guarantee that no rule inserts text between characters.
                if match.end() == match.start():
                    return ""
                hits += 1
                if table is not None:
                    return table.placeholder(name, match.group(0))
                return replacement

            line = compiled.sub(substitute, line)
            if counter is not None and hits:
                counter.add(name, hits)
        return line


@dataclasses.dataclass(frozen=True)
class Scope:
    """Which strings of a structured artifact Bajutsu reads back, and so must keep as they are.

    `leaves` names keys whose string (or list of strings) is kept; `subtrees` names keys whose
    whole value is kept; `root` names keys kept only at the document's top level. Keys themselves
    are never rewritten.
    """

    leaves: frozenset[str] = frozenset()
    subtrees: frozenset[str] = frozenset()
    root: frozenset[str] = frozenset()


# An element's `identifier` and `traits`: `coverage` rebuilds screen fingerprints from them.
ELEMENTS = Scope(leaves=frozenset({"identifier", "traits"}))

EXCHANGES = Scope(
    leaves=frozenset({"method", "source", "phase", "responseBodySha256", "sha256"}),
)

# `events.json` (BE-0540): every string an event carries can echo a secret, so no leaf is kept.
STREAM_EVENTS = Scope()

APP_TRACE = Scope(leaves=frozenset({"begin", "end"}))

# The manifest, `result.json`, `ctrf.json`, diagnostics, and the report's render inputs: run, step,
# device, and artifact identity, statuses, kinds, timestamps, versions, and scenario names.
RUN_DOCUMENT = Scope(
    leaves=frozenset(
        {
            "action",
            "actual",
            "after_verdict",
            "annotate",
            "backend",
            "baseline",
            "baseline_name",
            "browser",
            "columns",
            "component",
            "contentType",
            "coordinates",
            "declaredBy",
            "depicts",
            "device",
            "deviceName",
            "deviceRuntime",
            "device_name",
            "device_runtime",
            "diff",
            "engine",
            "engines",
            "entry",
            "evidencePrefix",
            "evidence_prefix",
            "generatedBy",
            "gesture",
            "id",
            "identifier",
            "interactive",
            "key",
            "kind",
            "list",
            "log",
            "name",
            "path",
            "provider",
            "reportFormat",
            "runId",
            "scenario",
            "scenarioHash",
            "scenarioId",
            "scenarios",
            "sid",
            "stored",
            # The webhook's `change` / `recovery` events find the prior run by it.
            "sourceName",
            "specVersion",
            "status",
            "target",
            "timestamp",
            "toolVersion",
            "gitRevision",
            "traits",
            "unit",
            "via",
        }
    ),
    subtrees=frozenset(
        {
            "appSource",
            "commandExecutions",
            "configSource",
            "derived_secrets",
            "environment",
            # The run's attribution and its signature (BE-0576): a base64 signature or a digest
            # would read as a secret and be masked, which breaks the check that reads them back.
            "executor",
            "originalExecutor",
            "run_coordinates",
            "targets",
            "target_devices",
            "toolSource",
            "unboundSecrets",
        }
    ),
    root=frozenset({"label", "target"}),
)

# A scenario's structured definition, which the report shows but nothing replays.
DEFINITIONS = Scope(leaves=frozenset({"action", "id", "kind", "name", "target", "targets"}))

# A crawl's screen map. `--continue` and `--resume-src` replay its actions and match its operation
# descriptions against the live screen, and the web UI joins edges to node targets by description.
SCREEN_MAP = Scope(
    leaves=frozenset(
        {
            "action",
            "actions",
            "dst",
            "fields",
            "fingerprint",
            "ids",
            "key",
            "kind",
            "label",
            "owner",
            "src",
            "target",
            "value",
        }
    ),
    subtrees=frozenset({"plan"}),
)

# The screen map's HTML page replays nothing; it keeps only what links it to files and nodes.
SCREEN_MAP_PAGE = Scope(
    leaves=frozenset({"dst", "fingerprint", "ids", "kind", "owner", "src", "target", "traits"})
)


def mask_tree(data: Any, mask: Callable[[str], str], scope: Scope) -> Any:
    """A copy of *data* with *mask* applied to every string leaf *scope* does not keep.

    Walks dictionaries, lists, tuples, and dataclass instances (a dataclass field name is its key).
    """

    def walk(value: Any, key: object, depth: int) -> Any:
        if isinstance(key, str) and (key in scope.subtrees or (depth == 1 and key in scope.root)):
            return value
        if type(value) is str:
            return value if key in scope.leaves else mask(value)
        if isinstance(value, Mapping):
            return {k: walk(v, k, depth + 1) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v, key, depth) for v in value]
        if isinstance(value, tuple):
            return tuple(walk(v, key, depth) for v in value)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            changes = {
                f.name: walk(getattr(value, f.name), f.name, depth + 1)
                for f in dataclasses.fields(value)
                if f.init
            }
            return dataclasses.replace(value, **changes)
        return value

    return walk(data, None, 0)
