"""The resolved config for one target — what every run path reads instead of the raw YAML."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from bajutsu.common.config.schema import (
    DeviceProvider,
    Mailbox,
    NotifyEndpoint,
    WebcamSettings,
)
from bajutsu.common.drivers import base
from bajutsu.common.scenario import CycleSettle, Posture, Redact, RenderSettle
from bajutsu.common.scenario.models.web_context import holds_hook_token

from .ai_config import AiConfig
from .android_config import AndroidConfig
from .doctor_thresholds import DoctorThresholds
from .evidence_dirs import EvidenceDirs
from .hook_phases import HookPhases
from .ios_config import IosConfig
from .run_defaults import RunDefaults
from .web_config import WebConfig

# The resolved platform-specific config, keyed by platform (BE-0126). The concrete type *is* the
# discriminator, so a caller must narrow (isinstance / match) before reading a platform's knobs —
# reading a web field on an iOS target is a type error, not a silently-meaningless value.
PlatformConfig = IosConfig | WebConfig | AndroidConfig


@dataclass(frozen=True)
class Effective:
    """The resolved config for one target."""

    target: str
    # The platform-specific knobs (BE-0126); its concrete type is the platform discriminator.
    platform_config: PlatformConfig
    # Derived from `platform` as a one-entry list (BE-0452), so the actuator selection keeps its shape.
    backend: list[str]
    locale: str
    launch_env: dict[str, str]
    launch_args: list[str]
    id_namespaces: list[str]
    capture: list[str]
    redact: Redact
    secrets: list[str] = field(default_factory=list)
    # The target's `subject.reinstall` (BE-0452): how the app is reinstalled when the scenario sets no
    # mode of its own. None leaves the built-in `clean`.
    reinstall: Literal["overwrite", "data", "clean", "erase"] | None = None
    # The target's `subject.launch.deeplink` (BE-0452), opened after launch unless the scenario sets one.
    deeplink: str | None = None
    # The target's `runsOn.ios.seedPhotos` (BE-0452) or `runsOn.android.seedPhotos`, rebased against the config file; a scenario's own
    # list replaces it.
    seed_photos: list[str] = field(default_factory=list)
    # The target's own `platform` key (BE-0452), which `schema_platform` reads. None for an
    # `Effective` built by hand, which then reads its platform from the sub-config.
    declared_platform: str | None = None
    # Resolved AI provider/model/endpoint/key (BE-0047), passed to the AI factory. None = env-only.
    ai: AiConfig | None = None
    # The IMAP / POP3 server the `email` step reads (`services.mailbox`, BE-0514). None = no
    # mailbox configured, so an `email` step fails cleanly.
    mailbox: Mailbox | None = None
    # Where this target's devices come from (BE-0236). None = the built-in local provider (today's
    # locally-attached `--udid` path). The config no longer names it (BE-0452): an `appium`
    # environment of the `--worker-config` in force fills it for the targets of the grid's platform.
    # Resolved by `acquire_device` against the provider registry — off the deterministic verdict path.
    device_provider: DeviceProvider | None = None
    # Evidence directory overrides — scenarios / baselines / schemas / goldens (BE-0252).
    evidence_dirs: EvidenceDirs = field(default_factory=EvidenceDirs)
    # The target's external-command hooks (BE-0491): the commands run around the run and around each
    # scenario, which replaced the `services.server` bring-up. Empty when the target declares none.
    hooks: HookPhases = field(default_factory=HookPhases)
    # The selector under `subject.startWhen.exists` (BE-0452): the run waits for it before the first
    # step and after a relaunch, by polling. None keeps the default readiness chain.
    start_when: base.Selector | None = None
    # The device conditions the target's `runsOn` declares, keyed by field (`model`, `os`, `avd`,
    # `apiLevel`, `family`, `browser.version`, or a listed `kind` or `browser.kind`); ranges are their text as written.
    # A run forms its runs from them and matches devices against them (BE-0452); `doctor`'s device
    # path still refuses a target that declares any, until unit 11.
    conditions: dict[str, str | list[str]] = field(default_factory=dict)
    # Every kind the target may run on (`runsOn.<platform>.kind`; both under `any`), kept after a run
    # narrows `conditions` to its own kind, so the check of `runsOn.ignoredSettings` reads the whole
    # set and not the one kind of this run (BE-0518). Empty on the web and for a hand-built value.
    kind_set: tuple[str, ...] = ()
    # Configurable doctor id-coverage thresholds (BE-0024 / BE-0252).
    doctor_thresholds: DoctorThresholds = field(default_factory=DoctorThresholds)
    # Webhook notification sinks (BE-0099). Empty when no `notify:` is configured.
    notify: list[NotifyEndpoint] = field(default_factory=list)
    visual_compare: str = "exact"
    # `evidence.reuseBeforeScreenshot` (BE-0588): False under `never`.
    reuse_before_screenshot: bool = True
    # `targets.<name>.evidence.webcam`: the camera a `webcam` capture records. None when unset.
    webcam: WebcamSettings | None = None
    # `targets.<name>.evidence.prestart`: captures started before the app launches (BE-0586).
    prestart: list[str] = field(default_factory=list)
    # `targets.<name>.renderSettle` (BE-0547): the `renderSettled` wait, the `scroll` handler on the
    # render grid, and the audit all read these.
    render_settle: RenderSettle = field(default_factory=RenderSettle)
    # `targets.<name>.cycleSettle` (BE-0562): the `settled` and `renderSettled` waits and the audit.
    cycle_settle: CycleSettle = field(default_factory=CycleSettle)
    # `targets.<name>.posture` (BE-0582): the strategy `setPosture` poses the device through.
    posture: Posture = field(default_factory=Posture)
    # Per-app run-behavior defaults (BE-0177 / BE-0252): the layer the run consults when neither a
    # CLI flag nor the scenario sets the value.
    run_defaults: RunDefaults = field(default_factory=RunDefaults)
    # The directory `rebased` resolved the relative path fields against — the config file's own
    # directory, a Git checkout root, or an uploaded bundle's root. The runner's build command
    # (`driver.runner.build`) runs here, so it lands where a relative `testRunner` already points
    # (#2277). None until rebased; that build then inherits the process's working directory.
    base_dir: Path | None = None

    @property
    def platform(self) -> str:
        """The resolved platform (ios / android / web), derived from the sub-config's type (BE-0126)."""
        if isinstance(self.platform_config, IosConfig):
            return "ios"
        if isinstance(self.platform_config, WebConfig):
            return "web"
        return "android"

    @property
    def schema_platform(self) -> str:
        """The platform the target declares, whose registered models shape its groups (BE-0452).

        Unlike `platform`, which reads a `fake` target as iOS because it resolves to the iOS-shaped
        sub-config, this keeps `fake`, so a scenario field is checked against the models the target
        was validated with. A `--backend fake` override leaves it alone: the target still declares
        its own platform.
        """
        return self.declared_platform or self.platform

    @property
    def app_identifier(self) -> str | None:
        """The bundle identifier or package the app installs under, or None for a web target.

        Two targets sharing one are two builds of one app: installing either replaces the other on
        a device they share (BE-0447).
        """
        if isinstance(self.platform_config, IosConfig):
            return self.platform_config.bundle_id or None
        if isinstance(self.platform_config, WebConfig):
            return None
        return self.platform_config.package or None

    def rebased(
        self, root: Path, *, confine: bool = True, confine_to: Path | None = None
    ) -> Effective:
        """A copy with the relative path fields resolved against `root`.

        The common path fields — `scenarios` / `baselines` / `schemas` / `goldens` — the iOS or
        Android sub-config's `app_path` / `source_root`, and an iOS or Android target's `seed_photos` are rebased; a future
        path field is rebased by adding it here. `build` (a shell command) is intentionally absent —
        it is not rewritten but run from `root`, recorded as `base_dir` — and a component the
        target's hooks call was already resolved against the config file when it loaded. Called
        for a Git checkout (BE-0063), for an uploaded bundle, and — `root` the config file's own
        directory — for a local config (BE-0242), so the caller's working directory no longer
        decides where a config's paths point.

        `confine` gates the escape check: when true, an absolute or `../` value that would leave the
        confinement boundary raises ValueError, mirroring the serve-hardening path confinement
        (BE-0051). That boundary is `root` itself by default — the same directory relative paths
        resolve against — which is right for both a Git checkout and an uploaded bundle, though `root`
        means a different tree to each. For a Git checkout `root` is the whole fetched tree and the
        config may sit anywhere within it, so a sibling reference elsewhere in the checkout is
        legitimate and only a path leaving the tree is refused. For an uploaded bundle `root` is
        instead the config file's own directory (`config_path.parent` — the bundle root, or the single
        wrapper subdirectory `find_bundle_config` accepts), so the config always sits at its top and a
        `../` reference to a sibling outside that directory is refused, not legitimate.
        `confine_to` overrides just the confinement boundary, decoupling it from the resolution base,
        for serve's local file-browser bind (`bind_config`): paths there still resolve against the
        config file's own directory (`root`, matching `state.binding.cwd`), but are confined to `--root`
        (`confine_to`) — the file-browser's own sandbox, not the narrower single directory the config
        happens to live in — so a config at `<root>/configs/x.yaml` may still reference a sibling tree
        like `<root>/scenarios` via `../scenarios`, exactly as the CLI's unconfined `--config` would
        resolve it, while a path leaving `--root` entirely is still refused.

        A fetched Git config and an uploaded bundle always pass `confine=True` (boundary = `root`) —
        either can carry attacker-authored path fields (a Git spec names any repo, an upload is any
        zip), so their paths are confined regardless of who requested the bind. The two local-config
        entry points diverge on this axis only: the CLI's `--config` (an operator typing a path at
        their own terminal, BE-0121) passes `confine=False` and may point anywhere, while serve's
        `bind_config` passes `confine=True, confine_to=state.root` as a defense-in-depth consistency
        check — not because the file it binds is less trusted (`bind_config` only ever resolves a file
        `_confined_config_path` already found inside `--root`, an operator-controlled tree, so its
        content is no less trusted than the CLI's), but so a config's path *fields* can't point outside
        that same already-sanctioned tree, regardless of bind source. Whether a config's commands run
        at all is a separate decision, the worker's command policy (BE-0492), which reads the config's
        source: rebasing makes `driver.runner.build`'s working directory `root` (#2277), but the
        policy decides whether it runs.
        """
        root_resolved = root.resolve()
        confine_resolved = confine_to.resolve() if confine_to is not None else root_resolved

        def at(field: str, value: str | None) -> str | None:
            if not value:
                return value
            candidate = root / value
            if confine and not candidate.resolve().is_relative_to(confine_resolved):
                raise ValueError(f"config field {field!r} escapes the confinement root: {value!r}")
            return str(candidate)

        common = replace(
            self,
            base_dir=root,
            evidence_dirs=replace(
                self.evidence_dirs,
                scenarios=at("paths.scenarios", self.evidence_dirs.scenarios),
                baselines=at("paths.baselines", self.evidence_dirs.baselines),
                schemas=at("paths.schemas", self.evidence_dirs.schemas),
                goldens=at("paths.goldens", self.evidence_dirs.goldens),
            ),
        )
        if isinstance(self.platform_config, AndroidConfig):
            # The Android sub-config's rebasable paths are the APK (BE-0007), the resident
            # server's directory (BE-0563), and the seeded photos.
            android = self.platform_config
            return replace(
                common,
                platform_config=replace(
                    android,
                    app_path=at("subject.path", android.app_path),
                    source_root=at("subject.sourceRoot", android.source_root),
                    resident_apk_dir=at("driver.runner.apkDir", android.resident_apk_dir),
                ),
                seed_photos=[
                    at("runsOn.android.seedPhotos", photo) or photo for photo in self.seed_photos
                ],
            )
        if isinstance(self.platform_config, WebConfig):
            # A target's `storageState` resolves against the file that declares it and is confined
            # like every other path field here (BE-0529).
            ctx = self.platform_config.context
            if ctx is None or ctx.storage_state is None or holds_hook_token(ctx.storage_state):
                # A token-built path has no location yet; the run confines it once it has one.
                return common
            rebased_ctx = ctx.model_copy(
                update={"storage_state": at("subject.context.storageState", ctx.storage_state)}
            )
            return replace(
                common, platform_config=replace(self.platform_config, context=rebased_ctx)
            )
        # Seeded photos resolve against the file that declares them, as `subject.path` does (BE-0452).
        common = replace(
            common,
            seed_photos=[at("runsOn.ios.seedPhotos", photo) or photo for photo in self.seed_photos],
        )

        ios = self.platform_config
        rebased_xcuitest = ios.xcuitest
        if rebased_xcuitest is not None and rebased_xcuitest.test_runner is not None:
            rebased_xcuitest = rebased_xcuitest.model_copy(
                update={"test_runner": at("driver.runner.testRunner", rebased_xcuitest.test_runner)}
            )
        return replace(
            common,
            platform_config=replace(
                ios,
                app_path=at("subject.path", ios.app_path),
                source_root=at("subject.sourceRoot", ios.source_root),
                xcuitest=rebased_xcuitest,
            ),
        )
