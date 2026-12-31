#!/usr/bin/env python3
"""Build, smoke-test, and package the standalone PyInstaller `onedir` Zilliz CLI from an installed PyPI wheel."""

from __future__ import annotations

import argparse
import importlib.util
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = REPO_ROOT / "packaging" / "zilliz.spec"


def detect_default_target() -> str:
    sys_name = platform.system().lower()
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        arch = "x86_64"
    elif machine in ("aarch64", "arm64"):
        arch = "aarch64"
    else:
        raise RuntimeError(f"Unsupported architecture: {machine}")

    if sys_name == "darwin":
        return f"{arch}-apple-darwin"
    if sys_name == "linux":
        return f"{arch}-unknown-linux-gnu"
    if sys_name == "windows":
        return f"{arch}-pc-windows-msvc"
    raise RuntimeError(f"Unsupported OS: {sys_name}")


def verify_installed_version(expected_version: str) -> str:
    import zilliz_cli

    installed = getattr(zilliz_cli, "__version__", "")
    if installed != expected_version:
        raise RuntimeError(
            f"Installed zilliz_cli.__version__ is {installed!r}, expected {expected_version!r}"
        )
    return installed


def smoke_test_bundle(bundle_dir: Path, version: str) -> None:
    is_win = os.name == "nt"
    zilliz_bin = bundle_dir / ("zilliz.exe" if is_win else "zilliz")
    zz_bin = bundle_dir / ("zz.exe" if is_win else "zz")

    if not zilliz_bin.exists():
        raise RuntimeError(f"Missing primary binary: {zilliz_bin}")
    if not (zz_bin.exists() or zz_bin.is_symlink()):
        raise RuntimeError(f"Missing alias binary: {zz_bin}")
    if not (bundle_dir / "_internal").is_dir():
        raise RuntimeError(f"Missing _internal runtime directory in {bundle_dir}")

    has_sdk = importlib.util.find_spec("zilliz_sdk") is not None

    with tempfile.TemporaryDirectory() as tmp_cfg:
        env = dict(os.environ)
        env["ZILLIZ_CONFIG_DIR"] = tmp_cfg
        env["ZILLIZ_NO_UPDATE_CHECK"] = "1"
        env["ZILLIZ_NO_COMPLETION_SETUP"] = "1"
        env.pop("ZILLIZ_API_KEY", None)
        env.pop("ZILLIZ_CLOUD_API_KEY", None)
        env.pop("ZILLIZ_API_ENDPOINT", None)

        for binary in (zilliz_bin, zz_bin):
            res = subprocess.run([str(binary), "--version"], env=env, capture_output=True, text=True, timeout=20)
            if res.returncode != 0 or res.stdout.strip() != f"zilliz {version}":
                raise RuntimeError(
                    f"{binary.name} --version failed (rc={res.returncode}): stdout={res.stdout!r}, stderr={res.stderr!r}"
                )

        smoke_commands = [
            ["cluster", "--help"],
            ["collection", "create", "-h"],
            ["acl", "role", "create", "-h"],
            ["volume", "upload", "-h"],
        ]
        if has_sdk:
            smoke_commands.extend(
                [
                    ["spark", "apps", "-h"],
                    ["spark", "stop", "-h"],
                    ["ray", "clusters", "-h"],
                    ["ray", "stop", "-h"],
                    ["notebook", "exec", "-h"],
                ]
            )

        for args in smoke_commands:
            res = subprocess.run([str(zilliz_bin), *args], env=env, capture_output=True, text=True, timeout=20)
            if res.returncode != 0 or "Usage:" not in res.stdout:
                raise RuntimeError(
                    f"Smoke command {args} failed (rc={res.returncode}): stdout={res.stdout!r}, stderr={res.stderr!r}"
                )

        res_err = subprocess.run(
            [str(zilliz_bin), "context", "current"], env=env, capture_output=True, text=True, timeout=20
        )
        if res_err.returncode != 1:
            raise RuntimeError(f"Expected exit code 1 from `context current` without context, got {res_err.returncode}")

        if not is_win:
            with tempfile.TemporaryDirectory() as sym_bin:
                sym_zilliz = Path(sym_bin) / "zilliz"
                sym_zz = Path(sym_bin) / "zz"
                sym_zilliz.symlink_to(zilliz_bin)
                sym_zz.symlink_to(zilliz_bin)
                for sym in (sym_zilliz, sym_zz):
                    sres = subprocess.run(
                        [str(sym), "cluster", "--help"], env=env, capture_output=True, text=True, timeout=20
                    )
                    if sres.returncode != 0 or "Usage:" not in sres.stdout:
                        raise RuntimeError(f"Symlink invocation {sym} failed (rc={sres.returncode}): {sres.stderr!r}")


def create_archive(bundle_dir: Path, out_dir: Path, version: str, target: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt" or "windows" in target:
        archive_path = out_dir / f"zilliz-{version}-{target}.zip"
        if archive_path.exists():
            archive_path.unlink()
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(bundle_dir.rglob("*")):
                rel = item.relative_to(bundle_dir)
                if item.is_dir():
                    continue
                zf.write(item, arcname=str(rel))
        return archive_path

    archive_path = out_dir / f"zilliz-{version}-{target}.tar.gz"
    if archive_path.exists():
        archive_path.unlink()
    with tarfile.open(archive_path, "w:gz") as tf:
        for child in sorted(bundle_dir.iterdir()):
            tf.add(child, arcname=child.name, recursive=True)
    return archive_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build standalone PyInstaller onedir archive for an installed PyPI zilliz-cli."
    )
    parser.add_argument("--version", required=True, help="Expected zilliz-cli version installed in this environment.")
    parser.add_argument(
        "--target", default=None, help="Target triple (e.g. aarch64-apple-darwin). Auto-detected if omitted."
    )
    parser.add_argument("--out-dir", default=str(REPO_ROOT / "dist"), help="Output directory for final archive.")
    parser.add_argument(
        "--work-dir", default=str(REPO_ROOT / "build" / "pyinstaller"), help="PyInstaller work/dist staging dir."
    )
    args = parser.parse_args()

    version = verify_installed_version(args.version)
    target = args.target or detect_default_target()
    work_root = Path(args.work_dir).resolve()
    pyi_dist = work_root / "dist"
    pyi_work = work_root / "work"

    if work_root.exists():
        shutil.rmtree(work_root)
    pyi_dist.mkdir(parents=True, exist_ok=True)
    pyi_work.mkdir(parents=True, exist_ok=True)

    print(f"==> Building Zilliz CLI v{version} standalone onedir bundle for {target}...")
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(pyi_dist),
        "--workpath",
        str(pyi_work),
        str(SPEC_PATH),
    ]
    subprocess.run(cmd, cwd=str(REPO_ROOT), check=True)

    bundle_dir = pyi_dist / "zilliz"
    if os.name == "nt":
        shutil.copy2(bundle_dir / "zilliz.exe", bundle_dir / "zz.exe")
    else:
        zz_link = bundle_dir / "zz"
        if zz_link.exists() or zz_link.is_symlink():
            zz_link.unlink()
        zz_link.symlink_to("zilliz")

    print("==> Running standalone bundle smoke tests (including symlink execution)...")
    smoke_test_bundle(bundle_dir, version)

    archive_path = create_archive(bundle_dir, Path(args.out_dir).resolve(), version, target)
    size_mb = archive_path.stat().st_size / (1024 * 1024)
    print(f"==> Packaged {archive_path} ({size_mb:.1f} MiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
