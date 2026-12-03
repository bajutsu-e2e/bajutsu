"""The CLI transport: one `maestro` process per call.

Slow by construction: every call pays for a JVM start and a driver start, which step 0 measured at
four to eight seconds. It stays as the fallback that needs no long-lived process, and as the
baseline the comparison harness measures the MCP transport against.

Maestro's default driver reinstall stays on. `--reinstall-driver=false` left the on-device driver
running after a normal exit in step 0, holding the UI automation that the side channel's activity
dump and Bajutsu's own reads need.
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

from .errors import MaestroActUncertain, MaestroFlowFailed, MaestroTransportError
from .shell import ShellChannel
from .transport import maestro_env

logger = logging.getLogger("bajutsu.common.drivers.maestro")

# A screen read has no side effect, so a read that outlives this is retried by the driver, not
# treated as uncertain. Generous: a cold CLI read took up to six seconds in step 0.
HIERARCHY_TIMEOUT_S = 60.0
_VERSION_TIMEOUT_S = 30.0
# The tail of Maestro's output a failed flow reports; its full log can run to a screen or more.
_FAILURE_TAIL_LINES = 12

Popen = Callable[..., subprocess.Popen[str]]


class CliTransport:
    """`maestro --device <serial> hierarchy` to read, `maestro --device <serial> test` to act."""

    def __init__(
        self,
        executable: str,
        serial: str,
        shell: ShellChannel,
        *,
        popen: Popen = subprocess.Popen,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._executable = executable
        self._serial = serial
        self._shell = shell
        self._popen = popen
        self._env = maestro_env(env)

    def _start(self, *args: str) -> subprocess.Popen[str]:
        try:
            return self._popen(
                [self._executable, *args],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=self._env,
            )
        except OSError as exc:
            raise MaestroTransportError(f"could not start maestro: {exc}") from exc

    def hierarchy(self) -> str:
        proc = self._start("--device", self._serial, "hierarchy")
        try:
            out, _ = proc.communicate(timeout=HIERARCHY_TIMEOUT_S)
        except subprocess.TimeoutExpired as exc:
            self._abandon(proc)
            raise MaestroTransportError("maestro hierarchy did not answer in time") from exc
        start = out.find("{")
        if proc.returncode != 0 or start < 0:
            self._cleanup_after_abnormal_exit()
            raise MaestroTransportError(f"maestro hierarchy failed: {_tail(out)}")
        return out[start:]

    def run_flow(self, yaml: str, timeout: float) -> None:
        with tempfile.TemporaryDirectory(prefix="bajutsu-maestro-") as tmp:
            flow = Path(tmp) / "flow.yaml"
            flow.write_text(yaml, encoding="utf-8")
            proc = self._start("--device", self._serial, "test", str(flow))
            try:
                out, _ = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                self._abandon(proc)
                raise MaestroActUncertain(
                    f"maestro test did not finish within {timeout:g}s"
                ) from exc
        if proc.returncode < 0:
            # Ended by a signal: the flow may have run, and nothing says how far.
            self._cleanup_after_abnormal_exit()
            raise MaestroActUncertain(f"maestro test ended by signal {-proc.returncode}")
        if proc.returncode != 0:
            raise MaestroFlowFailed(f"maestro flow failed: {_tail(out)}")

    def describe(self) -> str:
        proc = self._start("--version")
        try:
            out, _ = proc.communicate(timeout=_VERSION_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            self._abandon(proc)
            return "unknown"
        return out.strip().splitlines()[-1] if out.strip() else "unknown"

    def close(self) -> None:
        self._stop_driver()

    def _abandon(self, proc: subprocess.Popen[str]) -> None:
        proc.kill()
        proc.communicate()
        self._cleanup_after_abnormal_exit()

    def _cleanup_after_abnormal_exit(self) -> None:
        # A Maestro process that ends mid-call can leave its on-device driver holding UI automation,
        # which stalls every later read until it is stopped.
        self._stop_driver()

    def _stop_driver(self) -> None:
        try:
            self._shell.stop_maestro_driver()
        except (OSError, subprocess.CalledProcessError) as exc:
            logger.warning("could not force-stop Maestro's on-device driver: %s", exc)


def _tail(out: str) -> str:
    lines = [line for line in out.strip().splitlines() if line.strip()]
    return "\n".join(lines[-_FAILURE_TAIL_LINES:]) or "(no output)"
