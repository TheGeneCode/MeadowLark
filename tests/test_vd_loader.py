"""Tests for the ``tests/_vd_loader`` helpers that bind ``src.window_*`` modules."""

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest

from tests import _vd_loader
from tests._vd_loader import (
    MEADOWLARK_PYW,
    MeadowlarkPywFinder,
    import_vid_module,
    install_meadowlark_finder,
    meadowlark_spec,
    owner_module,
    window_module,
)


@pytest.fixture(scope="module")
def vd():
    return import_vid_module()


def test_owner_module_follows_moved_method(vd) -> None:
    mod = owner_module(vd, "_populate_resolution_grid")
    assert mod.__name__ == "src.window_layout"
    assert mod is vd._window_modules["src.window_layout"]


def test_owner_module_returns_vd_for_unmoved_method(vd) -> None:
    assert owner_module(vd, "request_detected") is vd


@pytest.mark.parametrize(
    "method",
    ["_filter_audio_playlist_urls", "_on_podcast_check_finished", "_hourly_podcast_check"],
)
def test_owner_module_podcast_check_methods(vd, method: str) -> None:
    assert owner_module(vd, method).__name__ == "src.window_podcast_check"


def test_label_from_comments_lives_in_podcast_check(vd) -> None:
    mod = window_module(vd, "podcast_check")
    assert hasattr(mod, "_label_from_comments")
    if "_label_from_comments" in vars(vd):
        assert vd._label_from_comments is mod._label_from_comments


def test_window_module_is_the_one_mywindow_uses(vd) -> None:
    mixin = next(c for c in vd.MyWindow.__mro__ if c.__name__ == "LayoutMixin")
    assert vars(window_module(vd, "layout"))["LayoutMixin"] is mixin


def test_loader_restores_sys_modules(vd) -> None:
    before = sys.modules.get("src.window_layout")
    import_vid_module()
    assert sys.modules.get("src.window_layout") is before
    assert sys.modules["yt_dlp"].__name__ == "yt_dlp"
    assert not hasattr(sys.modules["yt_dlp"], "_fake_marker")
    assert sys.modules["yt_dlp"].__file__ is not None


def test_window_module_unknown_name_raises(vd) -> None:
    with pytest.raises(KeyError):
        window_module(vd, "nope")


@pytest.mark.parametrize(
    "method",
    [
        "_create_podcast_status_table",
        "_show_podcast_status",
        "_on_podcast_status_dialog_destroyed",
        "_cache_put",
        "_cache_get_fresh",
        "_on_podcast_status_context_menu",
        "_guarded_status_action",
        "_open_latest_for_row",
        "_resolve_latest_via_ytdlp",
        "_try_open_default_browser",
        "_get_brave_controller",
        "_open_url_in_browser",
        "_refresh_podcast_status_dialog",
        "_download_podcast_now_action",
    ],
)
def test_owner_module_podcast_status_methods(vd, method: str) -> None:
    assert owner_module(vd, method).__name__ == "src.window_podcast_status"


def test_class_attributes_still_resolve_on_mywindow(vd) -> None:
    assert vd.MyWindow.CACHE_TTL_SECONDS == 6 * 60 * 60
    assert vd.MyWindow._BRAVE_PATHS


def test_patch_on_mywindow_shadows_mixin_method(vd) -> None:
    from unittest.mock import patch

    with patch.object(vd.MyWindow, "_cache_get_fresh", return_value="x"):
        assert vd.MyWindow._cache_get_fresh(None, "u") == "x"
    assert vd.MyWindow._cache_get_fresh.__module__ == "src.window_podcast_status"


@pytest.mark.parametrize(
    "method",
    ["_pending_deps", "_download_pending_now", "_retry_failed_downloads", "_show_history"],
)
def test_owner_module_download_list_methods(vd, method: str) -> None:
    assert owner_module(vd, method).__name__ == "src.window_download_lists"


def test_enabled_heights_patch_targets_differ_per_method(vd) -> None:
    from unittest.mock import patch

    grid = owner_module(vd, "_populate_resolution_grid")
    pending = owner_module(vd, "_download_pending_now")
    assert grid.__name__ == "src.window_layout"
    assert pending.__name__ == "src.window_download_lists"
    assert grid is not pending
    original = pending.enabled_heights
    with patch.object(grid, "enabled_heights", lambda: ["patched"]):
        assert pending.enabled_heights is original


@pytest.mark.parametrize("method", ["reload_settings", "_on_app_update_result", "do_updates"])
def test_owner_module_settings_methods(vd, method: str) -> None:
    assert owner_module(vd, method).__name__ == "src.window_settings"


_TRACKED = ("yt_dlp", "yt_dlp.utils", "src.download_executor", "src.ydl_utils", "vd")


def _snapshot() -> tuple[dict, dict]:
    mods = {n: sys.modules.get(n) for n in _TRACKED}
    return mods, dict(_vd_loader._window_mods())


def _assert_unchanged(before: tuple[dict, dict]) -> None:
    mods, window = before
    for n in _TRACKED:
        assert sys.modules.get(n) is mods[n], n
    assert _vd_loader._window_mods() == window
    assert sys.modules["yt_dlp"].__spec__ is not None


def test_failed_exec_restores_sys_modules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broken = tmp_path / "broken.pyw"
    broken.write_text('raise RuntimeError("boom")\n', encoding="utf-8")
    monkeypatch.setattr(_vd_loader, "MEADOWLARK_PYW", broken)
    before = _snapshot()
    with pytest.raises(RuntimeError, match="boom"):
        import_vid_module()
    _assert_unchanged(before)


def test_failed_spec_build_restores_sys_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(name: str) -> None:
        msg = f"no spec for {name}"
        raise ImportError(msg)

    monkeypatch.setattr(_vd_loader, "meadowlark_spec", _boom)
    before = _snapshot()
    with pytest.raises(ImportError):
        import_vid_module()
    _assert_unchanged(before)


def test_meadowlark_spec_works_without_pyw_suffix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(importlib._bootstrap_external, "SOURCE_SUFFIXES", [".py"])  # pyright: ignore[reportAttributeAccessIssue]
    assert importlib.util.spec_from_file_location("x", MEADOWLARK_PYW) is None
    spec = meadowlark_spec("x")
    assert isinstance(spec.loader, importlib.machinery.SourceFileLoader)
    assert spec.origin == str(MEADOWLARK_PYW)


def test_finder_only_claims_top_level_meadowlark() -> None:
    finder = MeadowlarkPywFinder()
    assert finder.find_spec("meadowlark", None) is not None
    assert finder.find_spec("meadowlark.x", None) is None
    assert finder.find_spec("other", None) is None
    assert finder.find_spec("meadowlark", ["somepath"]) is None


def test_finder_installed_once_at_end() -> None:
    install_meadowlark_finder()
    install_meadowlark_finder()
    ours = [i for i, f in enumerate(sys.meta_path) if isinstance(f, MeadowlarkPywFinder)]
    assert len(ours) == 1
    path_finders = [i for i, f in enumerate(sys.meta_path) if f is importlib.machinery.PathFinder]
    assert all(ours[0] > i for i in path_finders)
