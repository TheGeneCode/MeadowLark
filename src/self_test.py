"""
Headless report of the frozen runtime, for CI (roadmap Item C).

``meadowlark.pyw --self-test <json>`` runs this before any Qt object exists, so it needs no
display. ``collect_self_test_report`` never raises: every probe is reported, not propagated.
"""

import dataclasses
import json
import logging
import os
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from src import config
from src.pot_provider import check_pot_provider, warm_deno_cache

logger = logging.getLogger(__name__)

SELF_TEST_FLAG: Final = "--self-test"
_BGUTIL_PROVIDER_NAME: Final = "bgutil:script-deno"
_PROBE_NAME: Final = ".self-test-probe"


def self_test_output_path(argv: Sequence[str]) -> Path | None:
    """
    Parse ``--self-test PATH`` or ``--self-test=PATH`` from ``argv[1:]``.

    Returns:
        The output path, or None when the flag is absent.

    Raises:
        SystemExit: code 2 when the flag has no value (a CI typo must not launch the GUI).
    """
    args = list(argv[1:])
    for i, arg in enumerate(args):
        if arg == SELF_TEST_FLAG:
            value = args[i + 1] if i + 1 < len(args) else ""
        elif arg.startswith(SELF_TEST_FLAG + "="):
            value = arg.split("=", 1)[1]
        else:
            continue
        if not value:
            sys.stderr.write(f"{SELF_TEST_FLAG} requires an output file path\n")
            raise SystemExit(2)
        return Path(value)
    return None


def bgutil_deno_registered() -> bool:
    """
    Return True if yt-dlp's plugin loader registers the bgutil script-deno provider.

    This is the frozen discovery path (docs/plan-notes.md, "Frozen plugin discovery works with
    no runtime hook"); ``check_pot_provider`` only proves the module is importable.
    """
    try:
        from yt_dlp.extractor.youtube.pot import _registry  # noqa: PLC0415
        from yt_dlp.plugins import load_all_plugins  # noqa: PLC0415

        load_all_plugins()
        providers = _registry._pot_providers.value.values()
        return any(
            getattr(cls, "PROVIDER_NAME", "") == _BGUTIL_PROVIDER_NAME for cls in providers
        )
    except Exception:
        return False


def _probe_state_writable() -> tuple[bool, str | None]:
    try:
        config.RESOURCES_DIR.mkdir(parents=True, exist_ok=True)
        probe = config.RESOURCES_DIR / _PROBE_NAME
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        return False, str(exc)
    return True, None


def collect_self_test_report() -> dict[str, object]:
    """Gather the JSON-serialisable runtime report; FFmpeg is reported but not part of ``ok``."""
    status = check_pot_provider()
    warm = warm_deno_cache()
    registered = bgutil_deno_registered()
    writable, state_error = _probe_state_writable()
    meipass = getattr(sys, "_MEIPASS", None)
    deno = config.DENO_EXECUTABLE
    return {
        "frozen": bool(getattr(sys, "frozen", False)),
        "platform": sys.platform,
        "executable": sys.executable,
        "meipass": None if meipass is None else str(meipass),
        "cwd": str(Path.cwd()),
        "path": os.environ.get("PATH", ""),
        "deno_executable": None if deno is None else str(deno),
        "pot_provider": dataclasses.asdict(status) | {"ok": status.ok, "summary": status.summary()},
        "bgutil_deno_registered": registered,
        "deno_warm": dataclasses.asdict(warm),
        "ffmpeg": shutil.which("ffmpeg"),
        "error_log_path": str(config.ERROR_LOG_PATH.resolve()),
        "history_log_path": str(config.HISTORY_LOG_PATH.resolve()),
        "resources_dir": str(config.RESOURCES_DIR.resolve()),
        "archive_path": str(config.ARCHIVE_PATH.resolve()),
        "state_writable": writable,
        "state_error": state_error,
        "ok": bool(status.ok and registered and warm.ok and writable),
    }


def run_self_test(out: Path) -> int:
    """
    Write the report as JSON to ``out`` and return the process exit code.

    Returns:
        0 when ``report["ok"]``, else 1 (one ``logger.error`` line on failure).
    """
    report = collect_self_test_report()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    if report["ok"]:
        return 0
    logger.error("Self-test failed; see %s", out)
    return 1
