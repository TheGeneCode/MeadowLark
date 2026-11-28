"""Tests for the pure verdict functions in scripts/macos_app_checks.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    import types

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "macos_app_checks.py"
_STATE = Path("/Users/runner/Library/Application Support/MeadowLark")


def _load() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("macos_app_checks", _SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _good_report() -> dict[str, object]:
    return {
        "ok": True,
        "frozen": True,
        "platform": "darwin",
        "cwd": "/",
        "error_log_path": str(_STATE / "error_log.txt"),
        "history_log_path": str(_STATE / "history_log.txt"),
        "resources_dir": str(_STATE / "resources"),
        "archive_path": str(_STATE / "resources" / "archive.txt"),
        "ffmpeg": "/opt/homebrew/bin/ffmpeg",
    }


def test_native_modules_ok() -> None:
    files = [
        Path("a/swc.darwin-arm64.node"),
        Path("canvas/build/Release/canvas.node"),
        Path("x/libcairo.2.dylib"),
    ]
    assert _load().native_module_problems(files) == []


def test_native_modules_flag_win32() -> None:
    bad = Path("@swc/core-win32-x64-msvc/swc.win32-x64-msvc.node")
    problems = _load().native_module_problems([Path("a/swc.darwin-arm64.node"), bad])
    assert len(problems) == 1
    assert "win32-x64-msvc" in problems[0]


def test_native_modules_require_darwin_arm64_name() -> None:
    problems = _load().native_module_problems([Path("canvas.node")])
    assert any("darwin-arm64" in p for p in problems)


def test_native_modules_empty() -> None:
    problems = _load().native_module_problems([])
    assert any("no *.node" in p for p in problems)


def test_arch_problems() -> None:
    odd = Path("odd.node")
    problems = _load().arch_problems(
        [Path("a.node"), odd],
        lambda p: "x86_64" if p == odd else "arm64",
    )
    assert len(problems) == 1
    assert "odd.node" in problems[0]


def test_find_server_home_prefers_frameworks_then_resources(tmp_path: Path) -> None:
    mod = _load()
    app = tmp_path / "MeadowLark.app"
    resources = app / "Contents" / "Resources" / "bgutil-server"
    resources.mkdir(parents=True)
    assert mod.find_server_home(app) == resources
    frameworks = app / "Contents" / "Frameworks" / "bgutil-server"
    frameworks.mkdir(parents=True)
    assert mod.find_server_home(app) == frameworks
    resources.rmdir()
    frameworks.rmdir()
    assert mod.find_server_home(app) is None


def test_codesign_cmd_is_deep_strict() -> None:
    cmd = _load().codesign_verify_cmd(Path("A.app"))
    assert {"--verify", "--deep", "--strict"} <= set(cmd)
    assert cmd[-1] == "A.app"


def test_self_test_env_is_launchd_minimal() -> None:
    assert _load().self_test_env("/Users/r") == {
        "HOME": "/Users/r",
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
    }


def test_self_test_report_ok() -> None:
    problems = _load().self_test_problems(_good_report(), state_root=_STATE, require_ffmpeg=True)
    assert problems == []


def test_self_test_report_flags_cwd_relative_state() -> None:
    report = _good_report() | {"error_log_path": "/error_log.txt"}
    problems = _load().self_test_problems(report, state_root=_STATE, require_ffmpeg=True)
    assert len(problems) == 1
    assert "error_log_path" in problems[0]


def test_self_test_report_flags_non_homebrew_ffmpeg() -> None:
    mod = _load()
    for ffmpeg in ("/usr/bin/ffmpeg", None):
        report = _good_report() | {"ffmpeg": ffmpeg}
        assert mod.self_test_problems(report, state_root=_STATE, require_ffmpeg=True)
        assert mod.self_test_problems(report, state_root=_STATE, require_ffmpeg=False) == []


def test_self_test_report_not_ok_explains_why() -> None:
    report = _good_report() | {
        "ok": False,
        "pot_provider": {"summary": "Deno runtime (>= 2.4.3)"},
    }
    problems = _load().self_test_problems(report, state_root=_STATE, require_ffmpeg=True)
    assert any("Deno runtime (>= 2.4.3)" in p for p in problems)


@pytest.mark.parametrize(
    ("override", "key"),
    [
        ({"frozen": False}, "frozen"),
        ({"platform": "win32"}, "platform"),
        ({"cwd": "/Users/runner"}, "cwd"),
        ({"archive_path": None}, "archive_path"),
    ],
)
def test_self_test_report_flags_each_bad_field(override: dict[str, object], key: str) -> None:
    report = _good_report() | override
    problems = _load().self_test_problems(report, state_root=_STATE, require_ffmpeg=True)
    assert len(problems) == 1
    assert key in problems[0]


def test_self_test_report_missing_keys_flagged_not_raised() -> None:
    problems = _load().self_test_problems({}, state_root=_STATE, require_ffmpeg=True)
    joined = "\n".join(problems)
    for key in ("ok", "frozen", "platform", "cwd", "error_log_path", "archive_path", "ffmpeg"):
        assert key in joined


@pytest.mark.parametrize("nested", [None, "boom", ["x"]])
def test_self_test_report_not_ok_tolerates_non_dict_nested(nested: object) -> None:
    report = _good_report() | {"ok": False, "pot_provider": nested, "deno_warm": nested}
    problems = _load().self_test_problems(report, state_root=_STATE, require_ffmpeg=True)
    assert len(problems) == 1
    assert "self-test ok is not true" in problems[0]


@pytest.mark.parametrize("path", ["node_modules/Win32-x64/libfoo.dylib", "win32/bar.dylib"])
def test_native_modules_flag_win32_in_dir_name_of_dylib(path: str) -> None:
    problems = _load().native_module_problems([Path("a/swc.darwin-arm64.node"), Path(path)])
    assert len(problems) == 1
    assert "Windows native module" in problems[0]


@pytest.mark.parametrize(
    ("archs", "flagged"),
    [
        ("arm64 x86_64", False),
        ("x86_64 arm64\n", False),
        ("x86_64", True),
        ("lipo: can't open input file", True),
    ],
)
def test_arch_problems_universal_pass_and_lipo_error_flagged(*, archs: str, flagged: bool) -> None:
    problems = _load().arch_problems([Path("a.node")], lambda _p: archs)
    assert bool(problems) is flagged


def test_self_test_launches_executable_by_absolute_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With ``cwd="/"``, POSIX resolves a relative argv[0] against ``/``, not the caller's CWD."""
    import argparse
    import subprocess

    mod = _load()
    seen: dict[str, object] = {}

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen["cmd"] = cmd
        seen["cwd"] = kwargs.get("cwd")
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    monkeypatch.setattr(mod, "copy_app_logs", lambda _dest: None)
    monkeypatch.chdir(tmp_path)
    args = argparse.Namespace(
        app=Path("smoke/MeadowLark.app"),
        out=Path("smoke_artifacts/self-test.json"),
        require_ffmpeg=False,
    )
    mod.cmd_self_test(args)
    cmd = seen["cmd"]
    assert isinstance(cmd, list)
    assert seen["cwd"] == "/"
    exe = Path(str(cmd[0]))
    assert exe.is_absolute()
    assert exe == (tmp_path / "smoke" / "MeadowLark.app" / "Contents" / "MacOS" / "MeadowLark")
