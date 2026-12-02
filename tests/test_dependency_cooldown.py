"""
Guards the supply-chain cooldown shared by Dependabot and uv.

A release must age before it can reach the lockfile (and so a shipped build). uv enforces
this with ``[tool.uv] exclude-newer`` in ``pyproject.toml``; Dependabot with ``cooldown`` in
``.github/dependabot.yml``. If Dependabot's wait is shorter than uv's, it opens PRs that
uv refuses to lock.
"""

import re
import tomllib
from pathlib import Path
from typing import Any

import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DAYS_RE = re.compile(r"^\s*(?:(\d+)\s*days?|P(\d+)D)\s*$", re.IGNORECASE)


def _uv_settings() -> dict[str, Any]:
    pyproject = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return pyproject["tool"]["uv"]


def _dependabot_updates() -> list[dict[str, Any]]:
    config = yaml.safe_load(
        (_REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"),
    )
    return config["updates"]


def _uv_cooldown_days() -> int:
    span = _uv_settings()["exclude-newer"]
    match = _DAYS_RE.match(span)
    assert match is not None, f"exclude-newer {span!r} is not a whole-day span"
    return int(match.group(1) or match.group(2))


def test_every_dependabot_entry_has_a_cooldown() -> None:
    for update in _dependabot_updates():
        days = update.get("cooldown", {}).get("default-days", 0)
        assert days >= 1, f"{update['package-ecosystem']} entry has no cooldown"


def test_dependabot_uv_cooldown_covers_uv_exclude_newer() -> None:
    (uv_entry,) = [u for u in _dependabot_updates() if u["package-ecosystem"] == "uv"]
    assert uv_entry["cooldown"]["default-days"] >= _uv_cooldown_days(), (
        "Dependabot's uv cooldown is shorter than [tool.uv] exclude-newer; "
        "its PRs would fail to lock"
    )


def test_yt_dlp_family_is_exempt_from_uv_cooldown() -> None:
    # YouTube breakages need a same-day yt-dlp bump; see the comment above [tool.uv].
    exempt = _uv_settings()["exclude-newer-package"]
    for package in ("yt-dlp", "yt-dlp-ejs", "bgutil-ytdlp-pot-provider"):
        assert exempt.get(package) is False, f"{package} must be exempt from exclude-newer"
