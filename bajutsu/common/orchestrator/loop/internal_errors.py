"""Turns an exception nothing expected into one scenario's failure reason and a masked log."""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable

from bajutsu.common.evidence.redaction import Redactor
from bajutsu.common.orchestrator.types.derived_secrets import DerivedSecrets

_logger = logging.getLogger(__name__)


class InternalErrors:
    """One scenario's unexpected exceptions, masked before they reach any output."""

    def __init__(
        self,
        redactor: Redactor,
        derived: DerivedSecrets,
        write_log: Callable[[str], object] | None,
    ) -> None:
        self._redactor = redactor
        self._derived = derived
        self._write_log = write_log
        self._tracebacks: list[str] = []

    def mask(self, text: str) -> str:
        """*text* with the run's masking and every value derived so far."""
        # Read at call time: a step may have derived a secret just before.
        redactor = self._redactor.with_values(self._derived.values)
        return redactor.mask_leaf(redactor.redact_text(redactor.redact_quoted(text)))

    def __call__(self, exc: Exception) -> str:
        """The failure reason for *exc*; its traceback goes to the scenario's log."""
        self._tracebacks.append(self.mask("".join(traceback.format_exception(exc))))
        if self._write_log is not None:
            try:
                self._write_log("\n".join(self._tracebacks))
            except Exception as write_error:  # noqa: BLE001  # a log write must never end the run
                _logger.warning("writing the internal-error log failed (%s)", write_error)
        return f"internal error: {type(exc).__name__}: {self.mask(str(exc))}"
