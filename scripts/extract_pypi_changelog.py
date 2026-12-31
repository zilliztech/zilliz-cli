#!/usr/bin/env python3
"""Verify a zilliz-cli version on PyPI and extract its CHANGELOG section from the verified sdist."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+([.-][A-Za-z0-9.]+)?$")


def _default_urlopen(url: str, timeout: float = 20.0):
    return urllib.request.urlopen(url, timeout=timeout)


def extract_changelog_section(changelog_text: str, version: str) -> str:
    """Extract the body of `## [<version>]` from a Keep a Changelog document."""
    heading_prefix = f"## [{version}]"
    lines = changelog_text.splitlines()
    captured: list[str] = []
    found = False
    for line in lines:
        if found:
            if line.startswith("## ["):
                break
            captured.append(line)
        elif line.startswith(heading_prefix):
            rest = line[len(heading_prefix) :]
            if rest == "" or rest[0].isspace():
                found = True
    if not found:
        raise ValueError(f"No section for version [{version}] found in CHANGELOG.md")

    while captured and not captured[0].strip():
        captured.pop(0)
    while captured and not captured[-1].strip():
        captured.pop()
    return "\n".join(captured)


def read_changelog_from_sdist_bytes(sdist_bytes: bytes) -> str | None:
    """Return top-level CHANGELOG.md text from an sdist .tar.gz archive, or None if absent."""
    with tarfile.open(fileobj=io.BytesIO(sdist_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            parts = member.name.lstrip("/").split("/")
            if len(parts) == 2 and parts[1] == "CHANGELOG.md":
                extracted = tf.extractfile(member)
                if extracted is None:
                    return None
                return extracted.read().decode("utf-8")
    return None


def fetch_pypi_release_notes(
    version: str,
    *,
    package_name: str = "zilliz-cli",
    urlopen: Callable = _default_urlopen,
) -> str:
    """Verify `<package_name>==<version>` exists on PyPI and return release notes text."""
    if not SEMVER_RE.match(version):
        raise ValueError(f"Invalid semantic version: {version!r}")

    meta_url = f"https://pypi.org/pypi/{package_name}/{version}/json"
    try:
        with urlopen(meta_url, timeout=20.0) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise RuntimeError(f"{package_name}=={version} does not exist on PyPI yet.") from exc
        raise RuntimeError(f"Failed querying PyPI for {package_name}=={version}: HTTP {exc.code}") from exc

    urls = meta.get("urls") or []
    sdist = next((u for u in urls if u.get("packagetype") == "sdist" and str(u.get("filename", "")).endswith(".tar.gz")), None)
    if sdist is None:
        raise RuntimeError(f"{package_name}=={version} on PyPI is missing a .tar.gz source distribution.")

    expected_sha256 = (sdist.get("digests") or {}).get("sha256")
    sdist_url = sdist.get("url")
    if not expected_sha256 or not sdist_url:
        raise RuntimeError(f"Incomplete sdist metadata for {package_name}=={version} on PyPI.")

    with urlopen(sdist_url, timeout=60.0) as resp:
        sdist_bytes = resp.read()

    actual_sha256 = hashlib.sha256(sdist_bytes).hexdigest()
    if actual_sha256 != expected_sha256:
        raise RuntimeError(
            f"SHA-256 mismatch downloading {sdist.get('filename')}: expected {expected_sha256}, got {actual_sha256}"
        )

    changelog_text = read_changelog_from_sdist_bytes(sdist_bytes)
    if changelog_text is None:
        return f"Standalone binaries built from PyPI release [`{package_name}=={version}`](https://pypi.org/project/{package_name}/{version}/)."

    section = extract_changelog_section(changelog_text, version)
    if not section:
        return f"Standalone binaries built from PyPI release [`{package_name}=={version}`](https://pypi.org/project/{package_name}/{version}/)."
    return section


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify zilliz-cli version on PyPI and extract CHANGELOG notes from its verified sdist."
    )
    parser.add_argument("--version", required=True, help="Exact zilliz-cli version on PyPI (e.g. 2.1.0).")
    parser.add_argument("--out", type=Path, default=None, help="Optional output file path for extracted notes.")
    args = parser.parse_args(argv)

    notes = fetch_pypi_release_notes(args.version)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(notes + "\n", encoding="utf-8")
    else:
        print(notes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
