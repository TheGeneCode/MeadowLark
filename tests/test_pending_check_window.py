"""DownloadListsMixin / MyWindow wiring of the background pending-downloads check."""

from collections.abc import Callable
from pathlib import Path
from unittest.mock import Mock

import pytest
from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QApplication

from src import window_download_lists as mod
from src.pending_queue import load_pending_queue, make_pending_record, save_pending_queue
from tests._vd_loader import import_vid_module, owner_module

_app = QApplication.instance() or QApplication([])

URL = "https://www.youtube.com/watch?v=XXXXXXXXXXX"


class _Host(mod.DownloadListsMixin):
    def __init__(self, path: Path) -> None:
        self.pending_queue_path = path
        self.handle_log_entry = Mock()
        self._pending_check_running = False
        self._pending_recheck_wanted = False
        self._pending_closing = False
        self._pending_deps = Mock()
        self._refresh_pending_button = Mock()


@pytest.fixture
def host(tmp_path: Path) -> _Host:
    path = tmp_path / "pending_queue.json"
    save_pending_queue(path, [make_pending_record(URL, "1080playlists")])
    return _Host(path)


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[Callable[[object], None]]:
    """Capture each worker's on_done instead of starting a thread."""
    callbacks: list[Callable[[object], None]] = []
    monkeypatch.setattr(
        mod,
        "start_daemon_call",
        lambda _parent, _fn, on_done, **_kwargs: callbacks.append(on_done),
    )
    return callbacks


def test_requests_while_running_coalesce_into_one_follow_up(
    host: _Host, started: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mod, "apply_probes", lambda _deps, _probes: [])

    for _ in range(3):
        host.check_pending_queue()
    assert len(started) == 1

    started[0]({})
    assert len(started) == 2

    started[1]({})
    assert len(started) == 2
    assert not host._pending_check_running
    assert not host._pending_recheck_wanted


@pytest.mark.parametrize("failure", ["worker_crashed", "apply_raises"])
def test_failed_check_resets_running_flag_and_keeps_record(
    host: _Host, started: list, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    monkeypatch.setattr(mod, "apply_probes", Mock(side_effect=RuntimeError("boom")))
    host.check_pending_queue()

    started[0](None if failure == "worker_crashed" else {})

    assert not host._pending_check_running
    assert [r["url"] for r in load_pending_queue(host.pending_queue_path)] == [URL]
    host.check_pending_queue()
    assert len(started) == 2


def test_result_delivered_after_close_leaves_record_parked(
    host: _Host, started: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A probe finishing while the app closes must not un-park a video nobody will download."""
    apply = Mock()
    monkeypatch.setattr(mod, "apply_probes", apply)
    host.check_pending_queue()
    host.check_pending_queue()  # a follow-up is wanted, and must not start either

    host._abandon_pending_check()
    started[0]({})
    host.check_pending_queue()

    apply.assert_not_called()
    assert len(started) == 1
    assert [r["url"] for r in load_pending_queue(host.pending_queue_path)] == [URL]


def test_thread_start_failure_resets_running_flag(
    host: _Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = Mock(side_effect=RuntimeError("no threads"))
    monkeypatch.setattr(mod, "start_daemon_call", start)

    host.check_pending_queue()

    start.assert_called_once()
    assert not host._pending_check_running
    assert [r["url"] for r in load_pending_queue(host.pending_queue_path)] == [URL]


def test_setup_timers_defers_initial_check_to_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vd = import_vid_module()
    globals_module = owner_module(vd, "_setup_timers")
    monkeypatch.setattr(globals_module, "PENDING_QUEUE_FILE", tmp_path / "pending_queue.json")
    monkeypatch.setattr(globals_module, "LIVE_QUEUE_FILE", tmp_path / "live_queue.txt")
    monkeypatch.setattr(globals_module, "PODCAST_AUTO_CHECK", False)
    check = Mock()

    class Win(QObject):
        live_check_timer: QTimer
        _setup_timers = vd.MyWindow._setup_timers

        def check_pending_queue(self) -> None:
            check()

    win = Win()
    win._setup_timers()
    check.assert_not_called()

    _app.processEvents()
    check.assert_called_once_with()
    win.live_check_timer.stop()
