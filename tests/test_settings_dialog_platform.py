"""`_get_windows_release` must branch on `sys.platform` so it runs (and type-checks) everywhere."""

import platform
import sys
from types import SimpleNamespace

import pytest

from src.settings_dialog import _get_windows_release


def test_get_windows_release_non_windows_returns_platform_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []

    def _boom() -> None:
        calls.append(1)
        msg = "getwindowsversion must not be called off Windows"
        raise AssertionError(msg)

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "getwindowsversion", _boom, raising=False)
    monkeypatch.setattr(platform, "release", lambda: "6.8.0")

    assert _get_windows_release() == "6.8.0"
    assert calls == []


@pytest.mark.parametrize(
    ("build", "expected"),
    [(21999, "10"), (22000, "11")],
    ids=["last-win10-build", "first-win11-build"],
)
def test_get_windows_release_win11_build_boundary(
    monkeypatch: pytest.MonkeyPatch,
    build: int,
    expected: str,
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(
        sys,
        "getwindowsversion",
        lambda: SimpleNamespace(build=build),
        raising=False,
    )
    monkeypatch.setattr(platform, "release", lambda: "10")

    assert _get_windows_release() == expected
