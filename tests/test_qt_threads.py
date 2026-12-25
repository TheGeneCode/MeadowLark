"""Tests for src/qt_threads.py: result delivery thread and shutdown no-ops."""

import threading
import time
from unittest.mock import MagicMock, call

import pytest
from PyQt6.QtCore import QObject, QThread
from PyQt6.QtWidgets import QApplication

from src.qt_threads import shutdown_qthread, start_call_thread, start_daemon_call

_app = QApplication.instance() or QApplication([])


def _run(fn):
    """Run ``fn`` through start_call_thread; return (results, delivery threads, registry)."""
    parent = QObject()
    results: list[object] = []
    threads: list[threading.Thread] = []
    registry: dict[QThread, QObject] = {}

    def on_done(result: object) -> None:
        results.append(result)
        threads.append(threading.current_thread())

    start_call_thread(parent, fn, on_done, name="t", registry=registry)
    deadline = time.monotonic() + 5
    while (not results or registry) and time.monotonic() < deadline:
        _app.processEvents()
        time.sleep(0.005)
    return results, threads, registry


def test_call_thread_delivers_on_gui_thread():
    results, threads, registry = _run(lambda: 42)
    assert results == [42]
    assert threads == [threading.main_thread()]
    assert not registry


def test_call_thread_exception_delivers_none():
    def boom() -> object:
        msg = "boom"
        raise RuntimeError(msg)

    results, _, registry = _run(boom)
    assert results == [None]
    assert not registry


def test_shutdown_qthread_none_and_idle_noop():
    messages: list[str] = []
    shutdown_qthread(None, name="t", log=messages.append)
    shutdown_qthread(QThread(), name="t", log=messages.append)
    assert messages == []


@pytest.mark.parametrize(
    ("exits_on_quit", "expected"),
    [
        (True, [call.isRunning(), call.quit(), call.wait(2000)]),
        (
            False,
            [call.isRunning(), call.quit(), call.wait(2000), call.terminate(), call.wait(1000)],
        ),
    ],
)
def test_shutdown_qthread_running_terminates_only_on_quit_timeout(exits_on_quit, expected):
    thread = MagicMock()
    thread.isRunning.return_value = True
    thread.wait.return_value = exits_on_quit
    shutdown_qthread(thread, name="t", log=lambda _msg: None)
    assert thread.method_calls == expected


@pytest.mark.parametrize("fails", [False, True])
def test_daemon_call_runs_off_gui_thread_and_delivers_on_it(fails):
    parent = QObject()
    ran_on: list[threading.Thread] = []
    delivered: list[tuple[object, threading.Thread]] = []

    def fn() -> object:
        ran_on.append(threading.current_thread())
        if fails:
            msg = "boom"
            raise RuntimeError(msg)
        return 42

    start_daemon_call(
        parent, fn, lambda r: delivered.append((r, threading.current_thread())), name="t"
    )
    deadline = time.monotonic() + 5
    while not delivered and time.monotonic() < deadline:
        _app.processEvents()
        time.sleep(0.005)

    assert delivered == [(None if fails else 42, threading.main_thread())]
    assert ran_on[0] is not threading.main_thread()
    assert ran_on[0].daemon  # a non-daemon thread would hold the app open at exit
