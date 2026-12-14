"""
Guards the link between pyproject.toml's declared Python floor and its copies.

.github/workflows/ci.yml documents (in its own comments) that every OS leg of
the `test` job runs the `requires-python` floor and the matrix ceiling, and that
Windows runs the full range -- but a comment is not enforcement. This module
loads ci.yml with PyYAML, expands `jobs.test.strategy.matrix` the way GitHub
does (cross product of the axes, minus `exclude`, plus `include`), and asserts
that per-OS shape against the floor read out of `requires-python` (rather than
a repeated literal, so the two cannot silently drift). A regex over the file
cannot do this: it cannot tell an excluded leg from one that runs. Mirrors the
equivalent guard in the sibling genekit repo
(`python/tests/test_packaging_metadata.py`,
`test_ci_matrix_actually_exercises_the_declared_floor`).

A second group of tests guards the other places the 2026-09 `>=3.12` -> `>=3.11`
drop touched: `uv.lock`'s own `requires-python` header, the `genekit` git-tag
pin against `uv.lock`'s resolved version, `meadowlark.pyw`'s docstring (already
stale once before -- it said "Python 3.10+" while `pyproject.toml` said
`>=3.12`), and the `tomli` dependency that `uv lock` newly restored via
`coverage[toml]`'s `python_full_version <= '3.11'` marker now that the marker
is satisfiable somewhere in the supported range.
"""

import itertools
import re
import tomllib
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from packaging.markers import Marker

from tests._workflows import load_workflow, triggers

_REPO_ROOT = Path(__file__).resolve().parent.parent

_RESERVED_MATRIX_KEYS = frozenset({"include", "exclude"})


def _matrix_entries(matrix: dict[str, Any], key: str) -> list[dict[str, object]]:
    entries = matrix.get(key, [])
    assert isinstance(entries, list), f"matrix {key!r} is not a list: {entries!r}"
    for entry in entries:
        assert isinstance(entry, dict), f"matrix {key!r} entry is not a mapping: {entry!r}"
    return entries


def _expand_matrix(matrix: dict[str, Any]) -> list[dict[str, object]]:
    """
    GitHub's documented expansion: cross product of list axes, minus `exclude`, plus `include`.

    Per "Expanding or adding matrix configurations": an `exclude` entry drops every
    combination matching ALL of its keys (so a partial entry drops many). `include` is
    applied after `exclude`; each entry merges into every original combination where none
    of its original-axis keys conflicts (added non-axis keys may overwrite each other),
    and becomes a new combination if it merged into none. Combinations appended by an
    earlier `include` entry are not merge targets -- GitHub's own fruit/animal example
    keeps `{fruit: banana}` and `{fruit: banana, animal: cat}` as two jobs.
    """
    axes = {key: values for key, values in matrix.items() if key not in _RESERVED_MATRIX_KEYS}
    for key, values in axes.items():
        assert isinstance(values, list), f"matrix axis {key!r} is not a list: {values!r}"

    combos: list[dict[str, object]] = (
        [dict(zip(axes, values, strict=True)) for values in itertools.product(*axes.values())]
        if axes
        else []
    )

    for entry in _matrix_entries(matrix, "exclude"):
        unknown = sorted(set(entry) - set(axes))
        # GitHub rejects these too; a typo'd key would otherwise exclude nothing silently.
        assert not unknown, f"exclude entry {entry!r} names non-axis keys {unknown}"
        combos = [
            combo
            for combo in combos
            if not all(combo[key] == value for key, value in entry.items())
        ]

    original_count = len(combos)
    for entry in _matrix_entries(matrix, "include"):
        merged = False
        for combo in combos[:original_count]:
            if all(combo[key] == value for key, value in entry.items() if key in axes):
                combo.update(entry)
                merged = True
        if not merged:
            combos.append(dict(entry))
    return combos


def _versions_by_os(combos: list[dict[str, object]]) -> dict[str, set[str]]:
    by_os: dict[str, set[str]] = {}
    for combo in combos:
        os_name = combo.get("os")
        version = combo.get("python-version")
        assert isinstance(os_name, str), f"matrix combination has no string `os`: {combo!r}"
        assert isinstance(version, str), (
            f"python-version {version!r} is not a string -- quote it in the workflow: "
            f"unquoted YAML 3.10 loads as the float 3.1 (combination: {combo!r})"
        )
        by_os.setdefault(os_name, set()).add(version)
    return by_os


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))


def _requires_python_floor() -> str:
    with (_REPO_ROOT / "pyproject.toml").open("rb") as handle:
        requires_python = tomllib.load(handle)["project"]["requires-python"]
    floor = re.fullmatch(r">=(\d+\.\d+)", requires_python)
    assert floor is not None, f"requires-python is not a bare '>=X.Y' floor: {requires_python!r}"
    return floor.group(1)


def test_ci_matrix_actually_exercises_the_declared_floor() -> None:
    """
    A declared floor that no CI leg runs is a claim, not a fact.

    Written to fail loudly rather than emptily: a workflow reshape that broke
    the expansion would otherwise leave a green no-op, so a non-empty result,
    the shipped OS, and a plausible version count are asserted before the
    per-OS membership checks. Scoping to `jobs.test` keeps the `lint` job's
    unrelated `UV_PYTHON` pin (or a future job) from masking a `test` matrix
    that had genuinely dropped the floor.
    """
    test_job = load_workflow("ci.yml")["jobs"]["test"]
    matrix = test_job["strategy"]["matrix"]
    by_os = _versions_by_os(_expand_matrix(matrix))
    assert by_os, "the test job's matrix expanded to no legs; the guard went stale"
    assert "windows-latest" in by_os, f"no windows-latest leg in the test matrix: {sorted(by_os)}"

    axis = set(matrix["python-version"])
    assert len(axis) >= 3, f"test matrix names too few interpreters to be the real one: {axis}"

    floor = _requires_python_floor()
    # Numeric, not string, max: "3.9" > "3.14" as strings.
    ceiling = max(axis, key=_version_key)
    for os_name, versions in by_os.items():
        ordered = sorted(versions, key=_version_key)
        assert floor in versions, f"{os_name} does not run the declared floor {floor}: {ordered}"
        assert ceiling in versions, f"{os_name} does not run the ceiling {ceiling}: {ordered}"

    assert by_os["windows-latest"] == axis, (
        "the shipped platform must run the full range: "
        f"{sorted(by_os['windows-latest'], key=_version_key)} != {sorted(axis, key=_version_key)}"
    )
    assert test_job["runs-on"] == "${{ matrix.os }}", (
        f"test job runs-on is {test_job['runs-on']!r}; without the matrix.os wiring "
        "the os axis is decorative"
    )


def test_ci_matrix_real_shape_is_eight_legs() -> None:
    """Pins the runner-minute budget: a deleted exclude line (or a new axis value) fails here."""
    matrix = load_workflow("ci.yml")["jobs"]["test"]["strategy"]["matrix"]
    legs = Counter(combo["os"] for combo in _expand_matrix(matrix))
    assert legs == {"windows-latest": 4, "ubuntu-latest": 2, "macos-latest": 2}


def test_expand_matrix_cross_product() -> None:
    combos = _expand_matrix({"os": ["a", "b"], "python-version": ["3.11", "3.14"]})
    assert combos == [
        {"os": "a", "python-version": "3.11"},
        {"os": "a", "python-version": "3.14"},
        {"os": "b", "python-version": "3.11"},
        {"os": "b", "python-version": "3.14"},
    ]


def test_expand_matrix_partial_exclude_drops_every_match() -> None:
    combos = _expand_matrix(
        {
            "os": ["a", "b"],
            "python-version": ["3.11", "3.12", "3.13"],
            "exclude": [{"os": "b"}],
        }
    )
    assert combos == [
        {"os": "a", "python-version": "3.11"},
        {"os": "a", "python-version": "3.12"},
        {"os": "a", "python-version": "3.13"},
    ]


def test_expand_matrix_exclude_rejects_non_axis_key() -> None:
    """A typo'd exclude key would otherwise match nothing and silently keep every leg."""
    with pytest.raises(AssertionError, match="python_version"):
        _expand_matrix({"os": ["a"], "exclude": [{"python_version": "3.11"}]})


def test_expand_matrix_include_new_combo_when_axis_value_conflicts() -> None:
    combos = _expand_matrix(
        {
            "os": ["a"],
            "python-version": ["3.11"],
            "include": [{"os": "b", "python-version": "3.14"}],
        }
    )
    assert combos == [
        {"os": "a", "python-version": "3.11"},
        {"os": "b", "python-version": "3.14"},
    ]


def test_expand_matrix_include_merges_extra_key_into_matching_combos() -> None:
    combos = _expand_matrix({"os": ["a", "b"], "include": [{"os": "a", "experimental": True}]})
    assert combos == [{"os": "a", "experimental": True}, {"os": "b"}]


def test_expand_matrix_exclude_then_include_can_readd() -> None:
    combos = _expand_matrix(
        {
            "os": ["a", "b"],
            "python-version": ["3.11", "3.12"],
            "exclude": [{"os": "b", "python-version": "3.12"}],
            "include": [{"os": "b", "python-version": "3.12"}],
        }
    )
    assert {"os": "b", "python-version": "3.12"} in combos
    assert len(combos) == 4


def test_expand_matrix_matches_githubs_documented_example() -> None:
    """
    The fruit/animal example from GitHub's "Expanding or adding matrix configurations".

    Pins the subtle rules together: added keys may be overwritten (green -> pink),
    original axis values never are, and an appended combination (`{fruit: banana}`)
    is not a merge target for a later include entry.
    """
    combos = _expand_matrix(
        {
            "fruit": ["apple", "pear"],
            "animal": ["cat", "dog"],
            "include": [
                {"color": "green"},
                {"color": "pink", "animal": "cat"},
                {"fruit": "apple", "shape": "circle"},
                {"fruit": "banana"},
                {"fruit": "banana", "animal": "cat"},
            ],
        }
    )
    assert combos == [
        {"fruit": "apple", "animal": "cat", "color": "pink", "shape": "circle"},
        {"fruit": "apple", "animal": "dog", "color": "green", "shape": "circle"},
        {"fruit": "pear", "animal": "cat", "color": "pink"},
        {"fruit": "pear", "animal": "dog", "color": "green"},
        {"fruit": "banana"},
        {"fruit": "banana", "animal": "cat"},
    ]


def test_expand_matrix_rejects_scalar_axis() -> None:
    with pytest.raises(AssertionError, match="'os'"):
        _expand_matrix({"os": "windows-latest"})


def test_versions_by_os_rejects_unquoted_float_version() -> None:
    with pytest.raises(AssertionError, match="quote it"):
        _versions_by_os([{"os": "a", "python-version": 3.1}])


def test_release_build_waits_on_the_whole_ci_workflow() -> None:
    """
    release.yml must build only after every ci.yml job and matrix leg passes.

    A reusable-workflow caller job finishes after all of the called workflow's jobs,
    so `build: needs: ci` is what gates a release on the POSIX legs too.
    """
    jobs = load_workflow("release.yml")["jobs"]
    assert jobs["ci"]["uses"] == "./.github/workflows/ci.yml"
    needs = jobs["build"]["needs"]
    needs = [needs] if isinstance(needs, str) else needs
    assert "ci" in needs, f"release build no longer waits on ci: needs={needs!r}"


_SKIP_MACOS_INPUT = "skip-macos-tests"
_MACOS_EXCLUDE = {
    "os": (
        f"${{{{ (inputs.{_SKIP_MACOS_INPUT} || (github.event_name != 'schedule' && "
        "github.event_name != 'workflow_dispatch')) && 'macos-latest' || '' }}"
    )
}


def test_release_ci_gate_drops_macos_test_legs() -> None:
    """
    An unschedulable macOS runner must not block the Windows release, a PR, or a push.

    GitHub-hosted macOS arm64 capacity runs out often enough that a leg ends `cancelled`
    ("job was not acquired by Runner", 0 steps) -- v0.5.2, v0.5.3, v0.5.4. Because
    `build: needs: ci` waits on every called job, that one leg held the shipped platform's
    release. `continue-on-error` was tried in v0.5.4 and does not help: it forgives
    `failure`, not `cancelled`. From Dec 2026 the macOS legs run only on ci.yml's weekly
    schedule or its own workflow_dispatch (one exclude, allow-listing those events). The
    `workflow_call` input still matters: a release.yml dry run reaches ci.yml as
    workflow_dispatch. build-macos smoke-tests the .app on its own. The eight-leg shape
    test covers the scheduled side, where the exclude evaluates to "" and matches nothing.
    """
    ci = load_workflow("ci.yml")
    on = triggers(ci)
    call = on["workflow_call"]
    assert call["inputs"][_SKIP_MACOS_INPUT]["type"] == "boolean"
    assert call["inputs"][_SKIP_MACOS_INPUT]["default"] is False
    # Without these two triggers the exclude drops macOS from every run, silently.
    assert on["schedule"], "ci.yml has no schedule: the macOS legs would never run"
    assert "workflow_dispatch" in on, "ci.yml has no workflow_dispatch: no manual macOS run"

    excludes = ci["jobs"]["test"]["strategy"]["matrix"]["exclude"]
    assert _MACOS_EXCLUDE in excludes, f"no event/input-driven macOS exclude: {excludes!r}"

    for name in ("test", "lint", "typecheck"):
        assert "continue-on-error" not in ci["jobs"][name], f"{name} must always block"

    release_ci = load_workflow("release.yml")["jobs"]["ci"]
    assert release_ci.get("with", {}).get(_SKIP_MACOS_INPUT) is True


def test_skip_macos_exclude_drops_only_macos_when_input_is_true() -> None:
    """Simulate GitHub's evaluation of the exclude expression with the input set."""
    matrix = load_workflow("ci.yml")["jobs"]["test"]["strategy"]["matrix"]
    evaluated = {
        **matrix,
        "exclude": [
            {"os": "macos-latest"} if entry == _MACOS_EXCLUDE else entry
            for entry in matrix["exclude"]
        ],
    }
    legs = Counter(combo["os"] for combo in _expand_matrix(evaluated))
    assert legs == {"windows-latest": 4, "ubuntu-latest": 2}


def _eval_exclude_os(expression: str, event_name: str, skip_macos: bool) -> str:
    """
    Evaluate the one `${{ ... }}` exclude expression for a given event/input.

    GitHub's `&&`/`||` return an operand (not a bool) exactly like Python's `and`/`or`,
    so a literal translation reproduces the `cond && '' || x` pitfall faithfully.
    """
    inner = re.fullmatch(r"\$\{\{ (.+) \}\}", expression)
    assert inner is not None, f"not a single ${{{{ }}}} expression: {expression!r}"
    python = (
        inner.group(1)
        .replace("inputs.skip-macos-tests", "skip_macos")
        .replace("github.event_name", "event_name")
        .replace("&&", " and ")
        .replace("||", " or ")
    )
    assert re.fullmatch(r"[\w\s()!='\-]+", python), f"unexpected syntax: {python!r}"
    result = eval(  # noqa: S307
        python, {"__builtins__": {}}, {"skip_macos": skip_macos, "event_name": event_name}
    )
    assert isinstance(result, str)
    return result


@pytest.mark.parametrize(
    ("event_name", "skip_macos", "expected"),
    [
        ("push", False, "macos-latest"),
        ("pull_request", False, "macos-latest"),
        ("workflow_call", True, "macos-latest"),  # release.yml on a tag push
        ("workflow_dispatch", True, "macos-latest"),  # release.yml dry run
        ("schedule", False, ""),
        ("workflow_dispatch", False, ""),  # manual run of ci.yml itself
    ],
    ids=["push", "pr", "release-call", "release-dry-run", "schedule", "manual-dispatch"],
)
def test_macos_exclude_expression_by_event(
    event_name: str, skip_macos: bool, expected: str
) -> None:
    """The exclude must yield 'macos-latest' except on schedule/manual dispatch."""
    (expression,) = (_MACOS_EXCLUDE["os"],)
    assert _eval_exclude_os(expression, event_name, skip_macos) == expected


def test_pyproject_requires_python_floor_matches_helper() -> None:
    """
    Pin `_requires_python_floor`'s parse against the real pyproject.toml.

    A change to the `requires-python` shape (e.g. a pinned upper bound like
    ">=3.12,<3.15") is caught here with a clear message rather than as an
    opaque `AssertionError` inside the main matrix test.
    """
    assert _requires_python_floor() == "3.11"


# ---------------------------------------------------------------------------
# Coverage for the other places the 2026-09 `>=3.12` -> `>=3.11` drop touched:
# uv.lock's own header, the genekit git-tag pin, the tomli extra that `uv
# lock` newly restored, and meadowlark.pyw's docstring (which drifted silently
# once already -- it still said "Python 3.10+" under the old `>=3.12` floor).
# ---------------------------------------------------------------------------


def _uv_lock_packages() -> list[dict]:
    with (_REPO_ROOT / "uv.lock").open("rb") as handle:
        return tomllib.load(handle)["package"]


def _uv_lock_package(name: str) -> dict:
    matches = [pkg for pkg in _uv_lock_packages() if pkg["name"] == name]
    assert len(matches) == 1, (
        f"expected exactly one uv.lock [[package]] named {name!r}, found {len(matches)}"
    )
    return matches[0]


def _genekit_tag_version(tag: str) -> str:
    """Extract the `X.Y.Z` version genekit's `py-vX.Y.Z` release tag implies."""
    match = re.fullmatch(r"py-v(\d+\.\d+\.\d+)", tag)
    assert match is not None, f"genekit tag {tag!r} is not the expected 'py-vX.Y.Z' shape"
    return match.group(1)


def _genekit_pin_mismatch(tag: str, locked_version: str) -> str | None:
    """None if `tag` and `locked_version` agree; else a description of the drift."""
    expected = _genekit_tag_version(tag)
    if expected == locked_version:
        return None
    return f"tag {tag!r} implies version {expected!r} but uv.lock has {locked_version!r}"


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("py-v0.2.2", "0.2.2"),
        ("py-v0.1.0", "0.1.0"),
        ("py-v10.20.30", "10.20.30"),
        ("py-v0.0.0", "0.0.0"),
    ],
    ids=["nominal", "prior-pin", "multi-digit", "all-zero"],
)
def test_genekit_tag_version_boundary_values(tag: str, expected: str) -> None:
    assert _genekit_tag_version(tag) == expected


@pytest.mark.parametrize(
    "bad_tag",
    ["v0.2.2", "py-0.2.2", "py-v0.2", "py-v0.2.2.1", "py-vX.Y.Z", "", "py-v0.2.2 "],
    ids=[
        "missing-py-prefix",
        "missing-v",
        "two-component",
        "four-component",
        "non-numeric",
        "empty",
        "trailing-space",
    ],
)
def test_genekit_tag_version_rejects_malformed_tags(bad_tag: str) -> None:
    with pytest.raises(AssertionError, match="not the expected"):
        _genekit_tag_version(bad_tag)


def test_genekit_pin_mismatch_detects_real_drift() -> None:
    """Proves `_genekit_pin_mismatch`'s failing path fires, not just its passing one."""
    assert _genekit_pin_mismatch("py-v0.2.2", "0.2.2") is None
    drift = _genekit_pin_mismatch("py-v0.2.2", "0.2.1")
    assert drift is not None
    assert "0.2.2" in drift
    assert "0.2.1" in drift


def test_genekit_lock_version_matches_pyproject_tag() -> None:
    """
    pyproject.toml pins genekit by git tag; uv.lock records the resolved version.

    `uv sync --locked` already enforces these cannot diverge in CI (a full
    dependency resolution), but this is the same guarantee at pytest speed
    with a message that names the actual drift.
    """
    with (_REPO_ROOT / "pyproject.toml").open("rb") as handle:
        pyproject = tomllib.load(handle)
    tag = pyproject["tool"]["uv"]["sources"]["genekit"]["tag"]
    mismatch = _genekit_pin_mismatch(tag, _uv_lock_package("genekit")["version"])
    assert mismatch is None, f"pyproject.toml/uv.lock genekit pin drifted: {mismatch}"


def test_uv_lock_requires_python_matches_pyproject_floor() -> None:
    """
    uv.lock's own top-level `requires-python` header must match the floor too.

    That header is separate from the per-package `python_full_version`
    markers below it. `uv lock --check` (run manually per the implementation
    handoff) already enforces this; pin it here too so a local `pytest` run
    catches a lock/pyproject drift without needing a network-touching
    `uv lock --check` first.
    """
    with (_REPO_ROOT / "uv.lock").open("rb") as handle:
        lock = tomllib.load(handle)
    assert lock["requires-python"] == f">={_requires_python_floor()}"


def _coverage_toml_extra_tomli_marker() -> str:
    toml_extra = _uv_lock_package("coverage")["optional-dependencies"]["toml"]
    tomli_entries = [dep for dep in toml_extra if dep["name"] == "tomli"]
    assert len(tomli_entries) == 1, (
        "expected exactly one 'tomli' entry in coverage's [package.optional-dependencies] "
        f"'toml' extra, found {len(tomli_entries)} -- coverage's own extras reshaped."
    )
    marker = tomli_entries[0].get("marker")
    assert marker is not None, (
        "coverage's toml extra now pulls tomli unconditionally (no marker) -- this is the "
        "exact 'tomli appeared newly in uv.lock' change the 3.11-floor handoff flagged as "
        "needing a second look; confirm it is still meant to be marker-gated."
    )
    return marker


def test_coverage_toml_extra_still_declares_tomli_with_a_marker() -> None:
    assert _coverage_toml_extra_tomli_marker() == "python_full_version <= '3.11'"


@pytest.mark.parametrize(
    ("python_full_version", "tomli_installs"),
    [
        ("3.10.9", True),  # below this repo's floor, but the marker's own boundary
        ("3.11.0", True),  # exact floor patch: the one case where tomli DOES install
        ("3.11.1", False),  # just above 3.11.0 -- PEP 440 "3.11" == "3.11.0"
        ("3.11.13", False),  # the real interpreter version this repo's CI installs
        ("3.11.99", False),
        ("3.12.0", False),
    ],
    ids=[
        "below-floor",
        "at-floor-exact-patch-zero",
        "just-above-floor-patch",
        "nominal-3.11-patch",
        "just-below-3.12",
        "next-minor",
    ],
)
def test_coverage_toml_extra_tomli_marker_boundary(
    python_full_version: str,
    tomli_installs: bool,
) -> None:
    """
    Pin the exact boundary the implementation handoff reasoned about by hand.

    `python_full_version <= '3.11'` only matches the literal `3.11.0` patch
    (PEP 440 treats `3.11` as `3.11.0`), so real 3.11.x runners -- which are
    never bare `.0` in practice -- never actually install tomli. This proves
    that reasoning against the real marker string in uv.lock rather than
    trusting the handoff's prose, so a future `coverage`/`pytest-cov` bump
    that reshapes the marker (the handoff's own "worth a second look" note)
    fails this test instead of silently changing behavior.
    """
    marker = Marker(_coverage_toml_extra_tomli_marker())
    assert marker.evaluate({"python_full_version": python_full_version}) is tomli_installs


def test_meadowlark_pyw_docstring_floor_matches_pyproject() -> None:
    """
    Regression guard: this exact drift already happened once.

    Before this 3.11-floor change, `meadowlark.pyw`'s module docstring said
    "Python 3.10+" while `pyproject.toml` already said `>=3.12` -- stale
    prose nobody noticed because nothing checked it. Parses the floor back
    out of `requires-python` so the two cannot silently diverge again.
    """
    docstring = (_REPO_ROOT / "meadowlark.pyw").read_text(encoding="utf-8")
    match = re.search(r"^- Python (\d+\.\d+)\+$", docstring, re.MULTILINE)
    assert match is not None, "meadowlark.pyw docstring no longer has a '- Python X.Y+' line"
    assert match.group(1) == _requires_python_floor()


def test_developer_guide_prerequisite_floor_matches_pyproject() -> None:
    """Developer Setup said 'Python ≥ 3.10' long after the floor moved to 3.11."""
    guide = (_REPO_ROOT / "docs" / "DEVELOPING.md").read_text(encoding="utf-8")
    match = re.search(r"\*\*Python ≥ (\d+\.\d+)\*\*", guide)
    assert match is not None, "DEVELOPING.md Prerequisites lost its '**Python ≥ X.Y**' line"
    assert match.group(1) == _requires_python_floor()


def test_basedpyright_python_version_matches_pyproject_floor() -> None:
    """
    The type checker must judge code against the oldest supported interpreter.

    Without the pin basedpyright assumes the interpreter it runs on (3.14 in dev
    and CI), so a 3.12+-only stdlib name or syntax would type-check clean and
    then break the 3.11 leg at runtime.
    """
    with (_REPO_ROOT / "pyproject.toml").open("rb") as handle:
        checker = tomllib.load(handle)["tool"]["basedpyright"]
    assert checker["pythonVersion"] == _requires_python_floor()


def test_basedpyright_is_declared_in_the_dev_dependency_group() -> None:
    """
    `uv run --no-sync basedpyright` only works if the locked dev group installs it.

    Dropping it from `[dependency-groups].dev` would leave local `uv run` tolerant
    (it can fetch ad hoc) while CI's `--no-sync` run dies with "command not found".
    """
    with (_REPO_ROOT / "pyproject.toml").open("rb") as handle:
        dev_group = tomllib.load(handle)["dependency-groups"]["dev"]
    names = [re.split(r"[<>=!~\s\[;]", dep, maxsplit=1)[0] for dep in dev_group]
    assert "basedpyright" in names, f"basedpyright missing from the dev group: {names}"


def test_ci_typecheck_job_syncs_full_dev_env_then_runs_basedpyright() -> None:
    """
    The `typecheck` job must install everything, then actually invoke basedpyright.

    Two silent failure modes: a job that never runs basedpyright (green no-op), and
    a lint-style slim sync that skips PyQt6/yt-dlp/genekit, which makes every import
    unresolved so the frozen baseline no longer matches. `--no-sync` on the run line
    is only safe if a prior step did the full `--locked --group dev` sync.
    """
    workflow = (_REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    start = re.search(r"^  typecheck:$", workflow, re.MULTILINE)
    assert start is not None, "no '  typecheck:' job key found in ci.yml"
    following = re.search(r"^  \w[\w-]*:$", workflow[start.end() :], re.MULTILINE)
    end = start.end() + following.start() if following else len(workflow)
    job = workflow[start.start() : end]

    sync = re.search(r"^\s*(?:- )?run: (uv sync .*)$", job, re.MULTILINE)
    assert sync is not None, "typecheck job has no `uv sync` step"
    for required in ("--locked", "--group dev"):
        assert required in sync.group(1), f"typecheck sync lacks {required!r}: {sync.group(1)}"
    for forbidden in ("--no-dev", "--only-group", "--no-install"):
        assert forbidden not in sync.group(1), f"typecheck sync uses {forbidden!r}"

    run = re.search(r"^\s*(?:- )?run: uv run (?:--no-sync )?basedpyright\s*$", job, re.MULTILINE)
    assert run is not None, "typecheck job never runs `uv run basedpyright`"
    assert sync.start() < run.start(), "basedpyright runs before the dependency sync"


def test_no_workflow_carries_dead_private_genekit_auth() -> None:
    """
    Guard: no workflow carries the dead private-genekit auth step (the repo is public).

    A `GENEKIT_TOKEN` PAT or a global github.com `insteadOf` rewrite has no purpose.

    The rewrite is also a trap: it applies to *every* github.com URL, so once the
    now-unused secret is deleted it would inject an empty token into every clone.
    """
    workflows = sorted((_REPO_ROOT / ".github" / "workflows").glob("*.yml"))
    assert workflows, "no workflow files found"
    offenders = [
        f"{path.name}: {needle}"
        for path in workflows
        for needle in ("GENEKIT_TOKEN", "insteadOf")
        if needle in path.read_text(encoding="utf-8")
    ]
    assert not offenders, f"dead private-genekit auth crept back into CI: {offenders}"
