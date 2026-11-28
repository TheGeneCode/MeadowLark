"""Tests for FirstRunWizard folder defaults (wired to src.user_dirs)."""

from pathlib import Path

import pytest
from PyQt6.QtWidgets import QApplication

from src.first_run_wizard import FirstRunWizard
from src.user_dirs import default_podcast_dir, default_video_dir

_app = QApplication.instance() or QApplication([])


def test_wizard_prefills_platform_default_dirs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    wizard = FirstRunWizard()

    assert wizard._video_edit.text() == str(default_video_dir())
    assert wizard._podcast_edit.text() == str(default_podcast_dir())
    assert Path(wizard._video_edit.text()).is_relative_to(tmp_path)
