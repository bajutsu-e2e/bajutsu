"""Config-bundle upload serve operations (BE-0073, split out in BE-0127).

BE-0243 adds durable, cross-replica resolution on top of the local extraction sandbox: when
`state.object_store` is configured (the hosted `server` backend), the raw zip is persisted
content-addressed by its sha256 so another replica can fetch-and-extract it instead of refusing an
`upload`-kind bind. BE-0393 unit 5 resolves a replica's own extraction cache before an object store
is required, so a replica that already holds the extracted bundle rebinds it without a fetch. No
shipping configuration reaches the no-store branch yet — `restore_org_config`, the only caller,
needs a repository, and the one construction that assigns one also requires `BAJUTSU_SERVER_STORE`
— so it is groundwork for the deployment shapes units 6 and 7 open, not a recovery an operator can
perform today. The record naming those bytes lives on the org row (BE-0404 unit 1), written by the
bind itself.
"""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import yaml

from bajutsu.common.scenario import load_scenario_file
from bajutsu.serve.authz import _record_audit, _target_forbidden
from bajutsu.serve.helpers import list_targets, valid_scenario_ref, valid_sha256
from bajutsu.serve.operations.composition import materialize_composition, missing_legs
from bajutsu.serve.server.object_store import org_prefix, upload_store_key
from bajutsu.serve.state import ServeState
from bajutsu.serve.upload_artifacts import (
    ARTIFACT_KINDS,
    STORED_KINDS,
    ArtifactKind,
    StoredKind,
    artifact_store_key,
    local_artifact_dir,
    materialize_artifact,
)
from bajutsu.serve.uploads import (
    BundleError,
    Upload,
    find_bundle_config,
    materialize_bundle,
    read_scenario_zip,
    validate_bundle_config,
)

_logger = logging.getLogger(__name__)

# The kinds beyond `config` a composed triple's `artifacts` locator may name — `config` is the only
# always-required leg (see `_restore_composed_config`); `scenarios`/`binary` are optional at bind
# time (BE-0552), and `missing_legs` plus the dispatch gate cover a leg the config needs. Derived from
# `ARTIFACT_KINDS` (the authoritative closed set) rather than hand-duplicated, so a future fourth
# kind can't silently drift between the two.
_COMPOSED_KINDS: tuple[ArtifactKind, ...] = tuple(k for k in ARTIFACT_KINDS if k != "config")

# How many stored binaries the Run screen's picker is offered (BE-0555).
_MAX_LISTED_BINARIES = 200


def _safe_filename(name: str, *, default: str = "bundle.zip") -> str:
    """A display-safe basename for an uploaded file (provenance only): strip any directory and
    non-printable characters, bound the length, and fall back to *default* when nothing remains."""
    base = "".join(c for c in Path(name or "").name if c.isprintable()).strip()
    return (base or default)[:200]


def _upload_store_key(state: ServeState, org: str, sha256: str) -> str:
    """`upload_store_key` bound to this deployment's store prefix (BE-0243)."""
    return upload_store_key(state.object_store_prefix, org, sha256)


def _org_uploads_dir(state: ServeState, org: str) -> Path:
    """*org*'s root for the local sha256-keyed extraction cache under `state.uploads_dir` (BE-0243).

    Mirrors `_upload_store_key`'s org-scoping with the same `org_prefix` helper: `state.uploads_dir`
    is one shared path across every org on the server backend (unlike the per-org object-store
    prefix), so without this an org could claim another org's `sha256` in its own stored
    source record and cache-hit straight into that org's already-extracted tree, bypassing the
    object store's own org scoping entirely. `org_prefix("", "default")` is `""`, and
    `Path(...) / ""` is a no-op, so local (always-`default`-org) serve is unaffected."""
    return state.uploads_dir / org_prefix("", org)


def _artifacts_dir(state: ServeState) -> Path:
    """The local cache root for independently-uploaded artifacts (BE-0268), nested under
    `state.uploads_dir` alongside the legacy bundle cache: `artifacts/<kind>/<org>/<sha256>` never
    collides with a legacy bundle's bare `<sha256>`-named directory."""
    return state.uploads_dir / "artifacts"


def _compositions_dir(state: ServeState) -> Path:
    """The local cache root for materialized artifact-triple compositions (BE-0268), nested under
    `state.uploads_dir` alongside the legacy bundle cache and the per-artifact cache above."""
    return state.uploads_dir / "compositions"


def _org_compositions_dir(state: ServeState, org: str) -> Path:
    """*org*'s slice of the composition cache — org-scoped like `_org_uploads_dir`, and written in
    one place so the hit check and the compose path cannot drift apart (BE-0393)."""
    return _compositions_dir(state) / org_prefix("", org)


def _composed_cache_hit(
    state: ServeState, org: str, shas: dict[str, str], scenarios_name: str | None = None
) -> bool:
    """Whether *org* already holds this triple's composed tree locally (BE-0393).

    A single-YAML `scenarios` artifact's recorded name salts its composition id and a zip's does
    not, so both ids are looked for. Asked before an object store is required, so a replica that
    composed this triple once can rebind it with no store configured at all.
    """
    return any(
        (_org_compositions_dir(state, org) / _composition_id(shas, extra=salt)).exists()
        for salt in {"", scenarios_name or ""}
    )


def _legs_cached(state: ServeState, org: str, shas: dict[str, str]) -> bool:
    """Whether *org* holds every leg of this triple in its local artifact cache (BE-0393).

    The composed tree may be cached under a *salted* id — a single-YAML `scenarios` artifact's
    display name is part of the composition's identity — which a record written without that name
    cannot reconstruct. `_compose_and_bind` can still rebuild the tree from
    these legs with no object store (`_fetch_artifact` resolves this same cache), so holding them all
    is the second way a no-store deployment has something to restore from.
    """
    artifacts_dir = _artifacts_dir(state)
    return all(
        (local_artifact_dir(artifacts_dir, org, kind) / shas[kind]).exists()
        for kind in ARTIFACT_KINDS
        if kind in shas
    )


def _materialize_or_error(zip_path: Path, uploads_dir: Path, sha256: str) -> tuple[Any, int]:
    """`materialize_bundle`, wrapped in the `(payload, status)` convention `bind_git_config`/
    `bind_config` already use: `(dest, 200)` on success, or an "invalid bundle" 400."""
    try:
        return materialize_bundle(
            zip_path, uploads_dir, sha256, validate=validate_bundle_config
        ), 200
    except (OSError, ValueError, yaml.YAMLError) as e:
        return {"error": f"invalid bundle: {e}"}, 400


def _locate_config_or_heal(dest: Path) -> tuple[Any, int]:
    """`find_bundle_config(dest)`, wrapped the same way: `(config_path, 200)`, or a 500 — only
    reachable for a corrupted/tampered entry (`materialize_bundle` only ever returns a cache hit for
    a directory `validate_bundle_config` already approved). *dest* is left alone even here:
    `materialize_bundle` never deletes a directory once it exists, since another bind (this org, this
    replica or another) may already depend on it, and this rare branch is no exception — an operator
    inspects/clears the entry rather than a caller silently pulling it out from under a possible
    concurrent user (BE-0268)."""
    config_path = find_bundle_config(dest)
    if config_path is None:
        return {"error": "cached bundle is missing its config (try re-uploading)"}, 500
    return config_path, 200


def remember_org_config_source(state: ServeState, org: str, source: dict[str, Any]) -> None:
    """Record *source* as the configuration this org last bound (BE-0404 unit 1, BE-0393 unit 6).

    Called by every bind — the file browser, the Git picker, an uploaded bundle, and a composed
    triple; `Org.config_source` records what the column means and why it covers all four. Guarded
    like the other database reaches on this path: a flaky backend must leave the bind itself
    standing, since the binding in this process is complete either way.
    """
    repo = state.repository
    if repo is None:
        return
    try:
        repo.set_org_config_source(org, source)
    except Exception:  # noqa: BLE001  # a flaky database must leave the completed bind standing
        _logger.warning("failed to remember the org's config source", exc_info=True)


def _persist_bundle(
    state: ServeState, org: str, sha256: str, zip_path: Path
) -> tuple[Any, int] | None:
    """Write the bundle's zip under the key every replica and worker resolves (BE-0243), or say why
    not. A no-op without an object store, and for a zip the store already holds."""
    if state.object_store is None:
        return None
    key = _upload_store_key(state, org, sha256)
    try:
        if not state.object_store.exists(key):
            state.object_store.put_file(key, zip_path, content_type="application/zip")
    except Exception as e:  # noqa: BLE001  # SDK-specific errors vary by backend (S3 vs GCS), same broad catch
        # object_store.py's upload_tree already uses around a store write; exists() itself can
        # raise too (e.g. S3ObjectStore.exists re-raises a non-"not found" ClientError), so it
        # shares this try rather than crashing the request with an unhandled exception.
        return {"error": f"could not persist the uploaded bundle: {e}"}, 400
    return None


def store_bundle_artifact(
    state: ServeState,
    zip_path: Path,
    *,
    sha256: str,
    actor: str | None = None,
    machine_org: str | None = None,
    ci_job: dict[str, str] | None = None,
) -> tuple[Any, int]:
    """Store a project bundle for a later request to name by `bundleArtifact` (BE-0530).

    Validated and persisted exactly as `bind_upload_config` does, and then left unbound: no session
    slot, no fallback, and no remembered configuration changes, so a pipeline's upload never moves
    what a member runs. The org comes from `org_for`, because a machine identity has no user row.

    Returns:
        `{ok, kind, sha256, size}`, the shape every other artifact kind answers with.
    """
    size = zip_path.stat().st_size
    org = state.org_for(actor, machine_org)
    dest, status = _materialize_or_error(zip_path, _org_uploads_dir(state, org), sha256)
    if status != 200:
        return dest, status
    _config_path, status = _locate_config_or_heal(dest)
    if status != 200:
        return _config_path, status
    if persist_err := _persist_bundle(state, org, sha256, zip_path):
        return persist_err
    _record_audit(state, actor, org, "artifact:bundle", sha256, {"sha256": sha256}, ci_job=ci_job)
    return {"ok": True, "kind": "bundle", "sha256": sha256, "size": size}, 200


def bind_upload_config(
    state: ServeState,
    zip_path: Path,
    filename: str,
    *,
    sha256: str,
    actor: str | None = None,
    session: str | None = None,
) -> tuple[Any, int]:
    """Bind an uploaded zip bundle as the active config (BE-0073) — a third source in the "Open
    config" UI, alongside the file browser and the Git picker.

    The zip is a self-contained checkout — a ``bajutsu.config.yaml``, its scenario tree, and the
    built ``appPath`` binary it names — delivered over the wire. *sha256* is the digest the handler
    computed while streaming the upload to *zip_path* (so the file is read once, not again to hash).
    We extract it into a serve-owned, sha256-keyed cache (`materialize_bundle`), persist the raw zip
    to the object store when one is configured (BE-0243, so another replica can fetch it later), then
    bind it exactly like the Git source binds a checkout (`bind_git_config`): the asking session's
    binding points at the bundle's config with `cwd` at the bundle root, so the config's relative
    `appPath`/`scenarios`/`baselines` resolve against the extracted tree and the Replay / Record /
    Crawl tabs all run from it. Every target's path fields are confined to the bundle at bind
    (`Effective.rebased`), so an uploaded config can't point serve's scenario/build logic at host
    paths outside the tree (BE-0051). Returns `{config, targets, source}` like the other sources. A
    validation failure never lets a partial/invalid cache entry survive (`materialize_bundle`'s own
    cleanup). An object-store write failure leaves the local cache entry alone — it is valid,
    reusable content regardless of whether this store write succeeds, and by the time it fails a
    concurrent bind of the same `sha256` may already depend on it — and returns a 4xx without ever
    binding."""
    size = zip_path.stat().st_size
    org = state.org_of(actor)
    dest, status = _materialize_or_error(zip_path, _org_uploads_dir(state, org), sha256)
    if status != 200:
        return dest, status
    config_path, status = _locate_config_or_heal(dest)
    if status != 200:
        return config_path, status
    if persist_err := _persist_bundle(state, org, sha256, zip_path):
        return persist_err
    upload = Upload(
        dir=dest,
        config=config_path,
        filename=_safe_filename(filename),
        sha256=sha256,
        size=size,
        org=org,
        actor=actor,
    )
    state.bind_upload(upload, session)
    _record_audit(state, actor, org, "upload", upload.filename, {"sha256": sha256})
    source = {"kind": "upload", "filename": upload.filename, "sha256": sha256, "size": size}
    # The bind is the writer (BE-0404 unit 1): before this item the caller had to re-register the
    # returned record through the project registry this item deletes, so a record nobody persisted
    # would leave the recovery path with nothing to read.
    remember_org_config_source(state, org, source)
    return {
        "ok": True,
        "config": str(config_path),
        "targets": list_targets(config_path),
        "source": source,
    }, 200


def upload_scenarios(
    state: ServeState,
    zip_path: Path,
    *,
    target: str | None,
    actor: str | None = None,
    session: str | None = None,
) -> tuple[Any, int]:
    """Add a ``.zip`` of one or more scenario files to *target*'s scenario scope (BE-0340).

    Resolves the same ``ScenarioScope`` seam `save_scenario` resolves, so BE-0051's path
    confinement and BE-0015's org scoping apply unchanged; this adds a second way to *populate*
    that scope, not a new way to bind a config. Every entry is read and parsed with
    `load_scenario_file` before any is written — a zip where one entry fails to parse is rejected
    whole, writing nothing, so a batch that can't fully parse never leaves a partial overwrite
    behind (the same check-every-item-before-touching-any pattern `start_run_set` applies to a
    scenario fan-out). A write failure partway through the loop that follows — the scope's own
    store rejecting or erroring on a save — is not covered by that guarantee; each file is saved
    through `scope.save` independently, reporting whether it was newly added or overwrote an
    existing file of the same name — see `save_scenario`'s docstring for the one backend
    (`LocalTreeScenarioStorage`, a hosted Git/local-tree-sourced config) where that flag is not
    storage-accurate, since this loop's per-entry probe shares the same limitation."""
    target = target or None
    org = state.org_of(actor)
    if target is not None and _target_forbidden(state, org, target, session):
        return {"error": "forbidden"}, 403
    scope = state.for_org(org).scenarios.scope(target, session=session, org=org)
    if scope is None:
        return {"error": "path must be a *.yaml under the scenarios dir"}, 400
    try:
        entries = read_scenario_zip(zip_path)
    except BundleError as e:
        return {"error": str(e)}, 400
    for name, text in entries.items():
        if not valid_scenario_ref(name):
            return {"error": f"invalid scenario file name: {name!r}"}, 400
        try:
            load_scenario_file(text)
        except (ValueError, OSError, yaml.YAMLError) as e:
            return {"error": f"invalid scenario {name!r}: {e}"}, 400
    scenarios: list[dict[str, Any]] = []
    for name, text in entries.items():
        try:
            # See save_scenario's identical guard: an existing file that can't be decoded still
            # proves something is there to overwrite.
            overwritten = scope.read(name) is not None
        except (OSError, ValueError):
            overwritten = True
        saved = scope.save(name, text)
        if saved is None:
            return {"error": f"path must be a *.yaml under the scenarios dir: {name!r}"}, 400
        scenarios.append({"name": name, "overwritten": overwritten})
    _record_audit(state, actor, org, "scenarios.upload", target or "", {"names": list(entries)})
    return {"ok": True, "scenarios": scenarios}, 200


def bind_artifact(
    state: ServeState,
    kind: ArtifactKind,
    src_path: Path,
    *,
    sha256: str,
    actor: str | None = None,
    machine_org: str | None = None,
    ci_job: dict[str, str] | None = None,
) -> tuple[Any, int]:
    """Store one independently-uploaded artifact (BE-0268): persist it to the object store when one
    is configured (mirrors `bind_upload_config`'s own store write) and cache it locally
    (`materialize_artifact`). *sha256* is the digest the handler computed while streaming the upload
    to *src_path*, same as `bind_upload_config`.

    This does not bind anything as the active config — one artifact alone is not runnable; a bind
    takes a triple, composed lazily by `restore_uploaded_config` (BE-0268 widens the `upload`
    source locator from one bundle sha to `{"config", "scenarios", "binary"}` shas)."""
    size = src_path.stat().st_size
    org = state.org_for(actor, machine_org)
    if state.object_store is not None:
        key = artifact_store_key(state.object_store_prefix, org, kind, sha256)
        try:
            if not state.object_store.exists(key):
                state.object_store.put_file(key, src_path, content_type="application/octet-stream")
        except Exception as e:  # noqa: BLE001  # SDK-specific errors vary by backend (S3 vs GCS), same broad catch
            return {"error": f"could not persist the {kind} artifact: {e}"}, 400
    try:
        materialize_artifact(src_path, _artifacts_dir(state), org, kind, sha256)
    except OSError as e:
        return {"error": f"could not cache the {kind} artifact: {e}"}, 400
    _record_audit(state, actor, org, f"artifact:{kind}", sha256, {"sha256": sha256}, ci_job=ci_job)
    return {"ok": True, "kind": kind, "sha256": sha256, "size": size}, 200


def artifact_presence(state: ServeState, org: str, kind: ArtifactKind, sha256: str) -> bool | None:
    """Whether *org* holds the *kind*/*sha256* artifact: True, False when confirmed absent, or None
    when the object store could not answer.

    Three states rather than two because a caller that refuses on absence — the `run` override gate
    (BE-0431) — must not tell a caller its upload never happened when the store merely hiccupped.
    *sha256* must already be validated (`valid_sha256`).
    """
    if state.object_store is not None:
        try:
            return state.object_store.exists(
                artifact_store_key(state.object_store_prefix, org, kind, sha256)
            )
        except Exception:  # noqa: BLE001  # SDK-specific errors vary by backend (S3 vs GCS), same broad catch
            _logger.warning(
                "could not confirm %s artifact %s is stored", kind, sha256, exc_info=True
            )
            return None
    # No object store: consult the local content-addressed cache. Rather than join the untrusted
    # *sha256* onto a path and stat it (a filesystem read driven by client input), list the kind's
    # cache directory — whose path derives only from the allowlisted *kind* — and test *sha256* as a
    # plain string against the entry names. The sha never reaches a path expression, and a name with
    # a separator simply matches nothing.
    cache_dir = local_artifact_dir(_artifacts_dir(state), org, kind)
    try:
        return sha256 in {entry.name for entry in cache_dir.iterdir()}
    except FileNotFoundError:  # cache dir not created yet ⇒ nothing stored for this kind/org
        return False
    except OSError:
        _logger.warning("could not read the %s artifact cache", kind, exc_info=True)
        return None


def list_stored_binaries(
    state: ServeState,
    *,
    actor: str | None = None,
    machine_org: str | None = None,
) -> tuple[Any, int]:
    """The binaries this actor's org already stores, for the Run screen's picker (BE-0555).

    An editor may name a stored binary through the BE-0431 override but may not upload one, and
    nothing else tells the editor which digests exist, so this read is the editor's way to choose.
    Each entry is the content digest plus, where the cache can say, its size and last-write time.
    The list is capped so a long-lived org never answers an unbounded body, and ``truncated`` says
    when the cap cut it so the picker can say so too. The local cache lists
    newest first. An object store lists in digest order, since its keys carry no write time here.
    """
    org = state.org_for(actor, machine_org)
    entries: list[dict[str, Any]] = []
    if state.object_store is not None:
        try:
            prefix = artifact_store_key(state.object_store_prefix, org, "binary", "")
            for key in state.object_store.list_keys(prefix):
                sha = key[len(prefix) :]
                if valid_sha256(sha):
                    entries.append({"sha256": sha})
        except Exception:  # noqa: BLE001  # SDK-specific errors vary by backend (S3 vs GCS), same broad catch
            _logger.warning("could not list the stored binaries", exc_info=True)
            return {"error": "could not list the stored binaries"}, 503
        listed = sorted(entries, key=lambda e: e["sha256"])
        return {
            "binaries": listed[:_MAX_LISTED_BINARIES],
            "truncated": len(listed) > _MAX_LISTED_BINARIES,
        }, 200
    cache_dir = local_artifact_dir(_artifacts_dir(state), org, "binary")
    try:
        for entry in cache_dir.iterdir():
            if not valid_sha256(entry.name):
                continue
            st = entry.stat()
            entries.append({"sha256": entry.name, "size": st.st_size, "mtime": int(st.st_mtime)})
    except FileNotFoundError:  # nothing uploaded for this org yet
        return {"binaries": [], "truncated": False}, 200
    except OSError:
        _logger.warning("could not read the binary artifact cache", exc_info=True)
        return {"error": "could not list the stored binaries"}, 503
    entries.sort(key=lambda e: (-e["mtime"], e["sha256"]))
    return {
        "binaries": entries[:_MAX_LISTED_BINARIES],
        "truncated": len(entries) > _MAX_LISTED_BINARIES,
    }, 200


def store_artifact(
    state: ServeState,
    kind: StoredKind,
    src_path: Path,
    *,
    sha256: str,
    actor: str | None = None,
    machine_org: str | None = None,
    ci_job: dict[str, str] | None = None,
) -> tuple[Any, int]:
    """Store what `POST /api/artifacts/<kind>` received: a compose leg, or a bundle (BE-0530)."""
    if kind == "bundle":
        return store_bundle_artifact(
            state, src_path, sha256=sha256, actor=actor, machine_org=machine_org, ci_job=ci_job
        )
    return bind_artifact(
        state, kind, src_path, sha256=sha256, actor=actor, machine_org=machine_org, ci_job=ci_job
    )


def bundle_presence(state: ServeState, org: str, sha256: str) -> bool | None:
    """Whether *org* holds the bundle *sha256* (BE-0530), in `artifact_presence`'s three states.

    The object store answers when one is configured: a cache entry alone may outlive a store write
    that failed, and workers fetch the bundle from the store. The replica's extraction cache answers
    only without a store, and it is listed rather than joined with *sha256*, for the reason
    `artifact_presence` gives. *sha256* must already be validated (`valid_sha256`).
    """
    if state.object_store is not None:
        try:
            return state.object_store.exists(_upload_store_key(state, org, sha256))
        except Exception:  # noqa: BLE001  # SDK-specific errors vary by backend (S3 vs GCS), same broad catch
            _logger.warning("could not confirm bundle %s is stored", sha256, exc_info=True)
            return None
    try:
        return sha256 in {entry.name for entry in _org_uploads_dir(state, org).iterdir()}
    except FileNotFoundError:  # nothing extracted for this org yet
        return False
    except OSError:
        _logger.warning("could not read the bundle cache", exc_info=True)
        return None


def artifact_exists(
    state: ServeState,
    kind: str | None,
    sha256: str | None,
    *,
    actor: str | None = None,
    machine_org: str | None = None,
    ci_job: dict[str, str] | None = None,
) -> tuple[Any, int]:
    """Whether a *kind*/*sha256* artifact is already stored for this actor's org (BE-0268) — lets a
    client skip re-uploading bytes it already sent, whether or not an object store is configured.
    *kind*/*sha256* are raw query-string values (untrusted), validated the same way any other
    artifact sha is before it is ever turned into a path or object-store key."""
    if kind not in STORED_KINDS:
        return {"error": f"unknown artifact kind: {kind!r}"}, 400
    if not valid_sha256(sha256):
        return {"error": "sha256 must be a full lowercase hex digest"}, 400
    org = state.org_for(actor, machine_org)
    presence = (
        bundle_presence(state, org, sha256)
        if kind == "bundle"
        else artifact_presence(state, org, kind, sha256)
    )
    # Both "confirmed absent" and "could not confirm" answer False: a dedup caller reads either as
    # "upload it again", which is safe, so this endpoint keeps its two-state contract (BE-0431).
    exists = presence is True
    # A read, and the only org-resolving artifact route that recorded nothing. A pipeline's probe is
    # the first call in its sequence, so without this the audit trail for a CI run starts at the
    # upload and never shows the job that probed, found the build already stored, and skipped it
    # (BE-0414 unit 3).
    _record_audit(
        state,
        actor,
        org,
        f"artifact:{kind}:exists",
        str(sha256),
        {"exists": exists},
        ci_job=ci_job,
    )
    return {"exists": exists}, 200


def _artifact_display_names(
    shas: dict[str, str],
    *,
    filename: Any,
    scenarios_filename: str | None,
) -> dict[str, str]:
    """Per-leg display names for a composed bind's UI seed (`GET /api/compose/current`).

    Provenance only — `materialize_composition` never reads these. Config uses the request's
    `filename` (falling back to `bajutsu.config.yaml`); a single-YAML scenarios leg keeps the
    dropped `scenariosName` (needed to replay the cache-key salt); a zip scenarios leg and a binary
    leg get stable defaults when the request carries no display name."""
    names: dict[str, str] = {}
    if "config" in shas:
        raw = filename if isinstance(filename, str) else ""
        names["config"] = _safe_filename(raw, default="bajutsu.config.yaml")
    if "scenarios" in shas:
        if scenarios_filename:
            names["scenarios"] = _safe_filename(scenarios_filename, default="scenario.yaml")
        else:
            names["scenarios"] = "scenarios.zip"
    if "binary" in shas:
        names["binary"] = "binary"
    return names


def _composition_id(shas: dict[str, str], extra: str = "") -> str:
    """A deterministic cache key for a `(config, scenarios, binary)` triple, so composing the same
    combination twice is a cache hit (`materialize_composition`). Built from a fixed kind order
    (not `shas`' iteration order, which is whatever the untrusted source dict happened to use) so
    the same triple always yields the same id; an omitted leg joins as an empty segment, which can't
    collide with a present leg (every real sha256 is exactly 64 hex characters, never empty).

    *extra* salts the key with a single-file `scenarios` artifact's display name: the same bytes
    dropped under two names must compose to two distinct trees (each carrying that name), so the name
    is part of the identity, not just the content shas. It is empty for a zip `scenarios` artifact
    (whose names live inside the zip) and for a record that carries no name — leaving
    the key unchanged from the shas-only form."""
    parts = [shas.get(kind, "") for kind in ("config", "scenarios", "binary")]
    if extra:
        parts.append(extra)
    return hashlib.sha256(":".join(parts).encode("utf-8")).hexdigest()


def _fetch_artifact(
    state: ServeState, org: str, kind: ArtifactKind, sha256: str
) -> tuple[Path, int] | tuple[dict[str, Any], int]:
    """Resolve *kind*'s *sha256* artifact to a local path for composition: a cache hit reuses it
    as-is, a miss fetches it from the object store. The composed-triple sibling of
    `restore_uploaded_config`'s own fetch-or-cache shape, generalized to a single artifact file
    instead of a whole bundle tree. With no object store configured a local-cache miss means the
    artifact was never uploaded on this replica — a clean 404, not a crash — so the compose-picker
    path (`bind_composition`) works from the just-uploaded local cache on a plain `make serve`."""
    dest = local_artifact_dir(_artifacts_dir(state), org, kind) / sha256
    if dest.exists():
        return dest, 200
    store = state.object_store
    if store is None:
        return {"error": f"{kind} artifact {sha256!r} is not available"}, 404
    try:
        data = store.get_bytes(artifact_store_key(state.object_store_prefix, org, kind, sha256))
    except Exception as e:  # noqa: BLE001  # a transient store error must not read as "artifact absent"
        return {"error": f"could not fetch the {kind} artifact: {e}"}, 400
    if data is None:
        return {"error": f"{kind} artifact {sha256!r} is not available"}, 404
    fd, tmp_name = tempfile.mkstemp(prefix=f"{kind}-")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        dest = materialize_artifact(tmp, _artifacts_dir(state), org, kind, sha256)
    except OSError as e:  # disk full, permission error, etc. — a clean 400 like the sibling paths
        # (`bind_artifact`, `_materialize_or_error`) give the same failure mode, not an unhandled 500.
        return {"error": f"could not cache the {kind} artifact: {e}"}, 400
    finally:
        tmp.unlink(missing_ok=True)
    return dest, 200


def _collect_optional_shas(
    artifacts: dict[str, Any], shas: dict[str, str]
) -> tuple[Any, int] | None:
    """Validate the optional `scenarios`/`binary` legs and add each present one to *shas* (which
    already holds the required `config` leg). Every leg is untrusted (a client-shaped stored record
    or compose request), so a present sha must be a full lowercase hex digest (`valid_sha256`) before
    it is ever turned into a path or object-store key — the same guard the `config` leg gets in each
    caller. Returns an `(error, 400)` tuple on an invalid present leg, else `None`. An absent or
    empty leg is simply skipped (a config may need neither)."""
    for kind in _COMPOSED_KINDS:
        sha = artifacts.get(kind)
        if sha is None or sha == "":
            continue
        if not valid_sha256(sha):
            return {"error": f"invalid {kind} artifact sha"}, 400
        shas[kind] = sha
    return None


def _compose_and_bind(
    state: ServeState,
    shas: dict[str, str],
    *,
    filename: Any,
    size: int,
    org: str,
    actor: str | None,
    session: str | None = None,
    scenarios_filename: str | None = None,
) -> tuple[Upload, int] | tuple[dict[str, Any], int]:
    """Resolve a validated triple's legs, materialize the composition, and bind it as the active
    config — the shared core of `_restore_composed_config` (reactivating a stored record) and
    `bind_composition` (the compose picker). Returns `(upload, 200)` on success — the bound `Upload`,
    so a caller can read back its display-safe `filename` for an audit line / response without
    re-sanitizing — or an `(error, status)` pair. *filename* is the raw, untrusted provenance name
    (a client-shaped record or request); it is run through `_safe_filename` here for `Upload.filename`
    and again, independently, inside `_artifact_display_names` for the `config` entry of
    `artifact_names`. *scenarios_filename* names a single-file `scenarios` artifact so it lands under
    a meaningful `*.yaml` name and salts the cache key — but **only when that artifact is actually a
    single YAML**, not a zip: `materialize_composition` ignores the name for a zip (it content-sniffs with
    `zipfile.is_zipfile`), so salting a zip would fragment the cache into byte-identical trees. This
    invariant is enforced here, at the API boundary, not just in the UI's `.zip`-suffix gate — any
    `/api/compose` client gets it. The reactivation path passes the record's name, when it has one. A
    composed bind records its provenance as `compositionId` + one `<kind>Sha` per supplied artifact
    (`Upload.artifact_shas`), never a single top-level `sha256`."""
    paths: dict[str, Path] = {}
    salt = ""
    scenarios_sha = shas.get("scenarios")
    compositions_dir = _org_compositions_dir(state, org)
    if (
        scenarios_filename
        and (compositions_dir / _composition_id(shas, extra=scenarios_filename)).exists()
    ):
        # Already composed under the salted id, which settles the verdict with no leg to resolve.
        salt = scenarios_filename
    elif scenarios_filename and scenarios_sha is not None:
        # The cache key must reflect whether this scenarios artifact is a single YAML (name salts the
        # key) or a zip (name ignored ⇒ no salt), and that verdict is by *content*, so the scenarios
        # leg is resolved up front — before the composition-cache lookup, which the salt feeds. It's
        # one small artifact, and the resolved path is reused below (config/binary still skip their
        # fetch on a cache hit). Only reached when a name was supplied: by the compose picker, or by
        # a reactivation whose record carries one and whose salted tree is not here.
        fetched, status = _fetch_artifact(state, org, "scenarios", scenarios_sha)
        if status != 200:
            assert isinstance(fetched, dict)  # a non-200 is always the error payload
            return fetched, status
        assert isinstance(fetched, Path)  # `status == 200` only ever pairs with a resolved path
        paths["scenarios"] = fetched
        if not zipfile.is_zipfile(fetched):
            salt = scenarios_filename
    composition_id = _composition_id(shas, extra=salt)
    if not (compositions_dir / composition_id).exists():
        # Only resolve each remaining leg (local cache hit or object-store fetch) when this exact
        # triple hasn't been composed on this replica before — `materialize_composition` itself
        # no-ops on a cache hit without ever reading these paths, so a replica that's already
        # composed this triple (the common case on reactivation) skips every per-artifact fetch.
        for kind in ARTIFACT_KINDS:
            sha = shas.get(kind)
            if sha is None or kind in paths:  # `scenarios` may already be resolved above
                continue
            fetched, status = _fetch_artifact(state, org, kind, sha)
            if status != 200:
                assert isinstance(fetched, dict)  # a non-200 is always the error payload
                return fetched, status
            assert isinstance(fetched, Path)  # `status == 200` only ever pairs with a resolved path
            paths[kind] = fetched

    try:
        dest = materialize_composition(
            paths.get("config", Path()),
            paths.get("scenarios"),
            paths.get("binary"),
            compositions_dir=compositions_dir,
            composition_id=composition_id,
            scenarios_filename=scenarios_filename,
        )
    except (OSError, ValueError, yaml.YAMLError) as e:
        return {"error": f"invalid composition: {e}"}, 400
    upload = Upload(
        dir=dest,
        config=dest / "bajutsu.config.yaml",
        filename=_safe_filename(filename if isinstance(filename, str) else ""),
        sha256=composition_id,
        size=size,
        org=org,
        actor=actor,
        artifact_shas=shas,
        artifact_names=_artifact_display_names(
            shas, filename=filename, scenarios_filename=scenarios_filename
        ),
        # The name the composition was actually built with, so a worker rebuilding this tree lands
        # its single-YAML `scenarios` leg at the same path (`Upload.scenarios_name`). None for a
        # zip leg, which ignores the name, so no record carries one its composition id does not.
        scenarios_name=salt or None,
    )
    state.bind_upload(upload, session)
    return upload, 200


def _recorded_scenarios_name(source: dict[str, Any]) -> str | None:
    """The `scenariosName` a record carries, or None when it carries none it can use."""
    name = source.get("scenariosName")
    return name if isinstance(name, str) else None


def _restore_composed_config(
    state: ServeState,
    source: dict[str, Any],
    artifacts: dict[str, Any],
    *,
    org: str,
    actor: str | None = None,
    session: str | None = None,
) -> tuple[Any, int] | None:
    """Fetch-and-compose fallback for restoring a triple-bound `upload`-kind source (BE-0268) —
    the composed-triple sibling of `restore_uploaded_config`'s legacy single-sha path.

    Returns ``None`` when there is nothing to restore from — the `config` leg (the triple's only
    always-required artifact) is missing or not a valid sha, or this replica holds neither the
    composed tree nor all of its legs and has no object store to fetch them from — so the caller
    falls back to the existing `409`. Both local caches are resolved before an object store is
    required (BE-0393): they survive a restart, so a replica that already composed this triple
    rebinds it without a fetch. Every leg in *artifacts* is untrusted (the org's
    stored record, whose locator a client shaped at bind), so each present sha is validated with
    `valid_sha256` before it is ever turned into a path or object-store key, the same reasoning
    `restore_uploaded_config`'s legacy path already applies to its own single `sha256`."""
    config_sha = artifacts.get("config")
    if not valid_sha256(config_sha):
        return None
    shas: dict[str, str] = {"config": config_sha}
    err = _collect_optional_shas(artifacts, shas)
    if err is not None:
        return err
    if (
        state.object_store is None
        and not _composed_cache_hit(state, org, shas, _recorded_scenarios_name(source))
        and not _legs_cached(state, org, shas)
    ):
        return None
    raw_size = source.get("size")
    result, status = _compose_and_bind(
        state,
        shas,
        filename=source.get("filename"),
        size=raw_size if isinstance(raw_size, int) else 0,
        org=org,
        actor=actor,
        session=session,
        scenarios_filename=_recorded_scenarios_name(source),
    )
    if status != 200:
        return result, status
    assert isinstance(result, Upload)  # `status == 200` only ever pairs with a bound Upload
    return {"ok": True, "config": str(result.config)}, 200


def bind_composition(
    state: ServeState,
    artifacts: dict[str, Any],
    *,
    actor: str | None = None,
    session: str | None = None,
) -> tuple[Any, int]:
    """Compose a `(config, scenarios, binary)` artifact triple and bind it as the active config
    (BE-0268) — the compose-picker sibling of `bind_upload_config`, driven by `POST /api/compose`.

    The picker assembles a triple from artifacts already uploaded through `POST /api/artifacts/*`
    (pick config vX, scenarios vY, binary vZ) and runs it, so a new combination is a fresh *triple*
    over stored artifacts, never a fresh upload — the combination matrix. *artifacts* is the request
    body: a `config` sha256 (required, the triple's only always-required leg) plus optional
    `scenarios`/`binary` shas, a display `filename`, and a `scenariosName` (the dropped scenarios
    file's name, used only when that artifact is a single YAML file so it lands under a meaningful
    `*.yaml` name), each untrusted and validated before use. On success the composition materializes
    into a serve-owned tree and binds exactly like an uploaded bundle, so the Replay / Record / Crawl
    tabs run from it; returns `{config, targets, source, missing}`: `bind_upload_config`'s shape plus the legs the config
    names that no supplied artifact fills (BE-0552). A config alone binds; a run against a missing
    leg is refused at dispatch, never run against a half-built tree."""
    if not isinstance(artifacts, dict):
        return {"error": "artifacts must be an object"}, 400
    config_sha = artifacts.get("config")
    if not valid_sha256(config_sha):
        return {"error": "a config artifact sha256 is required"}, 400
    shas: dict[str, str] = {"config": config_sha}
    err = _collect_optional_shas(artifacts, shas)
    if err is not None:
        return err
    raw_scenarios_name = artifacts.get("scenariosName")
    scenarios_name = raw_scenarios_name if isinstance(raw_scenarios_name, str) else None
    org = state.org_of(actor)
    result, status = _compose_and_bind(
        state,
        shas,
        filename=artifacts.get("filename"),
        size=0,
        org=org,
        actor=actor,
        session=session,
        scenarios_filename=scenarios_name,
    )
    if status != 200:
        return result, status
    assert isinstance(result, Upload)  # `status == 200` only ever pairs with a bound Upload
    _record_audit(state, actor, org, "compose", result.filename, {"artifacts": shas})
    source = {"kind": "upload", "artifacts": shas, "filename": result.filename}
    # The name a single-YAML `scenarios` artifact landed under, so a restore rebuilds the same tree.
    named = {"scenariosName": result.scenarios_name} if result.scenarios_name else {}
    remember_org_config_source(state, org, {**source, **named})
    return {
        "ok": True,
        "config": str(result.config),
        "targets": list_targets(result.config),
        "source": source,
        "missing": missing_legs(result.config, shas),
    }, 200


def compose_current(
    state: ServeState, *, actor: str | None = None, session: str | None = None
) -> tuple[Any, int]:
    """The active composed bind's per-leg shas and display names, for the compose picker's resume
    seed (`GET /api/compose/current`).

    Returns `{"artifacts": {}, "missing": []}` with HTTP 200 when nothing composed is bound (no config, a Git/fs
    bind, a legacy zip bind, or another org's bind) so the UI treats "nothing to inherit" as an
    empty seed — never a 404. Does not materialize or rebind; it only reports what the asking
    session's binding
    already holds. The POST body of `/api/compose` stays a pure function of its request — this GET
    never fills omitted legs on the server."""
    upload = state.binding_for(session, state.org_of(actor)).upload
    if upload is None or upload.artifact_shas is None:
        return {"artifacts": {}, "missing": []}, 200
    if upload.org != state.org_of(actor):
        return {"artifacts": {}, "missing": []}, 200
    names = upload.artifact_names or {}
    artifacts = {
        kind: {"sha256": sha, "filename": names.get(kind) or kind}
        for kind, sha in upload.artifact_shas.items()
    }
    return {
        "artifacts": artifacts,
        "missing": missing_legs(upload.config, upload.artifact_shas),
    }, 200


def restore_org_config(
    state: ServeState, *, org: str, actor: str | None = None, session: str | None = None
) -> tuple[Any, int]:
    """Rebind the last bundle *org* uploaded, from the record on its row (BE-0404 unit 1).

    The reason the org row holds a config-source record at all: a hosted replica that never received
    the upload recovers it from the object store by the digests the record names.

    Restores an `upload` record only. Since BE-0393 unit 6 every bind writes the record, so a later
    `git` or `file` bind supersedes the bundle and this answers 404 — the bundle's bytes are still in
    the object store, but what the org *last bound* is no longer them. That is the honest reading of
    a one-record memory: this endpoint exists to recover bytes a replica may not hold, and a `git` or
    `file` source needs no such recovery, being rebindable through `POST /api/config` directly. The
    automatic per-session restore replays whichever kind the record names (`restore_org_binding`).

    Restores into the asking session's own binding, like every other bind (BE-0393 unit 2). Before
    that unit every bind replaced one process-global binding, so a restore that clobbered it was
    self-healing — the next bind overwrote it. Now that normal binds land in session slots, a
    restore that replaced the deployment's fallback would persist there until a restart, leaving
    every other org's sessionless requests resolving against this org's bundle. A caller with no
    session still replaces the fallback, which is what a replica warming itself up means.
    """
    repo = state.repository
    if repo is None:
        return {"error": "this deployment keeps no config memory"}, 400
    record = repo.get_org(org)
    source = record.config_source if record is not None else None
    if not isinstance(source, dict) or source.get("kind") != "upload":
        return {"error": "this org has no remembered uploaded config to restore"}, 404
    restored = restore_uploaded_config(state, source, org=org, actor=actor, session=session)
    if restored is None:
        return {"error": "the remembered bundle is no longer resolvable; re-upload it"}, 409
    return restored


def restore_uploaded_config(
    state: ServeState,
    source: dict[str, Any],
    *,
    org: str,
    actor: str | None = None,
    session: str | None = None,
) -> tuple[Any, int] | None:
    """Fetch-and-extract an `upload`-kind config source back into a live binding (BE-0243).

    Returns ``None`` when there is nothing to restore from — *source* carries no usable `sha256`, or
    its bundle is neither in this replica's extraction cache nor fetchable (no object store
    configured) — so the caller falls back to its own "re-upload it" error. The cache is resolved
    first (BE-0393): the extracted tree is keyed by content hash and survives a restart, so a replica
    that still holds it rebinds without a fetch. *source*
    reached the org row from a client-shaped bind, so its
    `sha256` is untrusted: it must be a full lowercase hex digest (`valid_sha256`) before it is ever
    turned into a path (`uploads_dir / sha256`) or object-store key, the same way the Git source
    validates a resolved commit SHA before doing the same (`bajutsu/common/config_source/_functions.py`) — an
    unvalidated value could otherwise walk `materialize_bundle` outside the cache root (a `../`) or
    step into a different, already-extracted cache entry — which is why the check stays ahead of the
    cache lookup BE-0393 unit 5 moved in front of the object store. Otherwise resolves the org-scoped
    sha256-keyed local cache (`materialize_bundle`, reused as-is on a hit — the same replica already
    validated this exact content), fetching the raw zip from the object store on a miss. A validation
    failure on a *fetched* bundle is a real error (the bytes existed but were corrupt), not a
    ``None`` fallback.

    A `source["artifacts"]` dict (BE-0268's composed-triple locator, `{"config", "scenarios",
    "binary"}` shas) branches to `_restore_composed_config` instead — the legacy single-`sha256`
    path below never runs for it, and vice versa; the two locator shapes are mutually exclusive."""
    artifacts = source.get("artifacts")
    if isinstance(artifacts, dict):
        return _restore_composed_config(
            state, source, artifacts, org=org, actor=actor, session=session
        )
    sha256 = source.get("sha256")
    if not valid_sha256(sha256):
        return None
    resolved = resolve_stored_bundle(state, org, sha256, fetch_error_status=400)
    if resolved is None:
        return None
    config_path, status = resolved
    if status != 200:
        return config_path, status
    dest = _org_uploads_dir(state, org) / sha256
    filename = source.get("filename")
    size = source.get("size")
    upload = Upload(
        dir=dest,
        config=config_path,
        filename=_safe_filename(filename if isinstance(filename, str) else ""),
        sha256=sha256,
        size=size if isinstance(size, int) else 0,
        org=org,
        actor=actor,
    )
    state.bind_upload(upload, session)
    return {"ok": True, "config": str(config_path)}, 200


def named_bundle(
    state: ServeState, org: str, sha256: str
) -> tuple[Upload | None, tuple[Any, int] | None]:
    """The stored bundle a request names by `bundleArtifact`, extracted and unbound (BE-0530).

    A confirmed miss is a 400 and a store that could not answer is a retryable 503, the split
    `artifact_presence` gives the per-job overrides. *sha256* must already be validated.
    """
    present = bundle_presence(state, org, sha256)
    if present is None:
        return None, (
            {"error": f"could not confirm bundleArtifact {sha256} is stored; try again shortly"},
            503,
        )
    resolved = (
        resolve_stored_bundle(state, org, sha256, fetch_error_status=503) if present else None
    )
    if resolved is None:
        return None, ({"error": f"bundleArtifact {sha256} is not stored for this org"}, 400)
    config_path, status = resolved
    if status != 200:
        return None, (config_path, status)
    return Upload(
        dir=_org_uploads_dir(state, org) / sha256,
        config=config_path,
        filename="",
        sha256=sha256,
        size=0,
        org=org,
        request_named=True,
    ), None


def resolve_stored_bundle(
    state: ServeState, org: str, sha256: str, *, fetch_error_status: int
) -> tuple[Any, int] | None:
    """The config of *org*'s stored bundle *sha256*, extracted on this replica if it was not yet.

    `(config_path, 200)` on success, None when neither the extraction cache nor the object store
    holds it, or `(error, status)` otherwise. A store error answers *fetch_error_status*: never
    folded into None, which would misreport a real infra failure as "nothing to restore from".
    *sha256* must already be validated (`valid_sha256`), since it becomes a path and a key.
    """
    uploads_dir = _org_uploads_dir(state, org)
    dest = uploads_dir / sha256
    if not dest.exists():
        store = state.object_store
        if store is None:
            return None
        try:
            data = store.get_bytes(_upload_store_key(state, org, sha256))
        except Exception as e:  # noqa: BLE001  # SDK-specific errors vary by backend (S3 vs GCS), same broad catch
            return {"error": f"could not fetch the uploaded bundle: {e}"}, fetch_error_status
        if data is None:
            return None
        fd, tmp_name = tempfile.mkstemp(suffix=".zip")
        tmp_zip = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            dest, status = _materialize_or_error(tmp_zip, uploads_dir, sha256)
        finally:
            tmp_zip.unlink(missing_ok=True)
        if status != 200:
            return dest, status
    return _locate_config_or_heal(dest)
