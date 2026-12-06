"""Which build of which code a run exercised, read once per run for the provenance stamp (BE-0506).

Pure metadata: a value that cannot be read is recorded as a gap and never changes a verdict or
stops the run. A group the target never configured is omitted instead, so "not configured" and
"tried and could not read" stay distinguishable.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from bajutsu.common.config.accessors import xcuitest_targets_real_device
from bajutsu.common.config.effective import (
    AndroidConfig,
    Effective,
    IosConfig,
    WebConfig,
    WebVersionSource,
)
from bajutsu.common.run_identity.app_version import android_version, ios_version
from bajutsu.common.run_identity.binary import hash_binary
from bajutsu.common.run_identity.gap import Gap, with_gaps
from bajutsu.common.run_identity.git import source_identity, tool_source
from bajutsu.common.run_identity.web_version import (
    VersionRead,
    read_hook_version,
    read_url_version,
)
from bajutsu.common.scenario.models.hook_command import SCOPE_SEP

if TYPE_CHECKING:
    # Runtime import would close a cycle: the report manifest imports this module.
    from bajutsu.common.runner.hook_commands import HookOutputs


@dataclass(frozen=True)
class RunIdentity:
    """The stamp's `targets` mapping and `toolSource`, shared by every stamp of one run."""

    targets: Mapping[str, Mapping[str, object]] = field(default_factory=dict)
    tool_source: Mapping[str, object] | None = None


def app_identity(path: Path, config: IosConfig | AndroidConfig) -> dict[str, object]:
    """The `app` group for the binary at *path*: its hash, and the version it declares."""
    hashed = hash_binary(path)
    if isinstance(hashed, Gap):
        # Nothing to read a version from either, for the same reason.
        keys = ("hash", "hashKind", "version", "buildNumber")
        return with_gaps(dict.fromkeys(keys, hashed))
    digest, kind = hashed
    read = ios_version if isinstance(config, IosConfig) else android_version
    version, build_number = read(path)
    return with_gaps(
        {"hash": digest, "hashKind": kind, "version": version, "buildNumber": build_number}
    )


def _installed_elsewhere(eff: Effective) -> bool:
    """Whether the run launches an install it did not make from `subject.path`.

    A non-local device provider hands the device over with the app on it, and a real iOS device's
    build is installed out of band. The file at `subject.path` is then not known to be what ran.
    """
    if xcuitest_targets_real_device(eff):
        return True
    return eff.device_provider is not None and eff.device_provider.kind != "local"


def _hook_values(
    source: WebVersionSource, target: str, outputs: HookOutputs | None
) -> dict[str, str]:
    """The keys the named `beforeRun` entry wrote, under either name a run stores it by.

    An entry a `hooks` component brought is stored under its target's scope (BE-0512), so the
    scoped name is tried first.
    """
    if outputs is None or source.hook is None:
        return {}
    scoped = f"{target}{SCOPE_SEP}{source.hook}"
    # Membership, not truthiness: an entry that wrote nothing is stored as {} and must not fall
    # through to another target's entry of the same name.
    return outputs.values.get(scoped if scoped in outputs.values else source.hook, {})


def web_identity(
    source: WebVersionSource, target: str, outputs: HookOutputs | None
) -> dict[str, object]:
    """A web target's `app.version`, and `appSource.commit` when the config names one (BE-0532)."""
    read: VersionRead = (
        read_url_version(source)
        if source.source == "url"
        else read_hook_version(source, _hook_values(source, target, outputs))
    )
    version, commit = read
    out: dict[str, object] = {"app": with_gaps({"version": version})}
    if commit is not None:
        out["appSource"] = with_gaps({"commit": commit})
    return out


def target_identity(
    eff: Effective, *, trusted: bool, name: str = "", outputs: HookOutputs | None = None
) -> dict[str, object]:
    """One target's `app` and `appSource`; empty for a target with nothing configured to read."""
    config = eff.platform_config
    if isinstance(config, WebConfig):
        if config.version_source is None:
            return {}
        return web_identity(config.version_source, name, outputs)
    if not isinstance(config, IosConfig | AndroidConfig):
        return {}
    out: dict[str, object] = {}
    if config.app_path and not _installed_elsewhere(eff):
        out["app"] = app_identity(Path(config.app_path), config)
    if config.source_root:
        out["appSource"] = source_identity(Path(config.source_root), trusted=trusted)
    return out


def read_run_identity(
    target_effs: Mapping[str, Effective],
    *,
    trusted: bool,
    outputs: HookOutputs | None = None,
) -> RunIdentity:
    """Read every target's identity and Bajutsu's own.

    Call it after the run's builds and before its first lease, so the hash covers what the run
    launches and a rebuild mid-run cannot give two scenarios different values. *trusted* is
    `source_identity`'s own. *outputs* is what `beforeRun` wrote, which a web target's `from: hook`
    version reads.
    """
    return RunIdentity(
        targets={
            name: target_identity(eff, trusted=trusted, name=name, outputs=outputs)
            for name, eff in sorted(target_effs.items())
        },
        tool_source=tool_source(),
    )
