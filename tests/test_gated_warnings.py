"""
Tests for gated_warnings and its wiring into execute() and the playlist failure path.

Strings under test are the exact ones yt-dlp emits (probed against the real
``InfoExtractor.report_warning`` / ``YoutubeDL.report_error``), not hand-written lookalikes.
"""

from unittest.mock import MagicMock, patch

import pytest
from yt_dlp import YoutubeDL
from yt_dlp.extractor.youtube import YoutubeIE
from yt_dlp.utils import DownloadError

import src.settings_dialog as sd
from src.download_executor import DownloadExecutor
from src.failed_downloads import ErrorCapturingLogger, FailureHook, make_failed_record
from src.failure_reason import classify_failure
from src.gated_warnings import GatedWarningLogger, GatedWarnings

_VID = "abcdefghijk"
_OTHER = "zzzzzzzzzzz"
_AGE = "This video is age-restricted; some (or all) formats may be missing"
_VERIFY = (
    "This video is age-restricted and YouTube is requiring account age-verification; "
    "some formats may be missing"
)
_SIGNIN = "One or more player clients are being asked to sign in; some formats may be missing"
_REASON = "Requested format is not available. Use --list-formats"
_SIGNIN_LINE = f"[youtube] {_VID}: {_SIGNIN}"
_NO_FORMAT = f"ERROR: [youtube] {_VID}: {_REASON}"


class _Recorder:
    """Minimal yt-dlp logger recording every line by level."""

    def __init__(self) -> None:
        self.lines: list[tuple[str, str]] = []

    def debug(self, msg: str) -> None:
        self.lines.append(("debug", msg))

    def warning(self, msg: str) -> None:
        self.lines.append(("warning", msg))

    def error(self, msg: str) -> None:
        self.lines.append(("error", msg))


@pytest.mark.parametrize(
    ("warning", "label"),
    [(_AGE, "Age-restricted"), (_VERIFY, "Age-restricted"), (_SIGNIN, "Sign-in / bot check")],
)
def test_real_ytdlp_warning_and_error_lines_annotate_and_classify(warning: str, label: str) -> None:
    """Real YoutubeDL + our proxy: warning -> hint in the ERROR line -> classifier label."""
    inner = _Recorder()
    ydl = YoutubeDL({"logger": GatedWarnings().attach({"logger": inner})["logger"]})
    YoutubeIE(ydl).report_warning(warning, _VID)
    with pytest.raises(DownloadError):
        ydl.report_error(f"[youtube] {_VID}: {_REASON}")
    error_line = next(m for lvl, m in inner.lines if lvl == "error")
    assert error_line.startswith(f"ERROR: [youtube] {_VID}: ")
    assert "Requested format is not available" in error_line
    assert classify_failure(error_line) == label
    assert ("warning", f"[youtube] {_VID}: {warning}") in inner.lines  # still delegated


@pytest.mark.parametrize(
    ("warnings", "expected"),
    [
        ([_SIGNIN, _VERIFY], "age-verified account"),
        ([_VERIFY, _SIGNIN], "age-verified account"),
        ([_SIGNIN, _AGE], "sign-in cookies"),
    ],
)
def test_observe_keeps_most_specific_rule_regardless_of_order(
    warnings: list[str], expected: str
) -> None:
    gated = GatedWarnings()
    for w in warnings:
        gated.observe(f"[youtube] {_VID}: {w}")
    assert expected in (gated.hint_for_failure(_NO_FORMAT) or "")


def test_hint_not_given_for_other_vid_or_non_format_failure() -> None:
    gated = GatedWarnings()
    gated.observe(f"[youtube] {_VID}: {_AGE}")
    assert gated.hint_for_failure(_NO_FORMAT.replace(_VID, _OTHER)) is None
    assert gated.hint_for_failure(f"ERROR: [youtube] {_VID}: HTTP Error 403: Forbidden") is None
    assert gated.annotate("HTTP Error 403: Forbidden") == "HTTP Error 403: Forbidden"


def test_attach_without_logger_returns_same_dict_and_never_mutates() -> None:
    gated = GatedWarnings()
    bare: dict = {"a": 1}
    assert gated.attach(bare) is bare
    inner = _Recorder()
    options = {"logger": inner}
    wrapped = gated.attach(options)
    assert options["logger"] is inner
    assert isinstance(wrapped["logger"], GatedWarningLogger)


def test_hint_survives_failed_record_truncation() -> None:
    gated = GatedWarnings()
    gated.observe(f"[youtube] {_VID}: {_VERIFY}")
    long_error = gated.annotate(_NO_FORMAT + " " + "x" * 2000)
    record = make_failed_record([f"https://youtu.be/{_VID}"], {}, "t", long_error)
    assert classify_failure(record["error"]) == "Age-restricted"


def test_playlist_path_failure_hook_receives_annotated_error() -> None:
    """Our proxy wraps ErrorCapturingLogger, so the hook sees the hint."""
    captured: list = []
    hook = FailureHook({}, on_failure=captured.append)
    capturing = ErrorCapturingLogger(_Recorder(), hook.record_log_error)
    logger = GatedWarnings().attach({"logger": capturing})["logger"]
    logger.warning(_SIGNIN_LINE)
    logger.error(_NO_FORMAT)
    hook.flush()
    assert len(captured) == 1
    assert classify_failure(captured[0]["error"]) == "Sign-in / bot check"


# ---------------------------------------------------------------------------
# execute() wiring
# ---------------------------------------------------------------------------


def _run_execute(
    first_error: str, qtype: str, warn_vid: str | None = _VID
) -> tuple[bool, str, list[dict], list[str]]:
    """Run execute() with a fake YDL whose first run warns (gated) then fails."""
    calls: list[dict] = []
    messages: list[str] = []

    class _YDL:
        def __init__(self, opts: dict) -> None:
            calls.append(opts)
            self.inst = MagicMock()
            if len(calls) == 1:
                logger = opts["logger"]

                def _fail(_urls: object) -> None:
                    if warn_vid:
                        line = f"[youtube] {warn_vid}: {_AGE}"
                        logger.warning(line)
                    raise DownloadError(first_error)

                self.inst.download.side_effect = _fail
            else:
                self.inst.download.side_effect = DownloadError("still failing")

        def __enter__(self) -> MagicMock:
            return self.inst

        def __exit__(self, *_: object) -> None:
            pass

    recorder = _Recorder()
    options = {"qmeta": {"type": qtype}, "logger": recorder}
    with (
        patch("src.download_executor.ENABLED_RESOLUTIONS", (1080, 720)),
        patch("src.download_executor.YoutubeDL", side_effect=_YDL),
        patch.dict(sd._runtime, {"VID_DL_VIDEO_FORMAT": "mp4"}),
    ):
        executor = DownloadExecutor(message_callback=messages.append)
        ok, err = executor.execute(["https://example.com/v"], options)
    assert options["logger"] is recorder  # caller's dict untouched
    attempts = [c for c in calls if "qmeta" in c]  # title lookups carry no qmeta
    return ok, err, attempts, messages


def test_execute_gated_format_unavailable_skips_descent_and_annotates() -> None:
    ok, err, calls, messages = _run_execute(_NO_FORMAT, "1080playlists")
    assert ok is False
    assert len(calls) == 1
    assert any("Not retrying" in m and "Age-restricted" in m for m in messages)
    assert "Age-restricted: YouTube requires sign-in cookies" in err


def test_execute_gated_403_still_descends() -> None:
    ok, _err, calls, messages = _run_execute(
        f"ERROR: [youtube] {_VID}: HTTP Error 403: Forbidden", "1080playlists"
    )
    assert ok is False
    assert len(calls) >= 2
    assert not any("Not retrying" in m for m in messages)


def test_execute_hint_for_different_vid_still_descends() -> None:
    _ok, _err, calls, messages = _run_execute(_NO_FORMAT, "1080playlists", warn_vid=_OTHER)
    assert len(calls) >= 2
    assert not any("Not retrying" in m for m in messages)


def test_execute_audio_source_annotated_without_not_retrying_message() -> None:
    ok, err, calls, messages = _run_execute(_NO_FORMAT, "audio_playlists")
    assert ok is False
    assert len(calls) == 1
    assert not any("Not retrying" in m for m in messages)
    assert "Age-restricted: YouTube requires sign-in cookies" in err
