# Proposal rules

Read this before you create or change a proposal in `@@proposals.dir@@/`. A proposal is a design
that implementation follows as its spec. Work that needs no design is a plain issue, not a
proposal.

## Files

- **One directory per proposal.** `@@proposals.dir@@/<id>-<slug>/` holds `<id>-<slug>.md`.
@@if languages.has_mirrors@@
  When proposals are mirrored, it also holds one mirror per language (`<id>-<slug>@@languages.mirror_suffix@@.md`
  for `@@languages.mirrors@@`). Write every language in the same change.
@@endif@@
- **The path never moves once numbered**, whatever the status.
- **Create a proposal with the command**, never by hand:
  `@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py new <slug> --title "<title>"`. It writes the files from the
  template with every section seeded.
- **Keep the shape.** In order: the language switch line (mirrored proposals only), the
  `# <id> — <title>` heading with an em dash, the metadata block between
  `<!-- @@proposals.metadata_marker@@ -->` and `<!-- /@@proposals.metadata_marker@@ -->`, then the
  sections the template defines. Mark what is not known yet `TBD`; never drop a section.
@@if languages.has_mirrors@@
- **The metadata block is machine-read.** Every language file holds the same facts. A mirror
  writes its header, field names, status words, and topics as its language's metadata table
  translates them (what `new` writes), and keeps every other value, such as links and handles,
  as in the source. The prose and the section headings are translated.
@@endif@@

## Ids

- **New proposals use the placeholder `@@proposals.id_placeholder@@`.** The real id
  (`@@proposals.id_example@@`, `@@proposals.digits@@` digits) is allocated on
  `@@project.default_branch@@` after the pull request merges, in merge order.
@@if !proposals.allow_manual@@
  Never pick a number by hand: `check --base` fails a proposal numbered in its own pull request.
@@endif@@
- **Ids are permanent.** Never renumber a proposal and never reuse a number.
- **Never reference a new proposal by its placeholder from another file.** Allocation rewrites
  only the proposal's own files, so such a link would dangle. `check` reports it. Link the
  proposal after it has its number.

## Metadata

| Field | Required | Value |
|---|---|---|
| `Proposal` | yes | A link to the file itself |
| `Author` | yes | `[@handle](https://github.com/handle)` of whoever first wrote it |
| `Status` | yes | One of the statuses below, in bold |
| `Tracking issue` | when the project has a repository | The issue search link `new` writes; derived from the id |
| `Implementing PR` | no | Every pull request that delivers the proposal |
@@if proposals.topics@@
| `Topic` | yes | One of: @@proposals.topics@@ |
@@else@@
| `Topic` | no | A short area name |
@@endif@@
| `Related` | no | Links to related proposals |
| `Superseded by` | no | A link to the replacing proposal |
| `Origin` | no | A link to the proposal this one came from |

Fields keep this order.

## Status

- **`Status` is one of** @@proposals.statuses@@.
- **@@proposals.closed_statuses@@ close the proposal's tracking issue;** every other status keeps
  it open, and moving back to one reopens it.
- **The code decides the status.** The pull request that ships a proposal's code sets `Status`
  in the same change, ticks its `Progress` boxes, and adds itself to `Implementing PR`. Never
  leave a proposal open once its code has shipped.
- **Rejecting a proposal keeps its body.** Open the first section with
  `> **Rejected — <reason>.**`, continue the blockquote with why rejection fits better than
  deferral, add a dated `Progress` entry, and link any replacing proposal with a
  `Superseded by` row. `check` fails a rejected proposal without that opening.

## Sections

- **`Detailed design` lists the work as units** that do not overlap and together cover the
  whole change.
- **`Progress` is a checklist with one box per unit**, ticked as the unit lands, plus a short
  dated log with pull request links. Strike through a unit closed without code and note why
  beneath it; name the proposal that took it over, if any.

## Links

- **Keep links reciprocal.** `Related` and `Superseded by` point both ways: the successor lists
  the old proposal under `Related`, and the old one names its successor under `Superseded by`.
- **Link another proposal by relative path**, such as `../<id>-<slug>/<id>-<slug>.md`. `check`
  fails a relative link whose target does not exist.

## Tracking issues

- Every open proposal has a GitHub issue labelled `@@proposals.tracking_label@@` with its id in
  the title. The issue's assignees record who works on the proposal, and nothing else does.
- Before you start, find that issue and assign yourself.
- The issues open, close, and reopen automatically from `Status` after each merge. Never close
  one by hand.

## Commands

| Command | Does |
|---|---|
| `@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py new <slug> --title "…"` | Create a placeholder proposal |
| `@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py check` | Validate every proposal's format; run it before you push, or make the gate (`@@commands.gate@@`) run it |
| `@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py find --grep <word>` | Find proposals by keyword; also `--status`, `--topic`, `--id` |

@@ext rules@@
