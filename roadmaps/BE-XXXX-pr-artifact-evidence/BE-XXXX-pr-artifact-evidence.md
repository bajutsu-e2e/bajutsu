**English** · [日本語](BE-XXXX-pr-artifact-evidence-ja.md)

# BE-XXXX — Show run evidence in a pull request's Artifacts tab

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-pr-artifact-evidence.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-XXXX%22) |
| Implementing PR | [#3141](https://github.com/bajutsu-e2e/bajutsu/pull/3141) |
| Topic | Integration with external services |
| Related | [BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action.md) |
<!-- /BE-METADATA -->

## Introduction

This item adds a composite GitHub Action, `post-pr-artifact`. It publishes a finished `bajutsu run`
as a **pull request artifact**. That is a Markdown page GitHub shows in the Artifacts tab of a pull
request. An Actions artifact is a different feature: a file to download.

The page opens with the verdict and a table of every scenario, passing ones included. Each scenario that
did not pass then shows its step, its reason, its screenshot, and its video. Images appear in place, and videos
play in place. A passing scenario shows its last screenshot and its video. A rerun updates the same page.

This repository's web smoke job is the first user. The action builds on the manifest reader of
[BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action.md).

## Motivation

The `post-evidence` action of [BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action.md)
posts a comment that names each failing scenario. Three gaps remain for a reviewer.

- The comment cannot show an image. An Actions artifact link needs a signed-in browser. The comment
  thus links to the screenshot.
- A video arrives as a download.
- A passing run shows no evidence at all. The reviewer sees a count and a zip link.

GitHub now offers pull request artifacts as a public preview. A page there can embed images and
videos that GitHub stores. We confirmed the behavior on a scratch pull request,
[#3135](https://github.com/bajutsu-e2e/bajutsu/pull/3135).

After this change, a reviewer opens the Artifacts tab and watches the run without a download. That
tab is the observable difference. A pull request that runs the web smoke lists a `Web smoke` page.

## Detailed design

### What the preview accepts

The scratch pull request published pages with a workflow's `GITHUB_TOKEN`.

| Probe | Result |
|---|---|
| Text with `pull-requests: write` | Published |
| Text with `pull-requests: read` | Refused |
| The same name a second time | Updated the existing page |
| PNG, MP4, and WebM with `contents: write` and `pull-requests: write` | Published, and all three display in the page |
| PNG with `contents: read` | Refused |
| A Markdown body of about 2,000 KB | Published |
| Viewing while signed out | No Artifacts tab, even on a public repository |

Each reader must turn the preview on under their own Feature preview menu. The comment of
[BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action.md) thus stays, and
this page is an addition to it.

### The action

The action lives at `.github/actions/post-pr-artifact/`. Its script sits beside the script of
`post-evidence` and imports the manifest reader from it. The action installs no Bajutsu. It publishes
through `gh-pr-artifact` v0.5.1. GitHub maintains that extension of its command-line tool. The action
fetches the binary and checks its Secure Hash Algorithm (SHA) 256 digest before it runs. A release
tag can move, and the command-line tool cannot pin a binary extension by commit.

| Input | Default | Meaning |
|---|---|---|
| `run-dir` | `runs` | One run directory, or a root that holds several |
| `name` | `<workflow>-<job>` | Name of the page. The same name updates the same page |
| `artifact-url` | empty | The whole-run zip to link |
| `max-attachments` | `20` | Files attached in all, up to the extension's limit of 50 |
| `max-video-mb` | `10` | A larger video is named and not attached. At most 100 |
| `github-token` | the job's token | Token that publishes |

Failing scenarios take the attachment slots first. A failing scenario shows the screenshot of its
failing step. A passing one shows its last screenshot. When a file does not fit, the page
gives its path in the zip.

### Permissions

Attaching a file needs `contents: write`. A job that runs scenarios also runs the app and its
dependencies. Such a job must never hold that permission, so the action runs in a second job. That
job downloads the zip that `post-evidence` uploaded, and it runs no scenario. To support this,
`post-evidence` gains an `artifact-name` output. A test pins that no other job of the web
workflow can write contents.

### Errors

The action never changes a job's result. The extension refuses some files before any
upload, and then it saves nothing. An upload can also stop midway, which leaves a page with broken
images. In both cases the action prints a warning and publishes again without videos. The last
attempt carries the text alone. When that does not work either, the action warns and exits zero. The publishing job stays outside the required `E2E (web)` check. A pull request from a
fork gets a token without write access, so the job skips there.

### Data exposure

The page carries the text that the manifest already masks. Screenshots and videos are the app's own
pixels, which masking does not cover. `post-evidence` deletes its uploads after `retention-days`.
GitHub documents no such limit for a pull request artifact. A team decides with that in mind, and
the action publishes nothing until a workflow calls it.

### Glossary

- **Post-PR-artifact action**: the action this item adds. It belongs in
  `docs/reference/glossary-tooling.md`.
- **Pull request artifact**: GitHub's page in the Artifacts tab. The same entry defines it.

### Work breakdown

1. Spike: probe permissions, attachments, and body size on a scratch pull request.
2. Script and action: selection, rendering, and publishing. Unit tests cover the text fallback too.
3. `post-evidence`: the `artifact-name` output.
4. Adoption: the second job in the web workflow.
5. Documentation: the CI guide, the reports guide, and the glossary.

## Alternatives considered

- **Publish `report.html`.** The page refers to images by relative path. The extension refuses
  attachments on HTML, so the images would be missing.
- **Render a new HTML page with embedded images.** It needs `pull-requests: write` alone. One job
  would be enough. It would also need a second report renderer. We have not verified that a video
  plays there. The Markdown page plays videos today.
- **Extend the `post-evidence` action itself.** The two actions need different permissions. They also
  run in different jobs. One action would invite a caller to grant `contents: write` to the job that runs
  scenarios.
- **Replace the comment.** A reader who has not turned the preview on would see nothing.
- **Call the REST API directly.** The documentation does not describe the endpoints for attachments.
  The extension absorbs changes to them during the preview.
- **Adopt the action in the iOS and Android workflows now.** Their jobs do not call `post-evidence`
  yet. The web lane shows first whether the page is useful.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Spike: permissions, attachments, and body size
- [x] Script and action, with unit tests
- [x] `artifact-name` output of `post-evidence`
- [x] Adoption in the web workflow
- [x] Documentation and glossary

Log:

- 2026-12-16: [#3135](https://github.com/bajutsu-e2e/bajutsu/pull/3135) recorded what the preview accepts. A
  signed-in reader confirmed that the image and the videos display.

## References

- [GitHub Docs, pull request artifacts](https://docs.github.com/en/pull-requests/reference/pull-request-artifacts)
- [`gh-pr-artifact`](https://github.com/github/gh-pr-artifact), the extension that publishes the page
- [BE-0504](../BE-0504-pr-evidence-comment-action/BE-0504-pr-evidence-comment-action.md): the sticky comment and the manifest reader
