"""Tests for the status a podcast row shows after Podcast Status -> Download Now."""

import contextlib
import queue
from collections.abc import Callable
from functools import partial
from pathlib import Path
from types import MethodType, ModuleType
from unittest.mock import MagicMock

import pytest

from tests._vd_loader import import_vid_module, owner_module

_EPISODE = {"url": "https://www.youtube.com/watch?v=L2xdoQIJ78A", "playlist": "Show"}
_OTHER = {"url": "other", "status": "Ready"}


@pytest.fixture(scope="module")
def vd() -> ModuleType:
    return import_vid_module()


@pytest.fixture
def win(vd: ModuleType, monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Return a window with two podcast rows, whose check handler only stores the rows."""
    status_module = owner_module(vd, "_download_podcast_now_action")
    monkeypatch.setattr(status_module, "load_known_unavailable_ids", frozenset)
    window = MagicMock(
        _podcast_last_statuses=[{"url": "u", "status": "Old"}, dict(_OTHER)],
        _podcasts_downloading={},
        _podcast_pending_urls=set(),
        _last_podcast_check_error=False,
        _podcast_check_running=False,
    )
    window._create_download_context.return_value = (None, None, {})
    window.get_options.return_value = {"format": "bestaudio"}
    window.append_properties.side_effect = lambda opts, props: {**opts, **props}

    def store_rows(*args: object) -> None:
        window._podcast_last_statuses = args[5]

    window._on_podcast_check_finished.side_effect = store_rows
    return window


def _statuses(win: MagicMock) -> list[str]:
    return [row["status"] for row in win._podcast_last_statuses]


@pytest.mark.parametrize(
    ("status", "pending", "had_error"),
    [
        ("Error: HTTP Error 403: Forbidden", [], True),
        ("Unavailable", [], False),
        ("Downloaded", [], False),
        ("Skipped Short", [], False),
        ("Upcoming", [], False),
        # The wait is bypassed here, so the filter should not return this; if it ever
        # does, nothing was queued and the row must say so.
        ("Pending SponsorBlock", [_EPISODE], False),
    ],
)
def test_nothing_queued_keeps_filter_status(
    vd: ModuleType, win: MagicMock, status: str, pending: list[dict], had_error: bool
) -> None:
    row = {"url": "u", "status": status}
    win._filter_audio_playlist_urls.return_value = ([], pending, had_error, [], [row])

    vd.MyWindow._download_podcast_now_action(win, 0)

    assert _statuses(win) == [status, "Ready"]
    assert win._podcasts_downloading == {}

    # Another download finishing must not turn the row into "Downloaded".
    vd.MyWindow._on_podcast_item_finished(win, ["another"], True, "")
    assert _statuses(win) == [status, "Ready"]


def test_queued_episode_shows_downloading_then_downloaded(vd: ModuleType, win: MagicMock) -> None:
    row = {"url": "u", "status": "Ready"}
    win._filter_audio_playlist_urls.return_value = ([_EPISODE], [], False, [], [row])

    vd.MyWindow._download_podcast_now_action(win, 0)

    assert win._on_podcast_check_finished.call_args.args[0] == [_EPISODE]
    assert _statuses(win) == ["Downloading", "Ready"]
    assert win._podcasts_downloading == {"u": _EPISODE["url"]}

    # Neither another download nor a drain signal sent before this one was queued ends it.
    vd.MyWindow._on_podcast_item_finished(win, ["another"], True, "")
    vd.MyWindow.handle_queue_empty(win)
    assert _statuses(win) == ["Downloading", "Ready"]

    vd.MyWindow._on_podcast_item_finished(win, [_EPISODE["url"]], True, "")
    assert _statuses(win) == ["Downloaded", "Ready"]
    assert win._podcasts_downloading == {}


def test_filter_crash_leaves_podcast_unregistered(vd: ModuleType, win: MagicMock) -> None:
    win._filter_audio_playlist_urls.side_effect = RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        vd.MyWindow._download_podcast_now_action(win, 0)

    assert win._podcasts_downloading == {}
    assert _statuses(win) == ["Old", "Ready"]


def test_queueing_crash_leaves_podcast_unregistered(vd: ModuleType, win: MagicMock) -> None:
    """A podcast left registered would have every later Download Now ignored."""
    row = {"url": "u", "status": "Ready"}
    win._filter_audio_playlist_urls.return_value = ([_EPISODE], [], False, [], [row])
    win._on_podcast_check_finished.side_effect = RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        vd.MyWindow._download_podcast_now_action(win, 0)

    assert win._podcasts_downloading == {}


_REAL_METHODS = (
    "_filter_audio_playlist_urls",
    "_episode_already_archived",
    "_skip_if_update_episode",
    "_skip_if_short_duration",
    "_classify_episode_by_age",
    "_on_podcast_check_finished",
    "_schedule_podcast_rechecks",
    "_queue_podcast_downloads_grouped",
    "_update_podcast_indicator",
    "handle_queue_empty",
    "_on_podcast_item_finished",
)

_NEW_EPISODE = ([{"id": "L2xdoQIJ78A", "webpage_url": _EPISODE["url"]}], False, {})


def _use_real_handlers(
    vd: ModuleType,
    win: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    latest: tuple | OSError,
) -> None:
    """Bind the real filter and result handlers; only the feed lookup (*latest*) is faked."""
    check = owner_module(vd, "_filter_audio_playlist_urls")
    # Two entries: enough for a second Download Now to look the feed up again.
    fetch = MagicMock(side_effect=[latest, latest])
    monkeypatch.setattr(check, "fetch_latest_accessible_entry", fetch)
    monkeypatch.setattr(check, "load_playlist_comments_for_source", lambda _source: {"x": "y"})
    monkeypatch.setattr(check, "podcast_base_dir", tmp_path.as_posix)
    monkeypatch.setattr(check, "log_exception", MagicMock())
    for name in _REAL_METHODS:
        setattr(win, name, MethodType(getattr(vd.MyWindow, name), win))
    win._fork_download_context.side_effect = lambda _opts: (
        None,
        None,
        {"ignoreerrors": "only_download", "logger": MagicMock()},
    )


@pytest.mark.parametrize(
    ("latest", "status", "queued"),
    [
        (_NEW_EPISODE, "Downloading", True),
        (([], True, {}), "Unavailable", False),
        (OSError("HTTP Error 403"), "Error: HTTP Error 403", False),
    ],
)
def test_real_filter_and_finish_handler_queue_and_label_the_row(
    vd: ModuleType,
    win: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    latest: tuple | OSError,
    status: str,
    queued: bool,
) -> None:
    _use_real_handlers(vd, win, monkeypatch, tmp_path, latest)

    vd.MyWindow._download_podcast_now_action(win, 0)

    assert _statuses(win) == [status, "Ready"]
    assert win._podcasts_downloading == ({"u": _EPISODE["url"]} if queued else {})
    batches = [call.args[0][0] for call in win.downloadQueue.put.call_args_list]
    assert batches == ([[_EPISODE["url"]]] if queued else [])


def test_second_download_now_queuing_nothing_keeps_first_registered(
    vd: ModuleType, win: MagicMock
) -> None:
    """The second call is ignored, so its error never replaces the active row's status."""
    win._filter_audio_playlist_urls.side_effect = [
        ([_EPISODE], [], False, [], [{"url": "u", "status": "Ready"}]),
        ([], [], True, [], [{"url": "u", "status": "Error: boom"}]),
    ]

    vd.MyWindow._download_podcast_now_action(win, 0)
    vd.MyWindow._download_podcast_now_action(win, 0)

    assert win._filter_audio_playlist_urls.call_count == 1
    assert "Already downloading u" in win.logEdit.appendPlainText.call_args.args[0]
    assert win._podcasts_downloading == {"u": _EPISODE["url"]}
    assert _statuses(win) == ["Downloading", "Ready"]

    # Once the first one has ended, e.g. in a failure, the row can be tried again.
    vd.MyWindow._on_podcast_item_finished(win, [_EPISODE["url"]], False, "HTTP Error 403")
    assert _statuses(win) == ["Failed: HTTP Error 403", "Ready"]
    vd.MyWindow._download_podcast_now_action(win, 0)
    assert win._filter_audio_playlist_urls.call_count == 2


def test_archive_only_mode_queues_nothing_and_keeps_the_row(
    vd: ModuleType, win: MagicMock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With "Skip download" on, get_options archives the playlist and returns None."""
    _use_real_handlers(vd, win, monkeypatch, tmp_path, _NEW_EPISODE)
    win.checkSkipDownload.isChecked.return_value = True
    win.get_options = MethodType(vd.MyWindow.get_options, win)

    vd.MyWindow._download_podcast_now_action(win, 0)

    win.skip_downloading.assert_called_once_with(["u"], "audio_playlists")
    win.downloadQueue.put.assert_not_called()
    assert _statuses(win) == ["Old", "Ready"]
    assert win._podcasts_downloading == {}


# --- The row after the queued download ran, through the real worker and signal wiring ---

_Execute = Callable[[list, dict], tuple[bool, str]]


def _saves(urls: list, options: dict) -> tuple[bool, str]:
    """Act like yt-dlp saving the episode: every progress hook sees "finished"."""
    for hook in options["progress_hooks"]:
        hook({"status": "finished", "info_dict": {"id": "x", "webpage_url": urls[0]}})
    return True, ""


def _logs_error(line: str) -> _Execute:
    """
    Act like yt-dlp hitting an error on a podcast run.

    Under ignoreerrors="only_download" it only logs the error: the run still "succeeds".
    """

    def _execute(_urls: list, options: dict) -> tuple[bool, str]:
        options["logger"].error(line)
        return True, ""

    return _execute


def _saves_then_logs_error(urls: list, options: dict) -> tuple[bool, str]:
    _saves(urls, options)
    return _logs_error("ERROR: Postprocessing: ffmpeg not found")(urls, options)


def _logs_error_then_saves(urls: list, options: dict) -> tuple[bool, str]:
    _logs_error("ERROR: unable to download video data: HTTP Error 403")(urls, options)
    return _saves(urls, options)


def _crashes(_urls: list, _options: dict) -> tuple[bool, str]:
    raise RuntimeError("boom")


def _start_worker(vd: ModuleType, win: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    """Build the window's real queue, worker and signal connections, without the thread."""
    monkeypatch.setattr(vd.qyt.QYTQueue, "start", lambda _self: None)
    monkeypatch.setattr(vd.qyt.QYTQueue, "_await_deno_warm", lambda _self: None)
    monkeypatch.setattr(vd.qyt, "keep", MagicMock())
    monkeypatch.setattr(vd.qyt, "log_exception", MagicMock())
    vd.MyWindow._setup_queue_and_downloader(win)


def _run_worker(win: MagicMock, monkeypatch: pytest.MonkeyPatch, execute: _Execute) -> None:
    """Run every queued item in this thread, so each signal reaches the window at once."""
    monkeypatch.setattr(win.downloader.executor, "execute", execute)
    monkeypatch.setattr(win.downloader.executor, "_extract_title", lambda _urls: "T")
    monkeypatch.setattr(win.downloadQueue, "get", partial(win.downloadQueue.get, block=False))
    with pytest.raises(queue.Empty):
        win.downloader.run()


@pytest.mark.parametrize(
    ("execute", "status"),
    [
        (_saves, "Downloaded"),
        (_logs_error_then_saves, "Downloaded"),
        (_logs_error("ERROR: [youtube] L2xdoQIJ78A: Private video"), "Failed: Private video"),
        # Names no video and the fake run showed no entry, so Failed Downloads never gets it.
        (
            _logs_error("ERROR: unable to download video data: HTTP Error 403: Forbidden"),
            "Failed: unable to download video data: HTTP Error 403: Forbidden",
        ),
        (_saves_then_logs_error, "Failed: Postprocessing: ffmpeg not found"),
        (lambda _urls, _options: (False, "no formats"), "Failed: no formats"),
        (_crashes, "Failed: RuntimeError: boom"),
        (_logs_error("ERROR: [youtube] L2xdoQIJ78A: Premieres in 6 hours"), "Upcoming"),
        # E.g. the match_filter parked an episode that is live right now.
        (lambda _urls, _options: (True, ""), "Nothing downloaded (see log)"),
    ],
)
def test_row_shows_how_the_download_ended(
    vd: ModuleType,
    win: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    execute: _Execute,
    status: str,
) -> None:
    _use_real_handlers(vd, win, monkeypatch, tmp_path, _NEW_EPISODE)
    _start_worker(vd, win, monkeypatch)
    vd.MyWindow._download_podcast_now_action(win, 0)
    assert _statuses(win) == ["Downloading", "Ready"]

    _run_worker(win, monkeypatch, execute)

    assert _statuses(win) == [status, "Ready"]
    assert not win._podcasts_downloading


# --- Download Now on one row leaves the other podcasts' state alone ---


@pytest.mark.parametrize(
    ("rows", "pending", "had_error", "want_pending", "want_error", "indicator"),
    [
        pytest.param(
            [{"status": "Old"}, {"status": "Pending SponsorBlock", "latest_url": "other-ep"}],
            {"other-ep"},
            False,
            {"other-ep"},
            False,
            "pending",
            id="other-pending-kept",
        ),
        pytest.param(
            [{"status": "Pending SponsorBlock", "latest_url": "own-ep"}, {"status": "Ready"}],
            {"own-ep"},
            False,
            set(),
            False,
            "all_good",
            id="own-pending-dropped",
        ),
        pytest.param(
            [{"status": "Error: a"}, {"status": "Error: b"}],
            set(),
            True,
            set(),
            True,
            "error",
            id="other-error-kept",
        ),
        pytest.param(
            [{"status": "Error: a"}, {"status": "Ready"}],
            set(),
            True,
            set(),
            False,
            "all_good",
            id="own-error-resolved",
        ),
        pytest.param(
            [{"status": "Old"}, {"status": "Ready"}],
            set(),
            True,
            set(),
            True,
            "error",
            id="crashed-check-left-no-error-row",
        ),
    ],
)
def test_other_podcasts_state_survives(
    vd: ModuleType,
    win: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    rows: list[dict],
    pending: set[str],
    had_error: bool,
    want_pending: set[str],
    want_error: bool,
    indicator: str,
) -> None:
    # Nothing accessible in the feed: the check itself adds no pending episode and no error.
    _use_real_handlers(vd, win, monkeypatch, tmp_path, ([], True, {}))
    win._podcast_last_statuses = [
        {"url": url, **row} for url, row in zip(("u", "other"), rows, strict=True)
    ]
    win._podcast_pending_urls = set(pending)
    win._last_podcast_check_error = had_error

    vd.MyWindow._download_podcast_now_action(win, 0)

    assert win._podcast_pending_urls == want_pending
    assert win._last_podcast_check_error is want_error
    win._set_podcast_indicator.assert_called_once_with(indicator)


def test_download_now_does_not_end_a_running_background_check(
    vd: ModuleType, win: MagicMock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Clearing the flag would let a second check start and drop the first one's thread refs."""
    _use_real_handlers(vd, win, monkeypatch, tmp_path, _NEW_EPISODE)
    win._podcast_check_running = True

    vd.MyWindow._download_podcast_now_action(win, 0)

    assert win._podcast_check_running is True


# --- A second Download Now while the first is still active ---


def test_second_download_now_does_not_queue_the_episode_again(
    vd: ModuleType, win: MagicMock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_real_handlers(vd, win, monkeypatch, tmp_path, _NEW_EPISODE)

    vd.MyWindow._download_podcast_now_action(win, 0)
    vd.MyWindow._download_podcast_now_action(win, 0)

    assert win.downloadQueue.put.call_count == 1


# --- The background check releases its running flag ---


@pytest.mark.parametrize("handler_error", [None, RuntimeError("boom")])
def test_background_check_releases_running_flag_when_it_finishes(
    vd: ModuleType,
    win: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    handler_error: RuntimeError | None,
) -> None:
    """A flag left set would skip every later scheduled check."""
    check = owner_module(vd, "_setup_podcast_check")
    monkeypatch.setattr(check, "QThread", MagicMock())
    monkeypatch.setattr(check, "load_known_unavailable_ids", frozenset)
    win._on_podcast_check_finished.side_effect = handler_error

    vd.MyWindow._setup_podcast_check(win, ["u"], {})
    assert win._podcast_check_running is True
    on_finished = win._PodcastCheckWorker.return_value.finished.connect.call_args_list[0].args[0]
    expected = pytest.raises(RuntimeError) if handler_error else contextlib.nullcontext()
    with expected:
        on_finished([], [], False, [], [])

    assert win._podcast_check_running is False
    assert win._podcast_worker_thread is None
