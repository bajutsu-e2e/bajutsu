"""Resolve the `${secrets.*}` / `${hooks.*}` tokens of a web context block before the lease (BE-0529).

The block holds credentials issued out of band, so its values are tokens more often than literals.
The runner resolves them after the hook commands ran and before the driver starts, which keeps the
driver and the lifecycle free of any binding lookup: they see plain values.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace

from bajutsu.common.config import Effective
from bajutsu.common.config.effective import WebConfig
from bajutsu.common.scenario import Scenario, interp
from bajutsu.common.scenario.models.hook_command import SCOPE_SEP, split_hook_token
from bajutsu.common.scenario.models.web_context import WebContext


def _resolved(context: WebContext | None, bindings: Mapping[str, str]) -> WebContext | None:
    if context is None:
        return None
    dumped = context.model_dump(by_alias=True, exclude_none=True)
    if not interp.find_tokens(dumped) & bindings.keys():
        return context
    return WebContext.model_validate(interp.interpolate(dumped, bindings))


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
    eff: Effective, scenario: Scenario, bindings: Mapping[str, str] | None
) -> tuple[Effective, Scenario]:
    """*eff* and *scenario* with the tokens of both context blocks substituted.

    Only the copies handed to the lease change; the caller keeps the originals, so the recorded
    scenario and the manifest show the token and never its value. A token the bindings do not
    provide stays in place and fails when the driver applies it.
    """
    if not bindings:
        return eff, scenario
    cfg = eff.platform_config
    if isinstance(cfg, WebConfig):
        eff = replace(eff, platform_config=replace(cfg, context=_resolved(cfg.context, bindings)))
    pre = scenario.preconditions
    if pre is not None and pre.subject.context is not None:
        subject = pre.subject.model_copy(
            update={"context": _resolved(pre.subject.context, bindings)}
        )
        scenario = scenario.model_copy(
            update={"preconditions": pre.model_copy(update={"subject": subject})}
        )
    return eff, scenario
