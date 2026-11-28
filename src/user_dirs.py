"""
Per-platform user directories: the settings root and the default media folders.

Hand-rolled (stdlib only) rather than platformdirs, deliberately:
- Windows must stay byte-identical to the original hard-coded
  ``Path.home()/AppData/Roaming/<app>``. platformdirs resolves the Known-Folder API
  (differs under folder redirection) and defaults to Local, not Roaming.
- No new wheel in the frozen bundle (PyInstaller, roadmap Item C).
QStandardPaths is likewise avoided for media defaults: on Windows it returns the
Known Folder (often OneDrive-redirected), which would move existing users' defaults,
and src.config (which uses these) is Qt-free.
Tracked as genekit ledger candidate ``user-state-dir``.
"""

import os
import sys
from pathlib import Path


def user_config_dir(app_name: str, *, platform: str | None = None) -> Path:
    """Return the per-user settings dir for *app_name* (*platform* defaults to sys.platform)."""
    plat = sys.platform if platform is None else platform
    home = Path.home()
    if plat == "win32":
        return home / "AppData" / "Roaming" / app_name
    if plat == "darwin":
        return home / "Library" / "Application Support" / app_name
    # XDG Base Directory spec: a relative XDG_CONFIG_HOME is invalid and must be ignored.
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else home / ".config"
    return base / app_name


def default_video_dir(*, platform: str | None = None) -> Path:
    """Return the default video download dir: ~/Movies on macOS, ~/Videos elsewhere."""
    plat = sys.platform if platform is None else platform
    return Path.home() / ("Movies" if plat == "darwin" else "Videos")


def default_podcast_dir() -> Path:
    """Return the default podcast download dir (~/Music/Podcasts on every platform)."""
    return Path.home() / "Music" / "Podcasts"
