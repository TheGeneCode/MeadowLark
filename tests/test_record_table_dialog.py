"""refocus_dialog: refocus a cached non-modal dialog or report it dead."""

from unittest.mock import Mock

from src.record_table_dialog import refocus_dialog


def test_refocus_dialog_none_and_dead() -> None:
    dead = Mock()
    dead.show.side_effect = RuntimeError("deleted")

    assert refocus_dialog(None, "ctx") is False
    assert refocus_dialog(dead, "ctx") is False


def test_refocus_dialog_live() -> None:
    live = Mock()

    assert refocus_dialog(live, "ctx") is True
    live.show.assert_called_once()
    live.raise_.assert_called_once()
    live.activateWindow.assert_called_once()
