"""Prove the resident server's direct tree read writes the tree the platform dump does (BE-0537).

`read=traverse` makes the resident server walk `AccessibilityNodeInfo` itself instead of calling
`UiDevice.dumpWindowHierarchy`. The two must be interchangeable behind `parse_hierarchy`, so this
module reads each fixed screen both ways and holds the results to the same standard the driver
applies: the body narrowed to the app with `narrowed_root` (the status-bar clock cannot then differ),
and the elements the driver builds from that tree. It compares more than elements. Every attribute of
every node must be equal, and so must the order of the windows, because a writer that dropped `NAF`
or `drawing-order`, or walked the windows in another order, would pass an element comparison and
still diverge from the dump it replaces.

Everything here speaks the resident server's HTTP directly over its own `adb forward`, below the
driver, like the cache-drop module: the driver is used only to launch the app and the server.

Runs in the Android fault-injection lane (`make -C demos/showcase/android e2e-fault-injection`),
never in `make check`: the `ondevice` marker is deselected by the gate's default, and a module-level
skip drops it whenever `BAJUTSU_FAULT_INJECTION_SERIAL` is unset. Run serially (`-n0`).
"""

from __future__ import annotations

import http.client
import os
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path

import ondevice_evidence
import pytest

from bajutsu.common.backend_cli import adb
from bajutsu.common.backend_cli.adb_resident import (
    _parse_forward_port,
    narrowed_root,
    server_apks_built,
)
from bajutsu.common.backend_cli.adb_resident.budgets import READ_TIMEOUT_S, WAIT_BUDGET_MS
from bajutsu.common.config import Effective, load_config, resolve
from bajutsu.common.drivers import base
from bajutsu.common.drivers.adb._functions import _elements_from_nodes
from bajutsu.common.evidence import intervals
from bajutsu.common.runner.launch import launch_driver

pytestmark = pytest.mark.ondevice

_serial = os.environ.get("BAJUTSU_FAULT_INJECTION_SERIAL")
if not _serial:
    pytest.skip(
        "the direct tree read check needs BAJUTSU_FAULT_INJECTION_SERIAL (a booted emulator with the "
        "showcase Compose a11y APK and the resident server built) — it runs in the Android E2E "
        "workflow, never the fast gate",
        allow_module_level=True,
    )
SERIAL: str = adb.resolve_serial(_serial)

_CONFIG_PATH = Path("demos/showcase/showcase.config.yaml")
_TARGET = "showcase-compose"

# The fixed screens: the conformance screen's withheld-event pair (a handful of labelled, clickable
# and plain nodes) and the showcase's own first screen, whose tree is the app's real one. Neither
# animates under `SHOWCASE_UITEST`, which is what lets two reads a moment apart agree.
_SCREENS = {
    "conformance": {"SHOWCASE_UITEST": "1", "SHOWCASE_CONFORMANCE": ",conformance.withheld"},
    "showcase": {"SHOWCASE_UITEST": "1"},
}

# The server's `SO_TIMEOUT_MS`: how long it holds an idle connection before serving the next one.
_SERVER_IDLE_OUT_S = 5.0


@pytest.fixture(scope="module")
def _eff() -> Effective:
    eff = resolve(load_config(_CONFIG_PATH.read_text()), _TARGET)
    return eff.rebased(_CONFIG_PATH.resolve().parent, confine=False)


@pytest.fixture(scope="module", params=sorted(_SCREENS))
def resident_port(request: pytest.FixtureRequest, _eff: Effective) -> Iterator[int]:
    """A host port forwarded to the resident server, with the app booted into one fixed screen."""
    assert server_apks_built(), (
        "build the resident server: make -C BajutsuAndroidUIAutomatorServer build"
    )
    launch_driver(SERIAL, _eff, "adb", extra_env=_SCREENS[request.param])
    port = _parse_forward_port(adb.real_run(adb.forward_cmd(SERIAL)))
    try:
        # The driver's readiness read leaves its connection open, and the server serves one at a
        # time, so the first request waits out that connection's idle-out.
        status, _ = _get(port, "/clock", _SERVER_IDLE_OUT_S + READ_TIMEOUT_S)
        assert status == 200
        yield port
    finally:
        adb.real_run(adb.forward_remove_cmd(SERIAL, port))


@pytest.fixture(autouse=True)
def _evidence(request: pytest.FixtureRequest) -> Iterator[None]:
    """Video + deviceLog for this case, kept only on failure."""
    yield from ondevice_evidence.capture(
        SERIAL,
        "tree-traverse-adb",
        request,
        start_video=ondevice_evidence.android_screenrecord,
        start_log=intervals.start_logcat,
    )


def _get(port: int, path: str, timeout: float) -> tuple[int, str]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        return resp.status, resp.read().decode("utf-8", "replace")
    finally:
        conn.close()


def _source(port: int, *, traverse: bool) -> str:
    query: dict[str, str | int] = {"budgetMs": WAIT_BUDGET_MS}
    if traverse:
        query["read"] = "traverse"
    status, body = _get(port, f"/source?{urllib.parse.urlencode(query)}", READ_TIMEOUT_S)
    assert status == 200, f"GET /source answered {status}: {body}"
    return body


def _narrowed(body: str) -> tuple[ET.Element, list[ET.Element]]:
    root, _, _ = narrowed_root(body)
    assert root is not None, "the body did not parse"
    return root, list(root.iter("node"))


def test_the_direct_read_builds_the_same_elements_as_the_dump(resident_port: int) -> None:
    dump_root, dump_nodes = _narrowed(_source(resident_port, traverse=False))
    walk_root, walk_nodes = _narrowed(_source(resident_port, traverse=True))
    assert len(dump_nodes) > 1, "the fixture screen is empty; the comparison would prove nothing"

    assert walk_root.attrib == dump_root.attrib
    assert [dict(n.attrib) for n in walk_nodes] == [dict(n.attrib) for n in dump_nodes]
    walk_elements: list[base.Element] = _elements_from_nodes(walk_nodes)
    dump_elements: list[base.Element] = _elements_from_nodes(dump_nodes)
    assert walk_elements == dump_elements


def test_the_direct_read_walks_the_windows_in_the_dumps_order(resident_port: int) -> None:
    # The platform dumper iterates a `HashSet` of window roots, so the order is not the window list's.
    # SystemUI's windows are in play here (the body is not narrowed): the packages say which window
    # each top-level node is, and the status bar's own text is left out of the comparison.
    def windows(body: str) -> list[str]:
        return [n.get("package", "") for n in ET.fromstring(body).findall("node")]

    dump = windows(_source(resident_port, traverse=False))
    walk = windows(_source(resident_port, traverse=True))
    assert len(dump) > 1, "the fixture screen has one window; the order proves nothing"
    assert walk == dump
