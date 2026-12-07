"""One file `chooseFiles` hands to a page's file input (BE-0535)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UploadFile:
    """A fixture as the page sees it: the name and type a user's own upload would carry, and the bytes.

    The handler reads the fixture and names it from the authored ref's base name, so the page never
    sees the machine's path and a symbolic link reaches the page under the name the scenario wrote.
    """

    name: str
    mime_type: str
    data: bytes
