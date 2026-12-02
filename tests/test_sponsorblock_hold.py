"""Tests for src/sponsorblock_hold.py and the Watch Later suffix helper."""

from datetime import UTC, datetime, timedelta

import pytest
from yt_dlp.utils import DownloadError

from src.pending_queue import load_pending_queue, upsert_pending
from src.release_status import parse_release_at, to_release_at
from src.sponsorblock_hold import (
    HoldOutcome,
    compute_release_after,
    due_holds,
    is_hold_eligible,
    make_hold_record,
    triage_drop,
)
from src.url_utils import strip_watch_later

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
WAIT = timedelta(hours=24)
URL = "https://www.youtube.com/watch?v=abc123def45"


def _never(*_args, **_kwargs):
    pytest.fail("should not be called")


def _triage(probe, check=lambda _vid: False):
    return triage_drop(
        URL, "1080", wait=WAIT, now=NOW, cookiefile=None, check_segments=check, probe=probe
    )


def _info(age: timedelta):
    return {"title": "T", "timestamp": (NOW - age).timestamp(), "live_status": "not_live"}


def test_eligible_single_watch_url():
    assert is_hold_eligible(URL, "1080")


@pytest.mark.parametrize(
    ("url", "source"),
    [
        (URL, "1080playlists"),
        (URL + "&list=PLxyz", "1080"),
        ("https://vimeo.com/1", "1080"),
        (URL, "Update"),
    ],
)
def test_ineligible_playlist_source_list_url_non_youtube(url, source):
    assert not is_hold_eligible(url, source)


def test_release_after_anchored_to_publish():
    ts = (NOW - timedelta(hours=2)).timestamp()
    assert compute_release_after(ts, NOW, WAIT) == NOW + timedelta(hours=22)


@pytest.mark.parametrize(
    "ts", [(NOW + timedelta(hours=5)).timestamp(), -1.0, None, 1e20, True, "123"]
)
def test_release_after_future_or_bad_ts_uses_drop_time(ts):
    assert compute_release_after(ts, NOW, WAIT) == NOW + WAIT


def test_release_after_rejects_naive():
    with pytest.raises(ValueError, match="aware"):
        compute_release_after(None, NOW.replace(tzinfo=None), WAIT)


def test_triage_segments_present_ready():
    result = _triage(_never, check=lambda _vid: True)
    assert result.outcome is HoldOutcome.READY_SEGMENTS
    assert result.record is None


def test_triage_fresh_no_segments_holds():
    result = _triage(lambda *_a, **_k: _info(timedelta(hours=1)))
    assert result.outcome is HoldOutcome.HOLD
    record = result.record
    assert record is not None
    assert record["title"] == "T"
    assert record["video_id"] == "abc123def45"
    assert parse_release_at(record["release_after"]) == NOW + timedelta(hours=23)
    assert record["first_seen"] == NOW.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def test_triage_old_video_ready_aged():
    result = _triage(lambda *_a, **_k: _info(timedelta(hours=48)))
    assert result.outcome is HoldOutcome.READY_AGED


def test_triage_probe_error_passes_through():
    def probe(*_args, **_kwargs):
        msg = "nope"
        raise DownloadError(msg)

    assert _triage(probe).outcome is HoldOutcome.PASS_THROUGH


def test_triage_live_or_upcoming_passes_through():
    result = _triage(lambda *_a, **_k: {"live_status": "is_upcoming"})
    assert result.outcome is HoldOutcome.PASS_THROUGH


def _record(release_after: str | None, video_id: str) -> dict:
    return {"url": URL, "video_id": video_id, "release_after": release_after}


def test_due_holds_expired_and_segment_and_waiting():
    expired = _record(to_release_at(NOW - timedelta(hours=1)), "expired")
    ready = _record(to_release_at(NOW + timedelta(hours=1)), "ready")
    waiting = _record(to_release_at(NOW + timedelta(hours=1)), "waiting")
    checked: list[str] = []

    def check(vid: str) -> bool:
        checked.append(vid)
        return vid == "ready"

    due = due_holds([expired, ready, waiting], now=NOW, check_segments=check)
    assert due == [(expired, HoldOutcome.READY_AGED), (ready, HoldOutcome.READY_SEGMENTS)]
    assert checked == ["ready", "waiting"]


def test_due_holds_corrupt_deadline_released():
    record = _record("garbage", "x")
    assert due_holds([record], now=NOW, check_segments=_never) == [(record, HoldOutcome.READY_AGED)]


def test_due_holds_segment_check_raises_keeps_record():
    def check(_vid: str) -> bool:
        msg = "api down"
        raise RuntimeError(msg)

    record = _record(to_release_at(NOW + timedelta(hours=1)), "x")
    assert due_holds([record], now=NOW, check_segments=check) == []


def test_hold_record_roundtrip_store(tmp_path):
    store = tmp_path / "h.json"
    record = make_hold_record(
        URL,
        "1080",
        video_id="abc123def45",
        title=None,
        dropped_at=NOW,
        published_at=None,
        release_after=NOW + WAIT,
    )
    upsert_pending(store, record)
    assert load_pending_queue(store) == [record]
    upsert_pending(store, {**record, "first_seen": "2030-01-01 00:00:00"})
    assert load_pending_queue(store)[0]["first_seen"] == record["first_seen"]


def test_strip_watch_later():
    base = "https://www.youtube.com/watch?v=x"
    assert strip_watch_later(base + "&list=WL") == base
    assert strip_watch_later(base) == base


def test_triage_age_exactly_wait_is_ready_aged():
    result = _triage(lambda *_a, **_k: _info(WAIT))
    assert result.outcome is HoldOutcome.READY_AGED


def test_triage_empty_probe_result_passes_through():
    assert _triage(lambda *_a, **_k: {}).outcome is HoldOutcome.PASS_THROUGH


def test_triage_segment_check_raises_passes_through():
    def check(_vid: str) -> bool:
        msg = "api down"
        raise RuntimeError(msg)

    assert _triage(_never, check=check).outcome is HoldOutcome.PASS_THROUGH


def test_due_holds_deadline_equal_now_released():
    record = _record(to_release_at(NOW), "x")
    assert due_holds([record], now=NOW, check_segments=_never) == [(record, HoldOutcome.READY_AGED)]


def test_due_holds_missing_video_id_falls_back_to_url():
    record = {"url": URL, "release_after": to_release_at(NOW + WAIT)}
    due = due_holds([record], now=NOW, check_segments=lambda vid: vid == "abc123def45")
    assert due == [(record, HoldOutcome.READY_SEGMENTS)]
