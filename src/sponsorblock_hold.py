"""
Hold-or-download decisions for YouTube videos dropped on a Drop Target (SponsorBlock wait).

Pure logic: no Qt, no store access, network calls injected. Every datetime is aware and
``now`` is always passed in, so the module is deterministic under test. Both worker-thread
entry points (:func:`triage_drop`, :func:`due_holds`) fail open: an unexpected error
downloads the video now (or releases the hold) rather than raising or stranding it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum

from .logging_utils import log_exception
from .pending_check import is_available
from .podcast_filtering import check_sponsorblock_for_video_id, parse_video_timestamp
from .release_status import parse_release_at, to_release_at
from .url_utils import extract_video_id
from .ydl_utils import extract_release_info

HoldRecord = dict
# keys: url (canonical watch URL as dropped, &list=WL stripped), source (drop target key),
#       video_id, title, first_seen ("YYYY-MM-DD HH:MM:SS" local = dropped at),
#       published_at (aware ISO | None), release_after (aware ISO; download without
#       segments at/after this), last_checked (str | None), last_error (None)

SegmentCheck = Callable[[str], bool]
Probe = Callable[..., dict]

# Same display format as pending_queue's first_seen, so merge_pending keeps the
# original drop time when the same video is dropped again.
_FIRST_SEEN_FORMAT = "%Y-%m-%d %H:%M:%S"


class HoldOutcome(Enum):
    """What to do with a dropped (or held) video; values double as log reasons."""

    HOLD = "hold"
    READY_SEGMENTS = "SponsorBlock segments found"
    READY_AGED = "wait for SponsorBlock expired"
    PASS_THROUGH = "not held"  # noqa: S105 - "PASS" is pass-through, not a password


@dataclass(frozen=True)
class TriageResult:
    """Decision for one dropped URL."""

    url: str
    source: str
    outcome: HoldOutcome
    record: HoldRecord | None = None  # set only when outcome is HOLD
    note: str = ""  # human-readable reason for the log


def is_hold_eligible(url: str, source: str) -> bool:
    """
    Return True when a dropped URL is a single YouTube video eligible for the hold.

    Playlist targets, the Update target, playlist URLs and non-YouTube links are not held.
    The caller passes the URL already through ``strip_watch_later``.
    """
    return (
        not source.endswith("playlists")
        and source != "Update"
        and "list=" not in url
        and extract_video_id(url) is not None
    )


def _published_utc(published_ts: object) -> datetime | None:
    """Convert a yt-dlp POSIX timestamp to an aware UTC datetime; None if absent/invalid."""
    # parse_video_timestamp passes yt-dlp's raw "timestamp" through, so guard the type too.
    if not isinstance(published_ts, int | float) or isinstance(published_ts, bool):
        return None
    if published_ts < 0:
        return None
    try:
        return datetime.fromtimestamp(published_ts, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def compute_release_after(
    published_ts: float | None,
    dropped_at: datetime,
    wait: timedelta,
) -> datetime:
    """
    Return when a held video downloads without segments: publish time (capped at drop) + wait.

    A missing, negative or unconvertible ``published_ts`` anchors at ``dropped_at``; a
    future (clock-skewed) publish time never extends the wait beyond ``dropped_at + wait``.

    Raises:
        ValueError: ``dropped_at`` is naive.
    """
    if dropped_at.tzinfo is None:
        msg = "dropped_at must be timezone-aware"
        raise ValueError(msg)
    published = _published_utc(published_ts)
    anchor = dropped_at if published is None else min(published, dropped_at)
    return anchor + wait


def make_hold_record(
    url: str,
    source: str,
    *,
    video_id: str,
    title: str | None,
    dropped_at: datetime,
    published_at: datetime | None,
    release_after: datetime,
) -> HoldRecord:
    """Build a hold record in the pending-store shape (see ``HoldRecord`` keys)."""
    return {
        "url": url,
        "source": source,
        "video_id": video_id,
        "title": title or url,
        "first_seen": dropped_at.astimezone().strftime(_FIRST_SEEN_FORMAT),
        "published_at": to_release_at(published_at),
        "release_after": to_release_at(release_after),
        "last_checked": None,
        "last_error": None,
    }


def triage_drop(
    url: str,
    source: str,
    *,
    wait: timedelta,
    now: datetime,
    cookiefile: str | None,
    check_segments: SegmentCheck = check_sponsorblock_for_video_id,
    probe: Probe = extract_release_info,
) -> TriageResult:
    """
    Decide whether a dropped URL is held for SponsorBlock or downloaded now.

    Runs on a worker thread and never raises: any unexpected error yields
    ``PASS_THROUGH`` so the normal download pipeline handles (and reports) the URL.
    """
    try:
        return _triage(
            url,
            source,
            wait=wait,
            now=now,
            cookiefile=cookiefile,
            check_segments=check_segments,
            probe=probe,
        )
    except Exception as exc:
        log_exception(exc, f"SponsorBlock hold triage failed for {url}")
        return TriageResult(
            url,
            source,
            HoldOutcome.PASS_THROUGH,
            note=f"hold check failed ({exc}); downloading now",
        )


def _triage(
    url: str,
    source: str,
    *,
    wait: timedelta,
    now: datetime,
    cookiefile: str | None,
    check_segments: SegmentCheck,
    probe: Probe,
) -> TriageResult:
    """Body of :func:`triage_drop`; may raise on unexpected errors."""
    video_id = extract_video_id(url)
    if video_id is None:
        return TriageResult(url, source, HoldOutcome.PASS_THROUGH, note="not a YouTube video URL")
    if check_segments(video_id):
        return TriageResult(url, source, HoldOutcome.READY_SEGMENTS)
    try:
        info = probe(url, cookiefile=cookiefile)
    except Exception as exc:
        # Covers YDL_EXTRACTION_ERRORS and anything else: fail open, the download
        # pipeline reports real errors.
        log_exception(exc, f"SponsorBlock hold probe failed for {url}")
        return TriageResult(
            url,
            source,
            HoldOutcome.PASS_THROUGH,
            note=f"metadata probe failed ({exc}); downloading now",
        )
    if not info or not is_available(info):
        return TriageResult(
            url,
            source,
            HoldOutcome.PASS_THROUGH,
            note="live or upcoming; normal pending handling",
        )
    ts = parse_video_timestamp(info)
    release_after = compute_release_after(ts, now, wait)
    if release_after <= now:
        return TriageResult(
            url,
            source,
            HoldOutcome.READY_AGED,
            note="published longer ago than the wait",
        )
    record = make_hold_record(
        url,
        source,
        video_id=video_id,
        title=info.get("title"),
        dropped_at=now,
        published_at=_published_utc(ts),
        release_after=release_after,
    )
    return TriageResult(url, source, HoldOutcome.HOLD, record=record)


def due_holds(
    records: list[HoldRecord],
    *,
    now: datetime,
    check_segments: SegmentCheck = check_sponsorblock_for_video_id,
) -> list[tuple[HoldRecord, HoldOutcome]]:
    """
    Return the held records that are ready to download, in input order, with the reason.

    Runs on a worker thread over a snapshot; never touches the store and never raises.
    A missing or corrupt ``release_after`` releases the record (``READY_AGED``) without a
    network call rather than stranding it. A failing segment check keeps the record held.
    """
    due: list[tuple[HoldRecord, HoldOutcome]] = []
    for record in records:
        try:
            outcome = _due_outcome(record, now=now, check_segments=check_segments)
        except Exception as exc:
            log_exception(exc, f"SponsorBlock hold recheck failed for {record!r}")
            continue
        if outcome is not None:
            due.append((record, outcome))
    return due


def _due_outcome(
    record: HoldRecord,
    *,
    now: datetime,
    check_segments: SegmentCheck,
) -> HoldOutcome | None:
    """Return why ``record`` is due now, or None while it should stay held."""
    try:
        deadline = parse_release_at(record.get("release_after"))
    except (OverflowError, OSError):
        # Hand-edited naive extreme dates blow up in astimezone() on Windows.
        deadline = None
    if deadline is None or deadline <= now:
        return HoldOutcome.READY_AGED
    video_id = record.get("video_id") or extract_video_id(record.get("url"))
    if not video_id:
        return None
    try:
        has_segments = check_segments(video_id)
    except Exception as exc:
        log_exception(exc, f"SponsorBlock segment check failed for {video_id}")
        return None
    return HoldOutcome.READY_SEGMENTS if has_segments else None
