"""Factory for building yt-dlp match_filter functions that skip live and withheld videos."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.failure_reason import UNAVAILABLE_SKIP_PREFIX
from src.logging_utils import log_exception
from src.unavailable_videos import is_still_withheld

if TYPE_CHECKING:
    from collections.abc import Callable, Collection


def build_match_filter(
    source: str,
    add_to_queue_fn: Callable[[str, str, str | None], None],
    log_fn: Callable[[str], None],
    known_unavailable: Collection[str] = frozenset(),
) -> Callable[[dict, bool], str | None]:
    """
    Build a yt-dlp match_filter that skips live/upcoming videos and queues them for later.

    ``known_unavailable`` holds the ids of videos that recently failed as private, removed or
    members-only; a playlist entry among them is skipped while its listing still says so.
    """

    def _mf(info: dict, incomplete: bool) -> str | None:
        try:
            is_live = info.get("is_live")
            live_status = info.get("live_status")
            availability = info.get("availability")
            if availability == "scheduled":
                return "Skipping: scheduled"
            if is_live or live_status in ("is_live", "is_upcoming"):
                url = info.get("webpage_url") or info.get("original_url") or info.get("url")
                if url:
                    playlist_id = info.get("playlist_id")
                    add_to_queue_fn(url, source, playlist_id)
                    log_fn(f"Queued live for later: {url} [{source}]")
                return "Skipping live; queued for later"
            # True means a flat playlist entry, before its extraction. After extraction yt-dlp
            # passes a collection of field names instead: that video works, so never skip it.
            if (
                incomplete is True
                and info.get("id") in known_unavailable
                and is_still_withheld(info)
            ):
                return f"{UNAVAILABLE_SKIP_PREFIX} {info['id']}"
        except Exception as exc:
            log_exception(exc, "Error in match_filter")
            return None
        return None

    return _mf
