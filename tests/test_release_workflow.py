"""
Guards the release pipeline's supply-chain properties.

.github/workflows/release.yml builds and publishes the installer users run, and
meadowlark.spec decides what goes inside it. Each property asserted here (SHA-pinned
actions, a locked dependency set, a hash-checked FFmpeg, a green-CI gate, no workflow
expressions inside `run:` scripts, a published checksum and provenance attestation,
an icons-only resource bundle) is easy to undo with an innocent-looking edit, and
nothing else would notice. The checks are text-based on purpose: PyYAML is not in
uv.lock, and the properties are all visible as plain lines.
"""

import ast
import importlib.util
import re
from pathlib import Path
from typing import Any

import pytest

from src.release_assets import MACOS_APP_ZIP, PLATFORM_ASSETS, WINDOWS_INSTALLER
from tests._workflows import job, load_workflow, run_text, steps, triggers

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SETUP_ISS = _REPO_ROOT / "installer" / "setup.iss"

_WORKFLOWS = _REPO_ROOT / ".github" / "workflows"
_RELEASE = _WORKFLOWS / "release.yml"
_CI = _WORKFLOWS / "ci.yml"
_BUMP = _WORKFLOWS / "ffmpeg-bump.yml"
_PIN_FILE = _REPO_ROOT / ".github" / "ffmpeg-pin.yml"
_SPEC = _REPO_ROOT / "meadowlark.spec"

_USES = re.compile(r"^\s*(?:-\s+)?uses:\s*([^\s#]+)", re.MULTILINE)
_SHA_PIN = re.compile(r"@[0-9a-f]{40}$")
_RUN = re.compile(r"^(\s*)(?:-\s+)?run:\s*(.*)$")
_FFMPEG_SHA256 = re.compile(r"^\s*FFMPEG_SHA256:\s*([0-9a-f]{64})\s*$", re.MULTILINE)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _run_script_lines(text: str) -> list[str]:
    """Return every line belonging to a `run:` value (inline or block scalar)."""
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        m = _RUN.match(lines[i])
        if m is None:
            i += 1
            continue
        key_indent, value = len(m.group(1)), m.group(2).strip()
        if value and value[0] not in "|>":
            out.append(value)
            i += 1
            continue
        i += 1
        while i < len(lines) and (not lines[i].strip() or _indent(lines[i]) > key_indent):
            out.append(lines[i])
            i += 1
    return out


def _spec_resource_sources() -> list[str]:
    """First element of every `("resources...", "<dest>")` pair in meadowlark.spec."""
    tree = ast.parse(_SPEC.read_text(encoding="utf-8"))
    sources: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Tuple) or len(node.elts) != 2:
            continue
        first, second = node.elts
        if (
            isinstance(first, ast.Constant)
            and isinstance(second, ast.Constant)
            and isinstance(first.value, str)
            and isinstance(second.value, str)
            and first.value.startswith("resources")
        ):
            sources.append(first.value)
    return sources


def test_every_workflow_action_is_sha_pinned() -> None:
    """A mutable tag lets an upstream retag run new code with this repo's tokens."""
    workflows = sorted(_WORKFLOWS.glob("*.yml"))
    assert workflows, "no workflow files found"
    offenders = [
        f"{path.name}: {ref}"
        for path in workflows
        for ref in _USES.findall(path.read_text(encoding="utf-8"))
        if not ref.startswith("./") and not _SHA_PIN.search(ref)
    ]
    assert not offenders, f"actions not pinned to a 40-hex commit SHA: {offenders}"


@pytest.mark.parametrize("workflow", [_RELEASE, _BUMP], ids=lambda path: path.name)
def test_run_scripts_never_interpolate_expressions(workflow: Path) -> None:
    """
    `${{ }}` inside `run:` is textual substitution into a shell script (injection).

    ci.yml is excluded on purpose: it interpolates matrix values into `run:` lines.
    """
    lines = _run_script_lines(workflow.read_text(encoding="utf-8"))
    assert lines, f"no run: scripts extracted from {workflow.name}; the parser went stale"
    offenders = [line for line in lines if "${{" in line]
    assert not offenders, f"workflow expression inside a run: script: {offenders}"


def test_run_script_parser_flags_inline_and_block_expressions() -> None:
    text = (
        "steps:\n"
        "  - run: echo ${{ github.ref_name }}\n"
        "  - run: |\n"
        "      echo start\n"
        "      echo ${{ x }}\n"
    )
    lines = _run_script_lines(text)
    flagged = [line for line in lines if "${{" in line]
    assert len(flagged) == 2
    assert any("github.ref_name" in line for line in flagged)
    assert any("${{ x }}" in line for line in flagged)


def test_run_script_parser_ignores_env_and_with_mappings() -> None:
    text = (
        "env:\n"
        "  TAG: ${{ github.ref_name }}\n"
        "- run: echo hi\n"
        "- uses: a/b@c\n"
        "  with:\n"
        "    x: ${{ y }}\n"
    )
    lines = _run_script_lines(text)
    assert lines == ["echo hi"]


def test_run_script_parser_stops_at_dedent() -> None:
    text = "- run: |\n    echo a\n- name: next\n  env:\n    X: ${{ z }}\n"
    assert [line.strip() for line in _run_script_lines(text)] == ["echo a"]


def test_release_uv_sync_is_locked() -> None:
    """Without --locked the build resolves fresh versions the test suite never saw."""
    syncs = [
        line for line in _RELEASE.read_text(encoding="utf-8").splitlines() if "uv sync" in line
    ]
    assert syncs, "release.yml has no `uv sync` step"
    assert all("--locked" in line for line in syncs), f"unlocked uv sync: {syncs}"


def test_release_ffmpeg_is_pinned_and_hash_checked() -> None:
    text = _RELEASE.read_text(encoding="utf-8")
    assert "/releases/download/latest/" not in text, "FFmpeg is fetched from the moving `latest`"
    assert _FFMPEG_SHA256.search(_PIN_FILE.read_text(encoding="utf-8")), (
        "FFMPEG_SHA256 is missing or not 64 lowercase hex in .github/ffmpeg-pin.yml"
    )
    assert "scripts/ffmpeg_pin.py fetch" in text, "FFmpeg download bypasses the verifying script"


def test_ffmpeg_pin_lives_outside_the_workflows_directory() -> None:
    """
    The bump bot pushes the pin with GITHUB_TOKEN, which may not modify workflow files.

    So the pin must sit in a file outside .github/workflows/, and release.yml must not
    carry its own copy (two copies would drift).
    """
    assert _PIN_FILE.is_file()
    assert _WORKFLOWS not in _PIN_FILE.parents
    release_text = _RELEASE.read_text(encoding="utf-8")
    assert not re.search(r"^\s*FFMPEG_(TAG|ASSET|SHA256):", release_text, re.MULTILINE)


def test_release_build_is_gated_on_ci() -> None:
    release = _RELEASE.read_text(encoding="utf-8")
    ci = _CI.read_text(encoding="utf-8")
    assert "uses: ./.github/workflows/ci.yml" in release
    assert "needs: ci" in release
    assert "workflow_call:" in ci, "ci.yml is not callable, so release.yml's gate cannot run"


def test_release_uv_run_never_resyncs() -> None:
    """A bare `uv run` re-syncs and can re-lock, undoing the `--locked` install above it."""
    scripts = _run_script_lines(_RELEASE.read_text(encoding="utf-8"))
    runs = [line for line in scripts if "uv run" in line]
    assert runs, "release.yml has no `uv run` step; the guard went stale"
    assert all("--no-sync" in line for line in runs), f"uv run without --no-sync: {runs}"


def test_release_checkout_fetches_full_history() -> None:
    """With a shallow clone `git describe` fails and the notes silently list one commit."""
    assert "fetch-depth: 0" in _RELEASE.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("ref", "pinned"),
    [
        ("actions/checkout@" + "a" * 40, True),
        ("actions/checkout@v4", False),
        ("actions/checkout@main", False),
        ("actions/checkout@" + "a" * 39, False),
        ("actions/checkout@" + "a" * 41, False),
    ],
    ids=["full-sha", "tag", "branch", "short-sha", "overlong-sha"],
)
def test_sha_pin_pattern_accepts_only_full_lowercase_commit_sha(ref: str, pinned: bool) -> None:
    """Proves the pin guard's failing path fires (a loosened `{40}` would pass tags)."""
    (found,) = _USES.findall(f"      - uses: {ref} # comment\n")
    assert found == ref
    assert bool(_SHA_PIN.search(found)) is pinned


def test_release_job_disables_uv_cache() -> None:
    """A cache restored from another run is input the published artifact did not build from."""
    assert "enable-cache: false" in _RELEASE.read_text(encoding="utf-8")


def test_release_publishes_checksum_and_attestation() -> None:
    text = _RELEASE.read_text(encoding="utf-8")
    assert "actions/attest-build-provenance@" in text
    assert ".exe.sha256" in text
    assert "body_path: release_notes.md" in text


def test_release_windows_asset_names_match_updater_constant() -> None:
    text = _RELEASE.read_text(encoding="utf-8")
    for folder in ("installer_output", "release_assets"):
        assert f"{folder}/{WINDOWS_INSTALLER.glob}" in text
        assert f"{folder}/{WINDOWS_INSTALLER.glob}.sha256" in text
    assert f'"{WINDOWS_INSTALLER.prefix}$env:VERSION{WINDOWS_INSTALLER.suffix}"' in text


def test_setup_iss_output_name_matches_updater_constant() -> None:
    text = _SETUP_ISS.read_text(encoding="utf-8")
    assert f"OutputBaseFilename={WINDOWS_INSTALLER.prefix}{{#AppVersion}}" in text


def test_every_published_platform_has_an_updater_asset() -> None:
    """
    A published asset prefix must appear in release.yml as the updater's full glob.

    The macOS assertions live in the dedicated publish tests below.
    """
    text = _RELEASE.read_text(encoding="utf-8")
    for asset in PLATFORM_ASSETS.values():
        if asset.prefix in text:
            forms = (asset.glob, asset.filename("$env:VERSION"), asset.filename("${VERSION}"))
            assert any(form in text for form in forms), asset


def test_ffmpeg_bump_pr_is_gated_on_smoke() -> None:
    """A bot PR may only open after the real-FFmpeg smoke tests and the full suite passed."""
    text = _BUMP.read_text(encoding="utf-8")
    assert "needs: [check, smoke]" in text
    assert "-m ffmpeg_smoke" in text
    assert '-m "not ffmpeg_smoke"' in text


def test_ffmpeg_bump_write_scopes_are_job_local() -> None:
    """Write tokens belong to the one job that needs them, never to the whole workflow."""
    text = _BUMP.read_text(encoding="utf-8")
    assert re.search(r"^permissions:\n  contents: read$", text, re.MULTILINE)
    assert text.count("contents: write") == 1
    assert text.count("issues: write") == 1


def test_spec_bundles_only_icons_from_resources() -> None:
    """Everything else under resources/ is per-user state (cookies, archive, queues)."""
    assert _spec_resource_sources() == ["resources/icons"]


@pytest.mark.parametrize(
    "bad_source",
    ['("resources", "resources")', '("resources/cookies.txt", "resources")'],
    ids=["whole-folder", "single-private-file"],
)
def test_spec_helper_detects_broader_resource_bundles(
    bad_source: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Proves the spec guard's failing path fires, not just its passing one."""
    fake = tmp_path / "x.spec"
    fake.write_text(f"datas = [{bad_source}, ('resources/icons', 'resources/icons')]\n")
    monkeypatch.setattr(f"{__name__}._SPEC", fake)
    assert _spec_resource_sources() != ["resources/icons"]


def _spec_hidden_import_names() -> list[str]:
    """Return the spec's `hiddenimports=` names: literals and `collect_submodules` args."""
    tree = ast.parse(_SPEC.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.keyword) and node.arg == "hiddenimports"):
            continue
        assert isinstance(node.value, ast.List), "hiddenimports is no longer a list literal"
        for elt in node.value.elts:
            target = elt.value if isinstance(elt, ast.Starred) else elt
            if isinstance(target, ast.Call) and target.args:
                target = target.args[0]
            if isinstance(target, ast.Constant) and isinstance(target.value, str):
                names.append(target.value)
    return names


def test_every_spec_hidden_import_resolves() -> None:
    """
    A stale hidden import only warns at build time, then the frozen app lacks the module.

    wakepy 1.0 moved its dynamically-registered methods out of `_implementations`;
    the old name would have shipped an exe that silently stopped keeping the PC awake.
    """
    names = _spec_hidden_import_names()
    assert "wakepy" in names, "spec parsing found no hidden imports; the guard is blind"
    missing = [name for name in names if importlib.util.find_spec(name) is None]
    assert not missing, f"hiddenimports name modules that do not exist: {missing}"


# --- build-macos job (Phase 2 of the macOS app release build) -------------------------------


def _release_job(name: str) -> dict[str, Any]:
    return job(load_workflow("release.yml"), name)


def _step_named(job_def: dict[str, Any], name: str) -> dict[str, Any]:
    (found,) = [s for s in steps(job_def) if (s.get("with") or {}).get("name") == name]
    return found


def test_build_macos_needs_ci_on_arm64_runner() -> None:
    mac = _release_job("build-macos")
    assert mac["needs"] == "ci"
    assert mac["runs-on"] == "macos-latest"


def test_build_macos_hygiene_matches_build() -> None:
    mac = _release_job("build-macos")
    setup_uv = [s for s in steps(mac) if str(s.get("uses", "")).startswith("astral-sh/setup-uv@")]
    assert [s["with"]["enable-cache"] for s in setup_uv] == [False]
    assert "RELEASE_TAG" in mac["env"]
    text = run_text(mac)
    assert "scripts/release_version.py --event" in text
    assert "uv sync --locked" in text


def test_both_builds_resolve_version_via_script() -> None:
    release = load_workflow("release.yml")
    for name in ("build", "build-macos"):
        assert "scripts/release_version.py" in run_text(job(release, name)), name
    assert "uv version --short" not in _RELEASE.read_text(encoding="utf-8")


def test_build_macos_zips_with_ditto_keep_parent() -> None:
    text = run_text(_release_job("build-macos"))
    assert "ditto -c -k --keepParent dist/MeadowLark.app" in text
    assert MACOS_APP_ZIP.filename("${VERSION}") in text
    assert not [line for line in text.splitlines() if line.lstrip().startswith("zip ")]


def test_build_macos_writes_sha256_and_uploads_both() -> None:
    upload = _step_named(_release_job("build-macos"), "macos-release")
    path = upload["with"]["path"]
    assert f"release_output/{MACOS_APP_ZIP.glob}" in path
    assert f"release_output/{MACOS_APP_ZIP.glob}.sha256" in path


def test_build_macos_runs_every_check() -> None:
    text = run_text(_release_job("build-macos"))
    assert "macos_app_checks.py bundle" in text
    (self_test,) = [ln for ln in text.splitlines() if "macos_app_checks.py self-test" in ln]
    assert "--require-bundled-ffmpeg" in self_test
    assert "macos_app_checks.py gui" in text


def test_build_macos_stages_ffmpeg_and_licenses_before_pyinstaller() -> None:
    text = run_text(_release_job("build-macos"))
    fetch = text.index("ffmpeg_pin.py fetch-macos")
    licenses = text.index("collect_licenses.py --out build/macos-licenses")
    build = text.index("pyinstaller meadowlark.spec")
    assert fetch < licenses < build
    assert "--license-dest build/macos-ffmpeg-license" in text


def test_build_macos_never_installs_homebrew_ffmpeg() -> None:
    assert "brew install" not in run_text(_release_job("build-macos"))


def test_release_macos_ffmpeg_pin_is_hash_checked() -> None:
    pin = (Path(__file__).resolve().parent.parent / ".github" / "ffmpeg-pin.yml").read_text(
        encoding="utf-8"
    )
    for key in ("FFMPEG", "FFPROBE", "LICENSE"):
        match = re.search(rf"^FFMPEG_MACOS_{key}_SHA256:[ \t]*(\S+)$", pin, re.MULTILINE)
        assert match
        assert re.fullmatch(r"[0-9a-f]{64}", match[1])
    build = re.search(r"^FFMPEG_MACOS_BUILD:[ \t]*(\S+)$", pin, re.MULTILINE)
    assert build
    assert re.fullmatch(r"\d{9,11}_\d+\.\d+(\.\d+)?", build[1])


def test_smoke_evidence_uploads_even_on_failure() -> None:
    assert _step_named(_release_job("build-macos"), "macos-smoke")["if"] == "always()"


def test_windows_build_self_tests_frozen_app_after_installer() -> None:
    names = [str(s.get("name", "")) for s in steps(_release_job("build"))]
    installer = names.index("Build installer")
    (check,) = [
        i
        for i, s in enumerate(steps(_release_job("build")))
        if "windows_app_checks.py self-test" in str(s.get("run", ""))
    ]
    assert check > installer
    assert "uv run --no-sync" in str(steps(_release_job("build"))[check]["run"])


def test_windows_smoke_evidence_uploads_even_on_failure() -> None:
    assert _step_named(_release_job("build"), "windows-smoke")["if"] == "always()"


def test_dispatch_dry_run_never_publishes() -> None:
    release = load_workflow("release.yml")
    assert "workflow_dispatch" in triggers(release)
    publishing = [
        s
        for j in release["jobs"].values()
        for s in j.get("steps", [])
        if str(s.get("uses", "")).startswith(
            ("actions/attest-build-provenance@", "softprops/action-gh-release@"),
        )
    ]
    assert publishing, "no publishing steps found; the guard went stale"
    attests = [s for s in publishing if s["uses"].startswith("actions/attest-build-provenance@")]
    assert attests, "no attest steps found; the guard went stale"
    assert all(s.get("if") == "github.event_name == 'push'" for s in attests)
    assert "github.event_name == 'push'" in str(release["jobs"]["publish"]["if"])


def test_spec_has_no_hardcoded_venv_layout() -> None:
    text = _SPEC.read_text(encoding="utf-8")
    for needle in (".venv/Scripts", ".venv/Lib", "deno.exe"):
        assert needle not in text, needle


def test_spec_bundles_macos_app() -> None:
    tree = ast.parse(_SPEC.read_text(encoding="utf-8"))
    bundles = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "BUNDLE"
    ]
    assert len(bundles) == 1
    kwargs = {k.arg: k.value for k in bundles[0].keywords}
    name = kwargs["name"]
    ident = kwargs["bundle_identifier"]
    assert isinstance(name, ast.Constant)
    assert name.value == "MeadowLark.app"
    assert isinstance(ident, ast.Constant)
    assert isinstance(ident.value, str)
    assert ident.value


def _publish() -> dict[str, Any]:
    return _release_job("publish")


def _uses_step(job_def: dict[str, Any], prefix: str) -> dict[str, Any]:
    (found,) = [s for s in steps(job_def) if str(s.get("uses", "")).startswith(prefix)]
    return found


def _release_files() -> str:
    return str(_uses_step(_publish(), "softprops/action-gh-release@")["with"]["files"])


def test_publish_needs_both_builds_and_runs_only_on_tag_push() -> None:
    publish = _publish()
    assert publish["needs"] == ["build", "build-macos"]
    assert "github.event_name == 'push'" in publish["if"]
    assert "!cancelled()" in publish["if"]


def test_publish_not_blocked_by_macos_failure() -> None:
    condition = _publish()["if"]
    assert "needs.build.result == 'success'" in condition
    assert "needs.build-macos.result" not in condition


def test_macos_download_is_conditional() -> None:
    (download,) = [
        s
        for s in steps(_publish())
        if str(s.get("uses", "")).startswith("actions/download-artifact@")
        and s["with"]["name"] == "macos-release"
    ]
    assert download["if"] == "needs.build-macos.result == 'success'"


def test_release_uploads_macos_zip_and_checksum() -> None:
    files = _release_files()
    assert f"release_assets/{MACOS_APP_ZIP.glob}" in files
    assert f"release_assets/{MACOS_APP_ZIP.glob}.sha256" in files


def test_release_uploads_windows_installer_and_checksum() -> None:
    files = _release_files()
    assert f"release_assets/{WINDOWS_INSTALLER.glob}" in files
    assert f"release_assets/{WINDOWS_INSTALLER.glob}.sha256" in files


def test_macos_zip_is_attested() -> None:
    attest = _uses_step(_release_job("build-macos"), "actions/attest-build-provenance@")
    assert attest["with"]["subject-path"] == f"release_output/{MACOS_APP_ZIP.glob}"
    assert attest["if"] == "github.event_name == 'push'"


def test_only_publish_has_contents_write() -> None:
    release = load_workflow("release.yml")
    for name, job_def in release["jobs"].items():
        perms = job_def.get("permissions") or {}
        if name == "publish":
            assert perms.get("contents") == "write"
        else:
            assert perms.get("contents", "read") != "write", name
    for name in ("build", "build-macos"):
        perms = job(release, name)["permissions"]
        assert perms["id-token"] == "write", name
        assert perms["attestations"] == "write", name


def test_single_release_creation() -> None:
    release = load_workflow("release.yml")
    creators = [
        name
        for name, job_def in release["jobs"].items()
        for s in job_def.get("steps", [])
        if str(s.get("uses", "")).startswith("softprops/action-gh-release@")
    ]
    assert creators == ["publish"]


def test_release_notes_label_macos_experimental_unsigned() -> None:
    text = run_text(_publish())
    assert "experimental, unsigned" in text
    assert MACOS_APP_ZIP.filename("$env:VERSION") in text
    assert "shasum -a 256" in text


def test_publish_checkout_fetches_full_history() -> None:
    checkout = _uses_step(_publish(), "actions/checkout@")
    assert checkout["with"]["fetch-depth"] == 0


def test_publish_downloads_the_artifacts_the_builds_upload() -> None:
    release = load_workflow("release.yml")

    def names(job_name: str, prefix: str) -> set[str]:
        return {
            s["with"]["name"]
            for s in steps(job(release, job_name))
            if str(s.get("uses", "")).startswith(prefix) and s["with"]["name"].endswith("-release")
        }

    uploaded = names("build", "actions/upload-artifact@") | names(
        "build-macos",
        "actions/upload-artifact@",
    )
    assert uploaded == names("publish", "actions/download-artifact@")
