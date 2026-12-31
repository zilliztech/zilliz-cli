"""Offline unit tests for scripts/extract_pypi_changelog.py."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract_pypi_changelog


def _make_sdist(files: dict[str, bytes], root: str = "zilliz_cli-2.1.0") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel, content in files.items():
            info = tarfile.TarInfo(name=f"{root}/{rel}")
            info.size = len(content)
            tf.addfile(info, io.BytesIO(content))
    return buf.getvalue()


class _FakeResp:
    def __init__(self, raw: bytes) -> None:
        self._raw = raw

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeResp:
        return self

    def __exit__(self, *_args) -> None:
        return None


class ExtractPyPIChangelogTests(unittest.TestCase):
    def test_extracts_exact_version_section(self) -> None:
        changelog = (
            "# Changelog\n\n"
            "## [Unreleased]\n\n"
            "## [2.1.0] - 2026-12-31\n\n"
            "### Added\n\n- Feature A\n\n"
            "## [2.0.5] - 2026-11-26\n\n"
            "### Fixed\n\n- Bug B\n"
        )
        section = extract_pypi_changelog.extract_changelog_section(changelog, "2.1.0")
        self.assertEqual(section, "### Added\n\n- Feature A")

    def test_missing_version_section_raises(self) -> None:
        changelog = "# Changelog\n\n## [2.0.5] - 2026-11-26\n\n- Bug B\n"
        with self.assertRaises(ValueError):
            extract_pypi_changelog.extract_changelog_section(changelog, "2.1.0")

    def test_fetch_verifies_sha256_and_reads_changelog(self) -> None:
        sdist = _make_sdist(
            {
                "CHANGELOG.md": b"# Changelog\n\n## [2.1.0] - 2026-12-31\n\n### Added\n\n- OIDC publishing\n",
                "pyproject.toml": b'[project]\nname = "zilliz-cli"\n',
            }
        )
        digest = hashlib.sha256(sdist).hexdigest()
        meta = {
            "urls": [
                {
                    "packagetype": "sdist",
                    "filename": "zilliz_cli-2.1.0.tar.gz",
                    "url": "https://files.pythonhosted.org/zilliz_cli-2.1.0.tar.gz",
                    "digests": {"sha256": digest},
                }
            ]
        }

        def fake_urlopen(url: str, timeout: float = 20.0):
            if url.endswith("/json"):
                return _FakeResp(json.dumps(meta).encode("utf-8"))
            return _FakeResp(sdist)

        notes = extract_pypi_changelog.fetch_pypi_release_notes("2.1.0", urlopen=fake_urlopen)
        self.assertEqual(notes, "### Added\n\n- OIDC publishing")

    def test_fetch_falls_back_when_older_sdist_lacks_changelog(self) -> None:
        sdist = _make_sdist({"pyproject.toml": b'[project]\nname = "zilliz-cli"\n'}, root="zilliz_cli-2.0.5")
        digest = hashlib.sha256(sdist).hexdigest()
        meta = {
            "urls": [
                {
                    "packagetype": "sdist",
                    "filename": "zilliz_cli-2.0.5.tar.gz",
                    "url": "https://files.pythonhosted.org/zilliz_cli-2.0.5.tar.gz",
                    "digests": {"sha256": digest},
                }
            ]
        }

        def fake_urlopen(url: str, timeout: float = 20.0):
            if url.endswith("/json"):
                return _FakeResp(json.dumps(meta).encode("utf-8"))
            return _FakeResp(sdist)

        notes = extract_pypi_changelog.fetch_pypi_release_notes("2.0.5", urlopen=fake_urlopen)
        self.assertIn("zilliz-cli==2.0.5", notes)

    def test_sha256_mismatch_fails_closed(self) -> None:
        sdist = _make_sdist({"pyproject.toml": b""})
        meta = {
            "urls": [
                {
                    "packagetype": "sdist",
                    "filename": "zilliz_cli-2.1.0.tar.gz",
                    "url": "https://files.pythonhosted.org/zilliz_cli-2.1.0.tar.gz",
                    "digests": {"sha256": "0" * 64},
                }
            ]
        }

        def fake_urlopen(url: str, timeout: float = 20.0):
            if url.endswith("/json"):
                return _FakeResp(json.dumps(meta).encode("utf-8"))
            return _FakeResp(sdist)

        with self.assertRaises(RuntimeError):
            extract_pypi_changelog.fetch_pypi_release_notes("2.1.0", urlopen=fake_urlopen)

    def test_missing_pypi_version_fails_closed(self) -> None:
        def fake_urlopen(url: str, timeout: float = 20.0):
            raise urllib.error.HTTPError(url, 404, "Not Found", hdrs={}, fp=io.BytesIO(b""))

        with self.assertRaises(RuntimeError):
            extract_pypi_changelog.fetch_pypi_release_notes("9.9.9", urlopen=fake_urlopen)


if __name__ == "__main__":
    unittest.main()
