"""The self-host stack builds its object store from pinned upstream source, because no pinned
upstream image can be pulled. The gate runs no Docker, so these check the files that drive the build."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

_SELF_HOST = Path(__file__).resolve().parents[1] / "deploy" / "self-host"
_DOCKERFILE = (_SELF_HOST / "object-store.Dockerfile").read_text(encoding="utf-8")


def _services() -> dict[str, Any]:
    compose = (_SELF_HOST / "docker-compose.yml").read_text(encoding="utf-8")
    services: dict[str, Any] = yaml.safe_load(compose)["services"]
    return services


@pytest.mark.parametrize(
    ("service", "target"), [("minio", "minio"), ("minio-init", "mc"), ("backup", "mc")]
)
def test_object_store_services_build_their_stage_and_pull_nothing(
    service: str, target: str
) -> None:
    spec = _services()[service]

    assert spec["build"]["context"] == "../.."
    assert spec["build"]["dockerfile"] == "deploy/self-host/object-store.Dockerfile"
    assert spec["build"]["target"] == target
    assert f"AS {target}\n" in _DOCKERFILE
    runtime_stage = _DOCKERFILE.split(f"AS {target}\n")[1].split("\nFROM ")[0]
    assert f"COPY --from=build-{target} /go/bin/{target} " in runtime_stage
    # An `image:` beside `build:` makes compose try a registry pull before it builds.
    assert "image" not in spec


def test_no_service_pulls_an_upstream_object_store_image() -> None:
    images = [spec.get("image", "") for spec in _services().values()]

    assert not [image for image in images if "minio/" in image]


@pytest.mark.parametrize("module", ["minio", "mc"])
def test_release_stamp_matches_the_pinned_commit(module: str) -> None:
    pin = re.search(
        rf"github\.com/minio/{module}@v0\.0\.0-(\d{{14}})-([0-9a-f]{{12}})", _DOCKERFILE
    )
    assert pin is not None, f"{module} is not pinned to one commit"
    when, commit = pin.groups()
    date = f"{when[:4]}-{when[4:6]}-{when[6:8]}"
    clock = (when[8:10], when[10:12], when[12:14])
    stage = _DOCKERFILE.split(f"AS build-{module}\n")[1].split("\nFROM ")[0]

    assert f".Version={date}T{':'.join(clock)}Z " in stage
    assert f".ReleaseTag=RELEASE.{date}T{'-'.join(clock)}Z " in stage
    assert re.search(rf"\.CommitID={commit}[0-9a-f]{{28}} ", stage)
    assert f".ShortCommitID={commit}" in stage
