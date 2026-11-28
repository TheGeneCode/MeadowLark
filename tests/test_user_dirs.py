"""Tests for src.user_dirs: per-platform settings root and media defaults."""

import sys
from pathlib import Path

import pytest

from src import app_env
from src.user_dirs import default_podcast_dir, default_video_dir, user_config_dir


@pytest.fixture(autouse=True)
def _fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)


def test_config_dir_windows_unchanged(tmp_path: Path) -> None:
    assert user_config_dir("MeadowLark", platform="win32") == (
        tmp_path / "AppData" / "Roaming" / "MeadowLark"
    )


def test_config_dir_macos(tmp_path: Path) -> None:
    assert user_config_dir("MeadowLark", platform="darwin") == (
        tmp_path / "Library" / "Application Support" / "MeadowLark"
    )


def test_config_dir_linux_xdg_absolute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert user_config_dir("MeadowLark", platform="linux") == tmp_path / "cfg" / "MeadowLark"


def test_config_dir_linux_xdg_relative_ignored(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", "rel/cfg")
    assert user_config_dir("MeadowLark", platform="linux") == tmp_path / ".config" / "MeadowLark"


@pytest.mark.parametrize("value", [None, ""])
def test_config_dir_linux_xdg_unset_or_empty(
    value: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if value is None:
        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    else:
        monkeypatch.setenv("XDG_CONFIG_HOME", value)
    assert user_config_dir("MeadowLark", platform="linux") == tmp_path / ".config" / "MeadowLark"


def test_config_dir_defaults_to_sys_platform(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    assert user_config_dir("MeadowLark") == (
        tmp_path / "Library" / "Application Support" / "MeadowLark"
    )


@pytest.mark.parametrize(
    ("platform", "name"),
    [("darwin", "Movies"), ("linux", "Videos"), ("win32", "Videos")],
)
def test_default_video_dir(platform: str, name: str, tmp_path: Path) -> None:
    assert default_video_dir(platform=platform) == tmp_path / name


def test_default_podcast_dir(tmp_path: Path) -> None:
    assert default_podcast_dir() == tmp_path / "Music" / "Podcasts"


def test_app_env_uses_user_config_dir() -> None:
    # Home is patched after import, so compare the platform branch, not the cached value.
    assert app_env.APPDATA_DIR.name == "MeadowLark"
    assert app_env.APPDATA_DIR / ".env" == app_env.USER_ENV_PATH
