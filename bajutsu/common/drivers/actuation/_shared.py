"""The cap on how many actuation records one drain may carry."""

from __future__ import annotations

# The driver primitives a record may name. `str` rather than a Literal on purpose: the report
# reconstructs these records from a manifest an older or newer version of the tool wrote (BE-0068
# makes that compatibility the loader's contract), so a Literal would assert at the type level a
# guarantee the file on disk cannot make. A reader treats an unlisted value as opaque text.
GESTURES: tuple[str, ...] = (
    "tap",
    "doubleTap",
    "longPress",
    "swipe",
    "scroll",
    "pinch",
    "rotate",
    "typeText",
    "deleteText",
    "selectAll",
    "copy",
    "paste",
    "pressKey",
    "selectOption",
    "setPickerValue",
    "systemAlert",
    "back",
    "navigate",
    "openUrl",
    "setViewport",
    "chooseFiles",
)

# How a gesture reached its target. `coordinate` and `resident` are the values that imply `points`.
CHANNELS: tuple[str, ...] = (
    "coordinate",  # the driver computed (or was handed) a point and sent it
    "handle",  # XCUITest actuated a snapshot handle; it chose the point
    "identity",  # the Android device resolved the element and chose the point
    "resident",  # the driver computed the points and the Android resident server injected them
    "bridge",  # a WebView bridge call addressed by element id, which picks its own coordinate
    "focused",  # a text primitive on whatever field holds focus, addressing no element
    "key",  # a key event (Android's system back, a `press` step), no coordinate at all
    "history",  # browser history navigation
    # a page load by URL (`navigate`) or a URL handed to the OS (`openUrl`); the URL itself stays out
    # of the record
    "url",
    "input",  # files set on a file input (`chooseFiles`): no pointer input, no coordinate
    "window",  # the browser window's size (`setViewport`), addressing no element
)

# Why the element actuated is not the one the driver's default rule would have named. Absent on the
# ordinary path. This is a separate axis from `via`, which answers how the gesture reached its target:
# a substituted tap still travels by `handle`; what changed is *which* element. Like `GESTURES`, an
# unlisted value is opaque text to a reader rather than an error, so an older report stays loadable.
SUBSTITUTIONS: tuple[str, ...] = (
    # The tap resolved uniquely but was refused, and exactly one named descendant inside its frame
    # was reachable — a container inflated over the control it wraps (BE-XXXX).
    "soleHittableDescendant",
    # A web tap whose point landed on the target's own `<label>`, which the browser forwards to the
    # control: the label is what was clicked, the control what it actuates (BE-0523).
    "owningLabel",
)

# The coordinate space a record's numbers live in. iOS reports points, Android raw pixels, a browser
# (and a WebView's own space) CSS pixels — so a coordinate is only comparable alongside its space.
UNITS: tuple[str, ...] = ("point", "pixel", "cssPixel")
