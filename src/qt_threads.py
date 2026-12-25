"""Run a plain callable on a QThread and deliver its result on the GUI thread."""

import threading
from collections.abc import Callable

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal, pyqtSlot

from .logging_utils import log_exception

THREAD_QUIT_TIMEOUT_MS = 2000
THREAD_TERMINATE_TIMEOUT_MS = 1000


class CallWorker(QObject):
    """Runs ``fn`` once; always emits ``finished`` (result, or None if ``fn`` raised)."""

    finished = pyqtSignal(object)

    def __init__(self, fn: Callable[[], object]) -> None:
        """Store the callable to run; no parent so the worker can be moved to a thread."""
        super().__init__()
        self._fn = fn

    @pyqtSlot()
    def run(self) -> None:
        """Call ``fn`` and emit its result."""
        result: object = None
        try:
            result = self._fn()
        except Exception as e:
            log_exception(e, "Background call failed")
        self.finished.emit(result)


class _ResultRelay(QObject):
    """Lives on the GUI thread so the queued finished->deliver hop lands there."""

    def __init__(self, on_done: Callable[[object], None], parent: QObject) -> None:
        super().__init__(parent)
        self._on_done = on_done

    @pyqtSlot(object)
    def deliver(self, result: object) -> None:
        """Hand ``result`` to the callback, then dispose of the relay."""
        try:
            self._on_done(result)
        finally:
            self.deleteLater()


def start_call_thread(
    parent: QObject,
    fn: Callable[[], object],
    on_done: Callable[[object], None],
    *,
    name: str,
    registry: dict[QThread, QObject],
) -> QThread:
    """
    Start ``fn`` on a new QThread; ``on_done(result)`` runs on ``parent``'s (GUI) thread.

    Call from the GUI thread only. ``registry`` holds the parentless worker alive
    until its thread finishes, and lets the caller shut running threads down.
    """
    thread = QThread(parent)
    thread.setObjectName(name)
    worker = CallWorker(fn)
    relay = _ResultRelay(on_done, parent)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.finished.connect(relay.deliver)
    worker.finished.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    thread.finished.connect(lambda: registry.pop(thread, None))
    thread.finished.connect(thread.deleteLater)
    registry[thread] = worker
    thread.start()
    return thread


def start_daemon_call(
    parent: QObject,
    fn: Callable[[], object],
    on_done: Callable[[object], None],
    *,
    name: str,
) -> None:
    """
    Like ``start_call_thread``, for slow work that is safe to abandon when the app exits.

    A QThread still busy at exit has to be waited for and then terminated, which stalls the
    close for seconds and can abort the process. A daemon thread just dies with it, so ``fn``
    must not write anything: it only returns a value.
    """
    worker = CallWorker(fn)
    relay = _ResultRelay(on_done, parent)
    # Queued explicitly: the emit comes from a Python thread, delivery belongs on the GUI thread.
    worker.finished.connect(relay.deliver, Qt.ConnectionType.QueuedConnection)
    threading.Thread(target=worker.run, name=name, daemon=True).start()


def shutdown_qthread(thread: QThread | None, *, name: str, log: Callable[[str], None]) -> None:
    """Quit ``thread``, waiting briefly, and terminate it if it will not exit."""
    if thread is None:
        return
    try:
        if not thread.isRunning():
            return
        log(f"Shutting down {name}...")
        thread.quit()
        # Wait a short while for clean exit
        if not thread.wait(THREAD_QUIT_TIMEOUT_MS):
            log(f"{name} did not exit; terminating thread.")
            try:
                thread.terminate()
            except (RuntimeError, OSError) as e:
                log(f"Error terminating {name}: {e}")
                log_exception(e, f"Error terminating {name}")
            thread.wait(THREAD_TERMINATE_TIMEOUT_MS)
    except (RuntimeError, OSError) as e:
        log(f"Error shutting down {name}: {e}")
        log_exception(e, f"Error shutting down {name}")
