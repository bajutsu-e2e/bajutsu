"""What a visual assertion reads, and where the images it produces go."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from bajutsu.common.drivers import base
from bajutsu.common.evidence.sink import RunArtifactWriter


@dataclass
class VisualContext:
    """What a visual assertion reads, and where the images it produces go.

    `screenshot_path` is the run's captured screenshot and `baselines_dir` the project's stored
    baselines, which live outside the run directory and are only ever read. Everything written goes
    through `writer` under `prefix` — the scenario's evidence dir — so this holds no writable handle
    into the run directory (BE-0331). `viewport` is the backend-reported screen size read alongside
    that screenshot; only `capture_actual` sets it, and `dataclasses.replace` resets it to `None`.
    """

    screenshot_path: Path
    baselines_dir: Path
    writer: RunArtifactWriter
    prefix: str
    default_compare: str = "exact"
    # `dataclasses.replace` cannot carry an `init=False` field, so a derived context (the
    # step-level one in `loop/_functions.py`) starts at `None` and must re-run `capture_actual`
    # before any element-scoped comparison reads it.
    viewport: base.Point | None = field(default=None, init=False)
    # The full-page capture a `fullPage: true` assertion compares (BE-0536), taken only when some
    # assertion at the capture point asks. Set by `capture_actual` and reset by `replace`, like
    # `viewport`. A capture that failed leaves its message in `full_page_error`, which the assertion
    # reports, so one bad page fails that assertion rather than the run.
    full_page: base.FullPageCapture | None = field(default=None, init=False)
    full_page_error: str | None = field(default=None, init=False)
    full_page_path: Path | None = field(default=None, init=False)

    @property
    def actual_name(self) -> str:
        """The captured screenshot's artifact name, relative to the run dir."""
        return f"{self.prefix}/{self.screenshot_path.name}"

    @property
    def full_page_name(self) -> str:
        """The full-page image's artifact name, relative to the run dir (BE-0536)."""
        return f"{self.prefix}/visual-actual-full.png"

    def capture_actual(self, driver: base.Driver, *, full_page: bool = False) -> None:
        """Capture the screenshot this scenario's `visual` assertions compare against.

        The driver writes the image itself, so the sink reserves the path and records the bytes as
        uninspected — pixels cannot be masked (BE-0151). With `full_page`, a second image holds the
        whole scrollable page, one per mode the capture point's assertions ask for (BE-0536).
        """
        driver.screenshot(str(self.screenshot_path))
        self.writer.record_unmasked(self.actual_name)
        # The queried tree of a scrollable screen keeps off-screen children, so its extent
        # overshoots the screen and would mis-scale element frames onto these pixels (BE-0326).
        # A failing read propagates, as in `scroll`'s `_viewport`: only a backend without the
        # provider falls back to the extent, never one whose provider errored.
        self.viewport = driver.viewport() if isinstance(driver, base.ViewportProvider) else None
        if full_page:
            self._capture_full_page(driver)

    def _capture_full_page(self, driver: base.Driver) -> None:
        from bajutsu.common.evidence.visual import CAPTURE_PIXEL_BUDGET

        self.full_page = None
        self.full_page_error = None
        self.full_page_path = None
        if not isinstance(driver, base.FullPageCaptureProvider):
            # A backstop behind the capability preflight.
            self.full_page_error = "this driver cannot capture the whole page (fullPageScreenshot)"
            return
        path = self.writer.reserve(self.full_page_name)
        self.full_page_path = path
        try:
            self.full_page = driver.capture_full_page(str(path), max_pixels=CAPTURE_PIXEL_BUDGET)
        except base.FullPageCaptureError as e:
            self.full_page_error = str(e)
            return
        self.writer.record_unmasked(self.full_page_name)
