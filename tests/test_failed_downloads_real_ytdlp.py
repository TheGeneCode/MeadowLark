"""
Failed Downloads after a playlist run, driven through the real yt-dlp.

Which failures yt-dlp raises, which it only logs, and in what order relative to the progress
hooks is its own behaviour, so faking it would only pin our assumptions. Here a fake extractor
lists entries whose media sits on a local HTTP server; everything after that is real.
"""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Queue
from typing import Any, ClassVar
from unittest.mock import MagicMock

import pytest
from yt_dlp import YoutubeDL
from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.utils import PostProcessingError

from src import download_executor
from src.qyt import HistoryLogger, QYTQueue

_BODY = b"x" * 2048
_PLAYLIST = "fake:playlist"


class _Media(BaseHTTPRequestHandler):
    """Serve every path except those containing "forbidden", which get a 403."""

    def do_GET(self) -> None:
        if "forbidden" in self.path:
            self.send_error(403)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(_BODY)))
        self.end_headers()
        self.wfile.write(_BODY)

    def log_message(self, *_args: object) -> None:
        """Keep the test output clean."""


@pytest.fixture(scope="module")
def media_url() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Media)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join()


class _FakeIE(InfoExtractor):
    """List ``entry_ids`` as a flat playlist, or resolve one ``fake:<id>`` entry."""

    _VALID_URL = r"fake:(?P<id>\w+)"
    media_url: ClassVar[str] = ""
    entry_ids: ClassVar[list[str]] = []

    def _real_extract(self, url: str) -> Any:
        ident = self._match_id(url)
        if url == _PLAYLIST:
            entries: Any = [
                self.url_result(f"fake:{i}", ie=_FakeIE(), video_id=i, video_title=f"Flat {i}")
                for i in self.entry_ids
            ]
            return self.playlist_result(entries, "PLfake", "Show")
        if "crash" in ident:
            msg = "extractor crashed"
            raise TypeError(msg)
        return {
            "id": ident,
            "title": f"Title {ident}",
            "formats": [{"url": f"{self.media_url}/{ident}", "format_id": "0", "ext": "mp3"}],
        }


class _FailingPP(PostProcessor):
    """Fail for every video whose id contains "badpp"."""

    def run(self, information: dict) -> tuple[list, dict]:
        if "badpp" in information["id"]:
            msg = "boom"
            raise PostProcessingError(msg)
        return [], information


@pytest.fixture
def run(media_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> "_Runner":
    runner = _Runner(tmp_path, monkeypatch)

    class _Ydl(YoutubeDL):
        def __init__(self, params: Any) -> None:
            super().__init__(params, auto_init=False)
            self.add_info_extractor(_FakeIE())
            self.add_post_processor(_FailingPP(), when="post_process")

    monkeypatch.setattr(_FakeIE, "media_url", media_url)
    monkeypatch.setattr(download_executor, "YoutubeDL", _Ydl)
    monkeypatch.setattr(HistoryLogger, "HISTORY_PATH", tmp_path / "history.txt")
    return runner


class _Runner:
    """Run a playlist through QYTQueue.download and collect what was filed."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.tmp_path = tmp_path
        self._monkeypatch = monkeypatch

    def __call__(self, *entry_ids: str, urls: list[str] | None = None, **extra: object) -> list:
        self._monkeypatch.setattr(_FakeIE, "entry_ids", list(entry_ids))
        worker = QYTQueue(Queue())
        filed: list[dict] = []
        worker.download_failed.connect(filed.append)
        options = {
            "logger": MagicMock(),
            "ignoreerrors": "only_download",
            "outtmpl": (self.tmp_path / "%(id)s.%(ext)s").as_posix(),
            "qmeta": {"site": "fake", "type": "720playlists"},
            "retries": 0,
            "fixup": "never",
            **extra,
        }
        worker.download(urls or [_PLAYLIST], options)
        return filed


def test_media_403_is_filed_under_its_own_entry(run: _Runner) -> None:
    filed = run("ok1", "forbidden2", "ok3")

    assert [(r["urls"], r["title"]) for r in filed] == [(["fake:forbidden2"], "Title forbidden2")]
    assert filed[0]["error"] == "unable to download video data: HTTP Error 403: Forbidden"
    assert (run.tmp_path / "ok3.mp3").exists()


def test_postprocessing_error_after_the_download_finished_is_filed(run: _Runner) -> None:
    filed = run("ok1", "badpp2")

    assert [(r["urls"], r["error"]) for r in filed] == [(["fake:badpp2"], "Postprocessing: boom")]


@pytest.mark.parametrize(("return_type", "filed_urls"), [("video", [["fake:crash2"]]), ("any", [])])
def test_extractor_crash_is_never_blamed_on_the_previous_video(
    run: _Runner,
    monkeypatch: pytest.MonkeyPatch,
    return_type: str,
    filed_urls: list[list[str]],
) -> None:
    """yt-dlp shows match_filter a flat entry only if its extractor always returns one video."""
    monkeypatch.setattr(_FakeIE, "_RETURN_TYPE", return_type)

    assert [r["urls"] for r in run("ok1", "crash2", "ok3")] == filed_urls


def test_bare_video_urls_are_each_filed(run: _Runner) -> None:
    """A podcast run hands over watch URLs, so there is no flat playlist entry to remember."""
    filed = run(urls=["fake:forbidden1", "fake:ok2", "fake:forbidden3"])

    assert [r["urls"] for r in filed] == [["fake:forbidden1"], ["fake:forbidden3"]]


def test_aborted_single_run_is_filed_once(run: _Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without ignoreerrors the run fails as a whole and only that is filed."""
    monkeypatch.setattr(download_executor.DownloadExecutor, "_extract_title", lambda *_a, **_k: "T")

    filed = run(urls=["fake:forbidden1"], ignoreerrors=False)

    assert [r["urls"] for r in filed] == [["fake:forbidden1"]]
