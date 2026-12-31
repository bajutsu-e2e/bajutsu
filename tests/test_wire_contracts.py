"""The header names and payload keys Python, Swift and Kotlin each spell out for themselves.

No two of these sides are compiled together, and both ends ignore what they do not recognize, so a
renamed header or key drops data without an error. The names are read out of the sources, which
needs neither macOS nor the Android SDK. A change in how a source writes a name fails here too, and
is answered by updating the pattern.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import BaseModel

from bajutsu.common.evidence.network import _hmac_auth
from bajutsu.common.evidence.network.app_command import AppCommand
from bajutsu.common.evidence.network.app_command_report import AppCommandReport
from bajutsu.common.evidence.network.app_stub_table_command import AppStubTableCommand
from bajutsu.common.evidence.network.in_app_capability import InAppCapability
from bajutsu.common.evidence.network.network_exchange import NetworkExchange
from bajutsu.common.evidence.network.screen_transition import ScreenTransition
from bajutsu.common.scenario.models.assertions import RequestMatch
from bajutsu.common.scenario.models.mocks import Mock, MockResponse

_ROOT = Path(__file__).resolve().parents[1]
_SWIFT = _ROOT / "BajutsuKit/Sources"
_SERVER = _ROOT / "BajutsuAndroidUIAutomatorServer/server/src"
_ANDROID_NET = _ROOT / "BajutsuAndroid/src/main/java/dev/bajutsu/android/BajutsuNet.kt"


def _code(path: Path) -> str:
    """A source without its comments, so a name only a comment still mentions does not count."""
    text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
    return re.sub(r"(?m)^\s*(//|#).*$", "", text)


def _found(pattern: str, text: str) -> set[str]:
    found = set(re.findall(pattern, text))
    assert found, f"nothing matches {pattern!r}"
    return found


def _between(text: str, start: str, end: str) -> str:
    assert start in text, f"no {start!r}"
    rest = text.split(start, 1)[1]
    assert end in rest, f"no {end!r} after {start!r}"
    return rest.split(end, 1)[0]


def _wire_keys(model: type[BaseModel]) -> set[str]:
    return {field.alias or name for name, field in model.model_fields.items()}


# --- header names ---

# Stamped on request for the on-device cache-drop check, which is their only reader.
_DIAGNOSTIC_HEADERS = {"EVICT_MARK_HEADER", "EVENT_LOG_HEADER"}
_HEADER_LITERAL = r'"(X-Bajutsu-[\w-]+)"'


def _header_constants(*paths: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for path in paths:
        for name, value in re.findall(
            r'(?m)^\s*(?:(?:private|internal) )?(?:const val )?_?([A-Z_]+_HEADER) = "(X-Bajutsu-[^"]+)"',
            _code(path),
        ):
            assert found.setdefault(name, value) == value, f"{name} has two values"
    return found


def test_the_resident_server_and_the_host_name_the_same_headers() -> None:
    kotlin_sources = [*(_SERVER / "main").rglob("*.kt"), *(_SERVER / "androidTest").rglob("*.kt")]
    kotlin = _header_constants(*kotlin_sources)
    python = _header_constants(
        _ROOT / "bajutsu/common/backend_cli/adb_resident/_functions.py",
        _ROOT / "bajutsu/common/evidence/network/_hmac_auth.py",
    )
    assert python == {n: v for n, v in kotlin.items() if n not in _DIAGNOSTIC_HEADERS}

    # A header written inline would slip past the comparison of constants.
    for sources, constants in (
        (kotlin_sources, kotlin),
        (list((_ROOT / "bajutsu").rglob("*.py")), python),
    ):
        literals = {v for path in sources for v in re.findall(_HEADER_LITERAL, _code(path))}
        assert literals == set(constants.values())


def test_the_diagnostic_headers_match_their_on_device_reader() -> None:
    kotlin = _header_constants(*(_SERVER / "androidTest").rglob("*.kt"))
    reader = _header_constants(_ROOT / "tests/test_cache_drop_ondevice_android.py")
    assert reader == {name: kotlin[name] for name in _DIAGNOSTIC_HEADERS}


def test_the_signed_scheme_is_named_alike_in_all_three_languages() -> None:
    swift = _code(_SWIFT / "BajutsuKit/CollectorSigning.swift")
    kotlin = _code(_SERVER / "main/java/dev/bajutsu/android/server/ChannelAuth.kt")
    assert _found(r'let answerHeader: String = "([^"]+)"', swift) == {_hmac_auth.ANSWER_HEADER}
    assert _found(r'let scheme: String = "([^"]+)"', swift) == {_hmac_auth.SCHEME}
    assert _found(r'const val SCHEME = "([^"]+)"', kotlin) == {_hmac_auth.SCHEME}


def test_the_ios_runner_and_the_host_name_the_same_timing_header() -> None:
    swift = _code(_SWIFT / "BajutsuRunner/PhaseReport.swift")
    python = _code(_ROOT / "bajutsu/common/drivers/xcuitest/_functions.py")
    assert _found(r'headerName: String = "([^"]+)"', swift) == _found(
        r'getheader\("([\w-]*Phases)"\)', python
    )


# --- network exchange ---

# What bajutsu fills in itself, or only the web backend and the `http` step report.
_NOT_SENT_BY_APPS = {
    "startedAt",
    "source",
    "stepIndex",
    "phase",
    "injectedHeaders",
    "attempts",
    "requestFiles",
    "bodyTruncated",
    "responseBodyBytes",
    "responseBodySha256",
}


def _ios_exchange_keys() -> set[str]:
    report = _between(
        _code(_SWIFT / "BajutsuKit/BajutsuNet.swift"),
        "func report(_ exchange: CompletedExchange)",
        "stream: .exchange",
    )
    return _found(r'(?m)^\s*"(\w+)":', report) | _found(r'payload\["(\w+)"\]', report)


def _android_exchange_keys() -> set[str]:
    return _found(r'\.put\("(\w+)"', _code(_ANDROID_NET))


def test_the_ios_app_reports_the_keys_the_collector_reads() -> None:
    assert _ios_exchange_keys() == _wire_keys(NetworkExchange) - _NOT_SENT_BY_APPS


def test_the_android_app_reports_the_keys_the_ios_app_does() -> None:
    # The Android library has no mocks. `error` has its own test below.
    assert _android_exchange_keys() - {"error"} == _ios_exchange_keys() - {"mocked", "error"}


@pytest.mark.xfail(strict=True, reason="BajutsuNet.kt reports a failed exchange without `error`")
def test_the_android_app_reports_why_an_exchange_failed() -> None:
    assert "error" in _android_exchange_keys()


# --- the other iOS payloads ---


def test_a_screen_transition_carries_the_key_the_collector_reads() -> None:
    report = _between(
        _code(_SWIFT / "BajutsuKit/BajutsuScreen.swift"),
        "let payload: [String: Any] = [",
        "stream: .transition",
    )
    # `timestamp` is informational: the collector stamps its own receive time.
    assert _found(r'"(\w+)":', report) == _wire_keys(ScreenTransition) | {"timestamp"}


def test_the_control_channel_reads_and_answers_the_hosts_keys() -> None:
    swift = _code(_SWIFT / "BajutsuKit/BajutsuControlChannel.swift")
    read = _found(r'(?:object|command\.payload)\["(\w+)"\]', swift)
    assert read == _wire_keys(AppCommand) | _wire_keys(AppStubTableCommand)
    answer = _between(swift, "func report(", "private static func acknowledge")
    assert _found(r'"(\w+)":', answer) == _wire_keys(AppCommandReport)


def test_the_control_channel_names_the_hosts_capabilities() -> None:
    swift = _code(_SWIFT / "BajutsuKit/BajutsuControlChannel.swift")
    named = _found(r'\w+Capability(?:: String)? = "(\w+)"', swift)
    assert named == {capability.value for capability in InAppCapability}


def test_the_stub_table_is_parsed_by_the_hosts_keys() -> None:
    swift = _code(_SWIFT / "BajutsuKit/BajutsuMocks.swift")
    # The request matcher's fields a `Mock` refuses, or a stub has no use for.
    match = _wire_keys(RequestMatch) - {"status", "count", "query", "body"}
    assert _found(r'object\["(\w+)"\]', swift) == _wire_keys(Mock)
    assert _found(r'match\["(\w+)"\]', swift) == match
    assert _found(r'respond\["(\w+)"\]', swift) == _wire_keys(MockResponse)
    # The validation of a mid-scenario table lists the match keys a second time.
    validated = _between(swift, "for key in [", "]")
    assert _found(r'"(\w+)"', validated) == match


def test_the_z_order_reply_carries_the_keys_the_driver_reads() -> None:
    server = _code(_SWIFT / "BajutsuKit/ZOrderServer.swift")
    positions = _code(_SWIFT / "BajutsuKit/BajutsuZOrder.swift")
    driver = _code(_ROOT / "bajutsu/common/drivers/zorder/z_order_responder.py")
    envelope = _found(r'data\.get\("(\w+)"\)', driver)
    assert envelope <= _found(r'"(\w+)":', _between(server, "status: .success", ")"))
    assert _found(r'records\.append\(\["(\w+)":', positions) | _found(
        r'records\.append\(\[[^\]]*, "(\w+)":', positions
    ) == _found(r'record\.get\("(\w+)"\)', driver)
