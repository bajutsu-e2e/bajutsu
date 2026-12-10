<!--
Adapted from nakamura001, "Making the technical documents Codex writes easier to read"
(2026-10-09), a write-up of what makes step-by-step technical articles easy to follow.
-->

# Document structure and procedure steps

These rules govern the layout of a whole document and the writing of a procedure. They matter most
in a document the reader works through while acting: a how-to, a setup guide, or an explanation of a
feature. A document whose headings are fixed by a template keeps those headings; the rest applies.

## Leave the reader nothing to guess

Readability comes from how little the reader must fill in alone. After drafting, check that a
reader never has to guess:

- the order to read in, and the order to work in;
- how the terms relate to each other;
- the concrete operation and the concrete input;
- the condition that means the step succeeded.

Do not cut a prerequisite or a success check to make a document shorter.

## Titles and openings

- **Narrow the question in the title:** the task, the tool, and the method. Weak: "About the
  browser driver". Strong: "Install the browser driver's Chromium on Linux".
- **Keep the preamble short:** the subject and the environment it assumes, then start.
- **Gather the prerequisites in one place**, so a reader can tell at once whether the document
  applies to them.

## Heading order

- **Follow the reader's order:** the order the reader works, or the order their questions arise.
- **Explain the parts before the procedure that uses them.**
- **Start from a standard shape.** How-to: what the reader can do, prerequisites, the shortest
  procedure, checking the result, then variations. Explanation: the problem, what the technique
  does, its components and their roles, then examples.

## Writing one procedure step

Build each step from up to five units, adding one whenever its absence would force a guess:
**purpose**, **operation** (where to act and what to do), **input** (the command, code, or value),
**check** (the output that means success), and **note** (a reason or caution needed here, nothing
more).

- **Put the instruction next to what the reader uses verbatim:** the command, the file name, the
  value, directly below the instruction.
- **Give each self-contained operation its own step.**
- **Show the result of success**, not the input alone: the expected log, file, or number.

## How terms relate

- **Explain components along one shared axis:** each one's role, and how they relate, never a bare
  list of names.
- **Keep a name once chosen.** Repeat it instead of varying it.

## The main path and the extras

- **Make the main path a single road**, end to end in one environment with one configuration. Move
  other environments and tuning to a later section.
- **Serve both readers:** the first-timer follows the road; the returning reader jumps to a section.

## Visual and semantic breaks

- **Give each element one job:** headings, explanations, lists, code, and images each do different
  work, and a visual break falls where the meaning breaks.
- **Place an image or an output right after the sentence that describes it.**
