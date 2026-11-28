"""
Shared meadowlark.pyw module-loader shim.

Used by tests needing a real ``MyWindow`` bound to a stubbed ``yt_dlp``.
"""

import importlib.abc
import importlib.machinery
import importlib.util
import sys
import types
from collections.abc import Sequence
from pathlib import Path
from typing import Final


def _restore_module(name: str, mod: types.ModuleType | None) -> None:
    """
    Restore (or remove) a saved module and its parent-package attribute.

    exec_module re-imports popped submodules under the fake yt_dlp and rebinds
    them on their parent package (e.g. src.ydl_utils on src).  Restoring only
    sys.modules leaves a stale fake-bound attribute that breaks mock.patch
    targets resolved via getattr-walk like "src.ydl_utils.yt_dlp.YoutubeDL".
    """
    if mod is None:
        sys.modules.pop(name, None)
        return
    sys.modules[name] = mod
    parent_name, _, child = name.rpartition(".")
    if parent_name:
        parent = sys.modules.get(parent_name)
        if parent is not None:
            setattr(parent, child, mod)


# ``src.window_*`` modules with no yt_dlp tie: tests patch them directly via ``sys.modules``,
# so re-importing them per load would leave ``vd`` bound to a different module object.
_WINDOW_NON_MIXINS = frozenset({"src.window_base", "src.window_geometry"})


def _window_mods() -> dict[str, types.ModuleType]:
    """Snapshot loaded ``src.window_*`` mixin modules (those that may bind the fake yt_dlp)."""
    return {
        n: m
        for n, m in sys.modules.items()
        if n.startswith("src.window_") and n not in _WINDOW_NON_MIXINS
    }


MEADOWLARK_PYW: Final[Path] = Path(__file__).resolve().parent.parent / "meadowlark.pyw"


def meadowlark_spec(name: str) -> importlib.machinery.ModuleSpec:
    """
    Return a spec that loads meadowlark.pyw as module *name* on every OS.

    ``.pyw`` is in importlib.machinery.SOURCE_SUFFIXES only when os.name == "nt", so
    without an explicit loader spec_from_file_location returns None on Linux/macOS.
    Reads MEADOWLARK_PYW at call time so tests can point it at a broken file.
    """
    path = MEADOWLARK_PYW
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_file_location(name, path, loader=loader)
    if spec is None:  # unreachable with an explicit loader; keeps the type non-Optional
        msg = f"cannot build a module spec for {path}"
        raise ImportError(msg)
    return spec


class MeadowlarkPywFinder(importlib.abc.MetaPathFinder):
    """Resolve top-level ``import meadowlark`` to meadowlark.pyw where .pyw is no source suffix."""

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None = None,
        target: types.ModuleType | None = None,
    ) -> importlib.machinery.ModuleSpec | None:
        """Return the meadowlark.pyw spec for top-level ``meadowlark``; None otherwise."""
        del target  # MetaPathFinder protocol parameter; unused
        if fullname != "meadowlark" or path is not None:
            return None
        return meadowlark_spec(fullname)


def install_meadowlark_finder() -> None:
    """
    Append one MeadowlarkPywFinder to the END of sys.meta_path (idempotent).

    Appending after PathFinder leaves Windows unchanged: there PathFinder finds the
    .pyw first and this finder is never consulted.
    """
    if not any(isinstance(f, MeadowlarkPywFinder) for f in sys.meta_path):
        sys.meta_path.append(MeadowlarkPywFinder())


def _make_fake_yt_dlp() -> tuple[types.ModuleType, types.ModuleType]:
    """Build the stub ``yt_dlp`` package and its ``yt_dlp.utils`` (not yet installed)."""
    fake = types.ModuleType("yt_dlp")

    class _Dummy:
        def __init__(self, opts: dict) -> None:
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> bool:
            return False

        def extract_info(self, url: str, download: bool = False) -> dict:
            raise RuntimeError("unpatched DummyYDL invoked")

    fake.YoutubeDL = _Dummy
    utils_mod = types.ModuleType("yt_dlp.utils")

    class DownloadError(Exception):
        pass

    class ExtractorError(Exception):
        pass

    class MaxDownloadsReached(Exception):
        pass

    utils_mod.DownloadError = DownloadError
    utils_mod.ExtractorError = ExtractorError
    utils_mod.MaxDownloadsReached = MaxDownloadsReached
    return fake, utils_mod


# Entries import_vid_module swaps or pops for the duration of one load.
_SWAPPED_MODULES = ("yt_dlp", "yt_dlp.utils", "src.download_executor", "src.ydl_utils")


def import_vid_module(*, preimport: tuple[str, ...] = ("src.playlist_entry",)) -> types.ModuleType:
    """
    Load meadowlark.pyw as module ``vd`` against a stubbed ``yt_dlp``; restore sys.modules.

    Invariant: nothing mutates sys.modules before the ``try``, and the ``finally`` restores
    every swapped entry (plus ``vd`` itself when loading fails). A leak here surfaces as
    unrelated failures in later test files, never in the one that leaked.
    """
    # src.playlist_entry needs the real yt_dlp.extractor tree, which the fake below lacks;
    # cache it under the real package so meadowlark.pyw's import of it reuses that.
    for name in preimport:
        importlib.import_module(name)
    fake, utils_mod = _make_fake_yt_dlp()
    saved = {n: sys.modules.get(n) for n in (*_SWAPPED_MODULES, "vd")}
    # src.window_* mixins must be re-imported under the fake yt_dlp too (window_base has no
    # yt_dlp dependency, so it is shared).
    old_window_mods = _window_mods()
    loaded = False
    try:
        sys.modules["yt_dlp"] = fake
        sys.modules["yt_dlp.utils"] = utils_mod
        sys.modules.pop("src.download_executor", None)
        sys.modules.pop("src.ydl_utils", None)
        for n in old_window_mods:
            sys.modules.pop(n, None)

        repo_root = str(MEADOWLARK_PYW.parent)
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)

        spec = meadowlark_spec("vd")
        vd = importlib.util.module_from_spec(spec)
        sys.modules["vd"] = vd
        assert spec.loader is not None  # meadowlark_spec always sets a loader
        spec.loader.exec_module(vd)
        # Capture the mixin modules vd was built against before sys.modules is restored, so
        # tests can patch the globals moved methods actually read (see owner_module).
        vars(vd)["_window_modules"] = _window_mods()
        loaded = True
    finally:
        for n in _SWAPPED_MODULES:
            _restore_module(n, saved[n])
        if not loaded:
            _restore_module("vd", saved["vd"])
        new_window_names = [n for n in _window_mods() if n not in old_window_mods]
        src_pkg = sys.modules.get("src")
        for n in new_window_names:
            _restore_module(n, None)
            if src_pkg is not None:
                child = n.rpartition(".")[2]
                if child in vars(src_pkg):
                    delattr(src_pkg, child)
        for n, m in old_window_mods.items():
            _restore_module(n, m)
    return vd


def owner_module(vd: types.ModuleType, method: str) -> types.ModuleType:
    """
    Return the module whose globals ``vd.MyWindow.<method>`` resolves names in.

    Patch through this instead of ``vd`` so a test keeps targeting the right module when a
    method moves into a ``src.window_*`` mixin.
    """
    func = getattr(vd.MyWindow, method)
    name = func.__module__
    if name == vd.__name__:
        return vd
    return vd._window_modules[name]


def window_module(vd: types.ModuleType, name: str) -> types.ModuleType:
    """Return the ``src.window_<name>`` module ``vd`` was loaded against."""
    return vd._window_modules[f"src.window_{name}"]


def _make_dummy_win(vd: types.ModuleType, *, cache: dict | None = None):
    """Return a DummyWin instance wired to real MyWindow helpers."""

    class DummyWin:
        _podcast_latest_url_cache: dict = {}
        CACHE_TTL_SECONDS = vd.MyWindow.CACHE_TTL_SECONDS

        def _check_sponsorblock_for_video_id(self, vid: str) -> bool:
            return False

        def _cache_put(
            self,
            url: str,
            latest_url: str | None,
            latest_ts: int | None,
        ) -> None:
            pass  # no-op; individual tests override or inspect the real impl

        _episode_already_archived = vd.MyWindow._episode_already_archived
        _skip_if_update_episode = vd.MyWindow._skip_if_update_episode
        _skip_if_short_duration = vd.MyWindow._skip_if_short_duration
        _classify_episode_by_age = vd.MyWindow._classify_episode_by_age

    win = DummyWin()
    win._podcast_latest_url_cache = cache if cache is not None else {}
    return win
