"""Reporting — manifest.json, JUnit XML, and a self-contained interactive HTML report.

Split by stage (format -> manifest/richtext -> rows -> panels -> html) so a change to one
stage rarely touches the others (BE-0043). Public API is re-exported here, so
`from bajutsu.common.report import manifest_dict, junit_xml, html_report, write_report` is unchanged.
"""

from __future__ import annotations

from bajutsu.common.report.ctrf import ctrf_json
from bajutsu.common.report.html import (
    ScenarioPlanSource,
    html_report,
    scenario_render_inputs,
    scenario_source_meta,
    write_html_and_junit,
    write_report,
)
from bajutsu.common.report.load import load_run, rebake, rerender_html, results_from_manifest
from bajutsu.common.report.manifest import (
    RerunRecord,
    git_revision,
    junit_xml,
    manifest_dict,
    run_provenance,
    scenario_result_dict,
)

__all__ = [
    "RerunRecord",
    "ScenarioPlanSource",
    "ctrf_json",
    "git_revision",
    "html_report",
    "junit_xml",
    "load_run",
    "manifest_dict",
    "rebake",
    "rerender_html",
    "results_from_manifest",
    "run_provenance",
    "scenario_render_inputs",
    "scenario_result_dict",
    "scenario_source_meta",
    "write_html_and_junit",
    "write_report",
]
