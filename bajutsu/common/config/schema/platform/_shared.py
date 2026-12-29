"""Fields every platform's `subject` group shares, and the field validators the platform models reuse."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Final, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    Field,
    WithJsonSchema,
    field_validator,
    model_validator,
)

from bajutsu.common.capability.settings_support import SETTING_KEYS
from bajutsu.common.devices.version import VersionSpec
from bajutsu.common.scenario import Exists

from .._model import _Model

# Generous: a cold app build runs for many minutes. It detects a hang, such as a prompt nobody on a
# headless host can answer, rather than budgeting performance.
DEFAULT_BUILD_TIMEOUT_SECONDS: Final = 60 * 60
BuildTimeout = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class StartWhen(_Model):
    """`subject.startWhen`: the condition a run waits for before the first step (BE-0452).

    The same form an `interrupts` entry uses for its `condition`, so the config has one way to say
    "this element is on screen". Only `exists` is accepted, and without `negate`, because that is
    what the readiness gate evaluates today; any other assertion kind fails as an unknown field.
    """

    exists: Exists = Field(
        description="The element that must exist; only `exists`, without `negate`, is accepted."
    )

    @model_validator(mode="after")
    def _no_negate(self) -> Self:
        if self.exists.negate:
            raise ValueError(
                "subject.startWhen.exists cannot set negate: the run waits for presence"
            )
        return self


class AppCommon(_Model):
    """The `subject` fields every platform has: readiness and the identifier contract."""

    start_when: StartWhen | None = Field(
        default=None,
        alias="startWhen",
        description="Condition the run waits for before the first step: an `exists` check on screen.",
    )
    id_namespaces: list[str] = Field(
        default_factory=list,
        alias="idNamespaces",
        description="The first segments of the ids the app declares; `doctor` and the coverage report grade an id against them.",
    )


class LaunchEnv(_Model):
    """`subject.launch` on a platform that reads only environment variables (the web)."""

    env: dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables read by Playwright code generation; the web run itself passes them nowhere.",
    )


# How much state a run wipes before launch (BE-0452, BE-0473), weakest first: `overwrite` installs
# over the existing app and keeps its data, `data` wipes that data in place, `clean` uninstalls
# first, `erase` wipes the whole device (on Android, which has neither an in-place wipe nor a
# device-wide one, `data` and `erase` are the same as `clean`). Unset leaves it to the scenario, then
# the built-in `clean`.
Reinstall = Literal["overwrite", "data", "clean", "erase"]


def coerce_range(value: Any) -> Any:
    """Read an unquoted YAML integer as a range, and refuse an unquoted decimal.

    `apiLevel: 34` is a natural way to write one major version, so an integer becomes its text. A
    YAML float has already lost what the author wrote (`18.10` reads as `18.1`), so it fails and asks
    for quotes rather than silently selecting another version.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        raise ValueError(  # noqa: TRY004 - Pydantic turns only ValueError into a field error
            f"version range {value!r} is a YAML number; quote it so its digits survive, "
            'for example os: "18.10"'
        )
    return value


def check_range(value: str | None) -> str | None:
    """Reject a malformed version range at load, keeping the text as written.

    The text stays the stored value, so a printed config and the generated JSON Schema show what the
    author wrote; the run resolution parses it again where it compares.
    """
    if value is not None:
        VersionSpec.parse(value)
    return value


# A version-range field with both validators attached, so a platform's range field cannot acquire one
# without the other. Its JSON Schema admits the integer `coerce_range` reads, as `apiLevel: 34`.
RangeField = Annotated[
    str | None,
    BeforeValidator(coerce_range),
    AfterValidator(check_range),
    WithJsonSchema({"anyOf": [{"type": "string"}, {"type": "integer"}, {"type": "null"}]}),
]


def _destination_models(model: type[BaseModel]) -> dict[str, type[BaseModel]]:
    # A `runsOn` group's destination keys, each with the model of its block.
    out: dict[str, type[BaseModel]] = {}
    for name, field in model.model_fields.items():
        if isinstance(field.annotation, type) and issubclass(field.annotation, BaseModel):
            out[field.alias or name] = field.annotation
    return out


def destination_problems(model: type[BaseModel], block: Mapping[str, Any]) -> list[str]:
    """Each key of a `runsOn` group that is not one of the destinations *model* allows (BE-0469).

    A key that a destination block holds is a flat spelling from before the grouping, so its message
    names the path it moved to; any other key is a destination the platform does not run on.

    Args:
        model: The platform's registered `runsOn` model.
        block: The group as written, before validation.

    Returns:
        One message per key, each naming it; empty when every key is an allowed destination.
    """
    destinations = _destination_models(model)
    allowed = ", ".join(destinations) or "(none)"
    problems: list[str] = []
    for key in block:
        if key in destinations or key == IGNORED_SETTINGS:
            continue
        owner = next(
            (
                dest
                for dest, inner in destinations.items()
                if any(key in (n, f.alias) for n, f in inner.model_fields.items())
            ),
            None,
        )
        if owner is not None:
            problems.append(f"runsOn.{key} moved to runsOn.{owner}.{key}")
        else:
            problems.append(
                f"runsOn.{key} is not a destination this platform runs on; "
                f"allowed destinations: {allowed}"
            )
    return problems


# The one `runsOn` key that is not a destination: the settings this target's environment cannot apply.
IGNORED_SETTINGS = "ignoredSettings"


class RunsOnGroup(_Model):
    """The base of a platform's `runsOn` group: one block per destination it allows (BE-0469).

    `platform` names the app under test and `runsOn` where it runs, so the pair is checked rather than
    the two names compared: the destination keys a subclass declares are the allowed ones.
    `ignoredSettings` sits beside them, since it describes the same environment (BE-0473).
    """

    # Environment-specific settings this target's route cannot apply and runs without, each with the
    # reason the report shows (BE-0467). Target-only: `defaults` refuses it, since an ignored setting
    # belongs to one environment.
    ignored_settings: dict[str, str] = Field(
        default_factory=dict,
        alias="ignoredSettings",
        description="Settings this target's environment cannot apply and runs without, each with the reason the report shows; accepted on a target only.",
    )

    @field_validator("ignored_settings")
    @classmethod
    def _known_settings(cls, v: dict[str, str]) -> dict[str, str]:
        if unknown := [k for k in v if k not in SETTING_KEYS]:
            raise ValueError(
                f"runsOn.ignoredSettings: unknown setting(s) {', '.join(map(repr, unknown))}; "
                f"known settings: {', '.join(SETTING_KEYS)}"
            )
        if blank := [k for k, reason in v.items() if not reason.strip()]:
            raise ValueError(
                f"runsOn.ignoredSettings: {', '.join(map(repr, blank))} needs a non-blank reason"
            )
        return v

    @model_validator(mode="before")
    @classmethod
    def _destinations_only(cls, data: Any) -> Any:
        if isinstance(data, dict) and (problems := destination_problems(cls, data)):
            raise ValueError("; ".join(problems))
        return data


def check_choices(field: str, value: Any, allowed: tuple[str, ...]) -> Any:
    """Reject a value, or a listed one, that *allowed* lacks, naming every allowed value.

    It runs before the field's own enum type, whose union error would bury the allowed values.
    """
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, str) and item not in allowed:
            raise ValueError(f"invalid {field} {item!r}: use one of {', '.join(allowed)}")
    return value


# The `kind` value that lets a target run on whichever of its platform's kinds can run the scenario,
# once (BE-0518). A config value only: every run still lands on one concrete kind.
ANY_KIND: Final = "any"


def check_kind(field: str, value: Any, kinds: tuple[str, ...]) -> Any:
    """Reject a `kind` that names no known kind, or a list that repeats one or holds `any`.

    `any` stands alone: a list already means one run per listed kind, which `any` is not (BE-0518).
    """
    if isinstance(value, list):
        if ANY_KIND in value:
            raise ValueError(
                f"{field} lists {ANY_KIND!r}: a list runs once per kind it names, so write "
                f"{ANY_KIND!r} alone to run once on whichever kind fits"
            )
        check_choices(field, value, kinds)
        check_list(field, value)
        return value
    return check_choices(field, value, (*kinds, ANY_KIND))


def check_list(field: str, value: str | list[str] | None) -> str | list[str] | None:
    """Reject an empty or repeating list on a field whose list multiplies runs.

    An empty list would make no run at all, and a repeated value would run the same coordinates
    twice; both read as a mistake rather than as a request.
    """
    if isinstance(value, list):
        if not value:
            raise ValueError(f"{field} lists no value")
        if len(set(value)) != len(value):
            raise ValueError(f"{field} lists a value twice")
    return value
