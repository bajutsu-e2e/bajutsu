"""The target-independent half of codegen: naming, escaping, and assembling a generated file."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from typing import Any

from bajutsu.common.scenario import (
    STEP_ACTIONS,
    Assertion,
    Interrupt,
    InterruptEntry,
    Scenario,
    Step,
    find_css,
    find_tag,
)
from bajutsu.common.scenario.models.actions import (
    Eval,
    Generate,
    InstallApp,
    Manual,
    Otp,
    ParseJson,
    SetPrimaryTarget,
    Totp,
    Websocket,
    bypass_hint,
)
from bajutsu.common.scenario.models.steps import Parallel

from .code_generator import CodeGenerator
from .codegen_error import CodegenError

# Body lines (launch env, launch, steps, the expect block) sit one level inside the test function;
# the structural braces (`scenario_open` / `scenario_close`) carry their own indent. Both targets
# comment in C-style, so the `// expect` divider is shared.
_BODY_INDENT = "    "
_EXPECT_COMMENT = "// expect"
# The `setup` phase (BE-0392) needs no per-target construct: emitting its steps inline at the top of
# the test body is exactly its runtime meaning — they run first, and a failure aborts the rest. The
# divider is what keeps them readable as a phase rather than as more of the scenario's own steps.
_SETUP_COMMENT = "// setup (bajutsu lifecycle phase)"

# Regex metacharacters. A `labelMatches` value is a Python `re.search` pattern; only a
# metacharacter-free one is a plain substring a black-box target can map faithfully (NSPredicate
# `CONTAINS` on XCUITest, `By.textContains` on UI Automator). A real regex has no faithful form on
# either — NSPredicate `MATCHES` and `By.text(Pattern)` are full, differently-anchored matches — so
# it stays a `// TODO`. Shared here so a third target inherits the same substring/regex split.
_RE_METACHARS = set(r".^$*+?{}[]\|()")

# Every character that ends a `//` line comment in the generated targets — a lone `\r`, `\n`, a
# `\r\n`, and the Unicode line/paragraph separators (U+2028 / U+2029) — so agent-authored free text
# folded into a `// TODO` reason can never spill onto an unprefixed physical line (BE-0185).
_LINE_TERMINATORS = re.compile(r"[\r\n\u2028\u2029]+")


# `if` / `forEach` / `extract` are evaluated at run time against the live UI tree — a branch on the
# current state, a loop over the live match set, a capture of a resolved element's property. A static
# generated test has no runtime to reproduce that, so no target emits them (they fell through to a
# no-op `// TODO` stub before BE-0297). Silently dropping a whole branch or loop body is exactly the
# degradation the determinism-first directive forbids, so codegen refuses loudly at generation time
# and names `bajutsu run` as the faithful path — rather than emitting a test that quietly does less.
_RUNTIME_ONLY_HINT = "codegen has no runtime to evaluate it; run the scenario with `bajutsu run`"


def _collapse_line_terminators(text: str) -> str:
    """Fold any run of line terminators into a single space so text stays on one `//` comment line."""
    return _LINE_TERMINATORS.sub(" ", text)


# The whitespace escapes every target's string literal shares: a raw line break is a syntax error in
# a Swift, Kotlin or TypeScript literal alike, and an escaped tab stays visible in review. One table,
# so a target cannot drift from the others the way the Swift and TypeScript helpers once did.
WHITESPACE_ESCAPES = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}


def escape_literal(text: str, extra: dict[str, str]) -> str:
    """Escape `text` for the inside of a quoted string literal in a generated test.

    Args:
        text: The scenario value to embed.
        extra: The target's own additions on top of the shared backslash and whitespace escapes —
            its quote character, and whatever else its literal syntax reserves.

    Returns:
        The escaped text, without the surrounding quotes.
    """
    # One pass over the characters, so an escape's own backslash is never escaped a second time.
    table = {ord(char): escape for char, escape in WHITESPACE_ESCAPES.items()}
    table[ord("\\")] = "\\\\"
    table.update({ord(char): escape for char, escape in extra.items()})
    return text.translate(table)


def _one_line_comment(line: str) -> str:
    """Keep a `//` comment line on one physical line, whatever scenario text it quotes.

    A `// TODO` names the step it stands for by quoting its values — a URL, a label, a variable
    name. A line terminator in one would end the comment and leave the rest of the value as an
    unprefixed line the target compiles as code, so the scenario-body walk folds every such line.
    That covers the values no call site can reach — a `request` label interpolated unquoted — while
    a comment outside the body (a preamble, a footer) still folds at its own interpolation.
    """
    return _collapse_line_terminators(line) if line.lstrip().startswith("//") else line


def sleep_ms(seconds: float) -> int:
    """A `sleep` step's pause in whole milliseconds, rounded up so it never emits a no-op wait.

    `ms` truncates, which suits a gesture duration but would turn a sub-millisecond pause into zero.
    """
    return max(1, math.ceil(seconds * 1000))


def sleep_comment(reason: str) -> str:
    """The `//` comment carrying a `sleep` step's reason, so a generated fixed pause stays reviewable."""
    return f"// fixed pause: {_collapse_line_terminators(reason)}"


def ident(name: str) -> str:
    """Turn a scenario name into a test-method identifier (`test_`-prefixed, digit-safe).

    Swift and Kotlin both forbid a bare identifier starting with a digit and allow only
    `[0-9a-zA-Z_]`, so the sanitization is language-agnostic; a JS/TS target emitting a `test(...)`
    call with a string label does not need it.
    """
    cleaned = re.sub(r"[^0-9a-zA-Z]+", "_", name).strip("_")
    if not cleaned:
        cleaned = "scenario"
    if cleaned[0].isdigit():
        cleaned = "_" + cleaned
    return f"test_{cleaned}"


class IdentAllocator:
    """Hands out one `ident()` per scenario, suffixing `_2`, `_3`, … on a collision.

    `ident()` folds every non-ASCII or punctuation run to `_`, so distinct scenario names (two
    Japanese titles, `login-flow` and `login flow`) can map to one identifier, and a duplicate
    method in one Swift/Kotlin class does not compile. One allocator lives per generated class,
    and `allocate()` runs exactly once per scenario, in file order: allocating the same name
    twice hands back a `_2` suffix rather than the identifier it gave the first time.
    """

    def __init__(self) -> None:
        self._used: set[str] = set()

    def allocate(self, name: str) -> str:
        base = ident(name)
        candidate, n = base, 1
        while candidate in self._used:
            n += 1
            candidate = f"{base}_{n}"
        self._used.add(candidate)
        return candidate


def class_name(name: str, suffix: str) -> str:
    """Turn a file stem into a PascalCase test-class name with `suffix` appended.

    Args:
        name: The file stem to derive the class name from.
        suffix: The per-target class-name suffix (`"UITests"` for XCUITest, `"UITest"` for UI
            Automator).

    The digit-prefix guard applies to every target: a Swift or Kotlin `class` name has the same
    no-leading-digit restriction as a method identifier, so a digit-leading stem is prefixed `_`.
    """
    cleaned = re.sub(r"[^0-9a-zA-Z]+", " ", name).title().replace(" ", "")
    if not cleaned:
        cleaned = "Generated"
    if cleaned[0].isdigit():
        cleaned = "_" + cleaned
    return f"{cleaned}{suffix}"


def ms(seconds: float) -> int:
    """Convert a `float` seconds duration into an `int` milliseconds count for a generated call."""
    return int(seconds * 1000)


def is_plain_substring(pattern: str) -> bool:
    """Whether a `labelMatches` pattern is a metacharacter-free plain substring (not a real regex).

    True means the pattern can map faithfully to a native substring-contains call; False means it is
    a real regex with no faithful native form (the caller emits a `// TODO`).
    """
    return not (set(pattern) & _RE_METACHARS)


def network_unsupported(subject: str) -> str:
    """The `// TODO` reason for a network assertion on a target with no interception surface.

    Args:
        subject: The backend named in the message (`"XCUITest"`, `"the adb backend"`).

    Both black-box mobile targets emit the same shaped `// TODO` for a `request` assertion or
    `until: { request }` wait; only the named backend differs.
    """
    return f"{subject} has no network interception; assert via a mock/proxy; not generated"


def manual_todo(label: str, bypass: str | None) -> str:
    """The `// TODO` reason for a `manual` human-takeover step (BE-0185), shared by every target.

    Args:
        label: What the human did (the recorded operation, e.g. "solve the CAPTCHA").
        bypass: A deterministic bridge to wire (a test-build flag, a device-control / device-state
            primitive) when one exists, or None for an operation with no run-time equivalent.

    An operation only a human can perform has no generated-test form on any backend, so — like the
    `setLocation` / `push` device-control TODOs — it renders as a labeled `// TODO` naming what to
    wire (`bypass`) or that nothing can (a real CAPTCHA), never a silent skip that would fake a pass.
    """
    # `label`/`bypass` are agent-authored free text (only secret-masked, never newline-stripped), so
    # any line terminator embedded in one would break out of the `// TODO` comment into a new,
    # unprefixed physical line of generated source that CI then compiles. JavaScript ends a `//`
    # comment at U+2028 / U+2029 too (ECMA-262 `LineTerminator`), while Swift and Kotlin/Java end one
    # only at LF/CR/CRLF; collapsing all of them in this one shared helper is harmless where a target
    # is stricter and keeps the whole reason on the comment line, mirroring `uiautomator.py`'s `_s`.
    safe_label = _collapse_line_terminators(label)
    safe_bypass = _collapse_line_terminators(bypass) if bypass else None
    return f"{safe_label} — {bypass_hint(safe_bypass)}; not generated"


def _has_placeholder(value: object) -> bool:
    if isinstance(value, str):
        return "${" in value
    if isinstance(value, dict):
        return any(_has_placeholder(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_placeholder(v) for v in value)
    return False


def placeholder_todo(model: Step | Assertion, kind: str) -> str | None:
    """The `// TODO` for a step or assertion carrying a `${...}` placeholder, else None.

    The runner substitutes `${secrets.*}` / `${vars.*}` at run time; a generated test has no binding
    to read them from, so emitting the value would type or assert the literal placeholder text, a
    silent semantic difference from `bajutsu run`. Only the field name is named, never its value.
    """
    for field, value in model.model_dump(by_alias=True, exclude_none=True).items():
        # `name` and `from` are report / provenance metadata no target emits: a token in one leaves
        # the generated call identical, so it must not suppress an otherwise faithful step.
        if field in {"name", "from"}:
            continue
        if _has_placeholder(value):
            return (
                f"// TODO: {kind} {_collapse_line_terminators(str(field))} — "
                "runtime-substituted ${...} placeholder; not generated"
            )
    return None


def install_app_todo(install: InstallApp) -> list[str]:
    """The `// TODO` for an `installApp` step (BE-0447).

    It installs another device-group member's build on a shared device. A generated test drives one
    app on one device, so it renders as a labeled comment, never a silent skip.
    """
    return [
        f"// TODO: installApp(from: {_collapse_line_terminators(install.from_)}) — "
        "installs another target's build on a shared device; not generated"
    ]


def set_primary_target_todo(primary: SetPrimaryTarget) -> list[str]:
    """The `// TODO` for a `setPrimaryTarget` step (BE-0447).

    It only moves the target later steps follow, and is legal with a single declared target, the one
    shape that reaches these generators today.
    """
    return [
        "// TODO: setPrimaryTarget(target: "
        f"{_collapse_line_terminators(primary.target)}) — "
        "moves the default target across targets; not generated"
    ]


def eval_todo(evaluation: Eval) -> list[str]:
    """The `// TODO` for an `eval` step (BE-0472).

    `eval` transforms a `${vars.*}` value inside the bajutsu runner; no generated test has that
    runner, so — like `generate` — it renders as a labeled comment naming the variables it would
    have written, never a silent skip.
    """
    names = ", ".join(_collapse_line_terminators(n) for n in evaluation.into.names)
    return [f"// TODO: eval(into: {names}) — runner-computed value; not generated"]


def parse_json_todo(parse: ParseJson) -> list[str]:
    """The `// TODO` for a `parseJson` step (BE-0516).

    Like `eval`, it computes `${vars.*}` values inside the bajutsu runner, so it renders as a labeled
    comment naming the variables it would have written, never a silent skip.
    """
    names = ", ".join(_collapse_line_terminators(f.var) for f in parse.extract)
    return [f"// TODO: parseJson(into: {names}) — runner-computed values; not generated"]


def websocket_todo(websocket: Websocket) -> list[str]:
    """The `// TODO` for a `websocket` step (BE-0533).

    The bajutsu runner opens the connection, sends the frames, and judges the replies; no generated
    test has an equivalent, so it renders as a labeled comment giving the count, never the address
    or a header.
    """
    return [
        f"// TODO: websocket({len(websocket.send or [])} frames sent) — "
        "a runner-side protocol exchange; not generated"
    ]


def parallel_todo(parallel: Parallel) -> list[str]:
    """The `// TODO` for a `parallel` step (BE-0522).

    The bajutsu runner sends the requests together and judges their statuses; no generated test does
    either, so it renders as a labeled comment giving the count, never a URL.
    """
    return [
        f"// TODO: parallel({len(parallel.steps)} http requests) — "
        "sent together by the runner; not generated"
    ]


def totp_todo(totp: Totp) -> list[str]:
    """The `// TODO` for a `totp` step (BE-0046).

    The bajutsu runner computes the RFC 6238 code from a secret no generated test holds, so it
    renders as a labeled comment naming the generator and the variable, never the secret.
    """
    parts: list[str] = []
    if totp.name is not None:
        parts.append(f"name: {_collapse_line_terminators(totp.name)}")
    if totp.into is not None:
        parts.append(f"into: {_collapse_line_terminators(totp.into.var)}")
    return [f"// TODO: totp({', '.join(parts)}) — RFC 6238 OTP; not generated"]


def otp_todo(otp: Otp) -> list[str]:
    """The `// TODO` for an `otp` step (BE-0046), naming the generator and the variable."""
    return [
        f"// TODO: otp(from: {_collapse_line_terminators(otp.from_)}, "
        f"into: {_collapse_line_terminators(otp.into.var)}) — RFC 6238 OTP; not generated"
    ]


def generate_todo(generate: Generate) -> list[str]:
    """The `// TODO` for a `generate` step (BE-0377).

    The value is a generator draw or a clock read in the bajutsu runner, which no generated test has.
    """
    kind = "random" if generate.random is not None else "datetime"
    return [
        f"// TODO: generate({kind}, into: {generate.into.var}) — runner-computed value; "
        "not generated"
    ]


def manual_step_todo(manual: Manual) -> list[str]:
    """The `// TODO` for a `manual` step, which only a human can perform (BE-0185)."""
    return [f"// TODO: manual step — {manual_todo(manual.label, manual.bypass)}"]


def unsupported_step(_action: object) -> list[str]:
    """The `// TODO` for a step kind a target has no translation for."""
    return ["// TODO: unsupported step"]


type StepEmitters = Mapping[str, Callable[[Any], list[str]]]
"""A target's line builder for each step kind, called with the value of that step's action."""

# The kinds no target can translate, because the bajutsu runner or a person does the work.
RUNNER_ONLY_EMITTERS: StepEmitters = {
    "generate": generate_todo,
    "manual": manual_step_todo,
    "install_app": install_app_todo,
    "set_primary_target": set_primary_target_todo,
    "eval_": eval_todo,
    "parse_json": parse_json_todo,
    "parallel": parallel_todo,
    "websocket": websocket_todo,
    "totp": totp_todo,
    "otp": otp_todo,
}


def emit_by_kind(emitters: StepEmitters, step: Step) -> list[str]:
    """The lines *emitters* gives for the one action *step* carries."""
    kind = next(a for a in STEP_ACTIONS if getattr(step, a) is not None)
    return emitters[kind](getattr(step, kind))


def permissions_setup_lines(scenario: Scenario) -> list[str]:
    """The `// TODO` lines naming each `permissions` entry (BE-0276), one per service.

    No target here generates app-level test code that can pre-set OS permission state (bajutsu
    applies the field itself, before the generated test's launch step runs) — the same
    "labeled TODO, not generated" shape as the `setLocation` / `push` step TODOs (BE-0026), and
    named per service (not the field as a whole) so a scenario with a mixed grant/revoke set is
    unambiguous in the generated output. Shared by every target via `setup_lines` since none can
    represent it.
    """
    return [
        f"// TODO: permissions.{service} ({action}) — bajutsu applies this before launch; not generated"
        for service, action in scenario.permissions.items()
    ]


def interrupts_setup_lines(scenario: Scenario) -> list[str]:
    """The `// TODO` lines naming each `interrupts` handler (BE-0314), one per entry.

    No native XCUITest / Espresso / Playwright construct maps onto "check this condition
    opportunistically throughout the whole test," so — like `permissions_setup_lines` — this renders
    a labeled `// TODO` naming the field and each entry's condition rather than a silent skip. Only a
    scenario's own `interrupts` are visible to codegen (the walk sees the scenario, not the resolved
    config), matching how `permissions_setup_lines` emits only `scenario.permissions`.
    """
    return [
        f"// TODO: interrupts[{i}] "
        f"{_collapse_line_terminators(str(_interrupt_summary(entry)))}"
        " — bajutsu checks this opportunistically at run time; not generated"
        for i, entry in enumerate(scenario.interrupts)
    ]


def _interrupt_summary(entry: InterruptEntry) -> dict[str, Any]:
    # A screen entry is named by its condition, as before BE-0473; a systemAlert or tipKit entry is
    # its own whole declaration.
    target = entry.condition if isinstance(entry, Interrupt) else entry
    return target.model_dump(by_alias=True, exclude_none=True, exclude_defaults=True)


def indent_lines(lines: list[str], levels: int = 1) -> list[str]:
    """Indent `lines` by `levels` body levels, leaving blank lines blank.

    The teardown emitters build nested blocks (a `finally`, an outcome `if`) whose contents must sit
    one level in from the wrapped body the walk already indents — same unit, so the two agree.
    """
    pad = _BODY_INDENT * levels
    return [f"{pad}{line}" if line else "" for line in lines]


def css_todo(node: Step | Assertion, quote: Callable[[str], str]) -> str | None:
    """A labeled `// TODO` for a step or assertion holding a `css` selector, or None (BE-0525, BE-0542).

    Only the web resolves CSS, so a native test has nothing to run it against. The whole step or
    assertion becomes the TODO rather than a locator placeholder, which a negated `exists` or a
    `count equals: 0` would pass without ever checking anything. `quote` is the target's string literal.
    """
    css = find_css(node)
    if css is None:
        return None
    return f"// TODO: css(selector: {quote(css)}) — web-only; not generated"


def web_selector_todo(node: Step | Assertion, quote: Callable[[str], str]) -> str | None:
    """A labeled `// TODO` for a step or assertion holding a web-only selector (`css` or `tag`), or None.

    A native target has no tag-name query over every visible element either (BE-0577), and for the
    same reason as `css_todo` the whole step becomes the TODO, not a locator placeholder.
    """
    if (todo := css_todo(node, quote)) is not None:
        return todo
    tag = find_tag(node)
    if tag is None:
        return None
    return f"// TODO: tag(name: {quote(tag)}) — web-only; not generated"


def _reject_runtime_only(step: Step) -> None:
    """Fail loudly on a runtime-only construct no target can translate to a static test (BE-0297)."""
    if step.when is not None:
        # A block gated on `env` or a route has no run that could decide it; deciding the static
        # fields would need the run's target and platform rules here (BE-0513).
        raise CodegenError(
            f"codegen does not support a conditional setup block (`when`) — {_RUNTIME_ONLY_HINT}"
        )
    if step.if_ is not None:
        raise CodegenError(
            f"codegen does not support the `if` control-flow step — {_RUNTIME_ONLY_HINT}"
        )
    if step.for_each is not None:
        raise CodegenError(
            f"codegen does not support the `forEach` control-flow step — {_RUNTIME_ONLY_HINT}"
        )
    if step.while_ is not None:
        raise CodegenError(
            f"codegen does not support the `while` control-flow step — {_RUNTIME_ONLY_HINT}"
        )
    if step.extract is not None:
        raise CodegenError(f"codegen does not support the `extract` capture — {_RUNTIME_ONLY_HINT}")


def step_lines(gen: CodeGenerator, step: Step) -> list[str]:
    # `openUrl` / `navigate` keep their own labelled TODO, and an `assert` step checks each
    # assertion itself so a clean one still emits.
    own_handling = (
        step.open_url is not None or step.navigate is not None or step.assert_ is not None
    )
    if not own_handling and (todo := placeholder_todo(step, "step")) is not None:
        return [todo]
    return gen.step_lines(step)


def _scenario_lines(
    scenario: Scenario, app_launch_env: dict[str, str], gen: CodeGenerator
) -> list[str]:
    env = {**app_launch_env, **scenario.preconditions.subject.launch.env}
    for rule in scenario.cleanup:
        if rule.when is not None:
            raise CodegenError(
                f"codegen does not support a cleanup rule with `when` — {_RUNTIME_ONLY_HINT}"
            )
        for hook_step in rule.steps:
            _reject_runtime_only(hook_step)
    cleanup = gen.cleanup_lines(scenario.cleanup)
    body: list[str] = list(gen.setup_lines(scenario))
    body.extend(gen.launch_env_line(k, v) for k, v in env.items())
    body.append(gen.launch_line())
    body.append("")
    # Everything the teardown must observe sits inside the wrap — `setup` included, since a failing
    # `setup` step dispatches `cleanup` as a `failure` outcome at run time too.
    body.extend(cleanup.prologue)
    inner: list[str] = []
    if scenario.setup:
        inner.append(_SETUP_COMMENT)
        for step in scenario.setup:
            _reject_runtime_only(step)
            inner.extend(step_lines(gen, step))
        inner.append("")
    for step in scenario.steps:
        _reject_runtime_only(step)
        inner.extend(step_lines(gen, step))
    if scenario.expect:
        inner.append("")
        inner.append(_EXPECT_COMMENT)
        for assertion in scenario.expect:
            inner.extend(gen.assertion_lines(assertion))
    pad = _BODY_INDENT * cleanup.body_indent
    body.extend(f"{pad}{line}" if line else "" for line in inner)
    body.extend(cleanup.epilogue)
    return [
        gen.scenario_open(scenario.name),
        *(f"{_BODY_INDENT}{_one_line_comment(line)}" if line else "" for line in body),
        gen.scenario_close(),
    ]


def render_test_file(
    scenarios: list[Scenario], app_launch_env: dict[str, str] | None, gen: CodeGenerator
) -> str:
    """Render the whole test file: preamble, one block per scenario (blank-line separated), footer."""
    env = app_launch_env or {}
    body: list[str] = list(gen.file_preamble())
    for scenario in scenarios:
        body.extend(_scenario_lines(scenario, env, gen))
        body.append("")
    body.extend(gen.file_footer())
    return "\n".join(body) + "\n"
