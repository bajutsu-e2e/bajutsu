"""Check and resolve the tokens of a web context block (BE-0529).

The block holds credentials issued out of band, so its values are tokens more often than literals.
Every question is asked of one scenario's *merged* block, so a target token the scenario overrode
needs no value. The runner resolves the block after the hook commands ran and before the driver
starts, which keeps the driver and the lifecycle free of any binding lookup: they see plain values.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from pathlib import Path

from bajutsu.common.config import Effective
from bajutsu.common.config.effective import WebConfig
from bajutsu.common.config.preconditions import merged_web_context
from bajutsu.common.runner.hook_scratch import ScratchView
from bajutsu.common.runner.sandbox import SCRATCH_MOUNT
from bajutsu.common.scenario import Preconditions, Scenario, interp
from bajutsu.common.scenario.hook_scopes import scope_tokens
from bajutsu.common.scenario.models.hook_command import SCOPE_SEP, split_hook_token
from bajutsu.common.scenario.models.web_context import WebContext, holds_hook_token


def target_context(eff: Effective, pre: Preconditions) -> WebContext | None:
    """The merged block of one target, with its `hooks` component tokens scoped to it (BE-0512).

    Args:
        eff: The target's resolved config.
        pre: The scenario's preconditions, whose block lies over the target's.

    Returns:
        A copy safe to mutate, or None for a target that starts from a blank context.

    Raises:
        ValueError: A token writes a target scope Bajutsu writes itself.
    """
    merged = merged_web_context(eff, pre)
    return None if merged is None else _scoped(merged, eff)


def _scoped(block: WebContext, eff: Effective) -> WebContext:
    """A copy of *block* whose component tokens read under *eff*'s target."""
    copy = block.model_copy(deep=True)
    scope_tokens(
        copy,
        eff.target,
        {
            name: {eff.target}
            for name, entry in eff.hooks.named().items()
            if entry.origin is not None
        },
    )
    return copy


def context_tokens(eff: Effective, pre: Preconditions) -> set[str]:
    """The tokens the merged block of one target reads."""
    block = target_context(eff, pre)
    return set() if block is None else interp.find_tokens(block.model_dump(by_alias=True))


def resolve_state_path(
    template: str,
    bindings: Mapping[str, str],
    *,
    base_dir: Path | None,
    scratch: ScratchView | None,
) -> str:
    """The file a token-built `storageState` names, confined to the scratch directories.

    Args:
        template: The path as written, holding at least one `${hooks.*}` token.
        bindings: The values the hook commands wrote.
        base_dir: The suite root a relative result resolves against.
        scratch: The run's and the scenario's scratch directories.

    Returns:
        The absolute path outside any container.

    Raises:
        ValueError: The path resolves outside both scratch directories. The message holds the
            template and never the value, which a masked hook may have written.
    """
    value = str(interp.interpolate(template, bindings))
    outside = (
        f"subject.context.storageState {template!r} resolves outside the run's and the "
        "scenario's scratch directories (a command writes the file into $BAJUTSU_SCRATCH_DIR)"
    )
    if scratch is None:
        raise ValueError(outside)
    if scratch.mounted is not None and value.startswith(f"{SCRATCH_MOUNT}/"):
        value = str(scratch.mounted / value.removeprefix(f"{SCRATCH_MOUNT}/"))
    # Resolved before the check, so neither `..` nor a link a command planted leads out.
    path = ((base_dir or Path.cwd()) / value).resolve()
    if not any(path.is_relative_to(root) for root in scratch.roots):
        raise ValueError(outside)
    return str(path)


def context_hook_names(effs: Iterable[Effective], scenarios: Iterable[Scenario]) -> frozenset[str]:
    """The hook entry names a context block reads, which the run masks as if they set `mask: true`.

    A context value is a credential, and an entry's log and output file are copied into the run
    (BE-0491). A scenario that overrides or drops the target's token still counts: masking a value no
    one reads costs nothing, while missing one writes a live session into the evidence.
    """
    blocks = [cfg.context for eff in effs if isinstance(cfg := eff.platform_config, WebConfig)]
    blocks += [s.preconditions.subject.context for s in scenarios if s.preconditions is not None]
    names: set[str] = set()
    for block in blocks:
        if block is None:
            continue
        for token in interp.find_tokens(block.model_dump(by_alias=True, exclude_none=True)):
            if token.startswith("hooks."):
                name, _ = split_hook_token(token)
                # A target scope (`<target>:<name>`) is dropped: entries are matched by name.
                names.add(name.rpartition(SCOPE_SEP)[2])
    return frozenset(names)


def resolve_context_tokens(
    eff: Effective,
    scenario: Scenario,
    bindings: Mapping[str, str] | None,
    scratch: ScratchView | None = None,
) -> tuple[Effective, Scenario]:
    """*eff* and *scenario* with the tokens of both context blocks substituted.

    Only the copies handed to the lease change; the caller keeps the originals, so the recorded
    scenario and the manifest show the token and never its value. A token the bindings do not
    provide stays in place and fails when the driver applies it.

    Raises:
        ValueError: As `resolve_state_path`, for the `storageState` that survives the merge.
    """
    cfg = eff.platform_config
    if not bindings or not isinstance(cfg, WebConfig):
        return eff, scenario
    pre = scenario.preconditions
    own = pre.subject.context
    scenario_wins = own is not None and own.storage_state is not None
    dropped = "context" in pre.subject.model_fields_set and own is None

    def resolved(block: WebContext | None, *, wins: bool) -> WebContext | None:
        if block is None:
            return None
        dumped = _scoped(block, eff).model_dump(by_alias=True, exclude_none=True)
        if not interp.find_tokens(dumped) & bindings.keys():
            return block
        values = interp.interpolate(dumped, bindings)
        state = dumped.get("storageState")
        if state is not None and holds_hook_token(state):
            # Dropped rather than left unchecked when another level's path wins: the merge discards
            # this one, so it must never carry a path nothing confined.
            values["storageState"] = (
                resolve_state_path(state, bindings, base_dir=eff.base_dir, scratch=scratch)
                if wins
                else None
            )
        return WebContext.model_validate(values)

    context = resolved(cfg.context, wins=not scenario_wins and not dropped)
    eff = replace(eff, platform_config=replace(cfg, context=context))
    if own is not None:
        subject = pre.subject.model_copy(update={"context": resolved(own, wins=True)})
        scenario = scenario.model_copy(
            update={"preconditions": pre.model_copy(update={"subject": subject})}
        )
    return eff, scenario
