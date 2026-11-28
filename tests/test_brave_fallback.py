"""Tests for the Brave binary discovery used by the podcast-status browser fallback."""

import shutil
from pathlib import Path

import pytest

from src.window_podcast_status import PodcastStatusMixin, brave_executables


def test_existing_paths_then_path_hits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = tmp_path / "brave"
    real.touch()
    monkeypatch.setattr(shutil, "which", {"brave-browser": "/usr/bin/brave-browser"}.get)
    got = brave_executables([str(real), str(tmp_path / "missing")], ["brave-browser", "brave"])
    assert got == [str(real), "/usr/bin/brave-browser"]


def test_dedupes_same_binary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = tmp_path / "brave"
    real.touch()
    monkeypatch.setattr(shutil, "which", lambda _cmd: str(real))
    assert brave_executables([str(real)], ["brave-browser", "brave"]) == [str(real)]


def test_nothing_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)
    assert brave_executables([str(tmp_path / "missing")], ["brave"]) == []


def test_class_lists_cover_all_platforms() -> None:
    paths = PodcastStatusMixin._BRAVE_PATHS
    assert "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser" in paths
    assert sum(p.endswith("brave.exe") for p in paths) == 2
    assert PodcastStatusMixin._BRAVE_COMMANDS == ("brave-browser", "brave")
