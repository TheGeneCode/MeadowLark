"""
Platform-dependent runtime decisions for the frozen macOS build.

A Finder-launched ``.app`` differs from a dev run in three ways: its working directory is ``/``
(read-only), the launchd ``PATH`` omits Homebrew (so ``brew install ffmpeg`` is not found), and the
signed bundle itself is read-only. The pure helpers here encode those decisions.

This module must stay importable by ``src.config``, so it imports only the standard library and
never mutates ``os.environ`` at import time; callers decide when to apply changes.
"""

import os
import sys
from collections.abc import Callable, Iterable, MutableMapping
from pathlib import Path
from typing import Final

# Apple Silicon Homebrew first, then Intel/Rosetta Homebrew.
HOMEBREW_BIN_DIRS: Final[tuple[Path, ...]] = (Path("/opt/homebrew/bin"), Path("/usr/local/bin"))

_FFMPEG_MISSING_BASE: Final = (
    "FFmpeg is not installed or not on PATH.\nAudio and podcast downloads will fail."
)
_FFMPEG_BREW_HINT: Final = (
    "\n\nInstall it with Homebrew:\n    brew install ffmpeg\nthen restart MeadowLark."
)


def _platform(platform: str | None) -> str:
    return sys.platform if platform is None else platform


def _frozen(frozen: bool | None) -> bool:
    return bool(getattr(sys, "frozen", False)) if frozen is None else frozen


def is_frozen_macos(*, platform: str | None = None, frozen: bool | None = None) -> bool:
    """
    Return True only for a PyInstaller build running on macOS.

    Defaults come from ``sys.platform`` and ``sys.frozen``.
    """
    return _platform(platform) == "darwin" and _frozen(frozen)


def runtime_state_root(
    app_dir: Path,
    *,
    platform: str | None = None,
    frozen: bool | None = None,
) -> Path:
    """Return ``app_dir`` on frozen macOS, else ``Path()`` (CWD-relative, historical default)."""
    return app_dir if is_frozen_macos(platform=platform, frozen=frozen) else Path()


def append_existing_dirs(
    path_value: str,
    dirs: Iterable[Path],
    *,
    is_dir: Callable[[Path], bool] = Path.is_dir,
) -> str:
    """
    Append each existing dir not already an entry of ``path_value``.

    Entries are split on ``os.pathsep`` and compared as exact strings. Order and existing entries
    are kept; an empty ``path_value`` yields just the joined additions, and ``path_value`` is
    returned unchanged when nothing qualifies.

    >>> append_existing_dirs("", [Path("a")], is_dir=lambda _p: True)
    'a'
    """
    entries = [e for e in path_value.split(os.pathsep) if e]
    seen = set(entries)
    additions: list[str] = []
    for d in dirs:
        s = str(d)
        if s not in seen and is_dir(d):
            additions.append(s)
            seen.add(s)
    if not additions:
        return path_value
    return os.pathsep.join([path_value, *additions] if path_value else additions)


def add_homebrew_to_path(
    environ: MutableMapping[str, str] | None = None,
    *,
    platform: str | None = None,
    frozen: bool | None = None,
    is_dir: Callable[[Path], bool] = Path.is_dir,
) -> bool:
    """
    On frozen macOS append existing Homebrew bin dirs to ``environ["PATH"]``.

    ``environ`` defaults to ``os.environ``. Returns True if PATH changed; a no-op returning False
    anywhere else.
    """
    if not is_frozen_macos(platform=platform, frozen=frozen):
        return False
    env = os.environ if environ is None else environ
    old = env.get("PATH", "")
    new = append_existing_dirs(old, HOMEBREW_BIN_DIRS, is_dir=is_dir)
    if new == old:
        return False
    env["PATH"] = new
    return True


def ffmpeg_missing_message(platform: str | None = None) -> str:
    """Return the startup warning text; macOS adds a Homebrew install hint."""
    if _platform(platform) == "darwin":
        return _FFMPEG_MISSING_BASE + _FFMPEG_BREW_HINT
    return _FFMPEG_MISSING_BASE
