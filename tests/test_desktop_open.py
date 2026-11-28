"""Tests for src.desktop_open.open_local_path."""

import logging
from pathlib import Path
from unittest.mock import patch

import pytest
from PyQt6.QtCore import QUrl

from src.desktop_open import open_local_path


def test_opens_absolute_file_url(tmp_path: Path) -> None:
    path = tmp_path / "audio playlists.txt"
    with patch("src.desktop_open.QDesktopServices") as qds:
        qds.openUrl.return_value = True
        assert open_local_path(path) is True
    qds.openUrl.assert_called_once_with(QUrl.fromLocalFile(str(path.absolute())))
    url = qds.openUrl.call_args.args[0]
    assert Path(url.toLocalFile()) == path.absolute()


def test_relative_path_is_made_absolute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    with patch("src.desktop_open.QDesktopServices") as qds:
        qds.openUrl.return_value = True
        open_local_path("rel.txt")
    url = qds.openUrl.call_args.args[0]
    assert Path(url.toLocalFile()) == tmp_path / "rel.txt"


def test_failure_returns_false_and_logs(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = tmp_path / "x.txt"
    with (
        patch("src.desktop_open.QDesktopServices") as qds,
        caplog.at_level(logging.WARNING, logger="src.desktop_open"),
    ):
        qds.openUrl.return_value = False
        assert open_local_path(path) is False
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert str(path.absolute()) in warnings[0].getMessage()
