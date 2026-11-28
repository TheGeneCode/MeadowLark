"""Tests for src.platform_runtime: frozen-macOS state root, Homebrew PATH, FFmpeg text."""

import os
from pathlib import Path

import pytest

from src.platform_runtime import (
    add_homebrew_to_path,
    append_existing_dirs,
    ffmpeg_missing_message,
    runtime_state_root,
)

SEP = os.pathsep


def _exists(*names: str):
    existing = {Path(n) for n in names}
    return lambda p: p in existing


def test_append_existing_dirs_appends_only_existing_in_order() -> None:
    result = append_existing_dirs(
        "/x", [Path("/a"), Path("/b"), Path("/c")], is_dir=_exists("/b", "/c")
    )
    assert result == SEP.join(["/x", str(Path("/b")), str(Path("/c"))])


def test_append_existing_dirs_skips_entries_already_on_path() -> None:
    original = SEP.join(["/x", str(Path("/b"))])
    assert append_existing_dirs(original, [Path("/b")], is_dir=lambda _p: True) == original


def test_append_existing_dirs_empty_path() -> None:
    result = append_existing_dirs("", [Path("/b"), Path("/c")], is_dir=lambda _p: True)
    assert result == SEP.join([str(Path("/b")), str(Path("/c"))])


def test_append_existing_dirs_dedupes_within_additions() -> None:
    result = append_existing_dirs("/x", [Path("/b"), Path("/b")], is_dir=lambda _p: True)
    assert result == SEP.join(["/x", str(Path("/b"))])


@pytest.mark.parametrize(
    ("platform", "frozen"),
    [("darwin", False), ("win32", True), ("linux", True)],
)
def test_add_homebrew_noop_unless_frozen_macos(platform: str, *, frozen: bool) -> None:
    env = {"PATH": "/usr/bin"}
    assert (
        add_homebrew_to_path(env, platform=platform, frozen=frozen, is_dir=lambda _p: True) is False
    )
    assert env == {"PATH": "/usr/bin"}


def test_add_homebrew_frozen_macos_appends_existing() -> None:
    env = {"PATH": "/usr/bin:/bin"}
    changed = add_homebrew_to_path(
        env,
        platform="darwin",
        frozen=True,
        is_dir=_exists("/opt/homebrew/bin"),
    )
    assert changed is True
    assert env["PATH"].endswith(str(Path("/opt/homebrew/bin")))
    assert str(Path("/usr/local/bin")) not in env["PATH"]


def test_add_homebrew_returns_false_when_nothing_exists() -> None:
    env = {"PATH": "/usr/bin"}
    assert (
        add_homebrew_to_path(env, platform="darwin", frozen=True, is_dir=lambda _p: False) is False
    )


@pytest.mark.parametrize(
    ("platform", "frozen", "expected_app_dir"),
    [
        ("darwin", True, True),
        ("darwin", False, False),
        ("win32", True, False),
        ("linux", False, False),
    ],
)
def test_runtime_state_root(platform: str, *, frozen: bool, expected_app_dir: bool) -> None:
    app_dir = Path("/app/support")
    expected = app_dir if expected_app_dir else Path()
    assert runtime_state_root(app_dir, platform=platform, frozen=frozen) == expected


def test_ffmpeg_message_windows_text_unchanged() -> None:
    assert (
        ffmpeg_missing_message("win32")
        == "FFmpeg is not installed or not on PATH.\nAudio and podcast downloads will fail."
    )


def test_ffmpeg_message_macos_mentions_brew() -> None:
    msg = ffmpeg_missing_message("darwin")
    assert "brew install ffmpeg" in msg
    assert msg.startswith(ffmpeg_missing_message("win32"))
