"""Guards that private or per-developer files never become tracked again."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_GIT = shutil.which("git")

# scripts/ is gitignored wholesale (`scripts/*`) with per-file `!` re-includes, so a new
# script a test or workflow needs is silently left out of `git add .` until it gets its
# own negation -- passing locally, FileNotFoundError on CI's clean checkout.
_WORKFLOW_SCRIPT_RUN = re.compile(r"scripts/([\w.-]+\.(?:py|ps1|sh))")
# Tests load scripts by path (`/ "scripts" / <name>`) or via conftest's import_script.
# Scoped to path-building code, not prose, so docstrings and fake fixture paths don't match.
_TEST_SCRIPT_LOAD = re.compile(r"/ \"scripts\" / \"([\w.-]+)\"|import_script\(\"([\w.-]+)\"\)")
# Local-only on purpose; its test skips when the file is absent.
_LOCAL_ONLY_SCRIPTS = frozenset({"release.ps1"})


def _scripts_needed_on_clean_checkout() -> list[str]:
    names: set[str] = set()
    for workflow in (_REPO_ROOT / ".github" / "workflows").glob("*.yml"):
        names.update(_WORKFLOW_SCRIPT_RUN.findall(workflow.read_text(encoding="utf-8")))
    for test_file in (_REPO_ROOT / "tests").glob("*.py"):
        for groups in _TEST_SCRIPT_LOAD.findall(test_file.read_text(encoding="utf-8")):
            names.update(name for name in groups if name)
    return sorted(names - _LOCAL_ONLY_SCRIPTS)


def _git(*args: str, check: bool) -> subprocess.CompletedProcess[str]:
    assert _GIT is not None, "git must be on PATH to run this test"
    return subprocess.run(  # noqa: S603 -- fixed argv, no shell, trusted git binary
        [_GIT, *args],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=check,
    )


def _tracked(pathspec: str) -> str:
    return _git("ls-files", "--", pathspec, check=True).stdout


def _is_ignored(path: str) -> bool:
    # check=False: returncode 1 means "not ignored", which is an answer, not an error.
    return _git("check-ignore", "-q", "--", path, check=False).returncode == 0


def test_docs_plans_not_tracked() -> None:
    assert _tracked("docs/plans") == "", (
        "docs/plans/ holds local planning notes (some with a Windows profile path) "
        "and was untracked on purpose -- do not re-add it."
    )


def test_top_level_plans_dir_ignored_and_not_tracked() -> None:
    assert _is_ignored("plans/example.md"), (
        "plans/ must stay gitignored -- scripts/release.ps1 runs `git add .`."
    )
    assert _tracked("plans") == ""


def test_vscode_settings_ignored_and_not_tracked() -> None:
    assert _is_ignored(".vscode/settings.json"), (
        ".vscode/settings.json carries personal prefs and AI-agent auto-approve "
        "rules that every cloner would inherit."
    )
    assert _tracked(".vscode/settings.json") == ""


def test_script_reference_scan_finds_known_scripts() -> None:
    # Guards the scan below against going vacuous if a regex stops matching.
    needed = _scripts_needed_on_clean_checkout()
    assert {"ffmpeg_pin.py", "setup_pot_provider.py", "make_social_preview.py"} <= set(needed)


@pytest.mark.parametrize("name", _scripts_needed_on_clean_checkout())
def test_scripts_used_by_ci_are_not_gitignored(name: str) -> None:
    path = f"scripts/{name}"
    assert (_REPO_ROOT / path).is_file(), f"{path} is referenced but missing"
    assert not _is_ignored(path), (
        f"{path} is loaded by a test or workflow but matched by .gitignore's scripts/* -- "
        f"add `!{path}` there or CI's clean checkout won't have it."
    )


@pytest.mark.parametrize("path", ["docs/screenshot.png", "docs/social-preview.png"])
def test_readme_images_still_tracked(path: str) -> None:
    assert _tracked(path) != "", f"{path} must stay re-included past the docs/* rule"


@pytest.mark.parametrize(
    "path",
    [
        "resources/cookies.txt",
        "resources/archive.txt",
        "resources/failed_downloads.json",
        "resources/pending_queue.json",
        "resources/sponsorblock_holds.json",
        ".env",
    ],
)
def test_cookies_and_user_state_ignored(path: str) -> None:
    # Check tracking first: check-ignore reports a tracked file as not ignored.
    assert _tracked(path) == "", f"{path} is per-user state and must not be committed"
    assert _is_ignored(path), f"{path} is per-user state and must stay gitignored"


def test_dependabot_watches_uv_lockfile() -> None:
    config = (_REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert 'package-ecosystem: "uv"' in config


def test_dependabot_excludes_bgutil_from_python_group() -> None:
    # Without the exclusion, bgutil's bump rides in the grouped PR and turns the whole
    # group red (tests/test_pot_provider_pin.py), blocking unrelated dependency updates.
    config = (_REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    uncommented = "\n".join(
        line for line in config.splitlines() if not line.lstrip().startswith("#")
    )
    assert 'exclude-patterns: ["bgutil-ytdlp-pot-provider"]' in uncommented
