"""The error raised when a resident-channel answer does not prove it came from this run's server."""

from __future__ import annotations

from .adb_resident_error import AdbResidentError


class AdbResidentUnauthenticated(AdbResidentError):
    """An answer arrived on the resident port without this launch's signature.

    Held apart from its base because it is not a server that is slow or still starting: something
    answered, and it was not the server this run started, so waiting longer cannot help and nothing
    the answer carried may be used.
    """
