"""
Names of the GitHub Release assets per platform, and the updater's choice among them.

Single source of truth: .github/workflows/release.yml and installer/setup.iss must produce these
names; tests/test_release_workflow.py asserts that they do.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any, Final


@dataclass(frozen=True, slots=True)
class ReleaseAsset:
    """A release asset name of the form ``{prefix}{version}{suffix}``."""

    prefix: str
    suffix: str

    @property
    def glob(self) -> str:
        """Shell/fnmatch glob matching every version, e.g. ``MeadowLark-Setup-*.exe``."""
        return f"{self.prefix}*{self.suffix}"

    def filename(self, version: str) -> str:
        """Concrete asset name for ``version``, e.g. ``MeadowLark-Setup-0.2.0.exe``."""
        return f"{self.prefix}{version}{self.suffix}"

    def matches(self, name: str) -> bool:
        """Case-sensitive match; ``X.exe.sha256`` never matches ``*.exe``."""
        return fnmatchcase(name, self.glob)


WINDOWS_INSTALLER: Final = ReleaseAsset("MeadowLark-Setup-", ".exe")
MACOS_APP_ZIP: Final = ReleaseAsset("MeadowLark-macOS-", ".zip")

# Keyed by sys.platform. No Linux binary exists -> absent -> html_url.
PLATFORM_ASSETS: Final[Mapping[str, ReleaseAsset]] = {
    "win32": WINDOWS_INSTALLER,
    "darwin": MACOS_APP_ZIP,
}


def pick_download_url(release: Mapping[str, Any], platform: str) -> str:
    """
    Return the download URL for ``platform`` from a GitHub release dict.

    First asset (API order) whose name matches the platform's ReleaseAsset and that has a
    non-empty ``browser_download_url``; otherwise ``release["html_url"]`` (``""`` if absent).
    Checksum files never match because the suffix must end the name.
    """
    wanted = PLATFORM_ASSETS.get(platform)
    if wanted is not None:
        assets: Sequence[Mapping[str, Any]] = release.get("assets") or []
        for asset in assets:
            url = asset.get("browser_download_url") or ""
            if url and wanted.matches(asset.get("name") or ""):
                return url
    return release.get("html_url") or ""
