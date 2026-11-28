"""Tests for scripts/release_version.py (tag/pyproject resolution shared by both release jobs)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    import types

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "release_version.py"


def _load() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("release_version", _SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_tag_push_matching_version() -> None:
    assert _load().resolve_release_version("push", "v1.2.3", "1.2.3") == "1.2.3"


def test_tag_push_mismatch_raises() -> None:
    mod = _load()
    with pytest.raises(mod.ReleaseVersionError) as info:
        mod.resolve_release_version("push", "v1.2.4", "1.2.3")
    message = str(info.value)
    assert "v1.2.4" in message
    assert "1.2.3" in message
    assert "scripts/release.ps1" in message


@pytest.mark.parametrize("tag", ["1.2.3", "v1.2", "v1.2.3-rc1", "main"])
def test_tag_push_bad_tag_raises(tag: str) -> None:
    mod = _load()
    with pytest.raises(mod.ReleaseVersionError, match=r"is not vX\.Y\.Z"):
        mod.resolve_release_version("push", tag, "1.2.3")


def test_dispatch_builds_declared_version() -> None:
    assert _load().resolve_release_version("workflow_dispatch", "main", "1.2.3") == "1.2.3"


def test_export_writes_env_and_output(tmp_path: Path) -> None:
    env_file = tmp_path / "env"
    out_file = tmp_path / "out"
    env_file.write_text("A=1\n", encoding="utf-8")
    out_file.write_text("b=2\n", encoding="utf-8")
    _load().export_version(
        "1.2.3",
        {"GITHUB_ENV": str(env_file), "GITHUB_OUTPUT": str(out_file)},
    )
    assert env_file.read_text(encoding="utf-8") == "A=1\nVERSION=1.2.3\n"
    assert out_file.read_text(encoding="utf-8") == "b=2\nversion=1.2.3\n"


def test_export_without_github_files_is_noop() -> None:
    _load().export_version("1.2.3", {})


def test_declared_version_reads_project_table(tmp_path: Path) -> None:
    # Not compared against importlib.metadata: uv syncs this project as a virtual root, so
    # CI's test env has no meadowlark dist metadata (only release.yml's `uv pip install -e .`
    # creates it, from this same [project].version). A local stray meadowlark.egg-info masks that.
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        '[tool.decoy]\nversion = "0.0.0"\n\n[project]\nname = "x"\nversion = "9.8.7"\n',
        encoding="utf-8",
    )
    assert _load().declared_version(pyproject) == "9.8.7"


def test_repo_declared_version_is_taggable() -> None:
    mod = _load()
    declared = mod.declared_version()
    assert mod.resolve_release_version("push", f"v{declared}", declared) == declared


def test_main_exit_codes(capsys: pytest.CaptureFixture[str]) -> None:
    mod = _load()
    assert mod.main(["--event", "push", "--tag", "v0.0.0"]) == 1
    assert "error:" in capsys.readouterr().err
    assert mod.main(["--event", "workflow_dispatch", "--tag", "main"]) == 0
    assert capsys.readouterr().out.startswith("version=")


def test_export_skips_blank_env_values_and_writes_the_other(tmp_path: Path) -> None:
    out_file = tmp_path / "out"
    _load().export_version("1.2.3", {"GITHUB_ENV": "", "GITHUB_OUTPUT": str(out_file)})
    assert out_file.read_text(encoding="utf-8") == "version=1.2.3\n"
    assert not (tmp_path / "VERSION=1.2.3").exists()
