"""Tests for src.self_test: argv parsing, report assembly, exit codes."""

import json
import subprocess
from pathlib import Path

import pytest

from src import config, self_test
from src.pot_provider import DenoWarmResult, PotProviderStatus


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["app", "--self-test", "o.json"], Path("o.json")),
        (["app", "--self-test=o.json"], Path("o.json")),
        (["app"], None),
    ],
)
def test_output_path_parsing(argv: list[str], expected: Path | None) -> None:
    assert self_test.self_test_output_path(argv) == expected


@pytest.mark.parametrize("argv", [["app", "--self-test"], ["app", "--self-test="]])
def test_output_path_missing_value_exits_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        self_test.self_test_output_path(argv)
    assert exc.value.code == 2


def _patch_parts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    warm_ok: bool = True,
    resources: Path | None = None,
) -> None:
    monkeypatch.setattr(
        self_test,
        "check_pot_provider",
        lambda: PotProviderStatus(
            plugin_installed=True,
            deno_ok=True,
            script_found=True,
            node_modules_found=True,
        ),
    )
    monkeypatch.setattr(self_test, "warm_deno_cache", lambda: DenoWarmResult(warm_ok, 1.0, ""))
    monkeypatch.setattr(self_test, "bgutil_deno_registered", lambda: True)
    monkeypatch.setattr(config, "RESOURCES_DIR", resources or tmp_path / "res")


def test_report_ok_when_all_parts_ok(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _patch_parts(monkeypatch, tmp_path)
    report = self_test.collect_self_test_report()
    assert report["ok"] is True
    assert report["state_writable"] is True
    json.dumps(report)
    assert not (tmp_path / "res" / ".self-test-probe").exists()


def test_report_not_ok_when_warm_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _patch_parts(monkeypatch, tmp_path, warm_ok=False)
    assert self_test.collect_self_test_report()["ok"] is False


@pytest.mark.parametrize("failing", ["registered", "pot_status"])
def test_report_not_ok_when_single_part_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failing: str
) -> None:
    _patch_parts(monkeypatch, tmp_path)
    if failing == "registered":
        monkeypatch.setattr(self_test, "bgutil_deno_registered", lambda: False)
    else:
        monkeypatch.setattr(
            self_test,
            "check_pot_provider",
            lambda: PotProviderStatus(
                plugin_installed=False,
                deno_ok=True,
                script_found=True,
                node_modules_found=True,
            ),
        )
    assert self_test.collect_self_test_report()["ok"] is False


def test_report_not_ok_when_state_unwritable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    _patch_parts(monkeypatch, tmp_path, resources=blocker / "res")
    report = self_test.collect_self_test_report()
    assert report["state_writable"] is False
    assert report["state_error"]
    assert report["ok"] is False


def test_run_self_test_writes_json_and_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    out = tmp_path / "sub" / "r.json"
    for ok, code in ((False, 1), (True, 0)):
        monkeypatch.setattr(self_test, "collect_self_test_report", lambda ok=ok: {"ok": ok})
        assert self_test.run_self_test(out) == code
        assert json.loads(out.read_text(encoding="utf-8")) == {"ok": ok}


def test_bgutil_deno_registered_in_dev_venv() -> None:
    assert self_test.bgutil_deno_registered() is True


def _good_report(platform: str = "win32") -> dict[str, object]:
    return {"ok": True, "frozen": True, "platform": platform}


def test_report_problems_ok_report_is_clean() -> None:
    assert self_test.report_problems(_good_report(), platform="win32") == []


def test_report_problems_flags_platform_and_not_ok() -> None:
    report = _good_report("darwin") | {
        "ok": False,
        "deno_warm": {"detail": "deno timed out"},
        "pot_provider": {"summary": "bgutil server node_modules"},
    }
    problems = self_test.report_problems(report, platform="win32")
    assert len(problems) == 2
    assert problems[0].startswith("self-test ok is not true: ")
    assert "deno_warm.detail='deno timed out'" in problems[0]
    assert "pot_provider.summary='bgutil server node_modules'" in problems[0]
    assert problems[1] == "platform is 'darwin', expected 'win32'"


def test_report_problems_flags_not_frozen() -> None:
    problems = self_test.report_problems(_good_report() | {"frozen": None}, platform="win32")
    assert problems == ["frozen is None, expected True"]


def test_launch_self_test_timeout_returns_no_report(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd, float(str(kwargs["timeout"])))

    monkeypatch.setattr(self_test.subprocess, "run", fake_run)
    result = self_test.launch_self_test(
        tmp_path / "app.exe",
        tmp_path / "out" / "r.json",
        cwd=tmp_path,
        env=None,
        timeout_s=420.0,
    )
    assert result == (None, ["self-test timed out after 420s"])


@pytest.mark.parametrize(
    ("written", "returncode", "expected_report", "expected_problems"),
    [
        (None, 1, None, ["self-test exited 1", "self-test wrote no JSON at {out}"]),
        ('{"ok": true}', 0, {"ok": True}, []),
        ('{"ok": true}', 1, {"ok": True}, ["self-test exited 1"]),
        ("[1]", 0, None, ["self-test JSON at {out} is not an object"]),
    ],
)
def test_launch_self_test_loads_report(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    written: str | None,
    returncode: int,
    expected_report: dict[str, object] | None,
    expected_problems: list[str],
) -> None:
    out = tmp_path / "out" / "r.json"

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if written is not None:
            out.write_text(written, encoding="utf-8")
        return subprocess.CompletedProcess(cmd, returncode, "", "")

    monkeypatch.setattr(self_test.subprocess, "run", fake_run)
    report, problems = self_test.launch_self_test(
        tmp_path / "app.exe", out, cwd=tmp_path, env=None, timeout_s=1.0
    )
    assert report == expected_report
    assert problems == [p.format(out=out) for p in expected_problems]


def test_launch_self_test_invalid_json_is_a_problem(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    out = tmp_path / "r.json"

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        out.write_text('{"ok": tr', encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(self_test.subprocess, "run", fake_run)
    report, problems = self_test.launch_self_test(
        tmp_path / "app.exe", out, cwd=tmp_path, env=None, timeout_s=1.0
    )
    assert report is None
    assert len(problems) == 1
    assert problems[0].startswith(f"self-test wrote invalid JSON at {out}")


def test_print_problems_annotates_and_returns_exit_code(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert self_test.print_problems([]) == 0
    assert capsys.readouterr().out == ""
    assert self_test.print_problems(["a", "b"]) == 1
    assert capsys.readouterr().out == "::error::a\n::error::b\n"
