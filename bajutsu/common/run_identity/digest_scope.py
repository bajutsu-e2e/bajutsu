"""The file types a run digest covers, apart from signing so the runner can read it without `cryptography`."""

from __future__ import annotations

from typing import Final

# The file types a digest covers, frozen because a signature made today is checked by a server of
# any later version. An importing server must keep every one of them, or a digest that counted a
# dropped file would stop a stored run from verifying again after it is exported and imported
# elsewhere. Widening what the import keeps needs a new digest scope, never an edit to this set.
DIGEST_SUFFIXES: Final = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm", ".json", ".txt", ".log"}
    | {".yaml", ".yml"}
)
