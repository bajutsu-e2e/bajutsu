"""`bajutsu coverage` — statically map a suite's id-namespace coverage (no device, no AI, BE-0050).

Read-only and advisory: it walks every scenario in the target's configured `scenarios` dir, groups
the stable ids they reference by namespace, and measures them against the target's declared
`idNamespaces` — reporting per-namespace coverage, the gap list, and off-namespace ids. It never
runs a scenario and never gates CI: a successful coverage report exits 0 *even with gaps* (only a
missing config / scenarios dir or an unreadable scenario exits 2), so it strengthens
target-readiness insight without ever deciding a verdict.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import typer

from bajutsu.analysis import coverage as _coverage
from bajutsu.cli._shared import (
    DEFAULT_CONFIG,
    _effective_for,
    _load_config_with_source,
)
from bajutsu.common.scenario import load_scenarios_dir


def _visited_screens(runs_dir: Path) -> frozenset[str]:
    """The screen fingerprints the run set rendered.

    Each `elements.json` `read_element_lists` finds under *runs_dir* is one rendered screen —
    shared with `read_observed_ids`'s own id-coverage dimension, so the two dimensions can never
    disagree on how the run set's `elements.json` files are found or parsed.
    """
    return _coverage.screen_fingerprints(_coverage.read_element_lists(runs_dir))


def _discovered_screens(screenmap_path: Path) -> list[_coverage.ScreenRef] | None:
    """The screens a crawl discovered, from its `screenmap.json` nodes.

    Returns None when the file can't be read as JSON, so the caller skips the dimension with a
    warning like the other evidence readers; the node walk itself is `coverage.screen_refs`, shared
    with the serve Coverage view (BE-0146) so the two read one map the same way.
    """
    try:
        data = json.loads(screenmap_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return _coverage.screen_refs(data) if isinstance(data, dict) else []


def _screens_coverage(crawl: str, runs_path: Path | None) -> _coverage.ScreenCoverage | None:
    """The screens dimension for `--crawl <path>`, or None when its evidence is unusable.

    The denominator (discovered screens) comes from *crawl*; the numerator (screens visited) comes
    from `--runs` evidence, so the dimension needs both. *crawl* may name a crawl dir or the
    `screenmap.json` inside it. Every unusable-evidence case warns to stderr and returns None, so a
    missing dimension never fails the command.
    """
    crawl_path = Path(crawl)
    screenmap = crawl_path / "screenmap.json" if crawl_path.is_dir() else crawl_path
    if not screenmap.is_file():
        typer.echo(f"--crawl screenmap not found, skipping screens coverage: {crawl}", err=True)
        return None
    if runs_path is None or not runs_path.is_dir():
        typer.echo("--crawl needs --runs to know which screens were visited; skipping", err=True)
        return None
    discovered = _discovered_screens(screenmap)
    if discovered is None:  # unreadable/invalid map — skip the dimension, don't crash
        typer.echo(f"--crawl screenmap unreadable, skipping screens coverage: {crawl}", err=True)
        return None
    return _coverage.screen_coverage(discovered, _visited_screens(runs_path))


def _write_html(
    html: str,
    report: _coverage.Coverage,
    endpoints: _coverage.EndpointCoverage | None,
    observed_ids: _coverage.ObservedIdCoverage | None,
    screens: _coverage.ScreenCoverage | None,
    target_name: str,
) -> None:
    """Write the `--html` report, confirming on stderr; exit 2 on an unwritable location.

    The stdout (text or JSON) stays the same with or without it, so the confirmation goes to stderr
    rather than polluting a piped `--json` payload. Creates the parents of a nested path, and fails
    cleanly (exit 2, like the command's other errors) rather than crashing with a traceback.
    """
    html_path = Path(html)
    try:
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(
            _coverage.render_html(
                report,
                endpoints=endpoints,
                observed=observed_ids,
                screens=screens,
                target=target_name,
            ),
            encoding="utf-8",
        )
    except OSError as e:
        typer.echo(f"failed to write HTML report to {html_path}: {e}", err=True)
        raise typer.Exit(2) from None
    typer.echo(f"wrote HTML coverage report: {html_path}", err=True)


def _emit_report(
    report: _coverage.Coverage,
    endpoints: _coverage.EndpointCoverage | None,
    observed_ids: _coverage.ObservedIdCoverage | None,
    screens: _coverage.ScreenCoverage | None,
    *,
    as_json: bool,
) -> None:
    """Print the report and whichever evidence dimensions are present, as text or JSON."""
    if as_json:
        out: dict[str, object] = dataclasses.asdict(report)
        if endpoints is not None:
            out["endpoints"] = dataclasses.asdict(endpoints)
        if observed_ids is not None:
            out["observed_ids"] = dataclasses.asdict(observed_ids)
        if screens is not None:
            out["screens"] = dataclasses.asdict(screens)
        typer.echo(json.dumps(out, indent=2))
        return
    text = _coverage.render(report)
    if endpoints is not None:
        text += "\n" + _coverage.render_endpoints(endpoints)
    if observed_ids is not None:
        text += "\n" + _coverage.render_observed_ids(observed_ids)
    if screens is not None:
        text += "\n" + _coverage.render_screens(screens)
    typer.echo(text)


def coverage(
    target_name: str = typer.Option(..., "--target"),
    config: str = typer.Option(DEFAULT_CONFIG),
    runs: str = typer.Option(
        "",
        "--runs",
        help="a runs dir — adds endpoint coverage (network.json vs asserted) "
        "and observed-id coverage (elements.json vs declared namespaces)",
    ),
    crawl: str = typer.Option(
        "",
        "--crawl",
        help="a crawl's screenmap.json (or its run dir) — with --runs, adds screens-visited "
        "coverage (how many discovered screens the run set reached)",
    ),
    as_json: bool = typer.Option(False, "--json", help="emit the report as JSON instead of text"),
    html: str = typer.Option(
        "", "--html", help="also write a self-contained HTML coverage report to this path"
    ),
) -> None:
    """Statically map which of the target's declared id namespaces its scenario suite touches.

    Per-namespace coverage, the gap list (untested namespaces), and off-namespace ids. With
    `--runs`, also fold in two run-evidence dimensions: endpoint coverage (which observed endpoints
    in `network.json` the suite's network assertions cover) and observed-id coverage (which declared
    namespaces the runs actually rendered ids under, from each `elements.json`). With `--crawl` (and
    `--runs`), add screens-visited coverage: how many of a crawl's discovered screens the run set
    reached. With `--html`, also write a self-contained HTML report of the same figures. Read-only
    and advisory: it never runs a scenario and never gates CI — it exits 0 even with gaps; only a
    missing config / scenarios dir or an unreadable scenario exits 2.
    """
    loaded = _load_config_with_source(config)
    eff = _effective_for(loaded, target_name)
    if eff.evidence_dirs.scenarios is None:
        typer.echo(
            f"target '{target_name}' has no scenarios dir (set targets.{target_name}.scenarios)"
        )
        raise typer.Exit(2)
    scenarios_dir = Path(eff.evidence_dirs.scenarios)
    if not scenarios_dir.is_dir():
        typer.echo(f"scenarios dir not found: {eff.evidence_dirs.scenarios}")
        raise typer.Exit(2)
    try:
        scenarios = load_scenarios_dir(scenarios_dir, config_dir=loaded.path.parent)
    except (OSError, ValueError) as e:
        typer.echo(f"failed to load scenarios: {e}")
        raise typer.Exit(2) from None

    report = _coverage.coverage(scenarios, eff.id_namespaces)
    endpoints = None
    observed_ids = None
    screens = None
    runs_path = Path(runs) if runs else None
    if runs_path is not None and runs_path.is_dir():
        endpoints = _coverage.endpoint_coverage(scenarios, _coverage.read_exchanges(runs_path))
        observed_ids = _coverage.observed_id_coverage(
            _coverage.read_observed_ids(runs_path), eff.id_namespaces
        )
    elif runs:  # don't silently ignore the flag — warn (to stderr) and proceed without run evidence
        typer.echo(f"--runs not found, skipping run-evidence coverage: {runs}", err=True)
    if crawl:
        screens = _screens_coverage(crawl, runs_path)
    if html:
        _write_html(html, report, endpoints, observed_ids, screens, target_name)
    _emit_report(report, endpoints, observed_ids, screens, as_json=as_json)


def register(app: typer.Typer) -> None:
    """Register this command on the Typer app."""
    app.command()(coverage)
