"""Resolution — team defaults overlaid by per-target config, producing an `Effective`.

`resolve()` produces the effective config for one target. The loader has already merged `defaults`
into each target (`schema/_merge.py`), so resolution reads one validated target and builds today's
`Effective` from the regrouped keys (BE-0452); only `ai` merges field by field here. Scenario-level
overrides (preconditions) are applied later by the runner.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any, NamedTuple, cast

from bajutsu.common import _yaml
from bajutsu.common.config.effective import (
    AiConfig,
    AndroidConfig,
    DoctorThresholds,
    Effective,
    EvidenceDirs,
    HookPhases,
    IosConfig,
    PlatformConfig,
    RunDefaults,
    WebConfig,
    WebVersionSource,
)
from bajutsu.common.config.schema import (
    AiSettings,
    Config,
    TargetConfig,
    XcuitestConfig,
)
from bajutsu.common.config.schema.hooks import Hooks
from bajutsu.common.config.schema.platform._shared import ANY_KIND
from bajutsu.common.config.schema.platform.android import (
    AndroidApp,
    AndroidDriver,
    AndroidLaunch,
    AndroidRunsOn,
)
from bajutsu.common.config.schema.platform.fake import FakeApp, FakeDriver, FakeRunsOn
from bajutsu.common.config.schema.platform.ios import (
    IosApp,
    IosDriver,
    IosKind,
    IosLaunch,
    IosRunsOn,
)
from bajutsu.common.config.schema.platform.web import (
    WebApp,
    WebDriver,
    WebRunsOn,
    WebVersion,
    WebViewport,
)
from bajutsu.common.config.schema.xcuitest_config import (
    DEFAULT_STEP_EXECUTION,
    DEFAULT_TAP_SYNTHESIS,
)
from bajutsu.common.scenario import (
    CleanupRule,
    Interrupt,
    Step,
    system_alert_entries,
    tip_kit_entry,
)
from bajutsu.common.scenario.hook_scopes import scope_tokens

# `TargetConfig` types its three platform groups as the schema base, so the core names no platform
# there. Resolution reads their fields, and these unions are every model the registry can put there.
Subject = IosApp | AndroidApp | WebApp | FakeApp
RunsOn = IosRunsOn | AndroidRunsOn | WebRunsOn | FakeRunsOn
Driver = IosDriver | AndroidDriver | WebDriver | FakeDriver


def _merge_ai(base: AiSettings | None, over: AiSettings | None) -> AiConfig | None:
    """Merge defaults.ai with the target's ai, field by field (target wins). None when neither set."""
    if base is None and over is None:
        return None
    b = base or AiSettings()
    o = over or AiSettings()
    pricing = o.pricing if o.pricing is not None else b.pricing
    return AiConfig(
        provider=o.provider or b.provider,
        model=o.model or b.model,
        base_url=o.base_url or b.base_url,
        key_env=o.key_env or b.key_env,
        effort=o.effort or b.effort,
        language=o.language or b.language,
        usage_ledger=o.usage_ledger if o.usage_ledger is not None else b.usage_ledger,
        # `by_alias` emits the camelCase rate keys (`cacheWrite`/`cacheRead`) the ledger reads, so the
        # key names live only on `PricingEntry` — not restated here (keeps the AI stack out of core).
        pricing=(
            {k: v.model_dump(by_alias=True) for k, v in pricing.items()}
            if pricing is not None
            else None
        ),
    )


# The built-in locale a target runs under when `runsOn.ios.locale` is unset. iOS pins the Simulator's
# own system language to it (BE-0320); the other platforms read it nowhere but carry it for the report.
DEFAULT_LOCALE = "en_US"


def _conditions(runs_on: RunsOn) -> dict[str, str | list[str]]:
    """The device conditions *runs_on* declares, keyed by the field that declares each.

    The keys are the fields within the destination block (`model`, `browser.version`), not their
    `runsOn` paths: they name a run's coordinates, which BE-0469 left as they were.

    A single browser, iOS, or Android kind is how the target is driven rather than a condition; a
    listed one multiplies runs, so it counts (BE-0468), and so does `any`, which the devices settle
    (BE-0518).
    """
    candidates: dict[str, str | list[str] | None]
    if isinstance(runs_on, IosRunsOn):
        ios = runs_on.ios
        candidates = {
            "kind": _kind_condition(ios.kind),
            "model": ios.model,
            "os": ios.os,
            "family": list(ios.family) if isinstance(ios.family, list) else ios.family,
        }
    elif isinstance(runs_on, AndroidRunsOn):
        android = runs_on.android
        candidates = {
            "kind": _kind_condition(android.kind),
            "avd": android.avd,
            "apiLevel": android.api_level,
        }
    elif isinstance(runs_on, WebRunsOn):
        kind = runs_on.browser.kind
        candidates = {
            "browser.kind": list(kind) if isinstance(kind, list) else None,
            "browser.version": runs_on.browser.version,
        }
    else:
        candidates = {}
    return {name: value for name, value in candidates.items() if value is not None}


def _kind_condition(kind: str | Sequence[str]) -> str | list[str] | None:
    """A `kind` as a run condition: a list or `any`, which form the runs; None for a single kind."""
    if isinstance(kind, str):
        return kind if kind == ANY_KIND else None
    return list(kind)


def _xcuitest(driver: Driver, runs_on: RunsOn) -> XcuitestConfig | None:
    """Today's resolved runner block, built from `driver.runner` and `runsOn.ios.kind`, or None if unset.

    A listed kind, and `any`, resolve to their first; each run replaces it with its own (BE-0468,
    BE-0518).
    """
    runner = driver.runner if isinstance(driver, IosDriver) else None
    kinds: list[IosKind] = runs_on.ios.kinds if isinstance(runs_on, IosRunsOn) else ["simulator"]
    kind = kinds[0]
    if runner is None or (
        runner.test_runner is None
        and runner.build is None
        and runner.host_address is None
        and runner.tap_synthesis == DEFAULT_TAP_SYNTHESIS
        and runner.step_execution == DEFAULT_STEP_EXECUTION
        and runner.scroll_velocity is None
        and "device" not in kinds
    ):
        return None
    return XcuitestConfig(
        testRunner=runner.test_runner,
        build=runner.build,
        deviceType=kind,
        hostAddress=runner.host_address,
        tapSynthesis=runner.tap_synthesis,
        stepExecution=runner.step_execution,
        scrollVelocity=runner.scroll_velocity,
    )


def _version_source(v: WebVersion | None) -> WebVersionSource | None:
    if v is None:
        return None
    return WebVersionSource(
        source=v.source,
        url=v.url,
        json_path=v.json_path,
        commit_path=v.commit_path,
        hook=v.hook,
        key=v.key,
        commit_key=v.commit_key,
    )


def _platform_config(a: TargetConfig) -> PlatformConfig:
    """Build the platform-specific sub-config for the target's platform (BE-0126).

    A `fake` target resolves to the iOS-shaped sub-config, as it did before BE-0452.
    """
    app = cast("Subject", a.subject)
    if isinstance(app, WebApp):
        runs_on = a.runs_on
        assert isinstance(runs_on, WebRunsOn)
        driver = a.driver
        assert isinstance(driver, WebDriver)
        kind = runs_on.browser.kind
        return WebConfig(
            base_url=app.url,
            headless=driver.headless,
            # A listed browser kind is a condition each run replaces with its own (BE-0452); the
            # first stands in so the resolved type stays one browser.
            browser=kind[0] if isinstance(kind, list) else kind,
            device_mode=runs_on.browser.emulate,
            viewport=_viewport(runs_on.browser.viewport),
            device_scale_factor=runs_on.browser.device_scale_factor,
            id_attributes=tuple(driver.id_attributes),
            context=app.context,
            version_source=_version_source(app.version),
        )
    if isinstance(app, AndroidApp):
        driver = a.driver
        assert isinstance(driver, AndroidDriver)
        android = a.runs_on.android if isinstance(a.runs_on, AndroidRunsOn) else None
        return AndroidConfig(
            package=app.id,
            app_path=app.path,
            build=app.build,
            build_timeout=app.build_timeout,
            source_root=app.source_root,
            grant_permissions=list(app.grant_permissions),
            native_z=driver.native_z,
            resident_read_retries=driver.resident_recovery.read_retries,
            resident_restart=driver.resident_recovery.restart,
            resident_apk_dir=driver.runner.apk_dir,
            locale=android.locale if android is not None else None,
            # A listed kind, and `any`, resolve to their first; each run replaces it (BE-0518).
            device_kind=android.kinds[0] if android is not None else "emulator",
        )
    if isinstance(app, IosApp):
        return IosConfig(
            bundle_id=app.id,
            app_path=app.path,
            build=app.build,
            build_timeout=app.build_timeout,
            source_root=app.source_root,
            xcuitest=_xcuitest(cast("Driver", a.driver), cast("RunsOn", a.runs_on)),
        )
    return IosConfig(bundle_id=app.id or "")


def _viewport(viewport: WebViewport | None) -> tuple[int, int] | None:
    return (viewport.width, viewport.height) if viewport is not None else None


def _launch(app: Subject) -> tuple[dict[str, str], list[str], str | None]:
    """The app's launch environment, arguments, and deeplink; a field the platform lacks gives none."""
    launch = None if isinstance(app, FakeApp) else app.launch
    env = launch.env if launch is not None else {}
    args = launch.args if isinstance(launch, IosLaunch) else []
    deeplink = launch.deeplink if isinstance(launch, IosLaunch | AndroidLaunch) else None
    return dict(env), list(args), deeplink


def unknown_target(config: Config, target: str, *, list_targets: bool = True) -> str:
    """The error for a *target* name `targets:` lacks, which says so when it names a template.

    A template is a building block under `templates:` and never runnable (BE-0471), so a name that
    matches one gets that reason rather than a bare "unknown".

    Args:
        config: The loaded config.
        target: The name asked for.
        list_targets: Append every target the config declares. The server passes False: one
            config can hold several orgs' targets, and the list would show a caller the others'.
    """
    if target in config.templates:
        message = f"{target!r} is a template, not a target"
    else:
        message = f"unknown target: {target!r} (define targets.{target} in config)"
    if not list_targets:
        return message
    return f"{message}; targets: {', '.join(sorted(config.targets)) or 'none'}"


class _Phases(NamedTuple):
    setup: list[Step]
    cleanup: list[CleanupRule]
    interrupts: list[Interrupt]


def _scoped_phases(hooks: Hooks, target: str) -> _Phases:
    """*target*'s own `setup`, `cleanup`, and interrupt screens, reading its component names.

    A step of the target's own hooks reads under the target (BE-0512). The steps are copied first,
    so the loaded config keeps the tokens as written and resolving it again starts from them.
    """
    scoped = {
        name: {target}
        for entries in hooks.command_lists.values()
        for e in entries
        if e.origin is not None and (name := e.qualified_name) is not None
    }
    phases = _Phases(
        setup=[s.model_copy(deep=True) for s in hooks.setup],
        cleanup=[r.model_copy(deep=True) for r in hooks.cleanup],
        interrupts=[e.model_copy(deep=True) for e in hooks.screens],
    )
    # Walked even with no component name in reach, so a hand-written scope still fails at load.
    scope_tokens(list(phases), target, scoped)
    return phases


def resolve(config: Config, target: str) -> Effective:
    """Resolve the effective config for one target, whose `defaults` and templates the loader merged.

    Raises:
        KeyError: *target* is not under `targets:` (`unknown_target` words it).
    """
    if target not in config.targets:
        raise KeyError(unknown_target(config, target))
    a = config.targets[target]
    app = cast("Subject", a.subject)
    start_when = app.start_when
    launch_env, launch_args, deeplink = _launch(app)
    runs_on = cast("RunsOn", a.runs_on)
    ios = runs_on.ios if isinstance(runs_on, IosRunsOn) else None
    locale = (ios.locale if ios is not None else None) or DEFAULT_LOCALE
    android_dest = runs_on.android if isinstance(runs_on, AndroidRunsOn) else None
    seed_photos = list(
        ios.seed_photos if ios is not None else android_dest.seed_photos if android_dest else []
    )
    tip_kit = tip_kit_entry(a.hooks.interrupts)
    phases = _scoped_phases(a.hooks, target)
    return Effective(
        target=target,
        platform_config=_platform_config(a),
        start_when=start_when.exists.sel.as_selector() if start_when is not None else None,
        conditions=_conditions(runs_on),
        kind_set=tuple(
            ios.kinds if ios is not None else android_dest.kinds if android_dest is not None else ()
        ),
        backend=[a.platform],
        declared_platform=a.platform,
        locale=locale,
        launch_env=launch_env,
        launch_args=launch_args,
        reinstall=app.reinstall if isinstance(app, IosApp | AndroidApp) else None,
        deeplink=deeplink,
        seed_photos=seed_photos,
        id_namespaces=list(app.id_namespaces),
        hooks=HookPhases(
            before_run=list(a.hooks.before_run),
            after_run=list(a.hooks.after_run),
            before_scenario=list(a.hooks.before_scenario),
            after_scenario=list(a.hooks.after_scenario),
            sandbox=a.hooks.sandbox,
        ),
        mailbox=a.services.mailbox,
        capture=list(a.evidence.capture),
        redact=a.evidence.redact,
        secrets=list(a.evidence.secrets),
        ai=_merge_ai(config.defaults.ai, a.ai),
        evidence_dirs=EvidenceDirs(
            scenarios=a.paths.scenarios,
            baselines=a.paths.baselines,
            schemas=a.paths.schemas,
            goldens=a.paths.goldens,
        ),
        doctor_thresholds=DoctorThresholds(
            ok_coverage=config.doctor.id_coverage_ok,
            fail_coverage=config.doctor.id_coverage_fail,
        ),
        notify=list(config.notify),
        visual_compare=a.evidence.visual_compare or "exact",
        reuse_before_screenshot=a.evidence.reuse_before_screenshot != "never",
        webcam=a.evidence.webcam,
        prestart=list(a.evidence.prestart),
        render_settle=a.render_settle,
        cycle_settle=a.cycle_settle,
        posture=a.posture,
        run_defaults=RunDefaults(
            system_alerts=system_alert_entries(a.hooks.interrupts),
            network=a.evidence.collect_network,
            ios_tip_kit_handling=tip_kit is not None and tip_kit.tip_kit == "dismiss",
            setup=phases.setup,
            cleanup=phases.cleanup,
            interrupts=phases.interrupts,
            ignored_settings=dict(runs_on.ignored_settings),
        ),
    )


def parse_config_dict(
    data: dict[str, Any], *, path: Path | None = None, root: Path | None = None
) -> Config:
    """Validate an already-parsed config document into a `Config`.

    Top-level `orgs:` and `ui:` keys are dropped before validation: the hosted multi-tenancy org
    model (BE-0129) is a `serve` concern the deterministic core does not model, and a run in the
    hosted topology legitimately reads a config carrying it, so the core must ignore the key rather
    than reject it under `extra="forbid"`. `bajutsu.serve.orgs` parses that block separately. `ui:`
    held the retired `ui.default_theme`; it stays accepted so an older config still loads, and
    `bajutsu serve` warns that the key is no longer read. A key starting with `x-` is dropped too:
    it only hosts a YAML anchor that targets merge with `<<` (BE-0473), and the loader has already
    expanded every alias of it. Every other unknown key still fails loudly, preserving the typo
    guard.

    Args:
        data: The parsed YAML document.
        path: The config file, which a component called from a target's `hooks` resolves against
            and must stay beside or below (BE-0549). None for a document with no file, whose hooks
            may then call no component.
        root: The root a template file reference must stay inside (BE-0174): the checkout of a
            Git source, the bundle root of an upload or a composition. None means the config file's
            own directory.
    """
    # Only drop from an actual mapping; a non-dict document (a YAML scalar/list) flows unchanged
    # into model_validate, which raises a pydantic ValidationError (a ValueError) rather than the
    # AttributeError a `.items()` on a scalar would throw and escape the callers' handling.
    if isinstance(data, dict):
        data = {
            k: v
            for k, v in data.items()
            if k not in ("orgs", "ui") and not (isinstance(k, str) and k.startswith("x-"))
        }
    context: dict[str, Path] = {}
    if path is not None:
        context["config_path"] = path
        context["suite_root"] = root if root is not None else path.parent
    return Config.model_validate(data, context=context)


def load_config(text: str, *, path: Path | None = None, root: Path | None = None) -> Config:
    """Parse a YAML config string into a `Config` (see `parse_config_dict`)."""
    return parse_config_dict(_yaml.safe_load(text) or {}, path=path, root=root)


def load_config_file(path: Path, *, root: Path | None = None) -> Config:
    """Read and parse the config file at *path*, resolving hook components against it.

    Raises:
        OSError: The file cannot be read.
        ValueError: The document does not match the schema (a pydantic `ValidationError`) or is not
            valid YAML.
    """
    return load_config(path.read_text(encoding="utf-8"), path=path, root=root)
