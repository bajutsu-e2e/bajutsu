"""Driver abstraction — the linchpin shared by every backend, real or fake.

Frozen first because everything else depends on it:
- common types Point / Element / Selector
- the Driver Protocol (only the actuator performs actions)
- selector resolution (the determinism core): a single action requires a unique
  match, and an ambiguous match (2+) raises AmbiguousSelector to rule out
  nondeterminism structurally.
"""

from ._functions import (
    AMBIGUOUS_MATCH_MARKER,
    LEGACY_AMBIGUOUS_MATCH_MARKER,
    contains,
    deadline_ticks,
    default_wait_for,
    find_all,
    frame_center,
    gesture_anchor,
    id_candidates,
    matches,
    native_z_from_json,
    notification_banner_swipe_points,
    only_css_match,
    page_layer,
    permission_capability,
    press_key_capability,
    raise_if_covered,
    redirect_candidates,
    resolve_unique,
    selector_has_tag,
    topmost_at_point,
    validate_id_candidates,
    wait_until,
    without_cross_origin_frames,
)
from ._functions import _collapse_identical_duplicates as _collapse_identical_duplicates
from ._functions import _compile as _compile
from ._functions import _id_index as _id_index
from ._shared import (
    ANDROID_PERMISSION_CAPABILITIES,
    DEVICE_CONTROL_ALL,
    IOS_PERMISSION_CAPABILITIES,
    MAX_REDIRECT_CANDIDATES,
    OS_BACK_BUTTON,
    PERMISSION_SERVICES,
    PRESS_KEY_CAPABILITIES,
    PRESS_KEYS,
    SIMCTL_EVIDENCE_CAPABILITIES,
    Frame,
    Point,
    PressKeyName,
)
from .alert_pacing import AlertPacing
from .alert_resolving_target import AlertResolvingTarget
from .ambiguous_selector import AmbiguousSelector
from .app_crash_poll_resettable import AppCrashPollResettable
from .app_crash_signal import AppCrashSignal
from .app_crashed_error import AppCrashedError
from .app_not_in_front import AppNotInFront
from .backend_crash_error import BackendCrashError
from .backend_lifecycle import BackendLifecycle
from .background_screenshot_provider import BackgroundScreenshotProvider
from .banner_dismissal_reporter import BannerDismissalReporter
from .capability import Capability
from .channel_health_reporter import ChannelHealthReporter
from .css_selector_unsupported import CssSelectorUnsupported
from .display_scale_provider import DisplayScaleProvider
from .drained_interruptions import DrainedInterruptions
from .driver import Driver
from .element import Element
from .element_not_found import ElementNotFound
from .element_not_tappable import ElementNotTappable
from .evidence_provider import EvidenceProvider
from .full_page_capture import (
    FullPageCapture,
    FullPageCaptureError,
    FullPageCaptureProvider,
    HiddenScroller,
    ImageElement,
    ImageFrame,
)
from .gave_up_alert import GaveUpAlert
from .grid_comparison import ChangedArea, cell_edge, changed_area
from .incomplete_elements import (
    INCOMPLETE_REASON,
    IncompleteElements,
    IncompleteTaggedElements,
)
from .interruption_policy_target import InterruptionPolicyTarget
from .manual_step_required import ManualStepRequired
from .notification_banner_blocking import NotificationBannerBlocking
from .orientation import OrientationReading
from .page_event_reporter import PageEventReporter
from .queryable import Queryable
from .raw_source import RawSource
from .raw_source_provider import RawSourceProvider
from .read_lag_provider import ReadLagProvider
from .read_order_provider import ReadOrderProvider
from .render_grid import RenderGrid
from .render_grid_provider import RenderGridProvider
from .resolving_read import (
    ResolveMode,
    ResolvingRead,
    SystemAlertResolution,
    SystemAlertResolutionStatus,
)
from .selector import Selector
from .selector_error import SelectorError
from .settled_cache_invalidator import SettledCacheInvalidator
from .settled_read_provider import SettledReadProvider
from .tagged_elements import TaggedElements, TagSnapshotMissing
from .tagged_read_provider import TaggedReadProvider, tagged_reads
from .touch_not_delivered import TouchNotDelivered
from .trait import Trait
from .unsupported_action import UnsupportedAction
from .unsupported_operations import UnsupportedOperations
from .upload_file import UploadFile
from .viewport_cache import ViewportCache
from .viewport_provider import ViewportProvider

__all__ = [
    "AMBIGUOUS_MATCH_MARKER",
    "ANDROID_PERMISSION_CAPABILITIES",
    "DEVICE_CONTROL_ALL",
    "INCOMPLETE_REASON",
    "IOS_PERMISSION_CAPABILITIES",
    "LEGACY_AMBIGUOUS_MATCH_MARKER",
    "MAX_REDIRECT_CANDIDATES",
    "OS_BACK_BUTTON",
    "PERMISSION_SERVICES",
    "PRESS_KEYS",
    "PRESS_KEY_CAPABILITIES",
    "SIMCTL_EVIDENCE_CAPABILITIES",
    "AlertPacing",
    "AlertResolvingTarget",
    "AmbiguousSelector",
    "AppCrashPollResettable",
    "AppCrashSignal",
    "AppCrashedError",
    "AppNotInFront",
    "BackendCrashError",
    "BackendLifecycle",
    "BackgroundScreenshotProvider",
    "BannerDismissalReporter",
    "Capability",
    "ChangedArea",
    "ChannelHealthReporter",
    "CssSelectorUnsupported",
    "DisplayScaleProvider",
    "DrainedInterruptions",
    "Driver",
    "Element",
    "ElementNotFound",
    "ElementNotTappable",
    "EvidenceProvider",
    "Frame",
    "FullPageCapture",
    "FullPageCaptureError",
    "FullPageCaptureProvider",
    "GaveUpAlert",
    "HiddenScroller",
    "ImageElement",
    "ImageFrame",
    "IncompleteElements",
    "IncompleteTaggedElements",
    "InterruptionPolicyTarget",
    "ManualStepRequired",
    "NotificationBannerBlocking",
    "OrientationReading",
    "PageEventReporter",
    "Point",
    "PressKeyName",
    "Queryable",
    "RawSource",
    "RawSourceProvider",
    "ReadLagProvider",
    "ReadOrderProvider",
    "RenderGrid",
    "RenderGridProvider",
    "ResolveMode",
    "ResolvingRead",
    "Selector",
    "SelectorError",
    "SettledCacheInvalidator",
    "SettledReadProvider",
    "SystemAlertResolution",
    "SystemAlertResolutionStatus",
    "TagSnapshotMissing",
    "TaggedElements",
    "TaggedReadProvider",
    "TouchNotDelivered",
    "Trait",
    "UnsupportedAction",
    "UnsupportedOperations",
    "UploadFile",
    "ViewportCache",
    "ViewportProvider",
    "cell_edge",
    "changed_area",
    "contains",
    "deadline_ticks",
    "default_wait_for",
    "find_all",
    "frame_center",
    "gesture_anchor",
    "id_candidates",
    "matches",
    "native_z_from_json",
    "notification_banner_swipe_points",
    "only_css_match",
    "page_layer",
    "permission_capability",
    "press_key_capability",
    "raise_if_covered",
    "redirect_candidates",
    "resolve_unique",
    "selector_has_tag",
    "tagged_reads",
    "topmost_at_point",
    "validate_id_candidates",
    "wait_until",
    "without_cross_origin_frames",
]
