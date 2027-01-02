**English** · [日本語](BE-0151-screenshot-secret-capture-warning-ja.md)

# BE-0151 — Warn when screenshots and video may capture on-screen secrets

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0151](BE-0151-screenshot-secret-capture-warning.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0151") |
| Implementing PR | [#664](https://github.com/bajutsu-e2e/bajutsu/pull/664) |
| Topic | Security hardening |
<!-- /BE-METADATA -->

## Introduction

Screenshots and video captured during `record`/`enrich`/`triage` are not redacted. A typed password,
an OTP, or on-screen PII stays in the image and is written to disk under `runs/`. The current
screenshot is also sent to the configured AI provider as image content on every turn.

This item adds a clear, up-front warning when secrets are bound. The author learns of the exposure
before it happens, rather than the tool silently masking pixels.

## Motivation

The AI authoring/investigation agent sends the current screenshot as part of every turn's user
content. `_user_content` (`bajutsu/claude_agent.py:381`) appends the screenshot as a base64 `image`
block "as-is — images cannot be pixel-masked." It sits alongside the redacted textual element tree.
The tree is redacted by `Redactor` (`bajutsu/redaction.py:7`), which operates on text alone:
free-text evidence and structured element values, never image bytes. The same screenshots, and any
recorded video, persist in `runs/` on disk as evidence artifacts.

This is not a bug in the redaction mechanism. An image cannot be selectively masked without knowing
which pixels are the secret. Visual evidence (seeing what the app rendered) is the point of a
screenshot.

But the behavior has a consequence. Suppose a scenario binds `secrets:` ([BE-0032](../BE-0032-secret-variables/BE-0032-secret-variables.md)). The secret is most
commonly a password or OTP field that the app under test displays or partially unmasks. The raw
on-screen value can then end up in two places:

1. A screenshot or video file under `runs/` on the local disk.
2. The Anthropic API (or whichever provider is configured), sent as image content on every
   `record`/`enrich`/`triage` turn where the app is visible.

An author binding a secret for a login flow may reasonably assume that "secrets" means "the value
never leaves the machine" or "the value is masked everywhere." Neither is true for on-screen pixels.

The fix is not to attempt pixel redaction, which is out of scope and probably infeasible to do
reliably. The fix is to make the exposure visible. At the point secrets are bound, the tool warns
plainly that on-screen secrets can leak into evidence files and to the AI provider.

The scope is the AI authoring/investigation paths alone (`record`, `enrich`, `triage`). The
deterministic `run`/CI gate stays LLM-free and unaffected, per the prime directive that AI never
sits on the pass/fail path.

## Detailed design

1. **Warn when a command that both uses AI and binds secrets starts.** In `record`/`enrich`/
   `triage`, the resolved `Effective.secrets` list (`bajutsu/cli/_shared.py:37`) may be non-empty.
   The command then prints a one-time, explicit warning before the AI loop starts. The warning says
   three things:
   - On-screen secrets (typed passwords, OTPs, PII the app displays) are not redacted from
     screenshots or video.
   - Those secrets persist on disk under `runs/`.
   - The current screenshot is sent to the configured AI provider as image content on every turn
     where the app is visible.
2. **State what "secrets" redaction does and does not cover.** The warning names the boundary
   precisely. `${secrets.*}` values are redacted from the *text* evidence (network, element tree,
   logs) via `Redactor`, but never from *images*. Screenshots are sent as-is to the configured AI
   provider, and screenshot/video artifacts are stored as-is under `runs/`.
3. **No silent behavior change.** No new flag suppresses the screenshot capture or the AI call. This
   item is a disclosure, not a mitigation of the underlying exposure, because visual evidence is the
   product. An author who wants to avoid the exposure entirely already can: skip AI-driven authoring
   for secret-bearing flows, or avoid displaying the secret on-screen in the app under test. The
   warning makes that trade-off visible instead of implicit.
4. **Tests.** A `record`/`enrich`/`triage` invocation with `secrets:` bound emits the warning. An
   invocation with no secrets bound does not.
5. **Docs.** Document the screenshot/video redaction boundary alongside the existing secret
   variables and AI data sovereignty docs (`docs/` and `docs/ja/`).

## Alternatives considered

- **Attempt pixel-level redaction (blur/black-box regions).** Rejected: without app-specific
  instrumentation, there is no reliable way to know which region of a screenshot holds a secret
  value. Accessibility labels don't map to pixel regions across arbitrary UI. A wrong guess would
  give false confidence. Pixel redaction is explicitly out of scope. Visual evidence is by design
  unredacted, which is why a warning, not a mitigation, is the right fix.
- **Silently skip screenshot capture when secrets are bound.** Rejected: skipping would degrade the
  authoring/investigation experience, and the author would not have chosen that trade-off. The flows
  affected, such as login and OTP, are often those where visual evidence is most useful for
  confirming the UI behaved correctly.
- **Say nothing and rely on the general AI data sovereignty documentation ([BE-0047](../BE-0047-ai-data-sovereignty/BE-0047-ai-data-sovereignty.md)).** Rejected:
  [BE-0047](../BE-0047-ai-data-sovereignty/BE-0047-ai-data-sovereignty.md) covers the AI provider relationship in general. This exposure is specific and easy to miss,
  because screenshots feel like "just UI evidence," not "a channel that shares typed secrets." It
  warrants its own explicit, moment-of-use warning.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Warning emitted at the start of `record`/`triage --ai` when `secrets:` is bound
- [x] Warning text states the screenshot/video redaction boundary precisely
- [x] No behavior change to screenshot capture or the AI call itself
- [x] Tests: warning emitted with secrets bound, absent without
- [x] Docs updated (both languages)

Scope note: `enrich` has no CLI command — it is reachable only through the serve Web UI
(`bajutsu/serve/operations/enrich.py`), where it is called with `with_screenshot=False`, so the
enrich path never sends a screenshot to the AI provider and the on-screen-secret→AI exposure this
item warns about does not apply to it. The warning therefore lands on the two AI CLI paths that do
send screenshots (`record` and `triage --ai`); `enrich` is intentionally out of scope.

- [#664](https://github.com/bajutsu-e2e/bajutsu/pull/664) — [`_warn_onscreen_secrets`](../../bajutsu/cli/_shared.py), a shared helper printing the one-time
  disclosure to stderr when `Effective.secrets` is non-empty; wired into `record` (before the
  authoring loop) and `triage --ai` (after resolving the AI target). Docs updated in
  `docs/configuration.md` + `docs/ja/configuration.md`. Tests in
  `tests/scenario/test_secret_capture_warning.py`.

## References

- `bajutsu/claude_agent.py:381` — `_user_content`, sending the screenshot as-is alongside redacted text.
- `bajutsu/redaction.py:7` — `Redactor`'s module docstring: "Images (screenshots/video) cannot be
  masked and are left as-is."
- `bajutsu/cli/_shared.py:37` — resolving `Effective.secrets` against the environment.
- [BE-0047 — AI data sovereignty](../BE-0047-ai-data-sovereignty/BE-0047-ai-data-sovereignty.md)
- [BE-0097 — Crawl AI data sovereignty](../BE-0097-crawl-ai-data-sovereignty/BE-0097-crawl-ai-data-sovereignty.md)
- [BE-0032 — Secret variables](../BE-0032-secret-variables/BE-0032-secret-variables.md)
- Originates from the 2026-07-02 codebase-analysis report (security).
