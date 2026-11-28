"""Tests for scripts/windows_app_checks.py: the frozen-app state-path verdict."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import types

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "windows_app_checks.py"


def _load() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("windows_app_checks", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _report(dist: Path, **overrides: Any) -> dict[str, Any]:
    report: dict[str, Any] = {
        "ok": True,
        "frozen": True,
        "platform": "win32",
        "cwd": str(dist),
        "error_log_path": "error_log.txt",
        "history_log_path": "history_log.txt",
        "resources_dir": "resources",
        "archive_path": "resources/archive.txt",
    }
    report.update(overrides)
    return report


def test_state_paths_resolve_against_cwd(tmp_path: Path) -> None:
    mod = _load()
    assert mod.windows_self_test_problems(_report(tmp_path), dist_dir=tmp_path) == []


def test_state_path_outside_dist_flagged(tmp_path: Path) -> None:
    mod = _load()
    elsewhere = str((tmp_path.parent / "elsewhere" / "error_log.txt").resolve())
    problems = mod.windows_self_test_problems(
        _report(tmp_path, error_log_path=elsewhere),
        dist_dir=tmp_path,
    )
    assert len(problems) == 1
    assert "error_log_path" in problems[0]
