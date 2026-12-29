"""Tests for skipping videos that are known, and still shown, to be unavailable (backlog #31)."""

import logging
from collections import ChainMap
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from queue import Queue
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from src.failed_downloads import FailureHook, save_failed_downloads
from src.match_filter import build_match_filter
from src.podcast_helpers import MAX_LOOKAHEAD, fetch_latest_accessible_entry
from src.qyt import QLogger, QYTQueue
from src.unavailable_videos import RETRY_AFTER, is_still_withheld, known_unavailable_ids
from tests._vd_loader import import_vid_module, owner_module, window_module

_VID = "L2xdoQIJ78A"
_NOW = datetime(2026, 12, 28, 12, 0, 0).astimezone()
_PRIVATE = "Video unavailable. This video is private"
_MEMBERS = "This video is available to this channel's members on level: X. Join this channel"
_REMOVED = "Video unavailable. This video has been removed by the uploader"


def _record(error: str = _PRIVATE, age: timedelta = timedelta(days=1)) -> dict[str, Any]:
    url = f"https://www.youtube.com/watch?v={_VID}"
    failed_at = (_NOW - age).strftime("%Y-%m-%d %H:%M:%S")
    return {"key": url, "urls": [url], "error": error, "failed_at": failed_at}


@pytest.mark.parametrize("error", [_PRIVATE, _MEMBERS, _REMOVED])
def test_withheld_failures_are_known(error: str) -> None:
    assert known_unavailable_ids([_record(error)], _NOW) == {_VID}


@pytest.mark.parametrize(
    "error",
    [
        "HTTP Error 403: Forbidden",
        "Requested format is not available",
        # The title is quoted in run-level text and must not decide the category.
        "Error downloading 'My private video' (site: youtube, type: 1080): HTTP Error 403",
        "",
    ],
)
def test_other_failures_are_never_known(error: str) -> None:
    assert known_unavailable_ids([_record(error)], _NOW) == frozenset()


def test_failure_expires_after_retry_window() -> None:
    second = timedelta(seconds=1)
    assert known_unavailable_ids([_record(age=RETRY_AFTER - second)], _NOW) == {_VID}
    assert known_unavailable_ids([_record(age=RETRY_AFTER)], _NOW) == frozenset()
    # Clock set back: a timestamp far in the future is not a skip without end.
    assert known_unavailable_ids([_record(age=-RETRY_AFTER)], _NOW) == frozenset()


@pytest.mark.parametrize("failed_at", [None, 5, "", "yesterday"])
def test_unreadable_failed_at_is_not_known(failed_at: object) -> None:
    assert known_unavailable_ids([{**_record(), "failed_at": failed_at}], _NOW) == frozenset()


@pytest.mark.parametrize(
    ("entry", "withheld"),
    [
        ({"title": None}, True),
        ({"title": f"youtube video #{_VID}"}, True),
        ({"title": "[Deleted video]"}, True),
        ({"title": "Part 56", "availability": "subscriber_only"}, True),
        ({"title": "Part 56", "availability": None}, False),
        ({"title": "Private video games of 2026", "availability": "public"}, False),
    ],
)
def test_is_still_withheld(entry: dict[str, Any], withheld: bool) -> None:
    assert is_still_withheld({"id": _VID, **entry}) is withheld


def _filter(known: frozenset[str] = frozenset({_VID})) -> Callable[..., str | None]:
    return build_match_filter("1080playlists", MagicMock(), MagicMock(), known_unavailable=known)


def test_filter_skips_known_entry_only_while_withheld() -> None:
    # yt-dlp passes a ChainMap for flat entries.
    withheld = ChainMap({"id": _VID, "title": None})
    assert _VID in (_filter()(withheld, incomplete=True) or "")
    assert _filter(frozenset())(withheld, incomplete=True) is None
    assert _filter()({"id": _VID, "title": "Now public"}, incomplete=True) is None


def test_filter_never_skips_a_video_that_was_extracted() -> None:
    """After extraction yt-dlp passes ``_format_fields``: truthy, but not True."""
    members = {"id": _VID, "title": "Part 56", "availability": "subscriber_only"}
    assert _filter()(members, incomplete={"format_id", "url"}) is None
    assert _filter()(members, incomplete=False) is None


def test_run_summary_counts_failed_and_skipped() -> None:
    queue_obj = QYTQueue(Queue())
    messages: list[str] = []
    queue_obj.message_changed.connect(messages.append)

    def _execute(_urls: list, opts: dict) -> tuple[bool, str]:
        opts["match_filter"]({"id": _VID, "title": None}, incomplete=True)
        opts["logger"].error(f"ERROR: [youtube] aaaaaaaaaaa: {_PRIVATE}")
        opts["logger"].error("ERROR: [youtube] bbbbbbbbbbb: HTTP Error 403: Forbidden")
        return True, ""

    queue_obj.executor.execute = _execute  # type: ignore[method-assign]
    options = {"ignoreerrors": True, "logger": MagicMock(), "match_filter": _filter()}
    queue_obj.download(["u"], options)
    assert [m for m in messages if "1 failed, 1 skipped" in m]


def test_no_summary_without_unavailable_videos() -> None:
    hook = FailureHook({}, on_failure=MagicMock())
    hook.record_log_error("ERROR: [youtube] bbbbbbbbbbb: HTTP Error 403: Forbidden")
    assert hook.unavailable_summary() is None


@pytest.mark.parametrize(
    ("line", "level"),
    [
        (f"ERROR: [youtube] {_VID}: {_PRIVATE}", logging.WARNING),
        (f"ERROR: [youtube] {_VID}: HTTP Error 403: Forbidden", logging.ERROR),
        ("Error downloading 'My private video' (site: youtube): HTTP Error 403", logging.ERROR),
    ],
)
def test_qlogger_level(line: str, level: int, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger="src.qyt"):
        QLogger(Queue()).error(line)
    assert [r.levelno for r in caplog.records] == [level]


def _probe(entries: list[dict[str, Any]]) -> Any:
    """Fake extract_playlist_info that slices like yt-dlp's ``playlist_items``."""

    def _extract(_url: str, extra_opts: dict[str, str]) -> dict[str, Any]:
        n = int(extra_opts["playlist_items"])
        return {"title": "Show", "entries": entries[n - 1 : n]}

    return patch("src.podcast_helpers.extract_playlist_info", side_effect=_extract)


def _withheld(vid: str) -> dict[str, Any]:
    return {"id": vid, "title": f"youtube video #{vid}"}


def test_podcast_uses_previous_episode_while_latest_is_withheld() -> None:
    with _probe([_withheld(_VID), {"id": "older", "title": "Episode 1"}]):
        entries, skipped, _ = fetch_latest_accessible_entry("u", {_VID})
        assert ([e["id"] for e in entries], skipped) == (["older"], True)
        # Not known yet: queued once, so the failure gets recorded.
        entries, skipped, _ = fetch_latest_accessible_entry("u")
        assert ([e["id"] for e in entries], skipped) == ([_VID], False)


def test_podcast_takes_known_episode_once_public() -> None:
    with _probe([{"id": _VID, "title": "Episode 2"}]):
        entries, skipped, _ = fetch_latest_accessible_entry("u", {_VID})
    assert ([e["id"] for e in entries], skipped) == ([_VID], False)


@pytest.mark.parametrize("count", [1, MAX_LOOKAHEAD])
def test_podcast_with_only_withheld_episodes_is_not_an_error(count: int) -> None:
    ids = [f"dead{i}" for i in range(count)]
    with _probe([_withheld(v) for v in ids]):
        entries, skipped, info = fetch_latest_accessible_entry("u", set(ids))
    assert (entries, skipped, info["title"]) == ([], True, "Show")


@pytest.fixture(scope="module")
def vd() -> ModuleType:
    return import_vid_module()


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point the loader at a real store holding one fresh private-video failure."""
    path = tmp_path / "failed_downloads.json"
    failed_at = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    save_failed_downloads(path, [{**_record(), "failed_at": failed_at, "source": "720playlists"}])
    monkeypatch.setattr("src.unavailable_videos.FAILED_DOWNLOADS_FILE", path)
    return path


def test_status_row_for_podcast_with_nothing_accessible(
    vd: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    pc = owner_module(vd, "_filter_audio_playlist_urls")
    monkeypatch.setattr(pc, "load_playlist_comments_for_source", lambda _source: {})
    fetch = MagicMock(return_value=([], True, {"title": "Show"}))
    monkeypatch.setattr(pc, "fetch_latest_accessible_entry", fetch)

    to_download, pending, had_error, messages, statuses = vd.MyWindow._filter_audio_playlist_urls(
        MagicMock(), ["u"], {}, known_unavailable={_VID}
    )

    fetch.assert_called_once_with("u", {_VID})
    assert (to_download, pending, had_error) == ([], [], False)
    assert [s["status"] for s in statuses] == ["Unavailable"]
    assert messages == ["Latest episodes for podcast u are all unavailable"]


@pytest.mark.usefixtures("store")
def test_podcast_check_worker_receives_stored_ids(
    vd: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    pc = owner_module(vd, "_setup_podcast_check")
    monkeypatch.setattr(pc, "QThread", MagicMock())
    win = MagicMock(_podcast_check_running=False)

    vd.MyWindow._setup_podcast_check(win, ["u"], {})
    run_check = win._PodcastCheckWorker.call_args.args[0]
    run_check(["u"], {})

    win._filter_audio_playlist_urls.assert_called_once_with(["u"], {}, known_unavailable={_VID})


@pytest.mark.usefixtures("store")
def test_download_now_passes_stored_ids(vd: ModuleType) -> None:
    win = MagicMock(_podcast_last_statuses=[{"url": "u"}])
    win._create_download_context.return_value = (None, None, {})
    win.get_options.return_value = {"format": "bestaudio"}
    win._filter_audio_playlist_urls.return_value = ([], [], False, [], [])

    vd.MyWindow._download_podcast_now_action(win, 0)

    assert win._filter_audio_playlist_urls.call_args.kwargs["known_unavailable"] == {_VID}


@pytest.mark.parametrize("playlist_id", [None, "PL" + "a" * 32])
def test_retry_is_not_skipped_by_the_record_being_retried(
    vd: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    store: Path,
    playlist_id: str | None,
) -> None:
    """Both retry routes must drop the record before the store is read for the filter."""
    monkeypatch.setattr(window_module(vd, "download_lists"), "FAILED_DOWNLOADS_FILE", store)
    queued: list[dict] = []

    class Win:
        _retry_failed_downloads = vd.MyWindow._retry_failed_downloads
        _redownload = vd.MyWindow._redownload
        _delete_failed_downloads = vd.MyWindow._delete_failed_downloads
        make_match_filter = vd.MyWindow.make_match_filter
        add_to_live_queue = MagicMock()
        live_queue_log = MagicMock()
        handle_log_entry = MagicMock()
        _refresh_failed_button = MagicMock()
        _failed_dialog = None

        def request_detected(self, _urls: list, source: str) -> None:
            queued.append({"match_filter": self.make_match_filter(source)})

        def _pending_deps(self) -> SimpleNamespace:
            return SimpleNamespace(
                get_options=lambda _urls, source: {"match_filter": self.make_match_filter(source)},
                create_context=lambda: (None, None, {}),
                append_properties=lambda opts, props: {**opts, **props},
                detect_site=lambda _urls: "youtube",
                load_playlist_comments=lambda _source: {},
                enqueue=lambda _urls, opts: queued.append(opts),
                wire_signals=MagicMock(),
                set_progress_range=MagicMock(),
            )

    win = Win()
    entry = {"id": _VID, "title": None}
    assert win.make_match_filter("720playlists")(entry, incomplete=True)

    url = _record()["key"]
    win._retry_failed_downloads(
        [{"key": url, "urls": [url], "source": "720playlists", "playlist_id": playlist_id}]
    )

    (opts,) = queued
    assert opts["match_filter"](entry, incomplete=True) is None
