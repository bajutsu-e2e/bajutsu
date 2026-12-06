#!/usr/bin/env python3
"""AWS Device Farm batch submitter CLI (BE-0235; iOS support BE-0238).

A thin command-line wrapper over the submitter core in `bajutsu.common.cloud.devicefarm` (moved there by
BE-0336 so the core is coverage-measured and reusable by serve's fan-out). This file keeps only the
argparse glue and the two real-IO adapters that fill the core's `DeviceFarmClient` / `Transfer`
seams — the real boto3 client and the presigned-URL transfer — which do live network/AWS I/O and so
are exercised end to end rather than unit-tested against the in-memory fake. Everything the fake
covers (spec rendering, packaging, verdict, the upload/poll/collect state machine) is in the core.

The verdict still comes from **Bajutsu's own manifest**, never from Device Farm's run
classification, and the whole flow stays outside the deterministic `run`/CI verdict path.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from bajutsu.common.cloud.devicefarm import (
    APP_UPLOAD_TYPE,
    REQUIREMENTS_TXT,
    DeviceFarmClient,
    DeviceFarmError,
    DevicePoolReader,
    HttpTransfer,
    IosKind,
    build_package,
    check_pool_kind,
    render_test_spec,
    submit_and_collect,
)
from bajutsu.common.config import load_config_file, resolve


def _devicefarm_client() -> DeviceFarmClient:
    """Build the real boto3 ``devicefarm`` client (lazy import — the ``aws`` extra is optional)."""
    try:
        import boto3
    except ImportError as exc:  # pragma: no cover - exercised only without the extra installed
        raise DeviceFarmError(
            "the AWS Device Farm submitter needs boto3 — install it with `uv sync --extra aws`"
        ) from exc
    # Device Farm's control plane lives only in us-west-2. boto3's dynamically built client is
    # untyped, so present it as the DeviceFarmClient slice we actually use.
    return cast("DeviceFarmClient", boto3.client("devicefarm", region_name="us-west-2"))


def _local_path(entries: Sequence[tuple[Path, str]], arcname: str) -> Path | None:
    """The local file that lands at *arcname* inside the package, if a `--package` entry holds it.

    Scanned last entry first, since `build_package` keys its members by arcname: a later
    `--package` entry overwrites an earlier one that lands at the same path.
    """
    for src, arc in reversed(entries):
        prefix = arc.strip("/")
        if prefix in ("", "."):
            candidate = src / arcname
        elif arcname == prefix:
            candidate = src
        elif arcname.startswith(f"{prefix}/"):
            candidate = src / arcname[len(prefix) + 1 :]
        else:
            continue
        if candidate.is_file():
            return candidate
    return None


def _ios_kind(config: Path, target: str) -> IosKind:
    """*target*'s `runsOn.ios.kind`, which decides the spec and the pool it needs (BE-0557).

    Raises:
        DeviceFarmError: The target may run on either kind, but a pool reserves one device type.
    """
    kinds = resolve(load_config_file(config), target).kind_set
    if len(kinds) != 1:
        raise DeviceFarmError(
            f"target {target!r} runsOn.ios.kind must name one kind on Device Farm, whose pool "
            f"reserves one device type (got {', '.join(kinds)})"
        )
    return cast("IosKind", kinds[0])


def main(argv: Sequence[str] | None = None) -> int:
    """Package the payload and, unless ``--package-only``, submit it and print Bajutsu's verdict."""
    parser = argparse.ArgumentParser(
        description="Submit Bajutsu scenarios (Android or iOS) to AWS Device Farm."
    )
    parser.add_argument(
        "--scenario",
        action="append",
        dest="scenarios",
        required=True,
        help="scenario path inside the package (repeat for several)",
    )
    parser.add_argument("--target", required=True, help="targets.<name> config entry")
    parser.add_argument("--config", required=True, help="Bajutsu config path inside the package")
    parser.add_argument(
        "--platform",
        choices=["android", "ios"],
        default="android",
        help="reserved-device platform (selects the backend, --udid, and app upload type)",
    )
    parser.add_argument(
        "--app",
        "--app-apk",
        dest="app",
        type=Path,
        required=True,
        help="the app artifact to install (Android .apk or iOS .ipa)",
    )
    parser.add_argument(
        "--package",
        required=True,
        help="entry as source=arcname (repeat)",
        action="append",
        dest="package_entries",
        metavar="SRC=ARCNAME",
        default=[],
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("devicefarm-package.zip"),
        help="where to write the test package zip",
    )
    parser.add_argument("--python-version", default="3.13")
    parser.add_argument(
        "--package-only",
        action="store_true",
        help="build the package and spec, but do not submit (no AWS credentials needed)",
    )
    parser.add_argument(
        "--project-arn", help="Device Farm project ARN (required unless --package-only)"
    )
    parser.add_argument(
        "--device-pool-arn", help="Device Farm device-pool ARN (required unless --package-only)"
    )
    parser.add_argument(
        "--dest",
        type=Path,
        default=Path("devicefarm-artifacts"),
        help="where to download the run artifacts",
    )
    args = parser.parse_args(argv)

    entries: list[tuple[Path, str]] = []
    for raw in args.package_entries:
        src, _, arcname = raw.partition("=")
        entries.append((Path(src), arcname or Path(src).name))
    ios_kind: IosKind | None = None
    if args.platform == "ios":
        local_config = _local_path(entries, args.config)
        if local_config is None:
            parser.error(f"--config {args.config} is in no --package entry")
        ios_kind = _ios_kind(local_config, args.target)

    spec = render_test_spec(
        args.scenarios,
        target=args.target,
        config=args.config,
        platform=args.platform,
        python_version=args.python_version,
        ios_kind=ios_kind or "device",
    )
    spec_path = args.out.parent / "testspec.yml"
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    spec_path.write_text(spec, encoding="utf-8")

    build_package(entries, args.out, extra_texts={"requirements.txt": REQUIREMENTS_TXT})
    print(f"wrote package {args.out} and spec {spec_path}")

    if args.package_only:
        return 0
    if not args.project_arn or not args.device_pool_arn:
        parser.error("--project-arn and --device-pool-arn are required unless --package-only")

    client = _devicefarm_client()
    if ios_kind is not None:
        # boto3's client carries the pool reads too; the cast names the slice this check uses.
        check_pool_kind(cast("DevicePoolReader", client), args.device_pool_arn, ios_kind)
    verdict = submit_and_collect(
        client,
        HttpTransfer(),
        project_arn=args.project_arn,
        device_pool_arn=args.device_pool_arn,
        app_path=args.app,
        package_zip=args.out,
        spec_yaml=spec_path,
        dest=args.dest,
        app_upload_type=APP_UPLOAD_TYPE[args.platform],
    )
    print(f"bajutsu verdict: {'PASS' if verdict.ok else 'FAIL'} ({verdict.passed}/{verdict.total})")
    if verdict.failures:
        print("failed scenarios: " + ", ".join(verdict.failures))
    return 0 if verdict.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
