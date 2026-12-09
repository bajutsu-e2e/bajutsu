"""Every field of the scenario and config models carries a `Field(description=...)`.

The generated reference tables, the JSON Schemas, and an editor completing a scenario all read the
description, so a field without one leaves them with a name and a type and no meaning (#2851).
`COVERED` lists the model packages that are complete; a package joins it in the change that
describes its last field, so the set only grows.
"""

from __future__ import annotations

import importlib
import pkgutil

import pytest
from pydantic import BaseModel

COVERED = [
    "bajutsu.common.scenario.models.evidence",
    "bajutsu.common.scenario.models.mocks",
    "bajutsu.common.scenario.models.scenario",
    "bajutsu.common.scenario.models.steps",
    "bajutsu.common.scenario.models.assertions",
    "bajutsu.common.scenario.models.actions",
]


def _models(package: str) -> list[type[BaseModel]]:
    root = importlib.import_module(package)
    found: dict[type[BaseModel], None] = {}
    # `root` first: `walk_packages` yields submodules only, so a model declared in the package's own
    # `__init__.py` would otherwise go unchecked and the test would pass.
    modules = [root] + [
        importlib.import_module(info.name)
        for info in pkgutil.walk_packages(root.__path__, package + ".")
    ]
    for module in modules:
        for obj in vars(module).values():
            if (
                isinstance(obj, type)
                and issubclass(obj, BaseModel)
                and obj.__module__.startswith(package)
            ):
                found[obj] = None
    return list(found)


@pytest.mark.parametrize("package", COVERED)
def test_every_field_has_a_description(package: str) -> None:
    models = _models(package)
    assert models, f"no models found under {package}"
    missing = [
        f"{m.__module__}.{m.__name__}.{name}"
        for m in models
        for name, info in m.model_fields.items()
        if not (info.description or "").strip()
    ]
    assert not missing, "fields without a Field(description=...):\n" + "\n".join(sorted(missing))
