"""
CI-only checks of the built macOS ``.app`` (roadmap Item C); runs on ``macos-latest``.

Subcommands: ``bundle`` (signature, arch, native modules, bundled Deno, PO-token provider),
``self-test`` (run the frozen app's ``--self-test`` the way Finder starts it) and ``gui``
(launch, screenshot, collect logs). Each failure prints ``::error::<msg>``; exit 1 if any.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Final

# Run from the repo root (`uv run python scripts/macos_app_checks.py`), so `src.*`
# already resolves; make it work regardless of the caller's cwd.
_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT))

from src.app_env import APPDATA_DIR  # noqa: E402
from src.config import DENO_EXE_NAME  # noqa: E402
from src.platform_runtime import HOMEBREW_BIN_DIRS  # noqa: E402
from src.pot_provider import check_pot_provider  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

# The minimal PATH launchd gives a Finder-launched app.
LAUNCHD_PATH: Final = "/usr/bin:/bin:/usr/sbin:/sbin"
APP_EXECUTABLE: Final = Path("Contents/MacOS/MeadowLark")
FRAMEWORKS: Final = Path("Contents/Frameworks")
SERVER_DIRNAME: Final = "bgutil-server"
# The self-test warm-up may take 300 s on a cold Deno cache.
SELF_TEST_TIMEOUT_S: Final = 420.0
PROCESS_NAME: Final = "MeadowLark"
_APPEAR_TIMEOUT_S: Final = 30
_STATE_PATH_KEYS: Final = ("error_log_path", "history_log_path", "resources_dir", "archive_path")


# --------------------------------------------------------------------------- pure verdicts


def find_server_home(app: Path) -> Path | None:
    """Return the bundled bgutil server dir (Frameworks first, then Resources), if any."""
    for parent in (FRAMEWORKS, Path("Contents/Resources")):
        candidate = app / parent / SERVER_DIRNAME
        if candidate.is_dir():
            return candidate
    return None


def native_module_problems(files: Sequence[Path]) -> list[str]:
    """Check the ``*.node`` / ``*.dylib`` files found under the server home."""
    nodes = [f for f in files if f.suffix == ".node"]
    problems: list[str] = []
    if not nodes:
        problems.append("no *.node native modules found under the bundled server")
    problems.extend(
        f"Windows native module in the macOS bundle: {f}"
        for f in files
        if "win32" in f.as_posix().lower()
    )
    if nodes and not any("darwin-arm64" in f.name.lower() for f in nodes):
        problems.append("no *.node named *darwin-arm64* (the @swc/core binding is missing)")
    return problems


def arch_problems(files: Sequence[Path], archs_of: Callable[[Path], str]) -> list[str]:
    """Flag every file whose architecture list lacks arm64."""
    problems: list[str] = []
    for f in files:
        archs = archs_of(f)
        if "arm64" not in archs.split():
            problems.append(f"not arm64 ({archs.strip()!r}): {f}")
    return problems


def codesign_verify_cmd(app: Path) -> list[str]:
    """Return the argv that verifies the bundle's signature, including nested code."""
    return ["codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app)]


def self_test_env(home: str) -> dict[str, str]:
    """Return the minimal environment launchd gives a Finder-launched app."""
    return {"HOME": home, "PATH": LAUNCHD_PATH}


def self_test_problems(
    report: Mapping[str, object],
    *,
    state_root: Path,
    require_ffmpeg: bool,
) -> list[str]:
    """Judge a ``--self-test`` JSON report."""
    problems: list[str] = []
    if report.get("ok") is not True:
        pot = report.get("pot_provider")
        summary = pot.get("summary") if isinstance(pot, dict) else None
        warm = report.get("deno_warm")
        detail = warm.get("detail") if isinstance(warm, dict) else None
        problems.append(
            "self-test ok is not true: "
            f"pot_provider.summary={summary!r}, "
            f"bgutil_deno_registered={report.get('bgutil_deno_registered')!r}, "
            f"deno_warm.detail={detail!r}, state_error={report.get('state_error')!r}",
        )
    if report.get("frozen") is not True:
        problems.append(f"frozen is {report.get('frozen')!r}, expected True")
    if report.get("platform") != "darwin":
        problems.append(f"platform is {report.get('platform')!r}, expected 'darwin'")
    if report.get("cwd") != "/":
        problems.append(f"cwd is {report.get('cwd')!r}, expected '/' (Finder)")
    for key in _STATE_PATH_KEYS:
        value = report.get(key)
        if not isinstance(value, str) or not Path(value).is_relative_to(state_root):
            problems.append(f"{key} {value!r} is not under the state root {state_root}")
    if require_ffmpeg:
        ffmpeg = report.get("ffmpeg")
        if not isinstance(ffmpeg, str) or Path(ffmpeg).parent not in HOMEBREW_BIN_DIRS:
            problems.append(f"ffmpeg {ffmpeg!r} is not in a Homebrew bin dir {HOMEBREW_BIN_DIRS}")
    return problems


# ------------------------------------------------------------------- subprocess wrappers


def lipo_archs(path: Path) -> str:
    """Return ``lipo -archs`` output for *path* (stderr when it fails)."""
    proc = subprocess.run(  # noqa: S603
        ["lipo", "-archs", str(path)],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return (proc.stdout if proc.returncode == 0 else proc.stderr).strip()


def copy_app_logs(dest: Path) -> None:
    """Copy the app's error/history logs into *dest* when present."""
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("error_log.txt", "history_log.txt"):
        source = APPDATA_DIR / name
        if source.is_file():
            shutil.copy2(source, dest / name)


def _report(problems: Sequence[str]) -> int:
    for problem in problems:
        print(f"::error::{problem}")
    return 1 if problems else 0


# ------------------------------------------------------------------------- subcommands


def _check_signature_and_arch(app: Path, problems: list[str]) -> None:
    proc = subprocess.run(  # noqa: S603
        codesign_verify_cmd(app),
        capture_output=True,
        text=True,
        check=False,
    )
    print(proc.stdout + proc.stderr)
    if proc.returncode != 0:
        problems.append(f"codesign --verify failed: {proc.stderr.strip()}")
    main_archs = lipo_archs(app / APP_EXECUTABLE)
    print(f"{APP_EXECUTABLE}: {main_archs}")
    if "arm64" not in main_archs.split():
        problems.append(f"{APP_EXECUTABLE} is not arm64: {main_archs!r}")


def _check_native_modules(server_home: Path, problems: list[str]) -> None:
    files = sorted([*server_home.rglob("*.node"), *server_home.rglob("*.dylib")])
    for path in files:
        print(f"{lipo_archs(path):>12}  {path.relative_to(server_home)}")
    problems.extend(native_module_problems(files))
    problems.extend(arch_problems(files, lipo_archs))


def _check_deno(app: Path, problems: list[str]) -> None:
    deno = app / FRAMEWORKS / DENO_EXE_NAME
    try:
        proc = subprocess.run(  # noqa: S603
            [str(deno), "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        problems.append(f"bundled Deno could not run at {deno}: {exc}")
        return
    print(proc.stdout)
    if proc.returncode != 0:
        problems.append(f"bundled Deno exited {proc.returncode}: {proc.stderr.strip()}")


def cmd_bundle(args: argparse.Namespace) -> int:
    """Verify signature, architectures, native modules, bundled Deno and the provider."""
    app: Path = args.app
    problems: list[str] = []
    _check_signature_and_arch(app, problems)
    server_home = find_server_home(app)
    if server_home is None:
        problems.append(f"no {SERVER_DIRNAME} dir under {app}/Contents/{{Frameworks,Resources}}")
    else:
        print(f"server home: {server_home} -> {Path(server_home).resolve()}")
        _check_native_modules(server_home, problems)
    _check_deno(app, problems)
    status = check_pot_provider(server_home=server_home, scripts_dir=app / FRAMEWORKS)
    print(dataclasses.asdict(status))
    if not status.ok:
        problems.append(f"PO-token provider incomplete: {status.summary()}")
    return _report(problems)


def cmd_self_test(args: argparse.Namespace) -> int:
    """Run ``--self-test`` as Finder would (CWD /, launchd PATH) and judge the JSON."""
    # Absolute, because POSIX resolves a relative argv[0] against `cwd` ("/"), not our CWD.
    app: Path = args.app.resolve()
    out: Path = args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    try:
        proc = subprocess.run(  # noqa: S603
            [str(app / APP_EXECUTABLE), "--self-test", str(out.resolve())],
            env=self_test_env(str(Path.home())),
            cwd="/",
            capture_output=True,
            text=True,
            timeout=SELF_TEST_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        problems.append(f"self-test timed out after {SELF_TEST_TIMEOUT_S:.0f}s")
        copy_app_logs(out.parent)
        return _report(problems)
    print(f"return code: {proc.returncode}\n{proc.stdout}\n{proc.stderr}")
    copy_app_logs(out.parent)
    if proc.returncode != 0:
        problems.append(f"self-test exited {proc.returncode}")
    if not out.is_file():
        problems.append(f"self-test wrote no JSON at {out}")
        return _report(problems)
    report = json.loads(out.read_text(encoding="utf-8"))
    print(json.dumps(report, indent=2))
    problems.extend(
        self_test_problems(report, state_root=APPDATA_DIR, require_ffmpeg=args.require_ffmpeg),
    )
    return _report(problems)


def _is_running() -> bool:
    proc = subprocess.run(  # noqa: S603
        ["pgrep", "-x", PROCESS_NAME],  # noqa: S607
        capture_output=True,
        check=False,
    )
    return proc.returncode == 0


def cmd_gui(args: argparse.Namespace) -> int:
    """Launch the app, confirm it stays up, screenshot it and collect its logs."""
    app: Path = args.app
    artifacts: Path = args.artifacts
    artifacts.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    subprocess.run(["open", "-n", str(app)], check=False)  # noqa: S603, S607
    appeared = False
    for _ in range(_APPEAR_TIMEOUT_S):
        if _is_running():
            appeared = True
            break
        time.sleep(1)
    if not appeared:
        problems.append(f"{PROCESS_NAME} never appeared within {_APPEAR_TIMEOUT_S}s")
    else:
        time.sleep(args.seconds)
        if not _is_running():
            problems.append(f"{PROCESS_NAME} exited within {args.seconds}s (startup crash)")
    shot = subprocess.run(  # noqa: S603
        ["screencapture", "-x", str(artifacts / "screenshot.png")],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    if shot.returncode != 0:
        reason = shot.stderr.strip()
        print(f"::warning::screencapture failed (TCC may block capture): {reason}")
    copy_app_logs(artifacts)
    subprocess.run(["pkill", "-x", PROCESS_NAME], check=False)  # noqa: S603, S607
    return _report(problems)


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    bundle = sub.add_parser("bundle", help="static checks of the .app")
    bundle.add_argument("app", type=Path)
    bundle.set_defaults(func=cmd_bundle)

    self_test = sub.add_parser("self-test", help="run --self-test like Finder would")
    self_test.add_argument("app", type=Path)
    self_test.add_argument("--out", type=Path, required=True)
    self_test.add_argument("--require-ffmpeg", action="store_true")
    self_test.set_defaults(func=cmd_self_test)

    gui = sub.add_parser("gui", help="launch, screenshot, collect logs")
    gui.add_argument("app", type=Path)
    gui.add_argument("--artifacts", type=Path, required=True)
    gui.add_argument("--seconds", type=int, default=20)
    gui.set_defaults(func=cmd_gui)
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point; returns the process exit code."""
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
