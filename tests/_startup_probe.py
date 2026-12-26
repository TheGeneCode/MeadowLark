"""
Run the real ``meadowlark.pyw`` startup up to ``app.exec()``; report blocking GUI-thread work.

Launched in a subprocess by tests/test_startup_order.py with an isolated environment. Prints one
JSON line: ``reached_exec``, ``shown_before_exec`` and ``blocking`` (each network or subprocess
call made on the main thread, with the app frames that led to it). Such calls raise ``OSError``, as
on a machine with no network, so nothing leaves the test. Worker threads are not recorded.

Usage: ``python _startup_probe.py <path to meadowlark.pyw>``
"""

import json
import os
import runpy
import socket
import subprocess
import sys
import threading
import traceback
from pathlib import Path
from typing import NoReturn

from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

_script = Path(sys.argv[1]).resolve()
_root = _script.parent
sys.path.insert(0, str(_root))
sys.argv = [str(_script)]

_blocking: list[str] = []


def _app_frames() -> str:
    names = [
        f"{Path(f.filename).name}:{f.lineno} {f.name}"
        for f in traceback.extract_stack()
        if Path(f.filename).is_relative_to(_root)
        and ".venv" not in f.filename
        and Path(f.filename) != Path(__file__)
    ]
    return " > ".join(names[-4:])


def _refuse(kind: str) -> object:
    def _call(*_args: object, **_kwargs: object) -> NoReturn:
        if threading.current_thread() is threading.main_thread():
            _blocking.append(f"{kind} from {_app_frames()}")
        msg = f"{kind} refused by the startup probe"
        raise OSError(msg)

    return _call


def _finish(*_args: object) -> NoReturn:
    shown = any(w.isVisible() for w in QApplication.topLevelWidgets())
    report = {"reached_exec": True, "shown_before_exec": shown, "blocking": _blocking}
    sys.__stdout__.write(json.dumps(report) + "\n")  # type: ignore[union-attr]
    sys.__stdout__.flush()  # type: ignore[union-attr]
    os._exit(0)  # the download worker thread never returns


# Imports run unpatched: they are module loading, not startup checks, and are cached here.
runpy.run_path(str(_script), run_name="startup_probe_import")

subprocess.Popen.__init__ = _refuse("subprocess")  # type: ignore[method-assign,assignment]
socket.socket.connect = _refuse("network connect")  # type: ignore[method-assign,assignment]
socket.getaddrinfo = _refuse("DNS lookup")  # type: ignore[assignment]
QMessageBox.warning = lambda *_args, **_kwargs: QMessageBox.StandardButton.Ok  # type: ignore[method-assign,assignment]
# The first-run wizard: a machine with no user .env (CI) would otherwise wait in it.
QDialog.exec = lambda _self: QDialog.DialogCode.Rejected  # type: ignore[method-assign,assignment]
QApplication.exec = _finish  # type: ignore[method-assign,assignment]

runpy.run_path(str(_script), run_name="__main__")
