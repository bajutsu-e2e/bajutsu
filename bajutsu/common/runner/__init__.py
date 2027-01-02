"""Run pipeline — execute scenarios through a device pool and write the report.

The pool leases a device per scenario, bundling the live driver with that device's per-device
resources (evidence sink, relaunch, device control, network collector); a single-device run is
a pool of one. Split by concern (BE-0043): `types` (the Lease), `launch` (bring a device up),
`pool` (lease devices + per-device control/relaunch), and `pipeline` (run + report). The public
API is re-exported here, so `from bajutsu.common.runner import ...` is unchanged.
"""

from __future__ import annotations

from bajutsu.common.evidence.sink import prepare_run_dir
from bajutsu.common.runner.launch import ReadinessResult, await_ready, launch_driver
from bajutsu.common.runner.options import EvidenceDirs, ReportMeta, RunOptions
from bajutsu.common.runner.pipeline import (
    evidence_sid,
    report_run_matrix,
    reroot_evidence,
    run_all,
    run_and_report,
    run_matrix_and_report,
)
from bajutsu.common.runner.pool import device_control, device_pool, device_relauncher
from bajutsu.common.runner.types import AlertGuardFor, Lease, LeaseFn, RelaunchFactory

__all__ = [
    "AlertGuardFor",
    "EvidenceDirs",
    "Lease",
    "LeaseFn",
    "ReadinessResult",
    "RelaunchFactory",
    "ReportMeta",
    "RunOptions",
    "await_ready",
    "device_control",
    "device_pool",
    "device_relauncher",
    "evidence_sid",
    "launch_driver",
    "prepare_run_dir",
    "report_run_matrix",
    "reroot_evidence",
    "run_all",
    "run_and_report",
    "run_matrix_and_report",
]
