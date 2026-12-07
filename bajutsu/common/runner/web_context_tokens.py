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
from bajutsu.common.scenario.models.web_context import WebContext, WebHeaders


def _resolved(context: WebContext | None, bindings: Mapping[str, str]) -> WebContext | None:
    if context is None:
        return None
    dumped = context.model_dump(by_alias=True, exclude_none=True)
    if not interp.find_tokens(dumped) & bindings.keys():
        return context
    return WebContext.model_validate(interp.interpolate(dumped, bindings))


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


def _own_groups(
    effs: Iterable[Effective], scenarios: Iterable[Scenario]
) -> list[tuple[str, WebHeaders]]:
    """Every header group the run's targets and scenarios write, with the level that wrote it."""
    groups: list[tuple[str, WebHeaders]] = []
    for eff in effs:
        cfg = eff.platform_config
        if isinstance(cfg, WebConfig) and cfg.context is not None and cfg.context.headers:
            groups.append(("target", cfg.context.headers))
    for s in scenarios:
        pre = s.preconditions
        if pre is not None and pre.subject.context is not None and pre.subject.context.headers:
            groups.append(("scenario", pre.subject.context.headers))
    return groups


def request_header_records(
    effs: Iterable[Effective], scenarios: Iterable[Scenario]
) -> list[dict[str, object]]:
    """The manifest's record of injected headers: each name and its scope, never a value (BE-0565)."""
    seen: dict[tuple[str, str, str], dict[str, object]] = {}
    for level, group in _own_groups(effs, scenarios):
        for name in group.values:
            key = (level, name.lower(), repr(group.scope))
            seen.setdefault(key, {"header": name, "scope": group.scope, "level": level})
    return list(seen.values())


def injected_header_names(effs: Iterable[Effective], scenarios: Iterable[Scenario]) -> list[str]:
    """The header names the run injects, lowercased, for the run's masked-header set (BE-0130)."""
    return sorted({n.lower() for _, g in _own_groups(effs, scenarios) for n in g.values})


def hook_header_values(
    effs: Iterable[Effective], scenarios: Iterable[Scenario], bindings: Mapping[str, str]
) -> list[str]:
    """The resolved values of headers whose text reads a `${hooks.*}` output.

    A hook command's output is credential-grade, so it is masked wherever it appears, as if the
    command entry set `mask: true` (BE-0491).
    """
    values: list[str] = []
    for _, group in _own_groups(effs, scenarios):
        for raw in group.values.values():
            if any(t.startswith("hooks.") for t in interp.find_tokens(raw)):
                resolved = interp.interpolate(raw, bindings)
                if resolved and resolved != raw:
                    values.append(resolved)
    return values
