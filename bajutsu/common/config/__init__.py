"""Configuration — team defaults overlaid by per-target config.

Split along its four responsibilities (BE-0252), one submodule each, with a one-directional
dependency from resolution outward: input schema (`schema`) -> resolved output types
(`effective`) <- merge/derivation (`resolve`) and platform-narrowing accessors (`accessors`).
The public API is re-exported here, so `from bajutsu.common.config import Effective, resolve,
require_ios, …` is unchanged and no call site outside this package is touched.
"""

from __future__ import annotations

from bajutsu.common.config.accessors import (
    android_package,
    ios_bundle_id,
    require_android,
    require_ios,
    require_web,
    web_base_url,
    web_engine,
    web_id_attributes,
    xcuitest_pins_runner,
    xcuitest_scroll_velocity,
    xcuitest_tap_synthesis,
    xcuitest_targets_real_device,
)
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
)
from bajutsu.common.config.preconditions import (
    ResolvedPreconditions,
    check_preconditions,
    command_preconditions,
    resolve_preconditions,
)
from bajutsu.common.config.resolve import (
    load_config,
    load_config_file,
    parse_config_dict,
    resolve,
    unknown_target,
)
from bajutsu.common.config.schema import (
    AiSettings,
    Config,
    Defaults,
    DeviceProvider,
    DoctorConfig,
    HookCommand,
    HookSandbox,
    Mailbox,
    NotifyEndpoint,
    PricingEntry,
    TargetConfig,
    XcuitestConfig,
)
from bajutsu.common.config.schema import (
    _Model as _Model,  # redundant alias: re-exported for callers importing the shared pydantic base
)

__all__ = [
    "AiConfig",
    "AiSettings",
    "AndroidConfig",
    "Config",
    "Defaults",
    "DeviceProvider",
    "DoctorConfig",
    "DoctorThresholds",
    "Effective",
    "EvidenceDirs",
    "HookCommand",
    "HookPhases",
    "HookSandbox",
    "IosConfig",
    "Mailbox",
    "NotifyEndpoint",
    "PlatformConfig",
    "PricingEntry",
    "ResolvedPreconditions",
    "RunDefaults",
    "TargetConfig",
    "WebConfig",
    "XcuitestConfig",
    "android_package",
    "check_preconditions",
    "command_preconditions",
    "ios_bundle_id",
    "load_config",
    "load_config_file",
    "parse_config_dict",
    "require_android",
    "require_ios",
    "require_web",
    "resolve",
    "resolve_preconditions",
    "unknown_target",
    "web_base_url",
    "web_engine",
    "web_id_attributes",
    "xcuitest_pins_runner",
    "xcuitest_scroll_velocity",
    "xcuitest_tap_synthesis",
    "xcuitest_targets_real_device",
]
