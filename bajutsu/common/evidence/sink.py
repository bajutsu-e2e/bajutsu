"""The single write path into a run directory (BE-0331).

Redaction used to be a habit: the `Redactor` existed, the evidence writers called it, and every
other writer was on its honor to do the same. This module makes it a property of the location
instead. A caller hands the sink a *relative name* and content, never a path; the sink resolves the
name against the run directory, redacts, serializes, and writes. Withholding the path is what makes
the boundary enforceable — a module that never receives the run directory cannot write into it
without the sink.

Content arrives *before* serialization, and there is one entry point per shape, because two of the
default rules are structural rather than textual: the masked-input trait keys on an element's trait,
and the credential-named default on an element's identifier or label. Once an element tree is a JSON
string that pairing is gone, so a sink that only scanned serialized text could apply neither, and
routing the network writer through such a sink would silently drop the header masking BE-0130 made
default-on. The pattern backstop runs last, over the serialized text, so it still catches a value
the structural rules did not reach.

The `redact.patterns` rules (BE-0539) run after those passes on each input: over each string leaf of
a structured artifact before it is serialized, so a regex never meets the quotes or braces around a
leaf, and over free text line by line.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from bajutsu.common.drivers import base, tracing
from bajutsu.common.evidence.patterns import (
    APP_TRACE,
    ELEMENTS,
    EXCHANGES,
    RUN_DOCUMENT,
    SCREEN_MAP,
    STREAM_EVENTS,
    Scope,
)
from bajutsu.common.evidence.redaction import Redactor, mask_credential_shapes
from bajutsu.common.run_meta.artifact_perms import restrict_file

# Aliased private: imported under its public name, this module would re-export the very path
# derivation the import contract withholds, so `from bajutsu.common.evidence.sink import run_dir_for_write`
# would hand a caller a writable run directory while still passing `lint-imports`.
from bajutsu.common.run_meta.root import run_dir_for_write as _run_dir_for_write

_logger = logging.getLogger(__name__)


# The most of an `http` step's response body `network.json` keeps, in UTF-8 bytes (BE-0524). A
# fixed constant for now; making it configurable is left to a later item.
STEP_BODY_LIMIT = 64 * 1024


def _bound_step_body(exchange: dict[str, Any]) -> dict[str, Any]:
    """Cut an already-masked step response body to `STEP_BODY_LIMIT` and record what it omits.

    The hash is of the masked, uncut text: a hash of the raw body would let a reader test guesses
    against a low-entropy secret. The app's own traffic passes through unchanged, so its entries
    keep their shape.
    """
    body = exchange.get("responseBody")
    if exchange.get("source") != "step" or not isinstance(body, str):
        return exchange
    encoded = body.encode("utf-8")
    out = dict(exchange)
    out["responseBodySha256"] = hashlib.sha256(encoded).hexdigest()
    if len(encoded) > STEP_BODY_LIMIT:
        # `ignore` drops only the character the byte cut split, so the text ends on a boundary.
        out["responseBody"] = encoded[:STEP_BODY_LIMIT].decode("utf-8", errors="ignore")
        out["bodyTruncated"] = True
        out["responseBodyBytes"] = len(encoded)
    return out


def prepare_run_dir(runs_dir: str | Path, run_id: str) -> None:
    """Create a run directory owner-only before a *subdirectory* materializes it (BE-0131).

    A sink creates its own directory, so a run whose first write goes through one needs nothing here.
    The cross-browser matrix is the exception: each engine pass writes under `run_dir/<engine>`, and
    the sink creating that directory would materialize the run directory above it with
    `mkdir(parents=True)`, at the ambient umask. Returns nothing, so the boundary is unchanged — a
    caller gets no writable handle from it.
    """
    _run_dir_for_write(runs_dir, run_id)


class RunArtifactWriter:
    """Writes every artifact of one run, applying the run's redactor on the way in.

    Construct one per run directory and pass it wherever a writer used to receive the directory
    itself. `unmasked` names the artifacts written without inspection (images, video, archives), so
    an artifact is never described as scrubbed by rules that did not run — the honesty BE-0151
    established for screenshots, kept for every opaque shape.
    """

    def __init__(self, run_dir: Path, redactor: Redactor) -> None:
        # The write provider is reached from here and nowhere else (BE-0331 unit 3): the sink is the
        # single module the import contract lets derive a writable run directory.
        self._dir = _run_dir_for_write(run_dir.parent, run_dir.name)
        self._redactor = redactor
        self.unmasked: list[str] = []

    @property
    def run_dir(self) -> Path:
        """The directory this sink writes under, for a caller that reads back what it wrote."""
        return self._dir

    @property
    def redactor(self) -> Redactor:
        """The run's redactor, for a caller that must scrub content it streams itself."""
        return self._redactor

    def add_secret_values(self, values: Sequence[str]) -> None:
        """Mask *values* in every artifact written from now on (BE-0472).

        Swaps in a widened copy rather than changing the redactor in place, which other writers in
        the run may share.
        """
        self._redactor = self._redactor.with_values(values)

    def write_elements(self, name: str, elements: list[base.Element]) -> Path:
        """Write an element tree, masking each element's value structurally first."""
        with tracing.traced_call("evidence", "write elements"):
            masked = self._redactor.redact_elements(elements)
            return self._write_json(name, self._redactor.mask_tree(masked, ELEMENTS))

    def write_exchanges(self, name: str, exchanges: list[dict[str, Any]]) -> Path:
        """Write captured network exchanges, masking sensitive headers, urls and bodies.

        The exchange entry point exists so BE-0130's default header masking keeps running inside the
        boundary rather than being left behind in the caller. An `http` step's response body is cut
        to size only after the masking, so no secret is halved past a whole-value masker (BE-0524).
        """
        masked = [
            _bound_step_body(self._redactor.mask_tree(self._redactor.redact_exchange(e), EXCHANGES))
            for e in exchanges
        ]
        return self._write_json(name, masked)

    def write_stream_events(self, name: str, lists: dict[str, dict[str, Any]]) -> Path:
        """Write a scenario's saved event lists, masked like a network exchange's body (BE-0540).

        Each event's name, `id`, and `data` pass through the free-text scrub an exchange body gets,
        then the rule pass; the lists in memory stay unmasked for the assertions that read them.
        """
        masked: dict[str, dict[str, Any]] = {}
        for key, entry in lists.items():
            events = [
                {
                    k: self._redactor.redact_text(v) if isinstance(v, str) else v
                    for k, v in event.items()
                }
                for event in entry.get("events", [])
            ]
            # A name can interpolate `${...}`, so it is scrubbed like the text it labels.
            masked[self._redactor.redact_text(key)] = {**entry, "events": events}
        return self._write_json(name, self._redactor.mask_tree(masked, STREAM_EVENTS))

    def write_screen_map(self, name: str, screen_map: dict[str, Any]) -> Path:
        """Write a crawl's screen map, masking the input values its actions carry.

        The structural rule reaches an action's `value`/`fields` only; a node's ids, an edge's
        description, a stop reason and a crash path carry free text an app can echo a secret into,
        so the full key/known-value pass still runs over the map's strings. Only its *keys* are
        exempt: those are the crawl's own control schema (`kind`, `label`, `key`, `path`,
        `fingerprint`), which `screenmap_from_dict` reads back on `--continue`, so a target naming an
        app body field after one of them would break the resume rather than protect anything
        (BE-0331).
        """
        return self._write_json(
            name,
            self._redactor.redact_screen_map(screen_map),
            scrub_text=True,
            scrub_keys=False,
            scope=SCREEN_MAP,
        )

    def write_json(self, name: str, data: Any) -> Path:
        """Write structured content with no shape-specific rule — the key/known-value path."""
        return self._write_json(name, data, scrub_text=True, scope=RUN_DOCUMENT)

    def redact_document(self, data: Any) -> Any:
        """The structure `write_json` would serialize, for a caller that writes it more than once."""
        return self._redactor.mask_tree(self._redactor.redact_structure(data), RUN_DOCUMENT)

    def serialized_view(self, name: str, data: Any) -> Any:
        """The document as `write_redacted_document` would leave it on disk, parsed back.

        A caller that hashes the document needs the bytes' content, not the structure before the
        value and credential-shape passes, which can still rewrite text a rule missed.
        """
        body = json.dumps(data, ensure_ascii=False, indent=2)
        return json.loads(self._scrub(name, self._redactor.redact_json(body)))

    def chain_view(self, name: str, data: Any) -> Any:
        """*data* as `redact_document` and the write would leave it, without counting a match.

        The step chain hashes each record while the run executes, and the manifest's own chain is
        computed over the document as written (BE-0581). Both sides must see the same text, so
        this runs the structural rules too, on a copy that leaves the run's counts alone.
        `mask_tree` reads the document root at depth 1, so a step's own `target` is masked through
        `RUN_DOCUMENT.leaves` here, as it is nested in the manifest.
        """
        quiet = copy.copy(self)
        quiet._redactor = self._redactor.without_accounting()  # noqa: SLF001  # this class's own copy
        return quiet.serialized_view(name, quiet.redact_document(data))

    def write_redacted_document(self, name: str, data: Any) -> Path:
        """Serialize what `redact_document` returned, without running its rules a second time.

        A rule's matches are counted once however often the document is written, and a key the
        caller adds to the redacted structure is not rewritten by any rule (BE-0539).
        """
        body = json.dumps(data, ensure_ascii=False, indent=2)
        return self._write(name, self._scrub(name, self._redactor.redact_json(body)))

    def write_text(self, name: str, text: str, *, patterns: bool = True) -> Path:
        """Write free text (a log, a report, a rendered scenario), scrubbed as free text.

        `patterns=False` keeps the `redact.patterns` rules off: the scenario snapshot and a crawl's
        repro must replay what ran, and a rendered page was masked on its inputs.
        """
        masked = self._scrub(name, self._redactor.redact_text(text))
        return self._write(name, self._redactor.mask_patterns(masked) if patterns else masked)

    def mask_embedded(self, name: str, text: str) -> str:
        """*text* as `write_text(patterns=False)` would mask it, for content *name* embeds encoded.

        A compressed or base64 block is opaque to the passes over the written file, so its
        content crosses them here first.
        """
        return self._scrub(name, self._redactor.redact_text(text))

    def write_bytes(self, name: str, data: bytes) -> Path:
        """Write content the sink cannot inspect — an image, a video, an archive.

        Recorded in `unmasked`: an image is not claimed to be protected.
        """
        self.unmasked.append(name)
        return self._replace(name, lambda tmp: tmp.write_bytes(data))

    def copy_bytes(self, source_name: str, dest_name: str) -> Path:
        """Copy an already-written artifact's bytes to a new name, without exposing them to the
        caller — the module's byte content never leaves this boundary (see the module docstring).

        Used to reuse a screenshot across steps (BE-0407 Unit 1) instead of a fresh capture: the two
        names then describe the identical pixels, at the cost of a local copy. Recorded in
        `unmasked` like `write_bytes`, since the source was already recorded there when it was
        first written.
        """
        self.unmasked.append(dest_name)
        return self._replace(
            dest_name, lambda tmp: tmp.write_bytes(self._resolve(source_name).read_bytes())
        )

    def reserve(self, name: str) -> Path:
        """A path for content an external recorder writes itself (simctl, screenrecord, logcat).

        The one place the sink hands out a path, because a subprocess cannot be handed bytes. It is
        not a hole in the boundary: nothing is redacted *at* reservation, and the caller must close
        the loop with `scrub_reserved` for text or `record_unmasked` for an opaque recording, so the
        artifact still crosses redaction before it ships.
        """
        path = self._resolve(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def reserve_restricted(self, name: str) -> Path:
        """`reserve`, with the file created owner-only before the recorder writes into it.

        For a recorder that will not have finished by the time the caller can call `record_unmasked`
        — the background screenshot of BE-0407 Unit 2 — where the ordinary reserve/record pair would
        leave a file that can hold on-screen secrets at the ambient umask for the whole overlap
        window. Opening an existing path for writing keeps the mode it already has, so the recorder's
        own bytes land already restricted (BE-0131). The caller still closes the redaction loop with
        `record_unmasked` afterwards, for the `unmasked` bookkeeping it also does.
        """
        path = self.reserve(name)
        path.touch()
        return restrict_file(path)

    def discard(self, name: str) -> bool:
        """Delete a reserved artifact that must not ship; return whether it is gone."""
        try:
            self._resolve(name).unlink(missing_ok=True)
        except OSError:
            return False
        return True

    def record_unmasked(self, name: str) -> None:
        """Note that a reserved artifact holds content the sink could not inspect.

        Restricts the file like every other artifact the sink writes: a reserved recording is
        exactly the kind that carries on-screen secrets (a screenshot, a video), and the recorder
        that wrote it obeyed the ambient umask (BE-0131).
        """
        self.unmasked.append(name)
        restrict_file(self._resolve(name))

    def scrub_reserved(self, name: str) -> bool:
        """Scrub a reserved text artifact in place; return whether it is safe to ship.

        Safe (True) means there is nothing left to leak: it was scrubbed, or there was nothing to
        read. Unsafe (False) means the file exists but could not be read, so the caller must not
        emit it — redaction is a security control, so it fails closed rather than shipping unread
        bytes.
        """
        path = self._resolve(name)
        if not path.exists():
            return True
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        scrubbed = self._redactor.mask_patterns(self._scrub(name, self._redactor.redact_text(text)))
        if scrubbed != text:
            path.write_text(scrubbed, encoding="utf-8")
        restrict_file(path)
        return True

    def scrub_reserved_json(self, name: str) -> bool:
        """`scrub_reserved` for a JSON document a recorder wrote, through the structured path.

        The masking runs over the parsed tree, so no match can break the document (BE-0539). A file
        that does not parse takes the free-text path rather than shipping unmasked; a file that
        cannot be read is reported unsafe, as `scrub_reserved` does.
        """
        if not self._redactor.active:
            return self.scrub_reserved(name)
        path = self._resolve(name)
        if not path.exists():
            return True
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return False
        except (ValueError, RecursionError):
            return self.scrub_reserved(name)
        self._write_json(name, data, scrub_text=True, scope=APP_TRACE, derived_tree=True)
        return True

    def _write_json(
        self,
        name: str,
        data: Any,
        *,
        scrub_text: bool = False,
        scrub_keys: bool = True,
        scope: Scope | None = None,
        derived_tree: bool = False,
    ) -> Path:
        # A shape-specific rule already ran over the structure; `scrub_text` additionally runs the
        # key/known-value pass for content that had no such rule. It runs in two halves, on either
        # side of serialization, because a key pattern reaches to end of line: shown a serialized
        # document it consumes a string's closing quote and the artifact stops parsing — which the
        # resume path and the web UI's live poll both read back (BE-0331). `scrub_keys=False` drops
        # the key half for a document whose names are Bajutsu's schema, not the app's.
        if scrub_text:
            data = self._redactor.redact_structure(data, keys=scrub_keys)
        # Last on the structure, so the rules see what the passes above already masked (BE-0539).
        if scope is not None:
            data = self._redactor.mask_tree(data, scope)
        # After the key and rule matching: a short derived value can rewrite the names they match on.
        if derived_tree:
            data = self._redactor.redact_derived_tree(data)
        # `ensure_ascii=False`: a run's evidence is read by people, and an app under test in
        # Japanese would otherwise land as a wall of \uXXXX escapes.
        body = json.dumps(data, ensure_ascii=False, indent=2)
        if scrub_text:
            body = self._redactor.redact_json(body)
        return self._write(name, self._scrub(name, body))

    def _scrub(self, name: str, text: str) -> str:
        """The pattern backstop, run last over serialized text (BE-0331 unit 7)."""
        masked, shapes = mask_credential_shapes(text)
        if shapes:
            # An earlier, more precise rule should have caught this, so the match is worth naming
            # rather than masking silently.
            _logger.warning(
                "masked a recognizable credential shape (%s) in %s — an earlier redaction rule "
                "should have covered it",
                ", ".join(shapes),
                name,
            )
        return masked

    def _write(self, name: str, text: str) -> Path:
        return self._replace(name, lambda tmp: tmp.write_text(text, encoding="utf-8"))

    def _replace(self, name: str, emit: Callable[[Path], object]) -> Path:
        """Write through a sibling temp file, then rename onto the artifact.

        Every artifact is written atomically, not just the ones whose callers thought to: a reader
        polling a run directory while it is being written (the web UI following a live crawl's screen
        map) never sees a half-written file. The temp file is restricted before the rename, so the
        artifact is never briefly world-readable under a permissive umask (BE-0131).
        """
        path = self._resolve(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        emit(tmp)
        restrict_file(tmp)
        tmp.replace(path)
        return path

    def _resolve(self, name: str) -> Path:
        """Resolve a relative artifact name against the run directory, refusing to escape it."""
        root = self._dir.resolve()
        path = (root / name).resolve()
        if path != root and root not in path.parents:
            raise ValueError(f"artifact name escapes the run directory: {name!r}")
        return path
