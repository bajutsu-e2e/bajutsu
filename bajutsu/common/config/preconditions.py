"""A scenario's preconditions merged over one target's config, and the checks run before device work.

A scenario writes its preconditions in the target's group names (`subject`, `run`), each merging over the
target's (BE-0452), and its device state under `device` (BE-0469). Where a run happens belongs to the
target alone, so no scenario field reaches the device conditions. The scenario schema cannot import
the config, so the platform-aware half lives here: `check_preconditions` validates the scenario's
fields against the platforms it drives, and `resolve_preconditions` builds what a platform
environment reads for one target.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal
from urllib.parse import urlsplit

from bajutsu.common.capability.version_floors import APP_LOCALE_MIN_API
from bajutsu.common.config.effective import AndroidConfig, Effective, IosConfig, WebConfig
from bajutsu.common.config.schema.platform import accepts_field, schema_for
from bajutsu.common.devices.runs import condition_path
from bajutsu.common.devices.version import VersionSpec
from bajutsu.common.scenario import Preconditions
from bajutsu.common.scenario.models.web_context import WebContext, merge_web_context


@dataclass(frozen=True)
class ResolvedPreconditions:
    """One target's preconditions after the scenario's merged over the target's (BE-0452).

    What a platform environment reads to install, launch, and seed the app. `launch_env` and
    `launch_args` hold the scenario's own additions, which the environment merges over the target's
    `Effective.launch_env` and appends after its `launch_args`; every other field is already merged.
    """

    # How much state the run wipes before launch, weakest first (BE-0473).
    reinstall: Literal["overwrite", "clean", "erase"] = "clean"
    launch_env: dict[str, str] = field(default_factory=dict)
    launch_args: list[str] = field(default_factory=list)
    deeplink: str | None = None
    # The scenario's own locale, or None to keep the target's (`Effective.locale` on iOS,
    # `AndroidConfig.locale` on Android).
    locale: str | None = None
    seed_photos: list[str] = field(default_factory=list)
    # The web context's cookies and storage state with the scenario's laid over the target's (BE-0529).
    web_context: WebContext | None = None

    @property
    def erase(self) -> bool:
        """Whether the run wipes the whole device: the top of the `reinstall` ladder."""
        return self.reinstall == "erase"

    def with_erase(self, erase: bool | None) -> ResolvedPreconditions:
        """These preconditions under an `--erase` / `--no-erase` flag (BE-0473).

        `--erase` raises the ladder to `erase`; `--no-erase` lowers an `erase` to `clean` and leaves
        `overwrite` and `clean` alone; None (no flag) keeps the merged value.
        """
        if erase:
            return replace(self, reinstall="erase")
        if erase is False and self.erase:
            return replace(self, reinstall="clean")
        return self

    def resolved_locale(self, target_locale: str) -> str:
        """The locale this run uses: the scenario's own, else the target's."""
        return self.locale or target_locale


def resolve_preconditions(
    eff: Effective, pre: Preconditions | None = None
) -> ResolvedPreconditions:
    """Merge a scenario's preconditions over the target *eff* resolves.

    A scenario value wins over the target's; unset falls through to the target and then to the
    built-in default (`reinstall: clean`).

    Args:
        eff: The target the scenario runs against.
        pre: The scenario's preconditions; None for a command that runs no scenario.
    """
    pre = pre or Preconditions()
    # The platform the target is driven as, not the one it declares: a `fake` target resolves to the
    # iOS-shaped sub-config and runs under the scenario's iOS locale, as the flat `locale` did.
    platform = eff.platform
    seed = pre.seed_photos_for(platform)
    locale = pre.resolved_locale("", platform) or pre.app_locale_for(platform)
    return ResolvedPreconditions(
        reinstall=pre.subject.reinstall or eff.reinstall or "clean",
        launch_env=dict(pre.subject.launch.env),
        launch_args=list(pre.subject.launch.args),
        deeplink=pre.subject.launch.deeplink or eff.deeplink,
        locale=locale or None,
        seed_photos=seed if seed is not None else list(eff.seed_photos),
        web_context=merged_web_context(eff, pre),
    )


def merged_web_context(eff: Effective, pre: Preconditions) -> WebContext | None:
    """The web context the run starts from: the target's block with the scenario's laid over it."""
    cfg = eff.platform_config
    if not isinstance(cfg, WebConfig):
        return None
    host = (urlsplit(cfg.base_url or "").hostname or "").lower()
    merged = merge_web_context(
        cfg.context,
        pre.subject.context,
        default_domain=host,
        dropped="context" in pre.subject.model_fields_set and pre.subject.context is None,
    )
    if merged is None:
        return None
    # Playwright's `add_cookies` refuses a cookie with neither a `domain`/`path` pair nor a `url`,
    # so the documented default lands on the cookie itself, not only on its merge key.
    return merged.model_copy(
        update={
            "cookies": [
                c if c.domain else c.model_copy(update={"domain": host}) for c in merged.cookies
            ]
        }
    )


def command_preconditions(eff: Effective, *, erase: bool | None) -> ResolvedPreconditions:
    """The target's own preconditions for a command that runs no scenario (`record`, `crawl`, `repl`).

    The command's `--erase` / `--no-erase` moves the target's `subject.reinstall` along its ladder
    (`ResolvedPreconditions.with_erase`); the target's `subject.launch.deeplink` and
    `runsOn.<platform>.seedPhotos` still apply.

    Raises:
        ValueError: An iOS target seeds photos but the run does not erase, which would seed none.
    """
    merged = resolve_preconditions(eff).with_erase(erase)
    if merged.seed_photos and not merged.erase and eff.platform != "android":
        raise ValueError(
            f"target {eff.target!r} sets runsOn.ios.seedPhotos, which seeds only a wiped device: "
            "drop --no-erase, or clear the target's seedPhotos"
        )
    return merged


def _subject_fields(pre: Preconditions) -> list[tuple[str, ...]]:
    """The `subject` fields *pre* sets, as paths under `preconditions.subject`."""
    launch = pre.subject.launch
    candidates: list[tuple[tuple[str, ...], bool]] = [
        # `erase` keeps `run.erase`'s reach (BE-0473): a web run's fresh browser context already
        # satisfies it, so a portable scenario that erases still runs there.
        (("reinstall",), pre.subject.reinstall not in (None, "erase")),
        (("launch", "env"), bool(launch.env)),
        (("launch", "args"), bool(launch.args)),
        (("launch", "deeplink"), launch.deeplink is not None),
        (("context",), "context" in pre.subject.model_fields_set),
    ]
    return [path for path, written in candidates if written]


def effective_conditions(
    eff: Effective, *, engine_flag: bool = False
) -> dict[str, str | list[str]]:
    """The `runsOn` conditions one target runs under: the target's own, since BE-0469.

    A `--browser` or `--browsers` flag (*engine_flag*) names the browser itself, so the target's
    listed browser kinds are dropped.

    Args:
        eff: The target to run.
        engine_flag: Whether a command-line flag already names the web engine.
    """
    merged = dict(eff.conditions)
    if engine_flag:
        merged.pop("browser.kind", None)
    # An `appium` grid serves one environment, so `kind` does not apply there and `any` names no
    # condition (BE-0518). A leased device may be of either kind, so it keeps `any` and still
    # fails loudly in `remote_condition_problems`.
    if merged.get("kind") == "any" and eff.device_provider and eff.device_provider.kind == "appium":
        del merged["kind"]
    return merged


def remote_condition_problems(
    eff: Effective, conditions: Mapping[str, str | list[str]]
) -> list[str]:
    """Why *conditions* cannot be matched for *eff*: it has no pool to read before the run.

    A physical iPhone (`runsOn.ios.kind: device`) and a target an `appium` grid serves are never matched,
    so a condition on either fails rather than going ignored (BE-0452). A physical iPhone still reports
    its family, so `family` is matched there (BE-0468). `locale` and `seedPhotos` are device state, not
    conditions, so they never appear here.

    Returns:
        One message per condition, each naming the field; empty when the target can be matched.
    """
    if not conditions:
        return []
    ios = eff.platform_config if isinstance(eff.platform_config, IosConfig) else None
    # The remote check comes first: a grid has no pool even for the family a local device reports.
    if eff.device_provider is not None and eff.device_provider.kind != "local":
        where = f"a remote environment ({eff.device_provider.kind})"
    elif ios is not None and ios.xcuitest is not None and ios.xcuitest.device_type == "device":
        where = "a physical device (runsOn.ios.kind: device)"
        conditions = {n: v for n, v in conditions.items() if n not in ("kind", "family")}
    else:
        return []
    return [
        f"{condition_path(eff.schema_platform, name)}: target {eff.target!r} runs on {where}, which has "
        "no device pool to match a condition against; remove the condition for this target"
        for name in conditions
    ]


def check_preconditions(
    pre: Preconditions,
    targets: Sequence[Effective],
    *,
    erase_flag: bool | None = None,
    tip_kit: bool = False,
) -> list[str]:
    """Every problem with *pre* against the *targets* a scenario drives, before any device work.

    A field never goes ignored (BE-0452). A `subject` field that no driven target's platform has is a
    problem, and so is a `tipKit` interrupt entry when no driven target is iOS. After merging, an iOS
    target whose `seedPhotos` is non-empty needs an effective `subject.reinstall: erase` (the
    scenario's, else the target's, then moved by the flag), because seeding happens only on the
    erase path. An Android target needs none: it resets the directory it seeds.

    A non-primary target with seeded photos is a problem too: the run seeds the photo library for
    the primary alone. An Android locale needs API level 33, so a target whose `apiLevel` admits an
    earlier level cannot set one (BE-0478); with `apiLevel` unset the device is checked at start.

    Args:
        pre: The scenario's preconditions, as written (before a command fills in run defaults).
        targets: Every target the scenario drives, the primary first.
        erase_flag: The `--erase` / `--no-erase` flag, or None when absent.
        tip_kit: Whether the scenario's own `interrupts` carries a `tipKit` entry.

    Returns:
        One message per problem, each naming the field; empty when the scenario is sound.
    """
    platforms = list(dict.fromkeys(eff.schema_platform for eff in targets))
    driven = ", ".join(platforms)
    unused = [
        f"subject.{'.'.join(path)}"
        for path in _subject_fields(pre)
        if not any(accepts_field(schema_for(p).subject, path) for p in platforms)
    ]
    problems = [
        f"preconditions.{field} applies to no target this scenario drives "
        f"(platform {driven}); remove it, or name a target whose platform has it"
        for field in unused
    ]
    if tip_kit and "ios" not in platforms:
        problems.append(
            f"interrupts: the tipKit entry applies to no target this scenario drives "
            f"(platform {driven}); TipKit is iOS only, so remove it, or name an iOS target"
        )
    for i, eff in enumerate(targets):
        merged = resolve_preconditions(eff, pre)
        if i and merged.seed_photos:
            # The run seeds the photo library for the primary alone.
            problems.append(
                f"seedPhotos on target {eff.target!r} applies to the primary target alone; clear "
                "it for this scenario, or make the target the scenario's primary"
            )
            continue
        if problem := _app_locale_api_problem(eff, merged):
            problems.append(problem)
        # Android seeds into a directory it resets itself, so only the iOS photo library needs a wipe.
        needs_wipe = eff.platform != "android"
        if needs_wipe and merged.seed_photos and not merged.with_erase(erase_flag).erase:
            problems.append(
                f"seedPhotos on target {eff.target!r} needs a wiped device: set "
                "preconditions.subject.reinstall: erase, the target's subject.reinstall: erase, or pass "
                "--erase"
            )
    return problems


# The first API level whose `cmd locale` sets a per-app language (`adb.APP_LOCALES_MIN_API`).
_APP_LOCALES_MIN_API = APP_LOCALE_MIN_API


def _app_locale_api_problem(eff: Effective, merged: ResolvedPreconditions) -> str | None:
    """Why an Android target cannot set its per-app locale on every device it may get, or None.

    Read from config alone, before the pool acquires a device: a range that admits a level below 33
    would meet the conflict only after a device boots.
    """
    config = eff.platform_config
    if eff.platform != "android" or not isinstance(config, AndroidConfig):
        return None
    locale = merged.locale or config.locale
    api_level = eff.conditions.get("apiLevel")
    if locale is None or not isinstance(api_level, str):
        return None
    spec = VersionSpec.parse(api_level)
    if not any(spec.contains(level) for level in range(1, _APP_LOCALES_MIN_API)):
        return None
    return (
        f"runsOn.android.locale {locale!r} on target {eff.target!r} needs API level "
        f"{_APP_LOCALES_MIN_API} or later, but runsOn.android.apiLevel {api_level!r} admits an "
        f'earlier one; narrow apiLevel to ">={_APP_LOCALES_MIN_API}"'
    )
