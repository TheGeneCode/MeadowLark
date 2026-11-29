"""Tests for the pure verdict functions in scripts/macos_app_checks.py."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    import types

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "macos_app_checks.py"
_STATE = Path("/Users/runner/Library/Application Support/MeadowLark")
_FRAMEWORKS = "/A.app/Contents/Frameworks"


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
        "meipass": _FRAMEWORKS,
        "ffmpeg": f"{_FRAMEWORKS}/ffmpeg",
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


def test_split_tree_problems_empty_when_tree_is_whole() -> None:
    assert _load().split_tree_problems([]) == []


def test_split_tree_problems_names_count_first_link_and_fix() -> None:
    first = Path("/A.app/Contents/Frameworks/bgutil-server/node_modules/jsdom")
    problems = _load().split_tree_problems([first, Path("/b")])
    assert len(problems) == 1
    assert problems[0].startswith("2 links leave the resolved bgutil-server")
    assert str(first) in problems[0]
    assert "keep_tree_as_data" in problems[0]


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
    problems = _load().self_test_problems(
        _good_report(), state_root=_STATE, require_bundled_ffmpeg=True
    )
    assert problems == []


def test_self_test_report_flags_cwd_relative_state() -> None:
    report = _good_report() | {"error_log_path": "/error_log.txt"}
    problems = _load().self_test_problems(report, state_root=_STATE, require_bundled_ffmpeg=True)
    assert len(problems) == 1
    assert "error_log_path" in problems[0]


def test_self_test_requires_bundled_ffmpeg() -> None:
    mod = _load()
    for ffmpeg in ("/opt/homebrew/bin/ffmpeg", None):
        report = _good_report() | {"ffmpeg": ffmpeg}
        assert mod.self_test_problems(report, state_root=_STATE, require_bundled_ffmpeg=True)
        assert mod.self_test_problems(report, state_root=_STATE, require_bundled_ffmpeg=False) == []


def test_tool_version_problems() -> None:
    mod = _load()
    assert mod.tool_version_problems("ffmpeg", 0, "ffmpeg version 9.1 Copyright (c)") == []
    assert mod.tool_version_problems("ffprobe", 1, "")
    (problem,) = mod.tool_version_problems("ffmpeg", 0, "dyld: Library not loaded\nmore")
    assert "dyld: Library not loaded" in problem


def test_licenses_problems() -> None:
    mod = _load()
    assert "no " in mod.licenses_problems(None)[0]
    assert "no FFmpeg row" in mod.licenses_problems("python\tx\t1\tMIT\tu\n")[0]
    row = "binary\tffmpeg\t9.1\tGPL-3.0-or-later\thttps://example.test\n"
    assert mod.licenses_problems(row) == []


def test_self_test_report_not_ok_explains_why() -> None:
    report = _good_report() | {
        "ok": False,
        "pot_provider": {"summary": "Deno runtime (>= 2.4.3)"},
    }
    problems = _load().self_test_problems(report, state_root=_STATE, require_bundled_ffmpeg=True)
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
    problems = _load().self_test_problems(report, state_root=_STATE, require_bundled_ffmpeg=True)
    assert len(problems) == 1
    assert key in problems[0]


def test_self_test_report_missing_keys_flagged_not_raised() -> None:
    problems = _load().self_test_problems({}, state_root=_STATE, require_bundled_ffmpeg=True)
    joined = "\n".join(problems)
    for key in ("ok", "frozen", "platform", "cwd", "error_log_path", "archive_path", "ffmpeg"):
        assert key in joined


@pytest.mark.parametrize("nested", [None, "boom", ["x"]])
def test_self_test_report_not_ok_tolerates_non_dict_nested(nested: object) -> None:
    report = _good_report() | {"ok": False, "pot_provider": nested, "deno_warm": nested}
    problems = _load().self_test_problems(report, state_root=_STATE, require_bundled_ffmpeg=True)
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
    import subprocess

    from src import self_test

    seen: dict[str, object] = {}

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen["cmd"] = cmd
        seen["cwd"] = kwargs.get("cwd")
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(self_test.subprocess, "run", fake_run)
    monkeypatch.chdir(tmp_path)
    cwd = Path("/")
    report, problems = self_test.launch_self_test(
        Path("smoke/MeadowLark.app/Contents/MacOS/MeadowLark"),
        Path("smoke_artifacts/self-test.json"),
        cwd=cwd,
        env=None,
        timeout_s=1.0,
    )
    cmd = seen["cmd"]
    assert isinstance(cmd, list)
    assert seen["cwd"] == cwd
    exe = Path(str(cmd[0]))
    assert exe.is_absolute()
    assert exe == (tmp_path / "smoke" / "MeadowLark.app" / "Contents" / "MacOS" / "MeadowLark")
    assert Path(str(cmd[-1])) == tmp_path / "smoke_artifacts" / "self-test.json"
    assert report is None
    assert problems[0] == "self-test exited 1"


def test_bundle_ignores_host_plugin_verdict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The host's ``plugin_installed=True`` must not hide a plugin file missing from the bundle."""
    import argparse

    from src.pot_provider import PotProviderStatus

    mod = _load()
    app = tmp_path / "MeadowLark.app"
    (app / "Contents" / "Frameworks" / "yt_dlp_plugins" / "extractor").mkdir(parents=True)
    monkeypatch.setattr(mod, "_check_signature_and_arch", lambda _app, _problems: None)
    monkeypatch.setattr(mod, "_check_native_modules", lambda _home, _problems: None)
    monkeypatch.setattr(mod, "_check_deno", lambda _app, _problems: None)
    monkeypatch.setattr(mod, "_check_bundled_tools", lambda _app, _problems: None)
    monkeypatch.setattr(mod, "_check_licenses", lambda _app, _problems: None)
    monkeypatch.setattr(mod, "find_server_home", lambda _app: app / "Contents" / "Frameworks")
    monkeypatch.setattr(
        mod,
        "check_pot_provider",
        lambda **_kw: PotProviderStatus(
            plugin_installed=True,
            deno_ok=True,
            script_found=True,
            node_modules_found=True,
        ),
    )
    assert mod.cmd_bundle(argparse.Namespace(app=app)) == 1
    errors = [line for line in capsys.readouterr().out.splitlines() if line.startswith("::error::")]
    assert len(errors) == 1
    assert "yt_dlp_plugins/extractor/getpot_bgutil_script.py" in errors[0]


def test_bundle_judges_file_fields_not_plugin_installed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Plugin file present, host import fails: pass; a missing file field: named failure."""
    import argparse

    from src.pot_provider import PotProviderStatus

    mod = _load()
    app = tmp_path / "MeadowLark.app"
    plugin_dir = app / "Contents" / "Resources" / "yt_dlp_plugins" / "extractor"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "getpot_bgutil_script.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(mod, "_check_signature_and_arch", lambda _app, _problems: None)
    monkeypatch.setattr(mod, "_check_native_modules", lambda _home, _problems: None)
    monkeypatch.setattr(mod, "_check_deno", lambda _app, _problems: None)
    monkeypatch.setattr(mod, "_check_bundled_tools", lambda _app, _problems: None)
    monkeypatch.setattr(mod, "_check_licenses", lambda _app, _problems: None)
    monkeypatch.setattr(mod, "find_server_home", lambda _app: app / "Contents" / "Frameworks")
    for node_modules_found, code in ((True, 0), (False, 1)):
        monkeypatch.setattr(
            mod,
            "check_pot_provider",
            lambda nm=node_modules_found, **_kw: PotProviderStatus(
                plugin_installed=False,
                deno_ok=True,
                script_found=True,
                node_modules_found=nm,
            ),
        )
        assert mod.cmd_bundle(argparse.Namespace(app=app)) == code
    errors = [line for line in capsys.readouterr().out.splitlines() if line.startswith("::error::")]
    expected = (
        "::error::PO-token provider files incomplete: "
        "deno_ok=True, script_found=True, node_modules_found=False"
    )
    assert errors == [expected]


def _tools_app(tmp_path: Path, mod: types.ModuleType, names: tuple[str, ...]) -> Path:
    frameworks = tmp_path / mod.FRAMEWORKS
    frameworks.mkdir(parents=True)
    for name in names:
        (frameworks / name).write_bytes(b"")
    return tmp_path


def test_check_bundled_tools_reports_each_missing_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _load()
    monkeypatch.setattr(mod, "arch_problems", lambda *_a, **_k: [])
    monkeypatch.setattr(
        mod.subprocess,
        "run",
        lambda cmd, **_k: subprocess.CompletedProcess(cmd, 0, "ffmpeg version 9.1", ""),
    )
    problems: list[str] = []
    mod._check_bundled_tools(_tools_app(tmp_path, mod, ("ffmpeg",)), problems)
    assert len(problems) == 1
    assert "bundled ffprobe missing" in problems[0]


def test_check_bundled_tools_records_spawn_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _load()
    app = _tools_app(tmp_path, mod, ("ffmpeg", "ffprobe"))

    def boom(*_args: object, **_kwargs: object) -> None:
        msg = "Exec format error"
        raise OSError(msg)

    monkeypatch.setattr(mod, "arch_problems", lambda *_a, **_k: [])
    monkeypatch.setattr(mod.subprocess, "run", boom)
    problems: list[str] = []
    mod._check_bundled_tools(app, problems)
    assert len(problems) == 2
    assert all("could not run" in p and "Exec format error" in p for p in problems)


def test_check_bundled_tools_judges_version_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _load()
    app = _tools_app(tmp_path, mod, ("ffmpeg", "ffprobe"))

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        good = Path(cmd[0]).name == "ffmpeg"
        out = "ffmpeg version 9.1\n" if good else "garbage\n"
        return subprocess.CompletedProcess(cmd, 0, out, "")

    monkeypatch.setattr(mod, "arch_problems", lambda *_a, **_k: [])
    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    problems: list[str] = []
    mod._check_bundled_tools(app, problems)
    (problem,) = problems
    assert "ffprobe" in problem
