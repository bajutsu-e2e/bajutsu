"""The seam for a backend that captures a whole scrollable page for a `visual` assertion (BE-0536)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import NewType, Protocol, runtime_checkable

from .element import Element

# x, y, w, h in *image* pixels. A distinct type from `Frame` (viewport CSS pixels) so a reader of
# viewport-space frames cannot take a full-page tree by mistake.
ImageFrame = NewType("ImageFrame", tuple[float, float, float, float])


class FullPageCaptureError(Exception):
    """A full-page capture the driver could not make trustworthy; the message names the cause.

    Raised for a page over the capture budget, or one that kept moving through every attempt. The
    visual assertion turns it into a failed result, so the run carries on and reports it.
    """


@dataclass(frozen=True)
class ImageElement:
    """One tree element with its frame already mapped into the full-page image's pixels.

    `element` is the driver's own record (its `frame` still viewport-space, kept only so a selector
    resolves against the same fields as everywhere else); `frame` is where the element sits in the
    image. `unmappable` marks an element whose frame cannot be trusted, so a selector that resolves
    to it stops the assertion instead of masking the wrong pixels.
    """

    element: Element
    frame: ImageFrame
    unmappable: bool = False


@dataclass(frozen=True)
class HiddenScroller:
    """A scrolling container that hides content from a full-page capture.

    `hidden_height` is its `scrollHeight` minus its `clientHeight` in CSS pixels, the unit
    `FullPageCapture.document_overflow` uses, so the two compare directly. `frame` is where it sits
    in the image, which an `exclude` mask can cover.
    """

    frame: ImageFrame
    hidden_height: float
    label: str


@dataclass(frozen=True)
class FullPageCapture:
    """A full-page image's companion data, all read at the moment the image was taken.

    `expected_size` is the document's scroll size in device pixels, `device_pixel_ratio` the ratio the
    image was captured at, and `document_overflow` the document's vertical overflow in CSS pixels.
    The core derives no scale from any of it: every frame is in image pixels already.
    """

    elements: list[ImageElement]
    expected_size: tuple[int, int]
    device_pixel_ratio: float
    document_overflow: float
    scrollers: list[HiddenScroller] = field(default_factory=list)
    # Whether `elements` came from the tagged query (BE-0577), so a `tag` mask can resolve on them.
    tagged: bool = False


@runtime_checkable
class FullPageCaptureProvider(Protocol):
    """A backend that can capture the whole scrollable page (the `fullPageScreenshot` token).

    A narrow opt-in like `ViewportProvider`: `Driver.screenshot` keeps its signature, and a driver
    without this protocol raises at capture time, a backstop behind the capability preflight.
    """

    def capture_full_page(self, path: str, *, max_pixels: int) -> FullPageCapture:
        """Write the whole page to *path* and return its companion data.

        Args:
            path: Where the image is written.
            max_pixels: The capture budget; an image that would exceed it is never taken.

        Raises:
            FullPageCaptureError: The page is over budget or never held still.
        """
        raise NotImplementedError
