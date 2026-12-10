"""The `chooseFiles` action: hand fixture files to a web `<input type=file>` (BE-0535)."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, PrivateAttr, field_validator

from bajutsu.common.scenario.models._base import _Model
from bajutsu.common.scenario.models.element_selector import ElementSelector


class ChooseFiles(_Model):
    """`chooseFiles` action — set the files of a web file input, without opening the OS dialog.

    Web-only, gated by the `chooseFiles` capability. `into` names the `<input type=file>`; a hidden
    input behind a styled button resolves too, since nothing here sends pointer input. Each `files`
    entry is a ref resolved against the directory of the file that holds the step and kept inside
    the root that file loads under, when the scenario loads (the `http` step's fixture rule); the
    resolved paths stay private, so the serialized step carries the authored refs alone. The page
    sees each file under its ref's base name, typed from that name's extension.
    """

    into: ElementSelector = Field(description="Selector of the file input to fill.")
    files: list[str] = Field(
        description="Fixture files to hand to the input, resolved against the file that holds the step."
    )
    # Set by the fixture resolver at load (`scenario/fixture_refs.py`); never serialized.
    _resolved: list[Path] = PrivateAttr(default_factory=list)

    @field_validator("files")
    @classmethod
    def _files_not_empty(cls, v: list[str]) -> list[str]:
        # An empty list tells `set_input_files` to clear the input, so the step would pass while
        # sending nothing.
        if not v:
            raise ValueError("chooseFiles files must not be empty (BE-0535)")
        if any(not ref.strip() for ref in v):
            raise ValueError("chooseFiles files must not hold an empty path (BE-0535)")
        return v

    @property
    def resolved_files(self) -> list[Path]:
        """The files' real paths, once the scenario loader has resolved and contained them."""
        return list(self._resolved)

    def set_resolved(self, paths: list[Path]) -> None:
        """Record the contained real paths of `files` (the fixture resolver's alone to call)."""
        self._resolved = list(paths)
