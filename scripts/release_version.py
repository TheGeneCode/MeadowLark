"""
Resolve the version release.yml builds, and export it to the job (VERSION env + `version` output).

Tag push: the tag must be vX.Y.Z and equal pyproject's [project].version. Any other event
(workflow_dispatch dry run): build the declared version; nothing is published.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

_PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"
_TAG_RE = re.compile(r"v(\d+\.\d+\.\d+)")


class ReleaseVersionError(ValueError):
    """The tag is malformed or disagrees with pyproject.toml."""


def declared_version(pyproject: Path = _PYPROJECT) -> str:
    """Return ``[project].version`` from *pyproject*."""
    with pyproject.open("rb") as handle:
        return str(tomllib.load(handle)["project"]["version"])


def resolve_release_version(event_name: str, tag: str, declared: str) -> str:
    """
    Return the version to build.

    >>> resolve_release_version("push", "v1.2.3", "1.2.3")
    '1.2.3'
    >>> resolve_release_version("workflow_dispatch", "main", "1.2.3")
    '1.2.3'
    """
    if event_name != "push":
        return declared
    match = _TAG_RE.fullmatch(tag)
    if match is None:
        msg = f"Tag '{tag}' is not vX.Y.Z"
        raise ReleaseVersionError(msg)
    if match.group(1) != declared:
        msg = (
            f"Tag {tag} but pyproject.toml declares {declared} -- "
            "run scripts/release.ps1, which commits the bump before tagging"
        )
        raise ReleaseVersionError(msg)
    return declared


def export_version(version: str, environ: Mapping[str, str] = os.environ) -> None:
    """Append the version to the GitHub Actions env/output files, skipping unset ones."""
    lines = (("GITHUB_ENV", f"VERSION={version}\n"), ("GITHUB_OUTPUT", f"version={version}\n"))
    for var, line in lines:
        target = environ.get(var)
        if target:
            with Path(target).open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point; returns the process exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", required=True, help="GITHUB_EVENT_NAME")
    parser.add_argument("--tag", required=True, help="RELEASE_TAG (github.ref_name)")
    args = parser.parse_args(argv)
    try:
        version = resolve_release_version(args.event, args.tag, declared_version())
    except ReleaseVersionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    export_version(version)
    print("version=" + version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
