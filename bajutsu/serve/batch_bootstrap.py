"""Fill the batch-provider registry with the real AWS-backed concrete from the environment (BE-0336).

A cloud-batch job resolves its provider by kind (`batch_provider.resolve`), but the registry only
holds a concrete once something registers one. This module is that step. A worker whose `worker.yaml`
names a device cloud as its `environment` runs it at startup (BE-0448), and it registers the real
`DeviceFarmBatchProvider` — its boto3 client and presigned-URL transfer wired to live AWS — when, and
only when, the environment names a Device Farm project. The server never calls it, so the process
that faces users holds no AWS role. With no project named, `devicefarm` stays unregistered, so a
mis-dispatched cloud-batch job fails loud at `resolve()` rather than silently vanishing (fail-closed).

boto3 and urllib are reached only inside the factories below, so importing this module stays
SDK-free — the import guard that keeps the base install lean (test_import_guard.py).
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast

from bajutsu.common.cloud.devicefarm import DeviceFarmClient, DeviceFarmError, HttpTransfer
from bajutsu.serve import batch_provider
from bajutsu.serve.batch_provider import BatchLifecycleHook

# Device Farm's control plane lives only in us-west-2; `DEVICEFARM_REGION` overrides it for a rare
# account pinned elsewhere. `DEVICEFARM_PROJECT_ARN` is the switch: its presence is what turns
# cloud-batch dispatch on for this serve process (AWS credentials come from boto3's own chain).
_PROJECT_ARN_ENV = "DEVICEFARM_PROJECT_ARN"
_REGION_ENV = "DEVICEFARM_REGION"
_HOOKS_ENV = "BAJUTSU_BATCH_HOOKS"
_DEFAULT_REGION = "us-west-2"


def _make_devicefarm_client(region: str) -> DeviceFarmClient:
    """Build the real boto3 ``devicefarm`` client (lazy import — the ``aws`` extra is optional)."""
    try:
        import boto3
    except ImportError as exc:  # pragma: no cover - exercised only without the extra installed
        raise DeviceFarmError(
            "cloud-batch dispatch needs boto3 — install it with `uv sync --extra aws`"
        ) from exc
    # boto3's dynamically built client is untyped, so present it as the DeviceFarmClient slice used.
    return cast("DeviceFarmClient", boto3.client("devicefarm", region_name=region))


def bajutsu_source_root() -> Path | None:
    """The Bajutsu source tree's root — the directory holding `pyproject.toml`, `tests/`, and the
    `bajutsu/` package — when Bajutsu runs from a checkout, else None.

    The cloud-batch (Device Farm) package is composed from this tree, not from the config's own
    directory: Device Farm's APPIUM_PYTHON_TEST_PACKAGE validation needs `tests/` at the package root
    and its test spec `pip install`s that root, both of which the config directory lacks. Returns
    None from an installed (non-checkout) Bajutsu — the tree carries no `pyproject.toml` there — so
    registration refuses rather than packaging a source-less directory.
    """
    root = Path(__file__).resolve().parent.parent.parent
    if (
        (root / "pyproject.toml").is_file()
        and (root / "tests").is_dir()
        and (root / "bajutsu").is_dir()
    ):
        return root
    return None


def _load_hooks(env: Mapping[str, str]) -> list[BatchLifecycleHook]:
    """Load BatchLifecycleHook instances from BAJUTSU_BATCH_HOOKS (BE-0435).

    Parses a comma-separated list of ``module:factory`` paths, imports each module, calls the
    named factory (no arguments), and returns the results in order. Hooks are wired at process
    start only — this function must never be called from a request path.

    Raises:
        ValueError: If any entry does not follow the ``module:factory`` format.
    """
    hooks_spec = env.get(_HOOKS_ENV, "").strip()
    if not hooks_spec:
        return []
    hooks: list[BatchLifecycleHook] = []
    for raw in hooks_spec.split(","):
        entry = raw.strip()
        if not entry:
            continue
        module_path, sep, factory_name = entry.rpartition(":")
        if not sep or not module_path or not factory_name:
            raise ValueError(f"BAJUTSU_BATCH_HOOKS entry {entry!r} must be 'module:factory'")
        module = importlib.import_module(module_path)
        factory = getattr(module, factory_name)
        hooks.append(factory())
    return hooks


def register_batch_providers(
    env: Mapping[str, str] | None = None,
    *,
    source_root: Path | None = None,
    client_factory: Callable[[str], DeviceFarmClient] | None = None,
) -> list[str]:
    """Register concrete batch providers named by the environment; return the kinds registered.

    Device Farm registers only when `DEVICEFARM_PROJECT_ARN` is set, so a process without AWS
    configured leaves the registry empty and a cloud-batch job dispatched by mistake fails loud at
    `resolve()`.

    Args:
        env: The environment to read (defaults to ``os.environ``); injected in tests.
        source_root: The Bajutsu source tree each job's package is composed from; the checkout this
            module runs from (`bajutsu_source_root`) when None.
        client_factory: Builds the Device Farm client for a region; the boto3 one when None.

    Returns:
        The provider kinds registered, in registration order — empty when none is configured.

    Raises:
        DeviceFarmError: A Device Farm project is named, but Bajutsu does not run from a source
            checkout, so no package could be composed; or the client cannot be built.
    """
    resolved = os.environ if env is None else env
    project_arn = resolved.get(_PROJECT_ARN_ENV)
    if not project_arn:
        return []
    root = source_root or bajutsu_source_root()
    if root is None:
        # An installed Bajutsu has no pyproject.toml or tests/ to ship, so every job would fail
        # Device Farm's package validation; refusing here says so once, before any job is leased.
        raise DeviceFarmError(
            "Device Farm dispatch needs Bajutsu run from a source checkout (pyproject.toml, tests/, "
            "and bajutsu/); an installed Bajutsu cannot compose the test package"
        )
    region = resolved.get(_REGION_ENV) or _DEFAULT_REGION
    hooks = _load_hooks(resolved)
    provider = batch_provider.DeviceFarmBatchProvider(
        client=(client_factory or _make_devicefarm_client)(region),
        transfer=HttpTransfer(),
        project_arn=project_arn,
        hooks=hooks,
        source_root=root,
    )
    batch_provider.register("devicefarm", provider)
    return ["devicefarm"]
