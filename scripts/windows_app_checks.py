"""
CI-only check of the built Windows app; runs on ``windows-latest`` after the installer.

Subcommand ``self-test <dist_dir> --out <json>`` runs the frozen app's ``--self-test`` (PO-token
provider, Deno warm-up, plugin discovery) from the PyInstaller onedir output and judges the
report. Each failure prints ``::error::<msg>``; exit 1 if any.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

# Run from the repo root (`uv run python scripts/windows_app_checks.py`), so `src.*`
# already resolves; make it work regardless of the caller's cwd.
_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT))

from src.self_test import (  # noqa: E402
    STATE_PATH_KEYS,
    launch_self_test,
    print_problems,
    report_problems,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

APP_EXE: Final = "MeadowLark.exe"
# The self-test warm-up may take 300 s on a cold Deno cache.
SELF_TEST_TIMEOUT_S: Final = 420.0


def windows_self_test_problems(report: Mapping[str, object], *, dist_dir: Path) -> list[str]:
    """Return every reason the frozen Windows self-test report is not acceptable."""
    problems = report_problems(report, platform="win32")
    root = dist_dir.resolve()
    cwd = Path(str(report.get("cwd", "")))
    for key in STATE_PATH_KEYS:
        raw = report.get(key)
        if not isinstance(raw, str):
            continue
        path = Path(raw)
        if not path.is_absolute():
            path = cwd / path
        if not path.resolve().is_relative_to(root):
            problems.append(
                f"{key} is {path}, outside {root}. Windows frozen state is CWD-relative on "
                "purpose (docs/plan-notes.md); it must land next to the app, not elsewhere",
            )
    return problems


def cmd_self_test(args: argparse.Namespace) -> int:
    dist_dir: Path = args.dist_dir
    report, problems = launch_self_test(
        dist_dir / APP_EXE,
        args.out,
        cwd=dist_dir.resolve(),
        env=None,
        timeout_s=SELF_TEST_TIMEOUT_S,
    )
    if report is not None:
        print(json.dumps(report, indent=2))
        problems.extend(windows_self_test_problems(report, dist_dir=dist_dir))
    return print_problems(problems)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    st = sub.add_parser("self-test", help="run the frozen app's --self-test and judge it")
    st.add_argument("dist_dir", type=Path, help="PyInstaller onedir output, e.g. dist/MeadowLark")
    st.add_argument("--out", type=Path, required=True, help="where the app writes its JSON report")
    st.set_defaults(func=cmd_self_test)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
