"""The top of a parsed `bajutsu.config.yaml`: team defaults and per-target config."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field, ValidationInfo, model_validator

from bajutsu.common.scenario.models.hook_command import SCENARIO_LEVEL

from ._conditions import check_condition_targets, check_own_conditions
from ._merge import merge_defaults
from ._model import _Model
from ._templates import check_templates, expand_extends
from .defaults import Defaults
from .doctor_config import DoctorConfig
from .notify_endpoint import NotifyEndpoint
from .target_config import TargetConfig


class Config(_Model):
    """A parsed `bajutsu.config.yaml`: team `defaults`, per-target config, and team-wide settings.

    `defaults` is merged into each target before the target is validated, so a field a target's
    platform requires may come from `defaults.platforms.<platform>`. `templates` are named, partial
    target blocks a target pulls in with `extends`, folded between `defaults` and the target itself
    (BE-0471); a template is never a target, so it lives outside `targets`. `reservedNamespaces` and
    `doctor` are team-wide rather than per target, so they sit at the top level.

    The hosted multi-tenancy `orgs:` block is a `serve` concern the core does not model (BE-0129);
    `parse_config_dict` drops it before validation so a run reading an org-bearing config keeps
    working, and `bajutsu.serve.orgs` owns the org model.
    """

    defaults: Defaults = Field(
        default_factory=Defaults,
        description="Team-wide defaults merged into each target before it is validated.",
    )
    targets: dict[str, TargetConfig] = Field(
        default_factory=dict, description="Per-app config, keyed by target name."
    )
    # Kept as written: `check_templates` checks each template's top-level keys at load, and its
    # nested fields are checked through the targets that extend it (BE-0471).
    templates: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="Named partial target blocks that a target pulls in with `extends`; a template is never a target.",
    )
    notify: list[NotifyEndpoint] = Field(
        default_factory=list, description="Webhook notification sinks."
    )
    reserved_namespaces: list[str] = Field(
        default_factory=list,
        alias="reservedNamespaces",
        description="Identifier namespaces reserved team-wide; the value is carried onto the effective config, which no check reads today.",
    )
    # Configurable doctor thresholds (BE-0024). Always present; defaults to DoctorConfig() (0.9/0.7).
    doctor: DoctorConfig = Field(
        default_factory=DoctorConfig,
        description="Thresholds for `bajutsu doctor`'s identifier-coverage grading.",
    )

    @model_validator(mode="before")
    @classmethod
    def _merge_defaults(cls, data: Any, info: ValidationInfo) -> Any:
        if not isinstance(data, dict):
            return data
        check_templates(data.get("templates"))
        targets = data.get("targets")
        if not isinstance(targets, dict):
            return data
        defaults = data.get("defaults")
        defaults = defaults if isinstance(defaults, dict) else None
        context = info.context if isinstance(info.context, dict) else {}
        config_path = context.get("config_path")
        root = context.get("suite_root")
        merged: dict[str, Any] = {}
        if SCENARIO_LEVEL in targets:
            raise ValueError(
                f"targets.{SCENARIO_LEVEL}: the name is reserved; a scenario's own hook commands "
                "write their logs where a target's name otherwise goes (BE-0501)"
            )
        for name, raw in targets.items():
            # A target with neither defaults nor templates stays as written, so its `null` values
            # reach validation as they always have.
            if not isinstance(raw, dict) or (defaults is None and "extends" not in raw):
                merged[name] = raw
                check_own_conditions(
                    name, raw, raw.get("platform") if isinstance(raw, dict) else None
                )
                continue
            layers = expand_extends(
                name,
                raw,
                data.get("templates"),
                config_path=config_path if isinstance(config_path, Path) else None,
                root=root if isinstance(root, Path) else None,
            )
            merged[name] = merge_defaults(defaults, *layers)
            # The platform may come from a template, but the conditions read are the target's own.
            check_own_conditions(name, raw, merged[name].get("platform"))
        return {**data, "targets": merged}

    @model_validator(mode="after")
    def _condition_targets(self) -> Config:
        check_condition_targets({name: t.hooks for name, t in self.targets.items()})
        return self
