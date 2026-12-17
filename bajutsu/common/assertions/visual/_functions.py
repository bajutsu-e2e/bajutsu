"""Compare a screenshot against its baseline and produce the evidence images."""

from __future__ import annotations

from pathlib import Path
from typing import cast

from bajutsu.common.assertions._common import (
    AssertionResult,
    CssMatches,
    _resolve_one,
    css_candidates,
    sel_str,
)
from bajutsu.common.drivers import base
from bajutsu.common.scenario import ExcludeRegion, Selector, SelectorRegion, VisualMatch

from ._prepared import _Prepared
from .visual_context import VisualContext
from .visual_evidence import VisualEvidence


def _visual_scale(
    screenshot_path: Path, elements: list[base.Element], viewport: base.Point | None = None
) -> tuple[float, float] | None:
    """The screenshot-pixel per element-point scale, or None if it can't be derived.

    Element frames are in points; the screenshot is in device pixels (2x/3x on retina). The scale
    is the screenshot's pixel size over the point-space screen size, so a resolved frame maps onto
    the actual image. The screen size is the backend-reported `viewport` when there is one, else the
    element extent. Returns None when neither can size the screen — the caller then can't resolve
    any selector to a frame.
    """
    from bajutsu.common.drivers.elements import screen_size_from_elements

    sw, sh = viewport if viewport is not None else (0.0, 0.0)
    if sw <= 0 or sh <= 0:
        sw, sh = screen_size_from_elements(elements)
    if sw <= 0 or sh <= 0:
        return None
    from PIL import Image

    with Image.open(screenshot_path) as img:
        iw, ih = img.size
    return iw / sw, ih / sh


def _frame_to_px(frame: base.Frame, scale: tuple[float, float]) -> ExcludeRegion:
    """A point-space element frame scaled to a screenshot-pixel rectangle."""
    sx, sy = scale
    x, y, w, h = frame
    return ExcludeRegion(x=round(x * sx), y=round(y * sy), w=round(w * sx), h=round(h * sy))


def _resolve_mask(
    elements: list[base.Element], sel: Selector, css: CssMatches | None = None
) -> tuple[base.Element | None, str]:
    """Resolve a selector *mask*: not-found is a no-op, ambiguous fails (prime directive 2).

    Returns (element, "") when a single element matches, (None, "") when nothing matches (there is
    nothing on screen to hide), and (None, reason) when the selector is ambiguous. A `css` mask
    reads the page matches the runner took beside the tree (BE-0542); a string the browser rejects
    fails like an ambiguous one rather than hiding nothing.
    """
    try:
        cand = css_candidates(sel, css)
        if cand is not None and not cand:
            return None, ""
        if cand is not None:
            return base.only_css_match(cand, sel.as_selector()["css"]), ""
        return base.resolve_unique(elements, sel.as_selector()), ""
    except base.ElementNotFound:
        return None, ""
    except (base.AmbiguousSelector, base.SelectorError) as e:
        return None, str(e)


def _unusable_frame(
    el: base.Element, image: Path | None, full_page: bool, what: str, role: str
) -> str:
    """Why a full-page element cannot be mapped onto the image, or "" when it can (BE-0536).

    An element the driver marked unmappable, or one whose mapped frame reaches past the image, stops
    the assertion with the selector named; it is never cropped or masked outside the image.
    """
    if not full_page:
        return ""
    if el.get("unmappable"):
        return (
            f"{role} {what} resolves to an element the full-page capture cannot place "
            "(it sits in an iframe that changed around the shutter)"
        )
    if image is None:
        return ""
    from PIL import Image

    with Image.open(image) as img:
        iw, ih = img.size
    x, y, w, h = el["frame"]
    if x < -1 or y < -1 or x + w > iw + 1 or y + h > ih + 1:
        return f"{role} {what} maps outside the full-page image ({iw}x{ih})"
    return ""


def _shift(region: ExcludeRegion, dx: float, dy: float) -> ExcludeRegion:
    """A mask rectangle translated into a cropped image's local coordinates."""
    return ExcludeRegion(x=region.x - dx, y=region.y - dy, w=region.w, h=region.h)


def _prepare_visual_comparison(
    ctx: VisualContext, a: VisualMatch, elements: list[base.Element], name: str
) -> _Prepared | AssertionResult:
    """Resolve frames and crop the actual to the scoped element, before the baseline check.

    Element scoping and selector masks (BE-0171) resolve against the live element tree in
    screenshot-pixel space; a comparison that needs neither keeps the whole-screen behavior. The
    crop happens *before* the missing-baseline check because it is both what we compare and what
    `approve` promotes — so the baseline is the element even on the first run (otherwise the first
    approve would store a whole-screen baseline and every later run would size-mismatch).

    Returns the prepared comparison, or an AssertionResult when preprocessing fails (Pillow missing,
    no elements to resolve against, or an unresolvable / empty-frame element scope).
    """
    detail = f"visual ≈ {a.baseline}"
    shot = ctx.full_page_path if a.full_page and ctx.full_page_path else ctx.screenshot_path
    actual_rel = ctx.full_page_name if a.full_page else ctx.actual_name
    needs_frames = a.element is not None or any(
        isinstance(r, SelectorRegion) for r in a.exclude or []
    )
    if not needs_frames:
        return _Prepared(shot, actual_rel, crop=None, scale=None)

    try:
        from PIL import Image
    except ImportError:
        return AssertionResult(
            False, "visual", detail, "visual assertions need the 'visual' extra (Pillow)"
        )
    # A full-page tree arrives mapped into image pixels, so it needs no scale of its own (BE-0536).
    scale = (1.0, 1.0) if a.full_page else _visual_scale(shot, elements, ctx.viewport)
    if scale is None:
        return AssertionResult(
            False, "visual", detail, "cannot resolve selectors: no elements on screen"
        )
    if a.element is None:
        return _Prepared(shot, actual_rel, crop=None, scale=scale)

    el, err = _resolve_one(elements, a.element)
    if el is None:
        ev = VisualEvidence(baseline_name=a.baseline, actual=actual_rel, element_scoped=True)
        return AssertionResult(False, "visual", detail, f"element {err}", visual=ev)
    if bad := _unusable_frame(el, shot, a.full_page, sel_str(a.element), "element"):
        ev = VisualEvidence(baseline_name=a.baseline, actual=actual_rel, element_scoped=True)
        return AssertionResult(False, "visual", detail, bad, visual=ev)
    crop = _frame_to_px(el["frame"], scale)
    if crop.w <= 0 or crop.h <= 0:
        # A zero-area frame (an off-screen / collapsed element) can't be cropped — fail
        # cleanly rather than letting Pillow raise on an empty image.
        ev = VisualEvidence(baseline_name=a.baseline, actual=actual_rel, element_scoped=True)
        return AssertionResult(
            False,
            "visual",
            detail,
            f"element has an empty frame: {sel_str(a.element)}",
            visual=ev,
        )
    cropped = f"{ctx.prefix}/actual-{name}"
    cropped_path = ctx.writer.reserve(cropped)
    box = (int(crop.x), int(crop.y), int(crop.x + crop.w), int(crop.y + crop.h))
    with Image.open(shot) as img:
        img.crop(box).save(cropped_path)
    ctx.writer.record_unmasked(cropped)
    return _Prepared(cropped_path, cropped, crop=crop, scale=scale)


def _resolve_masks(
    a: VisualMatch,
    elements: list[base.Element],
    scale: tuple[float, float] | None,
    crop: ExcludeRegion | None,
    detail: str,
    css: CssMatches | None = None,
    full_page_image: Path | None = None,
) -> tuple[list[ExcludeRegion], list[str]] | AssertionResult:
    """Resolve the compare-time exclude masks, translating them into crop-local coordinates.

    Plain rectangles pass through unchanged; selector masks resolve against the live tree to a pixel
    rectangle (an ambiguous selector fails, a match of nothing is a no-op). When element-scoped, the
    masks are shifted into the crop's local coordinate space. Returns `(masks, masked_selectors)`, or
    an AssertionResult when an exclude selector is ambiguous.
    """
    masks: list[ExcludeRegion] = []
    masked_selectors: list[str] = []
    for r in a.exclude or []:
        if not isinstance(r, SelectorRegion):
            masks.append(r)
            continue
        assert scale is not None  # a SelectorRegion sets needs_frames, so scale is resolved
        el, err = _resolve_mask(elements, r.selector, css)
        if err:
            return AssertionResult(False, "visual", detail, f"exclude selector {err}")
        if el is None:
            continue  # matched nothing — nothing on screen to hide
        if bad := _unusable_frame(
            el,
            full_page_image,
            full_page_image is not None,
            sel_str(r.selector),
            "exclude selector",
        ):
            return AssertionResult(False, "visual", detail, bad)
        masks.append(_frame_to_px(el["frame"], scale))
        masked_selectors.append(sel_str(r.selector))
    if crop is not None:
        masks = [_shift(m, crop.x, crop.y) for m in masks]
    return masks, masked_selectors


def _evidence_name(baseline: str) -> str:
    """The baseline key flattened into one file name for the in-run actual, copy, and diff.

    Every directory of the key stays in the name: two keys that share a basename
    (`home/main.png`, `settings/main.png`) would otherwise write the same evidence files under one
    prefix, and the report would show the later assertion's images for the earlier one. The mapping
    is not injective (`home/main.png` and `home-main.png` flatten to one name), and empty parts are
    dropped to keep the name free of a leading or doubled `-`.
    """
    return "-".join(part for part in baseline.replace("\\", "/").split("/") if part)


def _resolve_baselines(ctx: VisualContext, baseline_path: Path, name: str) -> tuple[str, str, Path]:
    """Prepare the run-dir baseline copy and the diff path for a compare.

    Copies the baseline into the run dir (so the report and serve are self-contained) and returns
    `(baseline_copy_name, diff_name, diff_path)`. Called only once the baseline is known to exist.
    Both are images, so they cross the sink as bytes it cannot inspect (BE-0151).
    """
    baseline_copy = f"{ctx.prefix}/baseline-{name}"
    ctx.writer.write_bytes(baseline_copy, baseline_path.read_bytes())
    diff = f"{ctx.prefix}/diff-{name}"
    return baseline_copy, diff, ctx.writer.reserve(diff)


def _eval_visual(  # noqa: C901  # one verdict path; the full-page gates add branches, not depth
    ctx: VisualContext | None,
    a: VisualMatch,
    elements: list[base.Element],
    css: CssMatches | None = None,
) -> AssertionResult:
    detail = f"visual ≈ {a.baseline}"
    if ctx is None:
        return AssertionResult(False, "visual", detail, "no visual context provided")
    if a.full_page:
        view = _full_page_view(ctx, a, detail)
        if isinstance(view, AssertionResult):
            return view
        elements = view
    # Confined like a golden path: a key outside the baselines dir would make the verdict depend on
    # the runner's filesystem and copy an arbitrary file into the published evidence.
    baselines_dir = ctx.baselines_dir.resolve()
    baseline_path = (baselines_dir / a.baseline).resolve()
    if not baseline_path.is_relative_to(baselines_dir):
        return AssertionResult(
            False, "visual", detail, f"baseline path escapes the baselines dir: {a.baseline}"
        )
    name = _evidence_name(a.baseline)

    # 1. Preprocess: resolve frames and crop the actual to the scoped element.
    prepared = _prepare_visual_comparison(ctx, a, elements, name)
    if isinstance(prepared, AssertionResult):
        return prepared

    # 2. Baseline: first run (or a brand-new screen) has nothing to compare against. Report the
    # actual (the element crop, when scoped) so it can be reviewed and approved into a baseline.
    if not baseline_path.is_file():
        ev = VisualEvidence(
            baseline_name=a.baseline,
            actual=prepared.actual_rel,
            missing=True,
            element_scoped=prepared.crop is not None,
        )
        return AssertionResult(
            False, "visual", detail, f"baseline not found: {a.baseline}", visual=ev
        )

    try:
        from bajutsu.common.evidence.visual import compare_images
    except ImportError:
        return AssertionResult(
            False, "visual", detail, "visual assertions need the 'visual' extra (Pillow)"
        )

    engine = a.compare or ctx.default_compare
    if engine == "exact" and {"color_tolerance", "antialiasing"} & a.model_fields_set:
        return AssertionResult(
            False,
            "visual",
            detail,
            "colorTolerance/antialiasing are set but the resolved engine is 'exact' "
            "(set compare: pixelmatch or the target's visualCompare)",
        )

    if a.full_page:
        too_big = _over_compare_budget(prepared, a, detail)
        if too_big is not None:
            return too_big
    masks_or_result = _resolve_masks(
        a,
        elements,
        prepared.scale,
        prepared.crop,
        detail,
        css,
        ctx.full_page_path if a.full_page else None,
    )
    if isinstance(masks_or_result, AssertionResult):
        return masks_or_result
    masks, masked_selectors = masks_or_result

    # 3. Compare: copy the baseline into the run dir, prepare the diff path, run the engine.
    baseline_copy, diff_name, diff_path = _resolve_baselines(ctx, baseline_path, name)
    if a.full_page:
        shifted = _size_mismatch(prepared.compare_actual, baseline_path)
        if shifted:
            # No diff is written for a size mismatch, so the evidence holds the actual alone.
            ev = VisualEvidence(
                baseline_name=a.baseline,
                actual=prepared.actual_rel,
                baseline=baseline_copy,
                diff_pct=100.0,
                engine=engine,
                element_scoped=prepared.crop is not None,
                masked_selectors=masked_selectors,
            )
            return AssertionResult(False, "visual", detail, shifted, visual=ev)
    result = compare_images(
        prepared.compare_actual,
        baseline_path,
        engine=engine,
        threshold=a.threshold,
        color_tolerance=a.color_tolerance,
        antialiasing=a.antialiasing,
        exclude=masks or None,
        diff_path=diff_path,
    )

    # 4. Build the result and its evidence.
    wrote_diff = diff_path.is_file()
    if wrote_diff:
        ctx.writer.record_unmasked(diff_name)
    ev = VisualEvidence(
        baseline_name=a.baseline,
        actual=prepared.actual_rel,
        baseline=baseline_copy,
        diff=diff_name if (not result.ok and wrote_diff) else None,
        diff_pct=result.diff_pct,
        engine=engine,
        element_scoped=prepared.crop is not None,
        masked_selectors=masked_selectors,
    )
    return AssertionResult(result.ok, "visual", detail, result.reason, visual=ev)


def _full_page_view(
    ctx: VisualContext, a: VisualMatch, detail: str
) -> list[base.Element] | AssertionResult:
    """The full-page capture's element tree for *a* to resolve against, or why it cannot be compared.

    Every check here reads numbers the capture carried, so a second provider of the protocol gets the
    same verdict and a test needs no browser (BE-0536): the capture budget, a truncated or narrowed
    image, and a scroller that hides content the page itself does not scroll.
    """
    from PIL import Image

    from bajutsu.common.evidence.visual import CAPTURE_PIXEL_BUDGET

    if ctx.full_page_error is not None:
        return AssertionResult(False, "visual", detail, f"fullPage: {ctx.full_page_error}")
    cap, path = ctx.full_page, ctx.full_page_path
    if cap is None or path is None:
        return AssertionResult(False, "visual", detail, "fullPage: no full-page capture was taken")
    ev = VisualEvidence(baseline_name=a.baseline, actual=ctx.full_page_name)

    def fail(reason: str) -> AssertionResult:
        return AssertionResult(False, "visual", detail, f"fullPage: {reason}", visual=ev)

    with Image.open(path) as img:
        iw, ih = img.size
    if iw * ih > CAPTURE_PIXEL_BUDGET:
        return fail(
            f"the image is {iw}x{ih} pixels ({iw * ih:,}), over the capture budget of "
            f"{CAPTURE_PIXEL_BUDGET:,}"
        )
    # A scroll size is a whole CSS pixel, rounded, so a faithful capture may sit that far under it.
    slack = cap.device_pixel_ratio
    ew, eh = cap.expected_size
    if ew - iw > slack:
        return fail(
            f"the page is {ew} pixels wide but the image is {iw}: the engine did not expand the "
            "horizontal axis, so content past the viewport width is outside the comparison"
        )
    if eh - ih > slack:
        return fail(
            f"the page is {eh} pixels tall but the image is {ih}: the capture was truncated at the "
            "browser's size limit"
        )
    elements: list[base.Element] = [
        cast(base.Element, {**ie.element, "frame": ie.frame, "unmappable": ie.unmappable})
        for ie in cap.elements
    ]
    if cap.tagged:
        elements = base.TaggedElements(elements)
    for r in a.exclude or []:
        if isinstance(r, SelectorRegion) and "css" in r.selector.as_selector():
            return fail(
                f"exclude selector {sel_str(r.selector)} uses `css`: a css match is read from the "
                "viewport, so the full-page capture cannot place it. Use a tree selector, or an "
                "{ x, y, w, h } rectangle"
            )
    masks_or_result = _resolve_masks(a, elements, (1.0, 1.0), None, detail, None, path)
    if isinstance(masks_or_result, AssertionResult):
        return masks_or_result
    masks, _ = masks_or_result
    uncovered = [s for s in cap.scrollers if not any(_covers(m, s.frame) for m in masks)]
    hidden = sum(s.hidden_height for s in uncovered)
    if hidden > cap.document_overflow:
        worst = max(uncovered, key=lambda s: s.hidden_height)
        extra = (
            "; the document does not scroll, so fullPage: true adds nothing here"
            if cap.document_overflow <= 0
            else ""
        )
        return fail(
            f"{hidden:g} CSS pixels sit inside scrolling containers, more than the document's own "
            f"{cap.document_overflow:g}, so part of the page is outside the comparison. The largest "
            f"is {worst.label} ({worst.hidden_height:g}); exclude it with a mask, or use a viewport "
            f"assertion{extra}"
        )
    return elements


def _covers(mask: ExcludeRegion, frame: tuple[float, float, float, float]) -> bool:
    """Whether *mask* wholly covers *frame* (both in image pixels), to a pixel of rounding.

    A selector mask is rounded edge by edge when it maps to pixels while a scroller's frame stays
    fractional, so a mask over the very element would otherwise miss it by a fraction.
    """
    x, y, w, h = frame
    return (
        mask.x <= x + 1
        and mask.y <= y + 1
        and mask.x + mask.w >= x + w - 1
        and mask.y + mask.h >= y + h - 1
    )


def _over_compare_budget(
    prepared: _Prepared, a: VisualMatch, detail: str
) -> AssertionResult | None:
    """A failed result when the image the engine would walk exceeds the compare budget (BE-0536)."""
    from PIL import Image

    from bajutsu.common.evidence.visual import COMPARE_PIXEL_BUDGET

    with Image.open(prepared.compare_actual) as img:
        w, h = img.size
    if w * h <= COMPARE_PIXEL_BUDGET:
        return None
    ev = VisualEvidence(
        baseline_name=a.baseline,
        actual=prepared.actual_rel,
        element_scoped=prepared.crop is not None,
    )
    return AssertionResult(
        False,
        "visual",
        detail,
        f"fullPage: the compared image is {w}x{h} pixels ({w * h:,}), over the compare budget of "
        f"{COMPARE_PIXEL_BUDGET:,}; scope the assertion with `element` to part of the page",
        visual=ev,
    )


def _size_mismatch(actual: Path, baseline: Path) -> str:
    """A full-page size mismatch's message, naming the axis that moved and by how much (BE-0536)."""
    from PIL import Image

    with Image.open(actual) as a, Image.open(baseline) as b:
        (aw, ah), (bw, bh) = a.size, b.size
    if (aw, ah) == (bw, bh):
        return ""
    moved = [
        f"{axis} {actual_px - base_px:+d} px"
        for axis, actual_px, base_px in (("width", aw, bw), ("height", ah, bh))
        if actual_px != base_px
    ]
    return (
        f"size mismatch: actual {(aw, ah)} vs baseline {(bw, bh)} ({', '.join(moved)}); a page whose "
        "scroll size changed, or a baseline recorded without fullPage, needs a new baseline"
    )
