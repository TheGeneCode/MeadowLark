# -*- mode: python ; coding: utf-8 -*-
# One spec for Windows (onedir -> installer/setup.iss) and macOS (onedir + BUNDLE -> dist/MeadowLark.app).
import importlib.metadata
import importlib.util
import sys
import sysconfig
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

sys.path.insert(0, SPECPATH)  # noqa: F821 -- SPECPATH is injected by PyInstaller
from src.config import deno_exe_name  # noqa: E402
from src.node_modules_layout import keep_tree_as_data, linked_entries  # noqa: E402

# Off again before copy_metadata runs: with the repo root first on sys.path, importlib.metadata
# picks up a stale local meadowlark.egg-info instead of the installed dist-info.
sys.path.remove(SPECPATH)  # noqa: F821

IS_MACOS = sys.platform == "darwin"

# PyInstaller runs this spec with the venv's interpreter, so "scripts" is the venv's Scripts
# dir on Windows and its bin dir on POSIX -- where the `deno` wheel installs its executable.
DENO = Path(sysconfig.get_path("scripts")) / deno_exe_name()
if not DENO.is_file():
    raise SystemExit(f"Deno not found at {DENO}; run `uv sync --locked --group dev` first")

# The bgutil plugin's own directory, wherever this OS keeps site-packages.
_plugin = importlib.util.find_spec("yt_dlp_plugins.extractor.getpot_bgutil")
if _plugin is None or _plugin.origin is None:
    raise SystemExit("bgutil-ytdlp-pot-provider is not installed in this venv")
PLUGIN_DIR = Path(_plugin.origin).parent

# Deno's default node_modules is links (junctions / symlinks). PyInstaller's datas walk drops or
# flattens them, and Deno then cannot resolve packages in the frozen app. File links (POSIX
# .bin/<cmd> shims, which hoisted still writes) are copied as files and are not reported.
SERVER_DIR = Path("vendor/bgutil-pot-provider/server")
SERVER_DEST = "bgutil-server"
_links = linked_entries(SERVER_DIR / "node_modules")
if _links:
    raise SystemExit(
        f"{len(_links)} links in {SERVER_DIR}/node_modules (first: {_links[0]}); "
        "run `uv run python scripts/setup_pot_provider.py --force` for the hoisted layout"
    )

# macOS: PyInstaller turns the .png into .icns (needs Pillow, in the dev group).
ICON = "resources/icons/meadowlark.png" if IS_MACOS else "resources/icons/meadowlark.ico"
# UPX invalidates macOS code signatures; arm64 macOS refuses to run unsigned code.
USE_UPX = not IS_MACOS

# macOS ships FFmpeg (scripts/ffmpeg_pin.py fetch-macos) and the licenses folder INSIDE the .app.
# They must be PyInstaller inputs: anything copied into the bundle after BUNDLE breaks its
# signature. Windows adds both to dist/ after the build instead (release.yml).
MACOS_FFMPEG_DIR = Path("build/macos-ffmpeg")
MACOS_LICENSES_DIR = Path("build/macos-licenses")
MACOS_FFMPEG_TOOLS = ("ffmpeg", "ffprobe")
_mac_binaries: list[tuple[str, str]] = []
_mac_datas: list[tuple[str, str]] = []
if IS_MACOS:
    _mac_inputs = [MACOS_FFMPEG_DIR / t for t in MACOS_FFMPEG_TOOLS]
    _mac_inputs.append(MACOS_LICENSES_DIR / "INVENTORY.txt")
    _missing = [str(p) for p in _mac_inputs if not p.is_file()]
    if _missing:
        raise SystemExit(
            f"missing macOS bundle input {_missing[0]}; see the build-macos job in "
            ".github/workflows/release.yml (ffmpeg_pin.py fetch-macos, then collect_licenses.py)"
        )
    _mac_binaries = [(str(MACOS_FFMPEG_DIR / t), ".") for t in MACOS_FFMPEG_TOOLS]
    _mac_datas = [(str(MACOS_LICENSES_DIR), "licenses")]

a = Analysis(
    ["meadowlark.pyw"],
    pathex=[],
    binaries=[
        (str(DENO), "."),
        *_mac_binaries,
    ],
    datas=copy_metadata("meadowlark")
    + copy_metadata("bgutil-ytdlp-pot-provider")
    + [
        # Only the icons ship. Everything else under resources/ is per-user runtime state
        # (cookies.txt, archive.txt, playlists/, *_queue.json, failed_downloads.json) that a
        # local build would otherwise bundle into the installer.
        ("resources/icons", "resources/icons"),
        # Under the package name in sys._MEIPASS (a sys.path entry): yt-dlp's PluginFinder only
        # resolves `yt_dlp_plugins` from a real `<sys.path entry>/yt_dlp_plugins/` directory.
        (str(PLUGIN_DIR), "yt_dlp_plugins/extractor"),
        (str(SERVER_DIR), SERVER_DEST),
    ]
    + _mac_datas,
    hiddenimports=[
        *collect_submodules("yt_dlp"),
        *collect_submodules("yt_dlp_plugins"),
        "yt_dlp_plugins.extractor.getpot_bgutil",
        "yt_dlp_plugins.extractor.getpot_bgutil_http",
        "yt_dlp_plugins.extractor.getpot_bgutil_script",
        # wakepy registers its keep-awake methods dynamically, so PyInstaller cannot trace them.
        # Collect the whole package: 1.0 moved them from `_implementations` to `methods`, and a
        # stale name only warns at build time while the frozen app silently stops keeping awake.
        *collect_submodules("wakepy"),
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

# macOS: keep the server one physical tree (see keep_tree_as_data) or Deno's read grant
# misses the half BUNDLE relocates. Windows has no split, so its build stays as is.
if IS_MACOS:
    a.binaries, a.datas = keep_tree_as_data(a.binaries, a.datas, SERVER_DEST)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MeadowLark",
    debug=False,
    strip=False,
    upx=USE_UPX,
    console=False,
    icon=ICON,
    target_arch="arm64" if IS_MACOS else None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=USE_UPX,
    upx_exclude=[],
    name="MeadowLark",
)

if IS_MACOS:
    app = BUNDLE(  # noqa: F821 -- injected by PyInstaller
        coll,
        name="MeadowLark.app",
        icon=ICON,
        bundle_identifier="io.github.thegenecode.meadowlark",
        version=importlib.metadata.version("meadowlark"),
        info_plist={
            "CFBundleName": "MeadowLark",
            "CFBundleDisplayName": "MeadowLark",
            "NSHighResolutionCapable": True,
        },
    )
