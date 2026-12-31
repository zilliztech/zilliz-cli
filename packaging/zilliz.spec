# -*- mode: python ; coding: utf-8 -*-
import importlib.util
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

spec = importlib.util.find_spec("zilliz_cli")
if spec is None or not spec.submodule_search_locations:
    raise RuntimeError("zilliz_cli must be installed in the active Python environment before building")

pkg_dir = Path(next(iter(spec.submodule_search_locations))).resolve()
entry_script = pkg_dir / "__main__.py"
if not entry_script.is_file():
    raise RuntimeError(f"Missing zilliz_cli entrypoint: {entry_script}")

datas = collect_data_files("zilliz_cli")
datas += collect_data_files("certifi")

hiddenimports = (
    collect_submodules("zilliz_cli")
    + collect_submodules("rich._unicode_data")
    + [
        "requests",
        "urllib3",
        "charset_normalizer",
        "certifi",
        "idna",
        "yaml",
        "jmespath",
        "questionary",
        "prompt_toolkit",
    ]
)

def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:
        return False


for optional_pkg in ("zilliz_sdk", "grpc"):
    if _has_module(optional_pkg):
        datas += collect_data_files(optional_pkg)
        hiddenimports += collect_submodules(optional_pkg)

if _has_module("google.protobuf"):
    hiddenimports += collect_submodules("google.protobuf")

for legacy_pkg in ("httpx", "httpcore", "anyio", "h11", "sniffio"):
    if _has_module(legacy_pkg):
        hiddenimports.append(legacy_pkg)

excludes = [
    "pytest",
    "_pytest",
    "mypy",
    "ruff",
    "pip",
    "setuptools",
    "wheel",
    "tkinter",
    "_tkinter",
    "test",
    "unittest.test",
]

a = Analysis(
    [str(entry_script)],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="zilliz",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=os.environ.get("PYINSTALLER_TARGET_ARCH") or None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="zilliz",
)
