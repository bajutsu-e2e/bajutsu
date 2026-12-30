"""The self-host stack runs several app replicas behind a load balancer (BE-0521). The gate runs no
Docker, so these check the files that wire it."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

_SELF_HOST = Path(__file__).resolve().parents[1] / "deploy" / "self-host"


def _read(name: str) -> str:
    return (_SELF_HOST / name).read_text(encoding="utf-8")


def _services() -> dict[str, Any]:
    services: dict[str, Any] = yaml.safe_load(_read("docker-compose.yml"))["services"]
    return services


def test_the_load_balancer_publishes_the_port_and_no_replica_does() -> None:
    services = _services()

    # A replica publishing a host port could not be scaled past one.
    assert "ports" not in services["bajutsu"]
    assert services["bajutsu"]["deploy"]["replicas"] == "${BAJUTSU_REPLICAS:-1}"
    assert services["lb"]["ports"] == ["${BIND_ADDR:-127.0.0.1}:8765:8765"]


@pytest.mark.parametrize(("name", "service"), [("Caddyfile", "caddy"), ("Caddyfile.lb", "lb")])
def test_both_load_balancers_share_the_replica_set(name: str, service: str) -> None:
    assert "import replicas.caddy" in _read(name)
    assert "import replicas {" in _read(name)
    assert "lb_policy least_conn" in _read("replicas.caddy")
    # Without the snippet beside the Caddyfile the import fails and the container exits at startup.
    assert "./replicas.caddy:/etc/caddy/replicas.caddy:ro" in _services()[service]["volumes"]


def test_the_load_balancer_keeps_the_https_a_tls_terminator_reports() -> None:
    lb = _read("Caddyfile.lb")

    assert "map {header.X-Forwarded-Proto} {client_proto}" in lb
    assert "import replicas {client_proto}" in lb
    assert "header_up X-Forwarded-Proto {args[0]}" in _read("replicas.caddy")


def test_the_replicas_share_a_live_log_their_image_can_read() -> None:
    services = _services()

    assert services["bajutsu"]["environment"]["BAJUTSU_REDIS_URL"] == "redis://redis:6379/0"
    assert "redis" in services
    extras = re.search(r"pip install [^\n]*'\.\[([a-z0-9,-]+)\]'", _read("Dockerfile"))
    assert extras and "redis" in extras[1].split(",")


def test_prometheus_scrapes_every_replica() -> None:
    (job,) = yaml.safe_load(_read("prometheus.yml"))["scrape_configs"]

    assert job["dns_sd_configs"] == [{"names": ["bajutsu"], "type": "A", "port": 8765}]
