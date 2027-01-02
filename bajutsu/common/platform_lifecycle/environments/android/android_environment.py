"""The Android emulator lifecycle over adb — the adb backend's environment."""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from bajutsu.common import backends
from bajutsu.common.backend_cli import adb
from bajutsu.common.capability.settings_support import enforce_settings, route_for
from bajutsu.common.config import Effective, require_android, resolve_preconditions
from bajutsu.common.config.preconditions import ResolvedPreconditions
from bajutsu.common.crawl_seams import AliveCheck, ClearBlocking, Recover, Reset
from bajutsu.common.drivers import base
from bajutsu.common.drivers.webview import CdpDomSource
from bajutsu.common.evidence import intervals
from bajutsu.common.evidence.network import Collector
from bajutsu.common.orchestrator import DeviceControl, RelaunchFn
from bajutsu.common.platform_lifecycle import readiness
from bajutsu.common.platform_lifecycle.device_control import android_device_control
from bajutsu.common.platform_lifecycle.prestart import Prestart
from bajutsu.common.platform_lifecycle.protocols import CollectorHost, ProvisionProfile
from bajutsu.common.platform_lifecycle.webview_source import NO_WEBVIEW_SOURCE, WebViewSource
from bajutsu.common.scenario import Relaunch, Scenario

from .resident_server_like import ResidentServerLike

if TYPE_CHECKING:
    from bajutsu.common.backend_cli.adb_resident import ResidentChannel

logger = logging.getLogger(__name__)

# Overrides the resident UI Automator read channel (BE-0245). By default the channel is on whenever
# the server APKs are built (`make -C BajutsuAndroidUIAutomatorServer build`) and off otherwise, so a fresh clone
# reads via `uiautomator dump` exactly as before. Set to 0/false/no to force the dump path even on a
# built tree; set to 1/true/yes to force the resident path (start() degrades loudly to dump if it is
# not built). Either way a channel failure falls back to `uiautomator dump`.
_RESIDENT_ENV = "BAJUTSU_ADB_RESIDENT"

# The three renderings one `date` read yields for a launch marker (BE-0424): the epoch, exit-info's
# `timestamp=` form, and `logcat -t`'s. A read returning anything else is treated as no marker.
_LAUNCH_MARKER_FIELDS = 3

# How long the `logcat` crash-block extraction re-dumps for, and how often. Bounded the same way, and
# for the same reason, as the driver's exit-info poll: `crash_dump` writes a native block after the
# death the detection already keyed off, so one snapshot can legitimately come up empty (BE-0424).
_LOGCAT_TIMEOUT = 5.0
_LOGCAT_POLL = 0.25

# How long `background` waits for the app to stop being the resumed activity, and how often it asks.
# `input keyevent` returns before the transition lands, so the step waits on that condition (BE-0478).
_BACKGROUND_TIMEOUT = 10.0
_BACKGROUND_POLL = 0.1
_BACKGROUND_POLL_MAX = 0.5

# How long the pre-launch orientation reset waits for the window manager to hold the portrait
# rotation, and how often it reads (BE-0585).
_ROTATION_RESET_TIMEOUT = 5.0
_ROTATION_RESET_POLL = 0.1


def _reset_exit_info_poll(driver: base.Driver) -> None:
    """Let a genuinely fresh launch restore the driver's app-crash poll bound (BE-0424).

    `isinstance` against the narrow `AppCrashPollResettable` protocol, the same shape
    `SettledCacheInvalidator` is checked with two lines above each call site: a concrete-class check
    would silently stop working the moment the driver reaches here through a wrapper (`TracingDriver`
    installs protocol members as real attributes precisely so this kind of check keeps reading true).
    """
    if isinstance(driver, base.AppCrashPollResettable):
        driver.reset_exit_info_poll()


def _newest_tombstone(listing: str, launched_at: float) -> str | None:
    """The newest `/data/tombstones` entry modified at or after *launched_at*, or None (BE-0424).

    Both sides of the comparison are the *device's* own seconds-since-epoch — `stat -c "%Y"` here,
    `date +%s` when the marker was stamped — so this is a plain number comparison and never resolves
    a device-side rendering through the host's timezone, the rule the whole marker design turns on.

    On API 30+ (this item's own floor) `debuggerd` writes both `tombstone_NN` (text) and its
    protobuf sibling `tombstone_NN.pb`, and the `tombstone_*` glob this reads matches both — so the
    `.pb` file is skipped here rather than in the shell glob: a `cat` of binary protobuf through the
    redacting text path would either mangle it (`errors="replace"`) or raise, silently dropping the
    whole layer.
    """
    newest: tuple[float, str] | None = None
    for line in listing.splitlines():
        epoch, _, path = line.strip().partition(" ")
        if path.endswith(".pb"):
            continue
        try:
            mtime = float(epoch)
        except ValueError:
            continue
        if mtime >= launched_at and (newest is None or mtime > newest[0]):
            newest = (mtime, path.rsplit("/", 1)[-1])
    return newest[1] if newest is not None else None


class AndroidEnvironment:
    """The Android emulator lifecycle via `adb` (the adb backend's environment).

    `start` runs the adb sequence — boot-readiness wait → optional APK (re)install → `pm clear` for a
    clean state (the `erase` equivalent) → `am force-stop` → runtime-permission pre-grant (`pm grant`,
    BE-0210) → seeded photos (`runsOn.android.seedPhotos`) → `am start` (launch env forwarded as intent extras) → deeplink — and returns the `adb`
    driver. The lease-shaping methods mirror the iOS
    `_DeviceEnvironment`, over `adb` instead of `simctl`: the same seam, a different subprocess tool.
    Network is not observed *natively* (the adb driver declares no `NETWORK` capability), but the app
    reports its own exchanges to the host collector, which `bridge_collector` reaches over `adb reverse`
    (BE-0283) — the same app-side capture iOS relies on, so a `request` assertion is satisfied without a
    native monitor. Device control backs the subset Android can honor: `setLocation` over the
    emulator console on a local emulator (BE-0211) and through the app's in-app BajutsuAndroid receiver
    elsewhere (BE-0481), plus clipboard (BE-0233) and `push` (BE-0498) through BajutsuAndroid's
    receivers. `clearKeychain` stays the one unsupported operation, since Android has no keychain.
    """

    def __init__(
        self,
        actuator: str,
        serial: str,
        adb_run: adb.RunFn = adb.real_run,
        *,
        resident_factory: Callable[[], ResidentServerLike] | None = None,
        provision: ProvisionProfile | None = None,
        spawn: intervals.Spawn = intervals.spawn,
    ) -> None:
        self._actuator = actuator
        self._serial = serial
        # Whether the device is an emulator, read on the first start (BE-0518).
        self._emulator: bool | None = None
        # Whether the display is wider than tall in its natural orientation, read once per lease for
        # the orientation reset (BE-0585): every scenario on this device shares it.
        self._natural_landscape: bool | None = None
        self._run = adb_run
        # How pre-launch interval processes are spawned (adb screenrecord); injectable for tests.
        self._spawn = spawn
        # A video recording begun before the app launched, for the sink to adopt (video timing).
        self._prestarted_video: intervals.Interval | None = None
        # The app under test's package, stashed at `start()` so `app_crash_artifacts()` — which takes
        # no arguments — can bound its `logcat` extraction to this process (BE-0424).
        self._package: str | None = None
        # The device-clock instant of the most recent launch, in the two renderings its two consumers
        # need: the epoch (the tombstone mtime bound) and exit-info's own `timestamp=` form, handed to
        # the driver as a live read. Stamped before each of the three launch sites, never after.
        self._launch_marker: tuple[float, str] | None = None
        # The same instant in `logcat -t`'s own format, which is a third rendering again — `logcat`
        # reads a bare integer as a line count, and its format carries no year where exit-info's does,
        # so neither of the two above substitutes for it.
        self._logcat_marker: str | None = None
        # Whether `_pull_tombstone` is about to raise the device to root itself, so
        # `_restore_unroot` only drops a privilege level this call actually raised (BE-0424).
        self._rooted_here: bool = False
        # The per-app locale each package's start applied (None: the device's own), so an
        # `installApp` that uninstalls the package can pin the same one again (BE-0478).
        self._app_locales: dict[str, str | None] = {}
        # The last location each package mocked through its in-app receiver this lease (BE-0481): a
        # launch re-sends it, in case the providers did not survive the process that registered them,
        # and the lease's end clears and revokes it. Written before the grant, so a failed broadcast
        # is still undone.
        self._mock_locations: dict[str, tuple[float, float]] = {}
        # Undoes this lease's `setPosture` moves (BE-0584); None until the first pose.
        self._posture_restore: Callable[[], None] | None = None
        # Override the resident-server construction in tests; None uses the real, env-gated default.
        self._resident_factory = resident_factory
        self._resident: ResidentServerLike | None = None
        # Which resident-server APK pair this run has already installed, per serial (BE-0407 unit
        # 22). Lives here, not on the per-lease `ResidentServer`, because that is the whole point:
        # every lease after the first was putting back the same bytes it had just uninstalled.
        self._installed_resident_apks: dict[str, tuple[str, str]] = {}
        # A device provider's readiness report (BE-0236); the inert default is a locally-attached
        # device, so `start` runs the full boot wait / install unless a cloud provider says otherwise.
        self._provision = provision or ProvisionProfile()
        # A device group's members on this device (BE-0447): each package's driver, its own launch
        # marker, and the resident channel `start` opened, which every member's driver shares. The
        # launch inputs `start` was given are kept too, so a member's `foreground` launches it the way
        # `relaunch` would.
        self._channel: ResidentChannel | None = None
        # Why this lease's server did not start, for the run's evidence; None when it did or when the
        # run chose the dump path.
        self._channel_start_failure: str | None = None
        self._drivers: dict[str, base.Driver] = {}
        # The driver `start` returned: the one whose bound is `_launch_marker`. Told apart by identity,
        # not package, since an update journey's two builds share one package (BE-0447).
        self._primary_driver: base.Driver | None = None
        # Every driver handed out to a member, including one a same-package member displaced from
        # `_drivers`, so the front check reaches all of them (BE-0447).
        self._group_drivers: list[base.Driver] = []
        self._member_markers: dict[str, tuple[float, str] | None] = {}
        self._launch_inputs: tuple[ResolvedPreconditions, Mapping[str, str]] = (
            ResolvedPreconditions(),
            {},
        )

    def resolve_device(self, udid: str) -> str:
        return adb.resolve_serial(udid, self._run)

    def captures_video(self) -> bool:
        return False  # screenrecord is a driver-interval capture, not the record command's video

    def start(
        self,
        eff: Effective,
        pre: ResolvedPreconditions,
        *,
        extra_env: Mapping[str, str] | None = None,
        record_video_dir: Path | None = None,
        permissions: Mapping[str, str] | None = None,
    ) -> base.Driver:
        # The route's settings table decides what this launch may apply (BE-0467): a setting Android
        # cannot apply (a launch argument, an ungranted permission service) raises unless the target
        # ignores it, and an ignored one is dropped here.
        pre, permissions = enforce_settings(self._actuator, eff, pre, permissions, self._serial)
        android = require_android(eff)
        self._launch_inputs = (pre, dict(extra_env or {}))
        # `app_crash_artifacts()` takes no arguments, so this is the only route the `logcat` extraction
        # has to the package it must bound itself to (BE-0424).
        self._package = android.package
        e = adb.Env(self._serial, run=self._run)
        try:
            # A device provider that hands over an already-booted device / an already-installed build
            # lets us skip the boot wait and the install (BE-0236); the local provider leaves both
            # flags off, so a locally-attached device runs the full sequence exactly as before. Both
            # skips still fail loudly if the provider's claim is wrong: a not-actually-booted device
            # trips the very next `pm clear` / `am start`, and a genuinely-absent app has no launcher
            # activity, so `am start` → `resolve_activity` raises a clean DeviceError — a false profile
            # never degrades into a silent pass.
            if not self._provision.boot_ready:
                readiness.await_boot(e)
            # After the boot wait, so a device still coming up answers its properties, and before
            # anything is installed, cleared, or launched (BE-0518).
            self._require_kind(eff)
            if android.app_path and not self._provision.app_preinstalled:
                if not Path(android.app_path).exists():
                    raise adb.DeviceError(
                        f"subject.path not found: {android.app_path} (build the app first)"
                    )
                # Only where the data is going anyway. A clean reinstall may cross a signing key or
                # drop a component the old build had, and `install -r` cannot express either — but on
                # the keep-data path removing the package first would throw away exactly what that
                # path exists to preserve, so there `install -r` is left to fail loudly instead.
                if pre.reinstall != "overwrite":
                    e.uninstall(android.package)
                e.install(android.app_path)
            # `pm clear` is the clean-state reset (fresh app data); skip it only on an explicit
            # `overwrite` reinstall, matching iOS's "keep data" overwrite path.
            if pre.reinstall != "overwrite":
                e.clear(android.package)
            e.force_stop(android.package)  # clean start so readiness reflects the new launch
            self._reset_orientation(e, eff)
            # Grant runtime permissions after `pm clear` (which resets grants) but before launch, so
            # a permission prompt never blocks the scenario — deterministic, no timing (BE-0210).
            e.grant_permissions(android.package, android.grant_permissions)
            # The per-scenario field (BE-0276), applied the same way: after clear, before launch.
            # Layers on top of the config-level grant above — a scenario can revoke a config-granted
            # permission to exercise the denied-path flow.
            if permissions:
                e.apply_permissions(android.package, permissions)
            self._apply_app_locale(e, android.package, pre.locale or android.locale)
            # The seed directory is the run's own, so seeding needs no wipe and runs on every
            # reinstall level. An empty list still empties what an earlier scenario seeded.
            e.add_media(pre.seed_photos)
            launch_env: Mapping[str, str] = {
                **eff.launch_env,
                **pre.launch_env,
                **(extra_env or {}),
            }
            # Start the scenario video now — the device is up and the app installed, but not yet
            # launched — so the recording spans the app's cold start rather than missing it.
            self._prestart_video(record_video_dir)
            try:
                # Stamped *before* `e.launch`, never after (BE-0424): `e.launch` is `am start -W`,
                # whose `-W` waits for the launch to complete, so a marker taken once it returns has
                # already been passed by a startup crash — and would then reject that crash's own
                # `logcat` block and exit-info entry, both timestamped before it.
                self._stamp_launch_marker()
                e.launch(android.package, launch_env)
                if pre.deeplink is not None:
                    e.open_url(pre.deeplink, android.package)
            except BaseException:
                self._stop_prestarted_video()  # a failed launch must not leak the screenrecord
                raise
        except subprocess.CalledProcessError as exc:
            raise adb.device_error(exc) from exc
        except OSError as exc:
            # adb itself could not be run (e.g. missing from PATH) — surface it as a clean
            # DeviceError (exit 2) rather than an unhandled traceback or a spin to the boot deadline.
            raise adb.DeviceError(
                f"could not run adb ({exc}); is Android platform-tools installed and on PATH?"
            ) from exc
        # The resident read channel drives whatever app is now on screen (BE-0245); a server that
        # cannot start degrades to `uiautomator dump` rather than failing the lease. A named
        # `driver.runner.apkDir` with a missing APK, and a protocol mismatch, do fail it (BE-0563).
        try:
            self._channel = self._begin_resident(
                apk_dir=android.resident_apk_dir,
                native_z=android.native_z,
                read_retries=android.resident_read_retries,
                restart=android.resident_restart,
            )
        except BaseException:
            self._stop_prestarted_video()  # a failed lease must not leak the screenrecord
            raise
        # A live read, not a value frozen at construction — the same seam `fetch_clock` uses — so a
        # mid-scenario `relaunch` moves the bound the driver compares against (BE-0424).
        driver = self._driver_for(android.package, launched_at=lambda: self._launch_marker)
        self._drivers = {android.package: driver}
        self._group_drivers = []
        self._primary_driver = driver
        return driver

    def _require_kind(self, eff: Effective) -> None:
        """Refuse a device of another kind than the target's `runsOn.android.kind` (BE-0518).

        It runs before anything is installed, cleared, or launched.

        Without it a target meant for a phone would pass against an emulator, an environment its
        author did not choose. Read once: every member of a group shares this device.
        """
        if self._emulator is None:
            try:
                self._emulator = adb.Env(self._serial, run=self._run).is_emulator()
            except subprocess.CalledProcessError as exc:
                raise adb.device_error(exc) from exc
            except FileNotFoundError as exc:
                raise adb.DeviceError(
                    f"adb not found ({exc}): cannot read whether {self._serial} is an emulator"
                ) from exc
        found = "emulator" if self._emulator else "device"
        wanted = require_android(eff).device_kind
        if found != wanted:
            raise adb.DeviceError(
                f"{self._serial} is {'an emulator' if self._emulator else 'a physical device'}, but "
                f"target {eff.target!r} runs on runsOn.android.kind {wanted}; set "
                f"runsOn.android.kind: {found} to run it here"
            )

    def _driver_for(
        self, package: str, *, launched_at: Callable[[], tuple[float, str] | None]
    ) -> base.Driver:
        channel = self._channel
        return backends.make_driver(
            self._actuator,
            self._serial,
            backends.AdbDeps(
                fetch_hierarchy=channel.fetch if channel is not None else None,
                fetch_clock=channel.clock if channel is not None else None,
                act=channel.act if channel is not None else None,
                channel_recovery=channel.recovery if channel is not None else None,
                channel_start_failure=self._channel_start_failure,
                type_on_device=channel.type_text if channel is not None else None,
                keys_on_device=channel.press_keys if channel is not None else None,
                set_picker_value=channel.set_picker_value if channel is not None else None,
                gesture_on_device=channel.gesture if channel is not None else None,
                render_grid_on_device=channel.render_grid if channel is not None else None,
                package=package,
                api_level=self._read_api_level(),
                launched_at=launched_at,
            ),
        )

    def _apply_app_locale(self, e: adb.Env, package: str, locale: str | None) -> None:
        """Pin *package*'s per-app language to *locale*, or clear one an earlier run left (BE-0478).

        The level is read on every start, whatever `apiLevel` states: a reused emulator can carry a
        per-app locale from an earlier scenario or an earlier invocation, so an unset locale resets it
        on API level 33 and later. An unreadable level fails a run that names a locale, and only warns
        in one that names none, keeping the tolerance `_read_api_level` has for exit detection.
        """
        self._app_locales[package] = locale
        api_level = self._read_api_level()
        if locale is None and api_level is None:
            logger.warning(
                "could not read the API level of %s; skipping the per-app locale reset for %s, so a "
                "per-app locale an earlier run left may still apply",
                self._serial,
                package,
            )
            return
        e.apply_app_locale(package, locale, api_level)

    def _read_api_level(self) -> int | None:
        """The device's SDK level, or None when it cannot be read (BE-0424).

        Nothing else in this codebase tracks it. The driver needs it because `ApplicationExitInfo`
        does not exist below API 30, and an unreadable level fails the probe closed rather than
        letting it poll for a signal the device may never report.
        """
        try:
            return int(self._run(adb.get_prop_cmd(self._serial, "ro.build.version.sdk")).strip())
        except (subprocess.CalledProcessError, OSError, ValueError):
            return None

    def _stamp_launch_marker(self) -> None:
        """Record the device-clock instant of the launch about to happen, in all three renderings.

        One `date` read, split on the host into the epoch (the tombstone mtime bound), the exit-info
        `timestamp=` rendering, and `logcat -t`'s — see `adb.launch_marker_cmd` for why one read
        rather than three, and why no rendering is derived from another on the host. A read that
        fails leaves the marker unset, which makes every consumer answer "cannot confirm" (BE-0424).
        """
        self._launch_marker, self._logcat_marker = self._read_launch_marker()

    def _read_launch_marker(self) -> tuple[tuple[float, str] | None, str | None]:
        """One device-clock read, as `(launch marker, logcat marker)`; both None when it fails."""
        try:
            fields = self._run(adb.launch_marker_cmd(self._serial)).strip().split("|")
        except (subprocess.CalledProcessError, OSError):
            return None, None
        if len(fields) != _LAUNCH_MARKER_FIELDS:
            return None, None
        epoch, exit_info_stamp, logcat_stamp = fields
        try:
            return (float(epoch), exit_info_stamp), logcat_stamp
        except ValueError:
            return None, None

    def _begin_resident(
        self,
        *,
        apk_dir: str | None = None,
        native_z: bool = False,
        read_retries: int = 1,
        restart: bool = True,
    ) -> ResidentChannel | None:
        """Start the resident server for this lease, or None to read via `uiautomator dump`."""
        self._channel_start_failure = None
        server = self._make_resident(
            apk_dir=apk_dir, native_z=native_z, read_retries=read_retries, restart=restart
        )
        if server is None:
            return None
        from bajutsu.common.drivers.adb import AdbResidentError

        try:
            channel = server.start()
        except AdbResidentError as exc:
            logger.warning(
                "resident UI Automator server unavailable (%s); reading via `uiautomator dump`, "
                "actuating via coordinates",
                exc,
            )
            self._channel_start_failure = str(exc)
            return None
        self._resident = server
        return channel

    def _make_resident(
        self,
        *,
        apk_dir: str | None = None,
        native_z: bool = False,
        read_retries: int = 1,
        restart: bool = True,
    ) -> ResidentServerLike | None:
        if self._resident_factory is not None:
            return self._resident_factory()
        from bajutsu.common.backend_cli.adb_resident import (
            SERVER_APK_NAME,
            TEST_APK_NAME,
            ResidentServer,
            server_apks_built,
        )
        from bajutsu.common.backend_cli.adb_resident._shared import _SERVER_APK, _TEST_APK

        override = os.environ.get(_RESIDENT_ENV, "").strip().lower()
        if override in {"0", "false", "no"}:
            # Explicit opt-out: reads go through `uiautomator dump` and gestures inject a coordinate —
            # the declared degraded mode, not a silent one (BE-0339 Unit 4), logged at the same level
            # as the "selected" branch below rather than louder, since opting out is an ordinary
            # configuration choice, not a fault.
            logger.debug(
                "%s=%s: reading via `uiautomator dump`, actuating via coordinates",
                _RESIDENT_ENV,
                override,
            )
            return None
        # A named directory is a request for that runner, so a missing file stops the run: reading
        # via `uiautomator dump` instead would hide the mistake (BE-0563).
        named = apk_dir is not None
        server_apk, test_apk = _SERVER_APK, _TEST_APK
        if apk_dir is not None:
            server_apk = Path(apk_dir) / SERVER_APK_NAME
            test_apk = Path(apk_dir) / TEST_APK_NAME
            for apk in (server_apk, test_apk):
                if not apk.is_file():
                    raise adb.DeviceError(f"driver.runner.apkDir: {apk} not found")
        # Default-on by APK presence: route reads through the resident server whenever it is built.
        # A truthy override forces it on even before a build (start() then degrades loudly to dump).
        forced_on = override in {"1", "true", "yes"}
        if not named and not forced_on and not server_apks_built():
            logger.debug(
                "resident UI Automator server APKs not built; reading via `uiautomator dump`, "
                "actuating via coordinates (BE-0339 Unit 4)"
            )
            return None
        # The choice now flips on whatever is built on disk, not an explicit flag, so log which
        # channel it landed on (and why) — otherwise a stale local build silently switching a run
        # onto the resident channel is invisible without inspecting build-output paths.
        logger.debug(
            "resident UI Automator channel selected (%s)",
            "driver.runner.apkDir"
            if named
            else f"{_RESIDENT_ENV} override"
            if forced_on
            else "server APKs built",
        )
        # `_installed_resident_apks` outlives the lease this server is built for, so a run's later
        # leases can skip putting the very same APK pair back on the device (BE-0407 unit 22).
        return ResidentServer(
            self._serial,
            run=self._run,
            installed=self._installed_resident_apks,
            native_z=native_z,
            read_retries=read_retries,
            restart=restart,
            server_apk=server_apk,
            test_apk=test_apk,
        )

    def device_catalog(self) -> dict[str, dict[str, str]]:
        return adb.device_catalog(self._run)

    def observes_network_via_driver(self) -> bool:
        # No native network monitor to actuate, so the app reports each exchange to the host
        # collector over `bridge_collector`'s `adb reverse` tunnel instead (BE-0283) — the same
        # external-receiver shape as iOS, and a real capture rather than a mocked one.
        return False

    def collector_host(self, eff: Effective) -> CollectorHost:  # noqa: ARG002  # Environment shape
        return (
            CollectorHost()
        )  # `adb reverse` makes the host's loopback the emulator's (`bridge_collector`)

    def reach_device_port(self, eff: Effective, port: int) -> tuple[int, Callable[[], None]]:  # noqa: ARG002  # Environment shape
        return port, lambda: None  # nothing between the host and the port to bridge

    def webview_source(self, eff: Effective) -> WebViewSource:
        # The WebView already serves CDP on its own DevTools socket, so the app binds no port and
        # learns none: `CdpDomSource` forwards the socket per `web:` block instead (BE-0482).
        source = CdpDomSource(self._serial, require_android(eff).package, self._run)
        return WebViewSource(source, None, NO_WEBVIEW_SOURCE.release)

    def mirrors_collector_port_on_device(self) -> bool:
        # `bridge_collector`'s `adb reverse tcp:<port> tcp:<port>` binds the same number inside the
        # guest, so the collector's port must be one the emulator can bind too.
        return True

    def records_video_up_front(self) -> bool:
        # Begin `screenrecord` before the app launches so its cold start is captured; the sink adopts
        # the running interval (`_prestart_video` / `prestarted_intervals`) instead of the driver's
        # on-demand `driver_interval("video")`. The pool reads this to wire `record_video_dir` in.
        return True

    def request_prestart(self, request: Prestart) -> None:
        """Ignored: only the XCUITest Simulator's warm path prestarts on request (BE-0586)."""

    def prestarted_intervals(self) -> list[intervals.Interval]:
        """Interval captures begun during `start()`, before the app launched, for the sink to adopt.

        Holds the scenario video started before launch (the adb twin of the iOS path), so the app's
        cold start is recorded; empty when no video was requested.
        """
        return [self._prestarted_video] if self._prestarted_video is not None else []

    def _prestart_video(self, record_video_dir: Path | None) -> None:
        """Begin the scenario video (`adb screenrecord`) before the app launches; None records nothing.

        The device-side recording is adopted by the sink at scenario start and pulled to the artifact
        path on stop (`intervals.adopt` wrapping `start_screenrecord`'s pull). Filed under the serial
        so concurrent device lanes writing into the shared dir never collide. `confirm_started`
        makes this block until the device-side process is confirmed (or the confirmation times out)
        — this call sits immediately before `start()`'s `e.launch(...)`, with nothing running
        concurrently, so that wait lands on the scenario's critical path.
        """
        if record_video_dir is None:
            return
        self._prestarted_video = intervals.start_screenrecord(
            self._serial,
            record_video_dir / f"prestart-{self._serial}.mp4",
            spawn=self._spawn,
            run=self._run,
            confirm_started=True,
        )

    def _stop_prestarted_video(self) -> None:
        """Finalize and discard a pre-started recording after a *failed* launch.

        Only the failure path calls this: on success the sink adopts the running interval. A launch
        that fails after `_prestart_video` would otherwise leave `screenrecord` running — leaking the
        local `adb shell` client and the device-side recording (up to its ~180s cap) plus the temp
        file — so stop it (finalizing the device side) and drop the orphan file. Best-effort: a
        cleanup error must not mask the launch error being re-raised.
        """
        interval = self._prestarted_video
        if interval is None:
            return
        self._prestarted_video = None
        with contextlib.suppress(Exception):
            interval.stop().unlink(missing_ok=True)

    def hook_collector(self, driver: base.Driver, scenario: Scenario) -> Collector:
        raise NotImplementedError("the adb backend does not observe network via the driver")

    def bridge_collector(self, port: int) -> Callable[[], None]:
        # The emulator's 127.0.0.1 is its own loopback, not the host's, so tunnel the collector port
        # back to the host with `adb reverse` — the injected BAJUTSU_COLLECTOR URL then resolves
        # on-device unchanged (BE-0283). The reverse-direction twin of the resident server's
        # forward_cmd (host → device); here the device reaches out to the host.
        try:
            self._run(adb.reverse_cmd(self._serial, port))
        except subprocess.CalledProcessError as exc:
            raise adb.device_error(exc) from exc
        except OSError as exc:
            # adb itself could not be run — surface a clean DeviceError, as start() does above,
            # rather than let a raw OSError escape lease().
            raise adb.DeviceError(
                f"could not run adb ({exc}); is Android platform-tools installed and on PATH?"
            ) from exc

        def remove() -> None:
            # Best-effort teardown: a failed remove (the device already gone) must not mask the
            # lease's own outcome, so it's swallowed rather than raised — but logged (mirroring
            # _begin_resident's degrade-with-a-log-line below), so a genuinely stuck tunnel is still
            # visible to someone debugging a flaky Android lane rather than silently invisible.
            try:
                self._run(adb.reverse_remove_cmd(self._serial, port))
            except (subprocess.CalledProcessError, OSError) as exc:
                logger.warning("adb reverse --remove failed for port %d: %s", port, exc)

        return remove

    def relauncher(
        self,
        eff: Effective,
        scenario: Scenario,
        driver: base.Driver,
        *,
        extra_env: Mapping[str, str] | None = None,
    ) -> RelaunchFn:
        package = require_android(eff).package
        e = adb.Env(self._serial, run=self._run)
        pre = resolve_preconditions(eff, scenario.preconditions)

        def relaunch(opts: Relaunch) -> None:
            e.force_stop(package)  # restart only the app; the device is not rebooted
            launch_env = {
                **eff.launch_env,
                **pre.launch_env,
                **(extra_env or {}),
                **(opts.env or {}),
            }
            # Before the launch, per `start` (BE-0424) — and this driver's own bound: a device-group
            # member's relaunch must not move the primary's, even when the two share a package
            # (BE-0447).
            if driver is self._primary_driver:
                self._stamp_launch_marker()
            else:
                self._member_markers[package] = self._read_launch_marker()[0]
            e.launch(package, launch_env)
            self._resend_mock_location(e, package)
            # `force_stop`/`launch` replace the screen through `adb.Env`, never through the driver's
            # own actuators — the one door `AdbDriver._settled_key` needs closed that its actuators
            # cannot close themselves (`base.SettledCacheInvalidator`, BE-0351).
            if isinstance(driver, base.SettledCacheInvalidator):
                driver.invalidate_settled_cache()
            # A genuinely fresh launch, so the app-crash probe's exit-info bound is worth paying
            # again — a separate seam from the cache invalidation above, which every ordinary gesture
            # also triggers and which would therefore clear this latch far too eagerly (BE-0424).
            _reset_exit_info_poll(driver)
            readiness.await_ready(driver, ready_sel=eff.start_when, id_namespaces=eff.id_namespaces)

        return relaunch

    def controller(self, eff: Effective) -> DeviceControl | None:
        # The subset Android can honor (setLocation over the console on a local emulator and over the
        # app's in-app receiver elsewhere, BE-0481, + clipboard and `push` over BajutsuAndroid's
        # receivers, BE-0233 / BE-0498, + `foreground` and `background` through this environment,
        # BE-0447 / BE-0478, + the status bar over the demo mode); `clearKeychain` raises
        # UnsupportedAction, and preflight
        # (BE-0212) rejects it up front from the adb capability set. The in-app broadcasts address
        # the app under test, so the package is threaded through.
        package = require_android(eff).package

        def record_mock_location(lat: float, lon: float) -> None:
            self._mock_locations[package] = (lat, lon)

        return android_device_control(
            self._serial,
            package,
            self._run,
            foreground=lambda: self._foreground(eff),
            background=lambda: self._background(eff),
            record_mock_location=record_mock_location,
            on_rotate=self._forget_viewports,
            on_posed=self._forget_geometry,
            record_posture_restore=self._record_posture_restore,
        )

    def _forget_viewports(self) -> None:
        """Drop every driver's cached screen size: the device turned for each one (BE-0585)."""
        # A driver a new build displaced is still the one its own lease reads through (BE-0447).
        for driver in [*self._group_drivers, *self._drivers.values()]:
            if isinstance(driver, base.ViewportCache):
                driver.forget_viewport()

    def _forget_geometry(self) -> None:
        """Drop everything the drivers cached about a screen the hinge replaced (BE-0584)."""
        # The other screen of a foldable has its own natural orientation.
        self._natural_landscape = None
        self._forget_viewports()
        for driver in [*self._group_drivers, *self._drivers.values()]:
            if isinstance(driver, base.SettledCacheInvalidator):
                driver.invalidate_settled_cache()

    def _record_posture_restore(self, restore: Callable[[], None]) -> None:
        # The first record holds the lease's starting posture; a later control saw a posed one.
        if self._posture_restore is None:
            self._posture_restore = restore

    def _can_rotate(self, eff: Effective) -> bool:
        """Whether this route advertises `setOrientation`, so a scenario starts it in portrait (BE-0585)."""
        route = route_for(self._actuator, eff)
        return route is not None and (
            base.Capability.DC_ORIENTATION in backends.capabilities_for_route(route)
        )

    def _reset_orientation(self, e: adb.Env, eff: Effective) -> None:
        """Turn the device to `portrait` before the scenario launches its app (BE-0585).

        Only on a route that advertises `setOrientation`. Checks the requested rotation, not the
        applied one: the launcher in front may lock the display, and an app that supports landscape
        alone must still launch. Auto-rotation stays off, so the device holds the orientation for the
        scenario.
        """
        if not self._can_rotate(eff):
            return
        if self._natural_landscape is None:
            try:
                self._natural_landscape = e.display_rotation().natural_landscape
            except adb.DeviceTimeout:
                raise  # a wedged host is a device fault, not a verdict on this step
            except adb.DeviceError as exc:
                # A level whose dump this cannot read skips the reset: failing here would stop every
                # scenario, including those that never rotate, while a `setOrientation` step still
                # fails on the same read.
                logger.debug("skipping the orientation reset: %s", exc)
                return
        wanted = adb.rotation_for("portrait", natural_landscape=self._natural_landscape)
        e.lock_rotation(wanted)
        # The window manager reads the setting through its own observer, after `settings put` returns.
        held = -1
        for _ in base.deadline_ticks(_ROTATION_RESET_TIMEOUT, _ROTATION_RESET_POLL):
            held = e.display_rotation().user_rotation
            if held == wanted:
                return
        raise adb.DeviceError(
            f"the device did not take the portrait rotation before the scenario "
            f"(user_rotation reads {held}, wanted {wanted})"
        )

    def _resend_mock_location(self, e: adb.Env, package: str) -> None:
        """Mock *package*'s recorded location again after a launch, as the emulator would keep it.

        The providers survived a force-stop and relaunch on an API 34 emulator, but nothing promises
        that elsewhere, and an `installApp` that uninstalls the package takes its grant along. The
        re-send is idempotent, so it costs one broadcast where the mock did survive. `launch` waits
        for the activity (`am start -W`), so the in-app receiver is registered by now.
        """
        if (location := self._mock_locations.get(package)) is not None:
            e.set_mock_location(package, *location)

    def _release_mock_location(self, e: adb.Env, package: str) -> None:
        """Undo *package*'s mock location at the end of its lease, before its app is stopped.

        The revoke runs even when the clear fails, so the app cannot mock afterward. Neither failure
        fails the run: the scenario's verdict is decided by now.
        """
        if self._mock_locations.pop(package, None) is None:
            return
        undo_steps: tuple[tuple[str, Callable[[], None]], ...] = (
            ("clear the mock location", lambda: self._clear_mock_location(e, package)),
            ("revoke the mock-location app-op", lambda: e.revoke_mock_location(package)),
        )
        for what, undo in undo_steps:
            try:
                undo()
            except (adb.DeviceError, subprocess.CalledProcessError, OSError) as exc:
                logger.warning("could not %s for %s on %s: %s", what, package, self._serial, exc)

    def _clear_mock_location(self, e: adb.Env, package: str) -> None:
        """Clear *package*'s test providers, launching the app first when it is no longer running.

        The receiver registers at run time, so a scenario that ends with the app stopped or crashed
        leaves no one to answer the clear. The providers outlive that process, and neither revoking
        the app-op nor the shell (`cmd location`, which lacks the mock-location app-op) removes them,
        so the app is launched to clear them itself; without that the next scenario on the device
        would start at the mocked location.
        """
        if not self._running(package):
            e.launch(package, {})
        e.clear_mock_location(package)

    def _background(self, eff: Effective) -> None:
        """Press Home, then wait until *eff*'s app no longer holds the resumed activity (BE-0478).

        The app keeps its process, so the exit poll reports nothing and a later `foreground` resumes
        it. Without the wait, a `visual` check right after the step could still capture the app on a
        slow emulator.

        Raises:
            UnsupportedAction: The app was still the resumed activity when the wait ran out.
        """
        package = require_android(eff).package
        e = adb.Env(self._serial, run=self._run)
        try:
            e.home()
            for _ in base.deadline_ticks(
                _BACKGROUND_TIMEOUT, _BACKGROUND_POLL, _BACKGROUND_POLL_MAX
            ):
                if package not in e.resumed_packages():
                    break
            else:
                raise base.UnsupportedAction(
                    f"background: {package} was still in front {_BACKGROUND_TIMEOUT:g}s after Home"
                )
        except subprocess.CalledProcessError as exc:
            raise adb.device_error(exc) from exc
        except adb.DeviceTimeout:
            raise  # a wedged host is a device fault, not a verdict on this step
        except adb.DeviceError as exc:
            # An unreadable dump fails the step that relies on it, like a wait that runs out.
            raise base.UnsupportedAction(f"background: {exc}") from exc
        driver = self._drivers.get(package)
        if isinstance(driver, base.SettledCacheInvalidator):
            driver.invalidate_settled_cache()

    def _foreground(self, eff: Effective) -> None:
        """Bring *eff*'s app to the front, launching it the way `relaunch` would if it is not running.

        A running app is only brought forward (`am start` resumes its task, clearing nothing). One
        that is not running gets `relaunch`'s launch without the terminate: the same launch env,
        a fresh launch marker, and the settle-cache and exit-info resets. Either way the step waits,
        on a condition, until the app's own tree is the one on screen (BE-0447).
        """
        package = require_android(eff).package
        e = adb.Env(self._serial, run=self._run)
        driver = self._drivers.get(package)
        resumed = self._running(package)
        try:
            if resumed:
                e.launch(package, {})
            elif driver is self._primary_driver:
                pre, extra_env = self._launch_inputs
                self._stamp_launch_marker()
                e.launch(package, {**eff.launch_env, **pre.launch_env, **extra_env})
                self._resend_mock_location(e, package)
                if driver is not None:
                    _reset_exit_info_poll(driver)
            else:
                self._launch_member(e, eff, package)
                if driver is not None:
                    _reset_exit_info_poll(driver)
        except subprocess.CalledProcessError as exc:
            raise adb.device_error(exc) from exc
        if driver is None:
            return
        if isinstance(driver, base.SettledCacheInvalidator):
            driver.invalidate_settled_cache()
        # `startWhen` names the app's launch screen, so it gates a launch alone: a resumed app comes
        # back on whatever screen it left, and waiting there for the launch screen would time out.
        result = readiness.await_ready(
            driver,
            ready_sel=None if resumed else eff.start_when,
            id_namespaces=eff.id_namespaces,
        )
        if not result.ready:
            # The step that was to bring the app up fails itself, rather than passing and leaving
            # the next step to fail against whatever is in front.
            raise base.AppNotInFront(f"foreground: {package} did not come to the front in time")

    def _running(self, package: str) -> bool:
        # toybox `pidof` exits 1 on no match, so "not running" arrives as an error (`pidof_cmd`).
        try:
            return bool(self._run(adb.pidof_cmd(self._serial, package)).strip())
        except (subprocess.CalledProcessError, OSError):
            return False

    def teardown(self, driver: base.Driver, eff: Effective) -> None:  # noqa: ARG002  # Environment shape
        # Stop the resident server first (BE-0245) so no instrumentation is left running on the device,
        # then force-stop the app — this runs in the run's finally, so it fires on failure/interrupt too.
        if self._resident is not None:
            self._resident.stop()
            self._resident = None
        e = adb.Env(self._serial, run=self._run)
        if self._posture_restore is not None:
            restore, self._posture_restore = self._posture_restore, None
            restore()
        # Every package still recorded, while its process lives (BE-0481): a device-group member
        # whose `end_member` already ran has left the record. Each is stopped too, since the clear
        # may have launched it.
        recorded = list(self._mock_locations)
        try:
            for package in recorded:
                self._release_mock_location(e, package)
        finally:
            for package in dict.fromkeys([*recorded, require_android(eff).package]):
                e.force_stop(package)

    def start_member(
        self,
        eff: Effective,  # Environment shape
        pre: ResolvedPreconditions,
        *,
        extra_env: Mapping[str, str] | None = None,  # noqa: ARG002
        permissions: Mapping[str, str] | None = None,
        install: bool = True,
    ) -> base.Driver:
        # The resident channel dumps whichever app is in front, so one channel serves every member:
        # each gets its own driver over it, bound to its own package (BE-0447). `start` already ran
        # the device-wide part (boot, the erase-equivalent clears of the first member), so this
        # never clears an app it did not install itself. The member's own target decides which of its
        # settings this route may apply, exactly as `start` does (BE-0467).
        self._require_kind(eff)
        pre, permissions = enforce_settings(self._actuator, eff, pre, permissions, self._serial)
        android = require_android(eff)
        e = adb.Env(self._serial, run=self._run)
        try:
            if install:
                self._install_for_start(e, android.package, android.app_path, pre)
                e.force_stop(android.package)  # a fresh launch, so readiness reflects this start
            e.grant_permissions(android.package, android.grant_permissions)
            if permissions:
                e.apply_permissions(android.package, permissions)
            self._apply_app_locale(e, android.package, pre.locale or android.locale)
            self._launch_member(e, eff, android.package)
        except subprocess.CalledProcessError as exc:
            raise adb.device_error(exc) from exc
        package = android.package
        driver = self._driver_for(package, launched_at=lambda: self._member_markers.get(package))
        # Two builds of one app share a package, so the driver this one displaces from the map is
        # still the one its own lease reads through: it is remembered, and takes the check too.
        if (displaced := self._drivers.get(package)) is not None:
            self._group_drivers.append(displaced)
        self._drivers[package] = driver
        self._group_drivers.append(driver)
        # Two apps now share the screen: every member's driver must refuse a read of another's tree.
        for member in [*self._group_drivers, *self._drivers.values()]:
            _require_front_app(member)
        return driver

    def _install_for_start(
        self, e: adb.Env, package: str, app_path: str | None, pre: ResolvedPreconditions
    ) -> None:
        # Android has no device-wide wipe: `erase` is each app's own uninstall and `pm clear`, as in
        # `start`. Clearing this member's package never touches another member's data.
        fresh = pre.reinstall != "overwrite"
        if app_path and not self._provision.app_preinstalled:
            if not Path(app_path).exists():
                raise adb.DeviceError(f"subject.path not found: {app_path} (build the app first)")
            if fresh:
                e.uninstall(package)
            e.install(app_path)
        if fresh:
            e.clear(package)

    def _launch_member(self, e: adb.Env, eff: Effective, package: str) -> None:
        pre, extra_env = self._launch_inputs
        launch_env = {**eff.launch_env, **pre.launch_env, **extra_env}
        # Stamped before the launch, per `start` (BE-0424): this member's own crash bound.
        self._member_markers[package] = self._read_launch_marker()[0]
        e.launch(package, launch_env)
        self._resend_mock_location(e, package)

    def install_member(self, eff: Effective, *, keep_data: bool) -> None:  # Environment shape
        # Explicit, so never skipped: the scenario asked for this build now (BE-0447). The running
        # process stops first, so the step's outcome does not depend on whether the install kills it.
        android = require_android(eff)
        if not android.app_path or not Path(android.app_path).exists():
            raise adb.DeviceError(
                f"subject.path not found: {android.app_path} (build the app first)"
            )
        e = adb.Env(self._serial, run=self._run)
        try:
            e.force_stop(android.package)
            if not keep_data:
                e.uninstall(android.package)
            e.install(android.app_path)
            if not keep_data:
                # The uninstall took the config's runtime grants with it; re-grant them the way
                # `start` does after `pm clear`, so no prompt blocks a later step (BE-0210).
                e.grant_permissions(android.package, android.grant_permissions)
                # It took the per-app locale too, so the start's choice is pinned again (BE-0478).
                if (locale := self._app_locales.get(android.package)) is not None:
                    self._apply_app_locale(e, android.package, locale)
        except subprocess.CalledProcessError as exc:
            error = adb.device_error(exc)
            if "INSTALL_FAILED_VERSION_DOWNGRADE" in f"{exc.output or ''}{exc.stderr or ''}":
                raise adb.DeviceError(
                    f"installApp {android.package}: Android refuses to install an older build over "
                    "a newer one while keeping its data — use keepData: false for a downgrade"
                ) from exc
            raise error from exc

    def end_member(self, driver: base.Driver, eff: Effective) -> None:
        package = require_android(eff).package
        # Two builds of one app share a package, so only this member's own driver leaves the map.
        if self._drivers.get(package) is driver:
            del self._drivers[package]
        e = adb.Env(self._serial, run=self._run)
        try:
            self._release_mock_location(e, package)
        finally:
            e.force_stop(package)

    def has_reusable_resident(self) -> bool:
        # The UI Automator read channel (BE-0245) is torn down per lease; amortizing it across leases
        # is out of scope for BE-0291 (which targets the XCUITest runner's cold startup).
        return False

    def request_device_replacement(self) -> None:
        # Nothing to serve the request with: an emulator or handset is brought up out of band, and
        # the wedge shape BE-0354 escalates for is the XCUITest runner channel's, which this backend
        # has no counterpart to. Restarting the emulator process stays the separate follow-up BE-0353
        # named. The crash retry keeps its forced-erase rung here, unchanged.
        return None

    def replaced_device(self) -> str | None:
        # An adb device (emulator or handset) is brought up out of band, so this lifecycle never
        # creates one to replace it.
        return None

    def take_crash_snapshot(self) -> Callable[[], list[tuple[str, bytes]]]:
        # This backend spawns no host-side resident whose output it captures: the UI Automator server
        # runs on the device and its failures reach the driver directly, so there is no host log or
        # crash report of its own to copy into the scenario's directory (BE-0421).
        return list

    def app_crash_artifacts(self) -> list[tuple[str, bytes]]:
        """The `logcat` crash block for the app under test's own crash (BE-0424).

        The always-available layer: it needs no elevated access and touches no channel a later step
        in this scenario still needs, which is what makes it safe to call the moment the crash is
        confirmed. The tombstone layer is `app_crash_tombstone()` instead, for exactly that reason.

        Nothing is cleared. The crash buffer is device-global and persists across launches, so
        `scripts/collect_android_diagnostics.sh`'s end-of-job sweep still needs everything before this
        launch; the `-t` bound is what keeps a stale crash out without destroying it.
        """
        try:
            return self._logcat_crash()
        except Exception as exc:  # noqa: BLE001  # crash evidence is optional and cannot change the verdict
            logger.debug("android: the app-crash logcat extraction failed (%s)", exc, exc_info=True)
            return []

    def _logcat_crash(self) -> list[tuple[str, bytes]]:
        """Poll the crash buffer for a block belonging to this app since this launch (BE-0424)."""
        if self._package is None or self._logcat_marker is None:
            return []
        for _ in base.deadline_ticks(_LOGCAT_TIMEOUT, _LOGCAT_POLL):
            # Re-dumped rather than trusted on one `-d` snapshot: `crash_dump` writes a native
            # `>>> <process> <<<` block only *after* the death `pidof` already reported, the same
            # asynchrony the driver's own exit-info poll exists to close.
            try:
                text = self._run(adb.logcat_crash_dump_cmd(self._serial, self._logcat_marker))
            except (subprocess.CalledProcessError, OSError):
                return []
            block = adb.extract_crash_block(text, self._package)
            if block is not None:
                return [("logcat-crash.txt", block.encode())]
        return []

    def app_crash_tombstone(self) -> list[tuple[str, bytes]]:
        """The native tombstone for the same crash, best-effort and root-gated (BE-0424).

        Called only from `pipeline.py`'s post-return scan. `adb root` restarts `adbd`, which kills the
        resident server's `am instrument -w` session and drops BE-0283's `adb reverse` tunnel — so
        firing it mid-scenario would make every outcome still to come raise `BackendCrashError`
        against a dead channel and discard the whole `RunResult`. Neither is re-established here:
        nothing later in this lease needs them, and `start()` rebuilds both from scratch on the next
        one regardless.

        A real device, a user build, or a refused `adb root` all resolve to skipping this layer
        silently. The event is still reported and `logcat-crash.txt` still lands; what is lost is the
        native-frame detail a managed-code crash never needed in the first place.
        """
        if self._launch_marker is None:
            return []
        try:
            return self._pull_tombstone(self._launch_marker[0])
        except Exception as exc:  # noqa: BLE001  # crash evidence is optional and cannot change the verdict
            logger.debug("android: the tombstone pull failed (%s)", exc, exc_info=True)
            return []
        finally:
            self._restore_unroot()

    def _pull_tombstone(self, launched_at: float) -> list[tuple[str, bytes]]:
        """`adb root`, then the newest tombstone written at or after *launched_at* (BE-0424)."""
        # Only restore what this method changed: a device an outer harness already rooted (the
        # `e2e` / `e2e-conformance` targets both do, for a whole session) must keep its root, or
        # every later scenario's `AdbDriver._rooted()` caches the wrong answer (BE-0424).
        # Reset first and set only once the probe has answered "not root": a probe that raises
        # leaves the privilege level unknown, and an unknown level must never be unrooted.
        self._rooted_here = False
        already_root = self._run(adb.id_u_cmd(self._serial)).strip() == "0"
        # Set before `adb root` runs so a root that half-completes is still undone.
        self._rooted_here = not already_root
        self._run(adb.root_cmd(self._serial))
        # Without this every command below races `adbd`'s restart — the same gate
        # `collect_android_diagnostics.sh` puts between its own `adb root` and its `adb pull`.
        self._run(adb.wait_for_device_cmd(self._serial))
        listing = self._run(adb.tombstones_cmd(self._serial))
        name = _newest_tombstone(listing, launched_at)
        if name is None:
            return []
        return [(name, self._run(adb.cat_cmd(self._serial, f"/data/tombstones/{name}")).encode())]

    def _restore_unroot(self) -> None:
        """Hand the device back at the privilege level `_pull_tombstone` actually found it at (BE-0424).

        `adb root` persists device-wide until `adb unroot` or a reboot, and nothing else in this
        repository restores it. Left leaked, a later scenario on this device would run its
        `install` / `pm clear` / `force_stop` / `launch` through a root shell — and, sharper,
        `AdbDriver._rooted()` caches `id -u` and two actuation decisions read it, so a two-finger
        gesture that should fail loudly with `UnsupportedAction` would instead run and pass, decided
        by whether an earlier, unrelated scenario happened to crash.

        The reverse leak is just as real: an outer harness that deliberately rooted the device for a
        whole session (`demos/showcase/android/Makefile`'s `e2e` / `e2e-conformance` targets both
        do, for scenarios like `gestures` that require it) must keep that root after this call — an
        unconditional `adb unroot` here would drop it mid-session, decided by whether an earlier,
        unrelated scenario happened to crash. `self._rooted_here` is set only when `_pull_tombstone`
        saw a non-root device and went on to root it, so this only undoes what this call changed.

        Verified, not merely attempted: swallowing the failure the way the pull's own errors are
        swallowed is exactly what would let that happen invisibly, so a shell still answering `0`
        afterward is logged loudly.
        """
        if not self._rooted_here:
            return
        try:
            self._run(adb.unroot_cmd(self._serial))
            self._run(adb.wait_for_device_cmd(self._serial))
            still_root = self._run(adb.id_u_cmd(self._serial)).strip() == "0"
        except (subprocess.CalledProcessError, OSError, adb.DeviceError) as exc:
            # This runs in a `finally`: a raise would discard the tombstone already pulled.
            logger.warning(
                "android: could not restore adbd to unrooted on %s (%s); later scenarios on this "
                "device may actuate differently than they would have",
                self._serial,
                exc,
            )
            return
        if still_root:
            logger.warning(
                "android: adbd on %s is still running as root after `adb unroot`; later scenarios "
                "on this device may actuate differently than they would have",
                self._serial,
            )

    def end_lease(self, driver: base.Driver, eff: Effective) -> None:
        self.teardown(driver, eff)  # no warm resident kept: a lease's end is its full teardown

    def has_devices(self) -> bool:
        return True

    def plan_lanes(self, udid_arg: str, workers: int) -> list[str]:
        serials = [self.resolve_device(s.strip()) for s in udid_arg.split(",") if s.strip()]
        return serials[: max(1, min(workers, len(serials)))]

    def crawl_reset(self, eff: Effective) -> Reset:
        package = require_android(eff).package
        e = adb.Env(self._serial, run=self._run)

        def reset(driver: base.Driver) -> None:
            e.force_stop(package)
            self._stamp_launch_marker()  # before the launch, per `start` (BE-0424)
            e.launch(package, eff.launch_env)
            self._resend_mock_location(e, package)
            # Same gap as `relauncher` above: this replaces the screen outside the driver's actuators.
            if isinstance(driver, base.SettledCacheInvalidator):
                driver.invalidate_settled_cache()
            # And the same second seam: a crawl builds one driver for the whole walk, so without this
            # the first unconfirmed detection would latch the poll off for every later one (BE-0424).
            _reset_exit_info_poll(driver)
            readiness.await_ready(driver, ready_sel=eff.start_when, id_namespaces=eff.id_namespaces)

        return reset

    def crawl_aliveness(self) -> AliveCheck | None:
        return None  # the engine reads the accessibility tree for device crash detection

    def crawl_recover(self) -> Recover | None:
        return None  # no in-lane recovery: a wedged device surfaces as a DeviceError

    def crawl_dialog_clearer(self) -> ClearBlocking | None:
        return None  # OS prompts are handled by the optional alert guard, wired by the CLI


def _require_front_app(driver: base.Driver) -> None:
    """Make *driver* refuse a read of another app's tree, where its backend can tell (BE-0447)."""
    require = getattr(driver, "require_front_app", None)
    if callable(require):
        require()
