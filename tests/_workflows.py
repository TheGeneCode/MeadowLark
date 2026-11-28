"""Helpers for tests that inspect GitHub Actions workflow files as parsed YAML."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent


def load_workflow(name: str) -> dict[str, Any]:
    """Parse ``.github/workflows/<name>`` into a mapping."""
    with (_REPO_ROOT / ".github" / "workflows" / name).open(encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle)
    assert isinstance(loaded, dict), f"{name} did not parse to a mapping"
    return loaded


def triggers(workflow: dict[str, Any]) -> dict[str, Any]:
    """Return the ``on:`` mapping (PyYAML parses the bare key ``on`` as ``True``)."""
    loose: dict[Any, Any] = workflow
    result = loose.get("on", loose.get(True))
    assert isinstance(result, dict), "workflow has no `on:` mapping"
    return result


def job(workflow: dict[str, Any], name: str) -> dict[str, Any]:
    """Return job *name*."""
    return workflow["jobs"][name]


def steps(job_def: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the job's step mappings."""
    return job_def["steps"]


def run_text(job_def: dict[str, Any]) -> str:
    """Join every step's ``run`` script with newlines."""
    return "\n".join(str(s["run"]) for s in steps(job_def) if "run" in s)
