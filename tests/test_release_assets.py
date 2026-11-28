"""Unit tests for per-platform release-asset selection."""

import pytest

from src.release_assets import MACOS_APP_ZIP, WINDOWS_INSTALLER, pick_download_url

_HTML = "https://github.com/TheGeneCode/MeadowLark/releases/tag/v99.9.9"
_EXE = {"name": "MeadowLark-Setup-99.9.9.exe", "browser_download_url": "https://x/setup.exe"}
_EXE_SHA = {
    "name": "MeadowLark-Setup-99.9.9.exe.sha256",
    "browser_download_url": "https://x/setup.exe.sha256",
}
_ZIP = {"name": "MeadowLark-macOS-99.9.9.zip", "browser_download_url": "https://x/mac.zip"}
_ZIP_SHA = {
    "name": "MeadowLark-macOS-99.9.9.zip.sha256",
    "browser_download_url": "https://x/mac.zip.sha256",
}
_OTHER_EXE = {"name": "uninstall.exe", "browser_download_url": "https://x/uninstall.exe"}
_LOWER_EXE = {"name": "meadowlark-setup-9.exe", "browser_download_url": "https://x/lower.exe"}


def _release(*assets: dict) -> dict:
    return {"tag_name": "v99.9.9", "html_url": _HTML, "assets": list(assets)}


@pytest.mark.parametrize(
    ("assets", "platform", "expected"),
    [
        ([_EXE, _EXE_SHA], "win32", _EXE["browser_download_url"]),
        ([_EXE_SHA, _EXE], "win32", _EXE["browser_download_url"]),
        ([_ZIP, _ZIP_SHA, _EXE, _EXE_SHA], "win32", _EXE["browser_download_url"]),
        ([_EXE, _EXE_SHA, _ZIP, _ZIP_SHA], "darwin", _ZIP["browser_download_url"]),
        ([_EXE, _EXE_SHA], "darwin", _HTML),
        ([_ZIP_SHA], "darwin", _HTML),
        ([_OTHER_EXE], "win32", _HTML),
        ([_EXE, _EXE_SHA, _ZIP, _ZIP_SHA], "linux", _HTML),
        ([_EXE, _EXE_SHA, _ZIP, _ZIP_SHA], "cygwin", _HTML),
        ([], "win32", _HTML),
        ([_LOWER_EXE], "win32", _HTML),
    ],
    ids=[
        "win-exe",
        "win-sha-listed-first",
        "win-mac-zip-present",
        "mac-zip",
        "mac-only-exe",
        "mac-only-sha",
        "win-unrelated-exe",
        "linux-all-assets",
        "unknown-platform",
        "no-assets",
        "case-sensitive",
    ],
)
def test_pick_download_url(assets: list[dict], platform: str, expected: str) -> None:
    assert pick_download_url(_release(*assets), platform) == expected


def test_pick_download_url_skips_asset_without_url() -> None:
    release = _release({"name": "MeadowLark-Setup-9.exe"}, _EXE)
    assert pick_download_url(release, "win32") == _EXE["browser_download_url"]


def test_pick_download_url_missing_assets_and_html_url() -> None:
    assert pick_download_url({"tag_name": "v9"}, "win32") == ""


def test_release_asset_filename_and_glob() -> None:
    assert WINDOWS_INSTALLER.filename("1.2.3") == "MeadowLark-Setup-1.2.3.exe"
    assert MACOS_APP_ZIP.filename("1.2.3") == "MeadowLark-macOS-1.2.3.zip"
    assert WINDOWS_INSTALLER.glob == "MeadowLark-Setup-*.exe"
    assert MACOS_APP_ZIP.glob == "MeadowLark-macOS-*.zip"
