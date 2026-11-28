"""Tests for src.self_test: argv parsing, report assembly, exit codes."""

import json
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
