"""Persistent store for failed downloads and the progress hook that captures them."""

import json
import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from genekit.atomic_write import atomic_write_text
from yt_dlp.extractor.youtube import YoutubePlaylistIE

from .failure_reason import UNAVAILABLE_SKIP_PREFIX, is_unavailable_failure
from .logging_utils import get_local_timestamp, log_exception
from .playlist_entry import YOUTUBE_PLAYLIST_URL, MatchFilter, playlist_id_of
from .url_utils import extract_video_id

FailedRecord = dict  # keys: key, urls, source, site, title, failed_at, error[, playlist_id]

_MAX_ERROR_LEN = 500

# yt-dlp reports a playlist entry that dies during *extraction* (unavailable,
# private, removed, members-only, geo-blocked) only through its logger:
# InfoExtractor.extract stamps the extractor name and video id onto every
# ExtractorError, YoutubeDL.report_error prefixes "ERROR:", and to_stderr hands
# the whole line to params["logger"].error. No progress hook fires, because the
# entry never reached the download stage - so with ignoreerrors="only_download"
# this line is the only evidence the entry existed and failed.
_ENTRY_ERROR_RE = re.compile(
    r"ERROR:\s+\[(?P<ie>[^\]\s]+)\]\s+(?P<vid>[\w-]+):\s+(?P<reason>.+)",
    re.DOTALL,
)
# Errors past extraction (a 403 on the media itself, a failed postprocessor) name no video.
_BARE_ERROR_RE = re.compile(r"ERROR:\s+(?P<reason>.+)", re.DOTALL)
# Logged for each playlist entry, after match_filter saw the flat entry and before extraction.
_NEXT_ITEM_PREFIX = "[download] Downloading item "
_ENTRY_KEYS = ("id", "title", "webpage_url", "url", "playlist_id", "ie_key")
_YOUTUBE_WATCH_URL = "https://www.youtube.com/watch?v={}"
_UNKNOWN_TITLE = "(unknown title)"
_UNTITLED_PREFIX = "[Title unavailable]"


def _untitled(ident: str | None) -> str:
    """
    Display title for a failure whose real title is unknowable.

    A private/deleted YouTube video's title is withheld everywhere a non-owner can
    look -- the watch page, the playlist listing (flat entries carry no title), and
    oEmbed (403) -- so the id is shown marked as such rather than posing as a title.
    """
    return f"{_UNTITLED_PREFIX} {ident}" if ident else _UNKNOWN_TITLE


def is_placeholder_title(title: object, record: FailedRecord) -> bool:
    """Say whether *title* carries no real title: missing, an untitled marker, or the URL/key."""
    if not isinstance(title, str) or not title.strip():
        return True
    if title.startswith(_UNTITLED_PREFIX) or title in {_UNKNOWN_TITLE, "(unknown)"}:
        return True
    urls = record.get("urls")
    return title == record.get("key") or (isinstance(urls, list) and title in urls)


def _entry_url(ie: str, vid: str) -> str:
    """
    Rebuild the canonical URL for an ``[extractor] <id>`` pair from an ERROR line.

    The plain "youtube" extractor's id is a video id. A youtube:tab /
    youtube:playlist id may be a playlist id - classified by yt-dlp's own
    playlist-id rule - or a channel id / handle / custom name, which cannot be
    told apart reliably. Anything unrecognised (including other sites) keeps
    the bare id rather than inventing a URL that points somewhere else.
    """
    if ie == "youtube":
        return _YOUTUBE_WATCH_URL.format(vid)
    if ie.startswith("youtube:") and YoutubePlaylistIE.suitable(vid):
        return YOUTUBE_PLAYLIST_URL.format(vid)
    return vid


def is_unavailable_error_line(line: str) -> bool:
    """Say whether a yt-dlp ERROR line reports a private, removed or members-only video."""
    match = _ENTRY_ERROR_RE.match(line.strip())
    return match is not None and is_unavailable_failure(match.group("reason"))


def load_failed_downloads(path: Path) -> list[FailedRecord]:
    """Load failed-download records; newest first. Returns [] on missing/corrupt file."""
    if not path.exists():
        return []
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log_exception(exc, f"load_failed_downloads: unreadable store at {path}")
        return []
    if not isinstance(parsed, list):
        return []
    return [r for r in parsed if isinstance(r, dict) and r.get("key")]


def save_failed_downloads(path: Path, records: list[FailedRecord]) -> None:
    """Write failed-download records atomically; never raises on write failure."""
    try:
        atomic_write_text(path, json.dumps(records, ensure_ascii=False, indent=1), mkdir=True)
    except OSError as exc:
        log_exception(exc, f"save_failed_downloads: could not write {path}")


def add_failed_download(path: Path, record: FailedRecord) -> list[FailedRecord]:
    """
    Add a record newest-first, replacing any existing record with the same key.

    A re-failure (e.g. Retry of a members-only video) is filed through the run-level path,
    whose title falls back to the URL; a real title captured on an earlier failure of the
    same key is kept rather than overwritten by that placeholder.
    """
    existing = load_failed_downloads(path)
    previous = next((r for r in existing if r.get("key") == record.get("key")), None)
    if (
        previous is not None
        and is_placeholder_title(record.get("title"), record)
        and not is_placeholder_title(previous.get("title"), previous)
    ):
        record = {**record, "title": previous["title"]}
    records = [r for r in existing if r.get("key") != record.get("key")]
    records.insert(0, record)
    save_failed_downloads(path, records)
    return records


def remove_failed_downloads(path: Path, keys: Iterable[str]) -> list[FailedRecord]:
    """Remove every record whose key is in *keys* in one write; unknown/falsy keys ignored."""
    drop = {key for key in keys if isinstance(key, str) and key}
    records = load_failed_downloads(path)
    # A hand-edited store can hold a non-string key (e.g. a list); testing it for
    # set membership raises TypeError, and an exception escaping a Qt slot aborts
    # the interpreter - so only string keys are ever looked up.
    kept = [r for r in records if not (isinstance(r.get("key"), str) and r["key"] in drop)]
    if len(kept) != len(records):
        save_failed_downloads(path, kept)
    return kept


def record_video_id(record: FailedRecord | None) -> str | None:
    """
    Return the YouTube video id of a record's first URL, or None.

    Gate on the URL resolving to a video id, not on record["site"]: a
    playlist-sourced failure's site is detected from the *playlist file's*
    raw entries (see detect_site_from_urls), which for a bare-playlist-id
    file (e.g. 720playlists.txt) comes back "unknown" even though the
    failed entry's own urls[0] is a real youtube.com watch URL. The video
    id -- what the archive actually keys on -- only needs that URL.
    """
    if not record:
        return None
    urls = record.get("urls")
    if not isinstance(urls, list) or not urls or not isinstance(urls[0], str):
        return None
    return extract_video_id(urls[0])


def keys_resolved_by_download(records: Iterable[FailedRecord], url: str | None) -> list[str]:
    """
    Return keys of failed records that a successful download of *url* resolves.

    Only single-URL records are eligible: a multi-URL batch record failed as a
    whole, and one entry succeeding says nothing about the rest. A record
    matches on exact URL, or on YouTube video id so youtu.be / watch / extra
    query-param spellings of one video resolve each other.
    """
    if not isinstance(url, str) or not url.strip():
        return []
    url = url.strip()
    vid = extract_video_id(url)
    keys: list[str] = []
    for record in records:
        key = record.get("key")
        urls = record.get("urls")
        if not (isinstance(key, str) and key and isinstance(urls, list) and len(urls) == 1):
            continue
        if urls[0] == url or (vid is not None and record_video_id(record) == vid):
            keys.append(key)
    return keys


def make_failed_record(
    urls: list,
    meta: dict | None,
    title: str,
    error: str,
    playlist_id: str | None = None,
) -> FailedRecord:
    """
    Normalize a failure into a display-ready record for the store.

    ``playlist_id`` is written only when known, so pre-#23 stores and records
    stay byte-identical; the key is absent, never None.
    """
    meta = meta or {}
    record: FailedRecord = {
        "key": urls[0] if urls else title,
        "urls": list(urls),
        "source": meta.get("type") or meta.get("source") or "unknown",
        "site": meta.get("site") or "unknown",
        "title": title,
        "failed_at": get_local_timestamp(),
        "error": error[:_MAX_ERROR_LEN],
    }
    if playlist_id:
        record["playlist_id"] = playlist_id
    return record


def progress_item_key(info: dict) -> str:
    """Identify the item a yt-dlp progress event's ``info_dict`` belongs to."""
    return str(
        info.get("id")
        or info.get("_filename")
        or info.get("url")
        or info.get("playlist_id")
        or "unknown",
    )


class FailureHook:
    """
    Progress hook buffering per-entry download errors.

    With ignoreerrors="only_download" (playlist sources), a failing entry never
    raises out of DownloadExecutor.execute - the only signal is its ERROR line, see
    record_log_error. (yt-dlp documents a progress event with status == "error" but
    never sends one; it is handled in case that changes.) A later
    "finished"/postprocessing event for the same video id means the video was
    downloaded after all, so the buffered failure is discarded. A postprocessing error
    comes after "finished" and so stays. flush() reports what remains.
    """

    def __init__(
        self,
        meta: dict | None,
        on_failure: Callable[[FailedRecord], None],
    ) -> None:
        """Initialize the hook with download metadata and a failure callback."""
        self.meta = meta or {}
        self.on_failure = on_failure
        self._buffered: dict[str, FailedRecord] = {}
        self._current_playlist_id: str | None = None
        # Per-run id -> title seen in flat playlist entries; never persisted.
        self._titles: dict[str, str] = {}
        # The entry yt-dlp is working on, which an ERROR line naming no video belongs to.
        self._current_entry: dict[str, Any] | None = None
        self._flat_entry_seen = False
        self._skipped_unavailable = 0

    def _vid_id(self, info: dict) -> str:
        return progress_item_key(info)

    def wrap_match_filter(self, inner: MatchFilter | None) -> MatchFilter:
        """
        Return a match_filter that remembers each entry, then defers to *inner*.

        yt-dlp hands every flat playlist entry to match_filter (incomplete=True) *before*
        extracting it. For members-only videos that flat entry is the only place the title
        is visible to us: the extraction that follows fails, and its ERROR line names only
        the id. Private/removed entries carry title=None there, so they stay untitled.
        It is called again with the extracted video, just before the download. An entry
        that *inner* lets through is the current one until the next call.
        Capture must never raise; *inner*'s return value and exceptions (notably
        DownloadCancelled) pass through untouched. A None *inner* means "download",
        as yt-dlp treats a missing filter.
        """

        def _mf(info: Mapping[str, Any], incomplete: bool = False) -> str | None:
            entry = self._read_entry(info)
            self._remember_title(entry)
            self._current_entry = None
            # "is True": yt-dlp also passes a set of field names, for an extracted video.
            self._flat_entry_seen = incomplete is True
            reason = inner(info, incomplete=incomplete) if inner is not None else None
            if reason is None and entry.get("id"):
                self._current_entry = entry
            if isinstance(reason, str) and reason.startswith(UNAVAILABLE_SKIP_PREFIX):
                self._skipped_unavailable += 1
            return reason

        return _mf

    @staticmethod
    def _read_entry(info: object) -> dict[str, Any]:
        """Copy the fields a failure record needs; {} for anything malformed."""
        # yt-dlp passes a ChainMap, not a dict, so guard on Mapping. A hostile
        # mapping whose .get raises must still never reach yt-dlp.
        if not isinstance(info, Mapping):
            return {}
        try:
            entry = {key: info.get(key) for key in _ENTRY_KEYS}
        except Exception as exc:  # capture must never break the filter
            log_exception(exc, "FailureHook: could not read a playlist entry")
            return {}
        if entry["ie_key"] == "Youtube" and entry["id"] and not entry["webpage_url"]:
            # A flat Short is listed under /shorts/, which a later success would not match.
            entry["webpage_url"] = _YOUTUBE_WATCH_URL.format(entry["id"])
        return entry

    def _remember_title(self, entry: dict[str, Any]) -> None:
        """Cache *entry*'s title under its id, if it has both."""
        vid = entry.get("id")
        title = entry.get("title")
        if isinstance(vid, str) and vid and isinstance(title, str) and title.strip():
            self._titles[vid] = title.strip()

    def _title_for(self, vid: object) -> str:
        """Return *vid*'s title captured from its playlist entry, else the untitled marker."""
        if isinstance(vid, str) and vid in self._titles:
            return self._titles[vid]
        return _untitled(vid if isinstance(vid, str) else None)

    def set_current_url(self, url: object) -> None:
        """
        Note the top-level URL yt-dlp is about to walk.

        One run can walk several playlists, and an extraction failure's ERROR line names only
        the video, so this is the only way to know which playlist a log-only failure came from.
        Never raises: it runs inside the download loop.
        """
        self._current_playlist_id = playlist_id_of(url)
        self._current_entry = None

    def start_next_item(self) -> None:
        """
        Forget the previous playlist entry once yt-dlp moves on to the next one.

        yt-dlp hands match_filter a flat entry only when its extractor always returns a
        single video (YouTube does). For others the previous entry would stay current, and
        an extractor crash would be filed under a video that was saved.
        """
        if not self._flat_entry_seen:
            self._current_entry = None
        self._flat_entry_seen = False

    def _buffer_failure(self, info: Mapping[str, Any], vid: str, error: str) -> None:
        """Buffer *error* under the video that *info* describes."""
        self._buffered[vid] = make_failed_record(
            urls=[info.get("webpage_url") or info.get("url") or vid],
            meta=self.meta,
            title=info.get("title") or self._title_for(info.get("id")),
            error=error,
            playlist_id=info.get("playlist_id") or self._current_playlist_id,
        )

    def __call__(self, d: dict) -> None:
        """Buffer an error event, or discard a buffered failure once the item finishes."""
        try:
            status = d.get("status")
            info = d.get("info_dict") or {}
            vid = self._vid_id(info)

            if status == "error":
                self._buffer_failure(
                    info, vid, str(d.get("error") or d.get("fragment_error") or "download error")
                )
            elif status == "finished":
                self._buffered.pop(vid, None)
            elif status == "postprocessing":
                postproc = (d.get("postprocessor") or "").lower()
                if "merger" in postproc or "ffmpegextractaudio" in postproc:
                    self._buffered.pop(vid, None)
        except (AttributeError, TypeError, OSError) as exc:
            # Never let failure capture break the download, but capture it
            log_exception(exc, "FailureHook failed while recording a download error")

    def record_log_error(self, message: str) -> None:
        """
        Buffer a per-entry failure parsed out of a yt-dlp ERROR line.

        Shares ``_buffered`` with the progress-hook path, keyed by video id, so a
        video that fails both ways is reported once, and one that later succeeds
        via a fallback still has its buffered failure discarded on "finished".

        Only extraction errors carry an ``[extractor] <id>:`` prefix. Any other error
        ("unable to download video data", "Postprocessing: ...") belongs to the entry
        wrap_match_filter last let through, and is ignored when there is none.
        """
        message = message.strip()
        match = _ENTRY_ERROR_RE.match(message)
        if match is None:
            self._record_bare_error(message)
            return
        vid = match.group("vid")
        if vid in self._buffered:
            return
        # The title comes from the flat playlist entry wrap_match_filter captured
        # before this extraction, when one was seen (members-only videos). Nothing
        # is re-fetched: extraction of the same URL just failed, and would again.
        self._buffered[vid] = make_failed_record(
            urls=[_entry_url(match.group("ie"), vid)],
            meta=self.meta,
            title=self._title_for(vid),
            error=match.group("reason").strip(),
            playlist_id=self._current_playlist_id,
        )

    def _record_bare_error(self, message: str) -> None:
        """Buffer an ERROR line that names no video under the current entry."""
        match = _BARE_ERROR_RE.match(message)
        entry = self._current_entry
        if match is None or entry is None:
            return
        vid = progress_item_key(entry)
        if vid not in self._buffered:
            self._buffer_failure(entry, vid, match.group("reason").strip())

    def unavailable_summary(self) -> str | None:
        """Count this run's private, removed and members-only videos; call before ``flush``."""
        failed = sum(is_unavailable_failure(r["error"]) for r in self._buffered.values())
        if not failed and not self._skipped_unavailable:
            return None
        return (
            f"Private, removed or members-only videos: {failed} failed, "
            f"{self._skipped_unavailable} skipped (already in Failed Downloads)"
        )

    def flush(self) -> None:
        """Report every still-buffered failure, then clear the buffer."""
        for record in self._buffered.values():
            try:
                self.on_failure(record)
            except (AttributeError, TypeError, OSError, RuntimeError) as exc:
                log_exception(exc, "FailureHook: on_failure callback failed")
        self._buffered.clear()


class ErrorCapturingLogger:
    """
    yt-dlp logger proxy that tees per-entry ERROR lines into a FailureHook.

    Install this only when ``ignoreerrors`` is set. Without it, a failing entry
    raises out of the download and the caller files the failure itself; teeing as
    well would file the same video twice under two different keys (the caller
    uses the URL the user supplied, this path the canonical watch URL).

    Every other logger method is delegated untouched, so the wrapped object keeps
    behaving as whatever it is - notably ``src.qyt.QLogger``, whose ``message_changed``
    signal the download thread reconnects after each run.
    """

    def __init__(
        self,
        inner: Any,  # noqa: ANN401 - duck-typed logger proxy target
        on_error_line: Callable[[str], None],
        on_next_item: Callable[[], None] = lambda: None,
    ) -> None:
        """Wrap *inner*, also reporting each error line and each start of a playlist entry."""
        self._inner = inner
        self._on_error_line = on_error_line
        self._on_next_item = on_next_item

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 - delegates to arbitrary logger attrs
        """Delegate warning and any other logger method to the wrapped logger."""
        return getattr(self._inner, name)

    def debug(self, msg: str) -> None:
        """Note when yt-dlp starts the next playlist entry, then log the line as usual."""
        if str(msg).startswith(_NEXT_ITEM_PREFIX):
            self._on_next_item()
        self._inner.debug(msg)

    def error(self, msg: str) -> None:
        """Record the line as a possible per-entry failure, then log it as usual."""
        try:
            self._on_error_line(str(msg))
        except (AttributeError, TypeError, ValueError) as exc:
            # Capturing a failure must never be the reason a download stops.
            log_exception(exc, "ErrorCapturingLogger: could not record an error line")
        self._inner.error(msg)
