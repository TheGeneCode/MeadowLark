"""StartupChecksMixin wiring of the background yt-dlp and PO-token provider checks."""

from collections.abc import Callable
from unittest.mock import Mock

import pytest
from PyQt6.QtWidgets import QApplication, QPushButton

from src import window_startup_checks as mod
from src.pot_provider import PotProviderStatus
from tests._vd_loader import import_vid_module

_app = QApplication.instance() or QApplication([])


class _Host(mod.StartupChecksMixin):
    def __init__(self) -> None:
        self.buttonUpdate = QPushButton()
        self.buttonUpdate.setVisible(False)
        self._pending_closing = False


def _status(*, ok: bool) -> PotProviderStatus:
    return PotProviderStatus(
        plugin_installed=True, deno_ok=True, script_found=True, node_modules_found=ok
    )


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Record warm-up, thread starts and inline check calls in one ordered mock."""
    recorder = Mock()
    for name in (
        "start_deno_warmup",
        "start_daemon_call",
        "check_pot_provider",
        "is_yt_dlp_update_available",
    ):
        monkeypatch.setattr(mod, name, getattr(recorder, name))
    return recorder


def test_scheduled_checks_warm_deno_first_then_run_both_checks_on_daemon_threads(
    calls: Mock,
) -> None:
    host = _Host()

    host._schedule_startup_checks()
    assert calls.mock_calls == []

    _app.processEvents()
    # Warm-up first: downloads only wait for one already started. No inline check calls.
    assert [c[0] for c in calls.mock_calls] == [
        "start_deno_warmup",
        "start_daemon_call",
        "start_daemon_call",
    ]
    handed_off = [c.args for c in calls.start_daemon_call.call_args_list]
    assert handed_off == [
        (host, calls.check_pot_provider, host._on_pot_provider_checked),
        (host, calls.is_yt_dlp_update_available, host._on_ytdlp_update_checked),
    ]


def test_main_window_init_schedules_startup_checks() -> None:
    """The startup-order probe only flags blocking calls, so it passes if the checks never run."""
    init = import_vid_module().MyWindow.__init__

    assert "_schedule_startup_checks" in init.__code__.co_names


@pytest.mark.parametrize(
    ("result", "shown", "tooltip"),
    [
        (None, False, ""),
        ((False, (2026, 1, 1), (2026, 1, 1)), False, "Update yt-dlp 2026.1.1 → 2026.1.1"),
        ((True, (2026, 1, 1), (2026, 2, 2)), True, "Update yt-dlp 2026.1.1 → 2026.2.2"),
    ],
    ids=["check_raised", "up_to_date", "update_available"],
)
def test_on_ytdlp_update_checked_sets_button(result: object, shown: bool, tooltip: str) -> None:
    host = _Host()

    host._on_ytdlp_update_checked(result)

    assert host.buttonUpdate.isHidden() is not shown
    assert host.buttonUpdate.toolTip() == tooltip


@pytest.mark.parametrize(
    ("result", "closing", "warns"),
    [
        (lambda: None, False, False),
        (lambda: _status(ok=True), False, False),
        (lambda: _status(ok=False), True, False),
        (lambda: _status(ok=False), False, True),
    ],
    ids=["check_raised", "complete", "incomplete_while_closing", "incomplete"],
)
def test_on_pot_provider_checked_warns_only_when_incomplete_and_open(
    monkeypatch: pytest.MonkeyPatch,
    result: Callable[[], object],
    closing: bool,
    warns: bool,
) -> None:
    warning = Mock()
    monkeypatch.setattr(mod.QMessageBox, "warning", warning)
    host = _Host()
    host._pending_closing = closing

    host._on_pot_provider_checked(result())

    assert warning.call_count == int(warns)
    if warns:
        assert "script dependencies (node_modules)" in warning.call_args.args[2]
