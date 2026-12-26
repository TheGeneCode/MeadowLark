"""
Invariant: startup never blocks the GUI thread on slow work, before or after the first show.

Before ``window.show()``, a network or subprocess call delays the window, by its whole
timeout on a bad day. Such checks go in ``src/window_startup_checks.py``, which runs them on
worker threads once the event loop is up.

Between ``window.show()`` and ``app.exec()`` nothing may run at all:

Explorer builds the taskbar button when the window is first shown and asks it for its
icon with ``WM_GETICON``. Only a message-pumping GUI thread can answer; if the
``__main__`` block runs synchronous work (a ``deno.exe`` spawn, a PATH scan, a network
probe) after ``window.show()`` and before ``app.exec()``, Explorer times out after
roughly a second, falls back to the generic class icon, and never asks again -- the
taskbar shows a blank app icon until the window is dragged to another monitor.

The only thing allowed in that gap is the first-run wizard: its modal ``exec()`` pumps
messages, so it cannot starve Explorer's query.
"""

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

_MAIN_SCRIPT = Path(__file__).parent.parent / "meadowlark.pyw"
_PROBE = Path(__file__).parent / "_startup_probe.py"


def _main_block() -> list[ast.stmt]:
    tree = ast.parse(_MAIN_SCRIPT.read_text(encoding="utf-8"))
    for node in tree.body:
        if (
            isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "__name__"
        ):
            return node.body
    msg = "meadowlark.pyw has no `if __name__ == '__main__':` block"
    raise AssertionError(msg)


def _is_method_call(stmt: ast.stmt, obj: str, method: str) -> bool:
    if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)):
        return False
    func = stmt.value.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == method
        and isinstance(func.value, ast.Name)
        and func.value.id == obj
    )


def _is_first_run_gate(stmt: ast.stmt) -> bool:
    return (
        isinstance(stmt, ast.If)
        and isinstance(stmt.test, ast.Call)
        and isinstance(stmt.test.func, ast.Name)
        and stmt.test.func.id == "needs_first_run"
    )


def test_nothing_blocks_the_gui_thread_between_main_window_show_and_event_loop() -> None:
    body = _main_block()
    shows = [i for i, s in enumerate(body) if _is_method_call(s, "window", "show")]
    execs = [i for i, s in enumerate(body) if _is_method_call(s, "app", "exec")]
    assert len(shows) == 1, "expected exactly one top-level window.show() in __main__"
    assert len(execs) == 1, "expected exactly one top-level app.exec() in __main__"
    assert shows[0] < execs[0], "window.show() must precede app.exec()"

    gap = body[shows[0] + 1 : execs[0]]
    offenders = [ast.unparse(s).splitlines()[0] for s in gap if not _is_first_run_gate(s)]
    assert offenders == [], (
        "Synchronous work between window.show() and app.exec() starves Explorer's "
        f"taskbar-icon query. Do not move it before window.show(), which delays the window: "
        f"run it on a worker from StartupChecksMixin: {offenders}"
    )


def test_no_network_or_subprocess_on_the_gui_thread_before_the_event_loop(
    tmp_path: Path,
) -> None:
    """Run the real startup in a child process; see tests/_startup_probe.py."""
    env = os.environ | {
        "QT_QPA_PLATFORM": "offscreen",
        "VID_DL_RESOURCES_DIR": str(tmp_path / "resources"),
        # Missing on purpose: an existing one is opened in the file manager.
        "VID_DL_VIDEO_STORAGE_DIR": str(tmp_path / "absent"),
        "VID_DL_APP_UPDATE_AUTO_CHECK": "false",
    }
    proc = subprocess.run(  # noqa: S603 -- fixed argv, this interpreter
        [sys.executable, str(_PROBE), str(_MAIN_SCRIPT)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout.splitlines()[-1])
    assert report["shown_before_exec"], "the main window was not shown before app.exec()"
    assert report["blocking"] == [], (
        "Slow work on the GUI thread delays the main window; run it on a worker from "
        "StartupChecksMixin"
    )


def _is_sys_exit(stmt: ast.stmt) -> bool:
    return _is_method_call(stmt, "sys", "exit") or (
        isinstance(stmt, ast.Raise)
        and isinstance(stmt.exc, (ast.Name, ast.Call))
        and "SystemExit" in ast.unparse(stmt.exc)
    )


def test_first_run_restart_exits_the_original_instance() -> None:
    """
    The wizard-accepted branch spawns a restart and must then really exit.

    ``app.quit()`` before ``app.exec()`` is ignored by Qt, so falling through to
    ``app.exec()`` leaves two instances on the same queue and ``.env`` (backlog #27).
    """
    gates = [s for s in _main_block() if _is_first_run_gate(s)]
    assert len(gates) == 1, "expected exactly one top-level `if needs_first_run():` in __main__"
    accepted = [
        s for s in ast.walk(gates[0]) if isinstance(s, ast.If) and "Accepted" in ast.unparse(s.test)
    ]
    assert len(accepted) == 1, "expected one wizard-Accepted branch inside the first-run gate"
    branch = accepted[0].body
    spawns = [i for i, s in enumerate(branch) if _is_method_call(s, "QProcess", "startDetached")]
    assert spawns, "wizard-Accepted branch no longer spawns the restart"
    assert _is_sys_exit(branch[-1]), (
        "wizard-Accepted branch must end in sys.exit(): app.quit() before app.exec() "
        f"is a no-op, so the original instance keeps running. Last stmt: {ast.unparse(branch[-1])}"
    )
    tail = [ast.unparse(s) for s in branch[spawns[-1] + 1 : -1]]
    assert all("quit" not in t for t in tail), f"dead app.quit() after restart spawn: {tail}"


def _mentions(stmt: ast.stmt, name: str) -> bool:
    return any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(stmt))


def test_self_test_runs_after_logging_before_qapplication() -> None:
    body = _main_block()
    logging_idx = next(
        i
        for i, s in enumerate(body)
        if isinstance(s, ast.Expr) and _mentions(s, "init_app_logging")
    )
    self_test_idx = next(i for i, s in enumerate(body) if _mentions(s, "self_test_output_path"))
    qapp_idx = next(i for i, s in enumerate(body) if _mentions(s, "QApplication"))
    assert logging_idx < self_test_idx < qapp_idx
