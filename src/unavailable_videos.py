"""
Decide which videos to leave alone because YouTube still withholds them.

A private, removed or members-only video fails extraction on every playlist run and every
hourly podcast check. Skipping it takes two signals together, because such videos often come
back: members-first uploads open to everyone and private ones get published, usually within
days.

1. The failed-downloads store holds a recent failure of that kind for the video.
2. The playlist listing still shows it as withheld, which costs no extra request.

A video is therefore tried again as soon as its listing recovers, and at the latest
``RETRY_AFTER`` after its last failure in case the listing is wrong.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from .config import FAILED_DOWNLOADS_FILE
from .failed_downloads import FailedRecord, load_failed_downloads, record_video_id
from .failure_reason import is_unavailable_failure

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

RETRY_AFTER: Final = timedelta(days=30)

_WITHHELD_AVAILABILITY: Final = frozenset({"private", "subscriber_only"})
_WITHHELD_TITLES: Final = frozenset(
    {"private video", "[private video]", "deleted video", "[deleted video]"}
)


def _failed_recently(failed_at: object, now: datetime) -> bool:
    """Say whether a stored ``failed_at`` is within ``RETRY_AFTER``; unreadable means no."""
    if not isinstance(failed_at, str):
        return False
    try:
        age = now - datetime.fromisoformat(failed_at).astimezone()
    except (ValueError, OverflowError, OSError):
        return False
    # abs(): a clock set back must not turn a future timestamp into a skip without end.
    return abs(age) < RETRY_AFTER


def known_unavailable_ids(
    records: Iterable[FailedRecord],
    now: datetime | None = None,
) -> frozenset[str]:
    """Return the YouTube ids whose stored failure is recent and says the video is withheld."""
    now = now or datetime.now().astimezone()
    return frozenset(
        vid
        for record in records
        if is_unavailable_failure(record.get("error"))
        and _failed_recently(record.get("failed_at"), now)
        and (vid := record_video_id(record)) is not None
    )


def load_known_unavailable_ids() -> frozenset[str]:
    """
    Read ``known_unavailable_ids`` from the failed-downloads store.

    Call it on the GUI thread, which also writes the store: on Windows a read on another
    thread can make the atomic replace fail and lose a record.
    """
    return known_unavailable_ids(load_failed_downloads(FAILED_DOWNLOADS_FILE))


def is_still_withheld(entry: Mapping[str, Any]) -> bool:
    """
    Say whether a playlist entry's own metadata shows it as private, removed or members-only.

    YouTube lists a private or removed video without a title. yt-dlp keeps that as None in a
    flat entry and fills in "youtube video #<id>" when it extracts one with
    ``ignore_no_formats_error`` (the podcast check). Members-only videos keep their title and
    are marked ``subscriber_only``. This alone is not proof: a bot check blanks the title too.

    >>> is_still_withheld({"id": "abc", "title": None})
    True
    >>> is_still_withheld({"id": "abc", "title": "Episode 1", "availability": "public"})
    False
    """
    if entry.get("availability") in _WITHHELD_AVAILABILITY:
        return True
    title = entry.get("title")
    if not isinstance(title, str) or not title.strip():
        return True
    return title.strip().lower() in _WITHHELD_TITLES or title == f"youtube video #{entry.get('id')}"
