#!/usr/bin/env python3
"""Assert Chart.yaml's appVersion is the Keycloak version the ScoutID image is built on.

The chart's appVersion is informational, but it is what an operator reads to learn which Keycloak
runs, so it must follow docker/Dockerfile in Scouterna/scoutid-keycloak, which Dependabot keeps
current. A mismatch means the chart needs a new appVersion (and so a new chart version).

Run from the repo root:  python3 scripts/check-app-version.py [DOCKERFILE_PATH_OR_URL]
The default is the Dockerfile on the main branch of the image repo.
"""

import re
import sys
import urllib.request

import yaml

CHART = "charts/scoutid-keycloak/Chart.yaml"
DEFAULT = "https://raw.githubusercontent.com/Scouterna/scoutid-keycloak/main/docker/Dockerfile"

# `FROM quay.io/keycloak/keycloak:<tag>`; older Dockerfiles used `ARG KEYCLOAK_TAG="<tag>"`.
PATTERNS = (
    re.compile(r"^FROM\s+quay\.io/keycloak/keycloak:(\d+\.\d+\.\d+)\b", re.M),
    re.compile(r'^ARG\s+KEYCLOAK_TAG="?(\d+\.\d+\.\d+)"?\s*$', re.M),
)


def keycloak_version(dockerfile: str) -> str:
    for pattern in PATTERNS:
        versions = set(pattern.findall(dockerfile))
        if len(versions) > 1:
            raise ValueError(f"the Dockerfile builds on several Keycloak versions: {sorted(versions)}")
        if versions:
            return versions.pop()
    raise ValueError("no Keycloak version found in the Dockerfile")


def read(source: str) -> str:
    if source.startswith("https://"):
        with urllib.request.urlopen(source, timeout=30) as response:
            return response.read().decode()
    with open(source, encoding="utf-8") as f:
        return f.read()


def main() -> int:
    source = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    try:
        image = keycloak_version(read(source))
    except (ValueError, OSError) as e:
        print(f"::error::cannot read the image's Keycloak version from {source}: {e}")
        return 1
    with open(CHART, encoding="utf-8") as f:
        app = str(yaml.safe_load(f)["appVersion"])
    if app != image:
        print(f"::error::appVersion is {app} but the ScoutID image is built on Keycloak {image}; "
              f"update appVersion in {CHART} (and bump the chart version)")
        return 1
    print(f"ok: appVersion {app} matches the image's Keycloak version")
    return 0


if __name__ == "__main__":
    sys.exit(main())
