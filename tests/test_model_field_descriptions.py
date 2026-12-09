"""Every field of the scenario and config models carries a `Field(description=...)`.

The generated reference tables, the JSON Schemas, and an editor completing a scenario all read the
description, so a field without one leaves them with a name and a type and no meaning (#2851).
`COVERED` pairs each model package with the sub-packages still undescribed; a package joins it as
soon as its own fields carry descriptions, and its skip list empties as each slice lands, so the
covered set only grows and the skipped set only shrinks.
"""

from __future__ import annotations

import importlib
import pkgutil

import pytest
from pydantic import BaseModel

COVERED: list[tuple[str, tuple[str, ...]]] = [
    ("bajutsu.common.scenario.models", ()),
    ("bajutsu.common.config.schema", ("platform",)),
]


def _models(package: str, skip: tuple[str, ...]) -> list[type[BaseModel]]:
    root = importlib.import_module(package)
    found: dict[type[BaseModel], None] = {}
    # `root` first: `walk_packages` yields submodules only, so a model declared in the package's own
    # `__init__.py` would otherwise go unchecked and the test would pass.
    modules = [root] + [
        importlib.import_module(info.name)
        for info in pkgutil.walk_packages(root.__path__, package + ".")
    ]
    skipped = {f"{package}.{name}" for name in skip}
    # A trailing dot keeps `platform` from also skipping a sibling module named `platforms`.
    prefixes = tuple(f"{name}." for name in skipped)
    for module in modules:
        if module.__name__ in skipped or module.__name__.startswith(prefixes):
            continue
        for obj in vars(module).values():
            if (
                isinstance(obj, type)
                and issubclass(obj, BaseModel)
                and obj.__module__.startswith(package)
                and obj.__module__ not in skipped
                and not obj.__module__.startswith(prefixes)
            ):
                found[obj] = None
    return list(found)


@pytest.mark.parametrize(("package", "skip"), COVERED)
def test_every_field_has_a_description(package: str, skip: tuple[str, ...]) -> None:
    models = _models(package, skip)
    assert models, f"no models found under {package}"
    missing = [
        f"{m.__module__}.{m.__name__}.{name}"
        for m in models
        for name, info in m.model_fields.items()
        if not (info.description or "").strip()
    ]
    assert not missing, "fields without a Field(description=...):\n" + "\n".join(sorted(missing))
