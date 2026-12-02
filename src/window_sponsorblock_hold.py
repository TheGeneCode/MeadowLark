"""Main-window SponsorBlock hold: dropped YouTube videos wait for SponsorBlock segments."""

from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, QThread, QTimer

from src.config import (
    ARCHIVE_PATH,
    DROP_SPONSORBLOCK_WAIT_HOURS,
    SPONSORBLOCK_HOLD_FILE,
    SPONSORBLOCK_HOLD_RECHECK_MINUTES,
)
from src.held_downloads_dialog import HeldDownloadsDialog
from src.logging_utils import get_local_timestamp, log_exception
from src.pending_queue import (
    load_pending_queue,
    remove_pending_many,
    save_pending_queue,
    upsert_pending,
)
from src.podcast_filtering import load_downloaded_video_ids
from src.qt_threads import shutdown_qthread, start_call_thread
from src.record_table_dialog import refocus_dialog
from src.release_status import format_release_at
from src.resolutions import source_key
from src.settings_dialog import enabled_heights, get_int_setting, get_setting
from src.sponsorblock_hold import (
    HoldOutcome,
    TriageResult,
    due_holds,
    is_hold_eligible,
    triage_drop,
)
from src.url_utils import extract_video_id, strip_watch_later
from src.window_base import WindowState
from src.ydl_options import resolve_cookiefile

if TYPE_CHECKING:
    from src.record_table_dialog import RecordTableDialog

# Same range the Settings spin box enforces; a hand-edited .env value is not range-checked.
MIN_WAIT_HOURS = 1
MAX_WAIT_HOURS = 168

_TRIAGE_FAILED_MSG = "SponsorBlock check failed; downloading now."


def _triage_all(
    urls: tuple[str, ...],
    source: str,
    *,
    wait: timedelta,
    now: datetime,
    cookiefile: str | None,
) -> list[TriageResult]:
    """Worker body: triage each dropped URL. Plain values in, decisions out; no Qt, no store."""
    return [triage_drop(u, source, wait=wait, now=now, cookiefile=cookiefile) for u in urls]


def clamp_wait_hours(hours: int) -> int:
    """Clamp the configured SponsorBlock wait to ``MIN_WAIT_HOURS``..``MAX_WAIT_HOURS``."""
    return min(max(hours, MIN_WAIT_HOURS), MAX_WAIT_HOURS)


def _held_video_id(record: dict) -> str | None:
    """Return a held record's Video Key, falling back to its URL for hand-edited records."""
    return record.get("video_id") or extract_video_id(record.get("url"))


class SponsorBlockHoldMixin(WindowState):
    """
    Hold dropped YouTube videos until SponsorBlock has segments or their wait expires.

    Invariants:
    1. Only GUI-thread code writes ``self.sponsorblock_hold_path``. Worker callables passed
       to ``start_call_thread`` capture plain values (lists of dict copies, ``timedelta``,
       ``datetime``, ``str``) and never touch widgets, ``get_setting`` or the store.
    2. A drop is never lost. Every URL reaching ``on_urls_dropped`` ends up either in
       ``request_detected`` or in the store: a worker that returns ``None`` (crashed), any
       exception on the GUI side, and a hold whose store write did not stick all fall back
       to ``request_detected``.
    3. Released Videos go through ``request_detected`` directly, never back through
       ``on_urls_dropped``, so a forced or expired hold is never re-held.
    """

    def _setup_sponsorblock_hold(self) -> None:
        """Initialise hold state, start the hourly recheck and schedule the startup one."""
        self.sponsorblock_hold_path = SPONSORBLOCK_HOLD_FILE
        self._hold_threads: dict[QThread, QObject] = {}
        self._hold_recheck_running = False
        self._held_dialog: RecordTableDialog | None = None
        self.sponsorblock_hold_timer = QTimer(self)
        self.sponsorblock_hold_timer.setInterval(SPONSORBLOCK_HOLD_RECHECK_MINUTES * 60 * 1000)
        self.sponsorblock_hold_timer.timeout.connect(self.check_sponsorblock_holds)
        self.sponsorblock_hold_timer.start()
        # Runs once the window is up: releases anything whose wait expired while the
        # app (or the computer) was off.
        QTimer.singleShot(0, self.check_sponsorblock_holds)
        try:
            self._on_holds_changed(load_pending_queue(self.sponsorblock_hold_path))
        except Exception as exc:
            # A store that will not even decode must not stop the window from opening.
            log_exception(exc, "SponsorBlock hold: could not read the hold store")

    def _hold_active(self) -> bool:
        """Return True when new drops should be checked against SponsorBlock."""
        # Skip Download marks the archive instantly, so holding would be wrong.
        return bool(get_setting("VID_DL_DROP_SPONSORBLOCK_HOLD")) and (
            not self.checkSkipDownload.isChecked()
        )

    def on_urls_dropped(self, urls: list, source: str) -> None:
        """Drop Target slot: hold eligible fresh YouTube videos, pass the rest through."""
        if not urls:
            self.request_detected(urls, source)
            return
        try:
            if not self._hold_active():
                passthrough, eligible = list(urls), []
            else:
                passthrough, eligible = self._partition_drop(urls, source)
        except Exception as exc:
            # E.g. a store or archive that will not decode: download as if the hold were off.
            log_exception(exc, "SponsorBlock hold: could not sort dropped URLs")
            self.handle_log_entry(_TRIAGE_FAILED_MSG)
            self.request_detected(urls, source)
            return
        try:
            if passthrough:
                self.request_detected(passthrough, source)
        finally:
            # A failing pass-through request must not take the eligible URLs with it.
            if eligible:
                self._start_triage(eligible, source)

    def _partition_drop(self, urls: list, source: str) -> tuple[list, list[str]]:
        """
        Split a drop into (pass-through originals, eligible cleaned URLs), keeping order.

        Already-archived Videos pass through (yt-dlp skips them instantly) unless Ignore
        Archive is checked; already-held Videos are logged and dropped, since the store has them.
        """
        cleaned = [strip_watch_later(u) for u in urls]
        if not any(is_hold_eligible(c, source) for c in cleaned):
            return list(urls), []
        archived = (
            set()
            if self.checkIgnoreArchive.isChecked()
            else load_downloaded_video_ids(str(ARCHIVE_PATH))
        )
        held = {_held_video_id(r) for r in load_pending_queue(self.sponsorblock_hold_path)}
        passthrough: list = []
        eligible: list[str] = []
        for url, clean in zip(urls, cleaned, strict=True):
            video_id = extract_video_id(clean)
            if not is_hold_eligible(clean, source) or video_id in archived:
                passthrough.append(url)
            elif video_id in held:
                self.handle_log_entry(f"Already held for SponsorBlock: {url}")
            else:
                eligible.append(clean)
        return passthrough, eligible

    def _start_triage(self, urls: list[str], source: str) -> None:
        """Check SponsorBlock and publish times for ``urls`` on a worker thread."""
        urls = list(urls)
        delivered = False

        def on_done(result: object) -> None:
            nonlocal delivered
            delivered = True
            self._on_triage_finished(urls, source, result)

        try:
            hours = clamp_wait_hours(
                get_int_setting("VID_DL_DROP_SPONSORBLOCK_WAIT_HOURS", DROP_SPONSORBLOCK_WAIT_HOURS)
            )
            work = partial(
                _triage_all,
                tuple(urls),
                source,
                wait=timedelta(hours=hours),
                now=datetime.now(UTC),
                cookiefile=resolve_cookiefile(),
            )
            self.handle_log_entry(f"Checking SponsorBlock for {len(urls)} dropped video(s)...")
            start_call_thread(
                self,
                work,
                on_done,
                name="SponsorBlockTriageThread",
                registry=self._hold_threads,
            )
        except Exception as exc:
            # E.g. a corrupt wait setting (get_int_setting raises ValueError). Only fail open
            # if the result was never delivered, or the URLs would be requested twice.
            log_exception(exc, "SponsorBlock hold: could not start the drop check")
            if not delivered:
                self.handle_log_entry(_TRIAGE_FAILED_MSG)
                self.request_detected(urls, source)

    def _on_triage_finished(self, urls: list[str], source: str, results: object) -> None:
        """Persist held Videos and download the rest; anything unhandled downloads now."""
        handled: set[str] = set()
        path = self.sponsorblock_hold_path
        try:
            if not isinstance(results, list):
                self.handle_log_entry(_TRIAGE_FAILED_MSG)
                return
            decisions = [r for r in results if isinstance(r, TriageResult)]
            holds = [r for r in decisions if r.outcome is HoldOutcome.HOLD and r.record]
            ready = [r for r in decisions if r not in holds]
            for r in ready:
                self.handle_log_entry(f"{r.note or r.outcome.value}: {r.url}")
            if ready:
                ready_urls = [r.url for r in ready]
                handled.update(ready_urls)
                self.request_detected(ready_urls, source)
            for r in holds:
                upsert_pending(path, dict(r.record or {}))
            # save_pending_queue swallows write errors, so confirm against the disk: a hold
            # that did not persist is left unhandled and downloads now (invariant 2).
            records = load_pending_queue(path)
            stored = {rec.get("url") for rec in records}
            for r in holds:
                if r.url not in stored:
                    continue
                handled.add(r.url)
                record = r.record or {}
                title = record.get("title") or r.url
                when = format_release_at(record.get("release_after"))
                self.handle_log_entry(f"Held for SponsorBlock: {title} — downloads by {when}")
            self._on_holds_changed(records)
        except Exception as exc:
            log_exception(exc, "SponsorBlock hold: handling the drop check failed")
        finally:
            leftover = [u for u in urls if u not in handled]
            if leftover:
                self.request_detected(leftover, source)

    def check_sponsorblock_holds(self) -> None:
        """
        Timer slot: release held Videos that now have segments or whose wait expired.

        Runs regardless of the enable setting, so turning the feature off never strands
        held Videos.
        """
        if self._hold_recheck_running:
            return
        try:
            records = load_pending_queue(self.sponsorblock_hold_path)
            if not records:
                self._on_holds_changed([])
                return
            snapshot = [dict(r) for r in records]
            work = partial(due_holds, snapshot, now=datetime.now(UTC))
            self._hold_recheck_running = True
            start_call_thread(
                self,
                work,
                partial(self._on_recheck_finished, snapshot),
                name="SponsorBlockRecheckThread",
                registry=self._hold_threads,
            )
        except Exception as exc:
            self._hold_recheck_running = False
            log_exception(exc, "SponsorBlock hold: could not start the recheck")

    def _on_recheck_finished(self, snapshot: list[dict], due: object) -> None:
        """Reconcile a recheck against a fresh store load, then release what is due."""
        try:
            if not isinstance(due, list):
                self.handle_log_entry("SponsorBlock recheck failed; will retry next hour.")
                return
            path = self.sponsorblock_hold_path
            # Fresh load: a Remove, Download Now or new hold during the worker run wins.
            records = load_pending_queue(path)
            due_by_url: dict[str, HoldOutcome] = {rec["url"]: outcome for rec, outcome in due}
            checked = {r.get("url") for r in snapshot}
            stamp = get_local_timestamp()
            stamped = False
            for record in records:
                url = record.get("url")
                if url in checked and url not in due_by_url:
                    record["last_checked"] = stamp
                    stamped = True
            if stamped:
                save_pending_queue(path, records)
            release = [r for r in records if r.get("url") in due_by_url]
            if release:
                reasons = {url: outcome.value for url, outcome in due_by_url.items()}
                self._release_held(release, reasons)
            else:
                self._on_holds_changed(records)
        except Exception as exc:
            log_exception(exc, "SponsorBlock hold: handling the recheck failed")
        finally:
            self._hold_recheck_running = False

    def _release_held(self, records: list[dict], reasons: dict[str, str] | str) -> None:
        """
        Remove held records from the store, then download them through ``request_detected``.

        Remove-first means a failure path can't leave a duplicate hold. A record whose
        request raises is put back so the next recheck retries it instead of losing it.
        """
        runnable = [r for r in records if r.get("url")]
        if not runnable:
            return
        path = self.sponsorblock_hold_path
        try:
            remaining = remove_pending_many(path, [r["url"] for r in runnable])
        except Exception as exc:
            # Nothing was removed, so nothing is requested: the holds stay for the next recheck.
            log_exception(exc, "SponsorBlock hold: could not remove released holds")
            return
        # enabled_heights() never returns an empty tuple, so [0] is safe.
        fallback_source = source_key(enabled_heights()[0])
        for record in runnable:
            url = record["url"]
            reason = reasons if isinstance(reasons, str) else reasons.get(url, "released")
            self.handle_log_entry(f"Releasing held video ({reason}): {record.get('title') or url}")
            try:
                self.request_detected([url], record.get("source") or fallback_source)
            except Exception as exc:
                log_exception(exc, f"SponsorBlock hold: could not queue released {url}")
                remaining = upsert_pending(path, record)
        self._on_holds_changed(remaining)

    def _remove_held(self, urls: list[str]) -> None:
        """Drop held Videos without downloading them."""
        try:
            self._on_holds_changed(remove_pending_many(self.sponsorblock_hold_path, urls))
        except Exception as exc:
            log_exception(exc, "SponsorBlock hold: could not remove holds")

    def _download_held_now(self, records: list[dict]) -> None:
        """Release held Videos immediately, skipping any a stale dialog no longer has stored."""
        try:
            stored = {r.get("url") for r in load_pending_queue(self.sponsorblock_hold_path)}
        except Exception as exc:
            log_exception(exc, "SponsorBlock hold: could not read the hold store")
            return
        present = [r for r in records if r.get("url") in stored]
        if present:
            self._release_held(present, "download now")

    def _on_holds_changed(self, records: list[dict]) -> None:
        """Refresh hold UI: top-bar count button and, when open, the holds dialog."""
        self.buttonHeld.setText(f"SB {len(records)}")
        self.buttonHeld.setVisible(bool(records))
        if self._held_dialog is not None:
            try:
                self._held_dialog.set_records(records)
            except RuntimeError:
                # The Qt object was deleted without `destroyed` reaching us.
                self._held_dialog = None

    def _show_held_downloads(self) -> None:
        """Open (or refocus) the non-blocking SponsorBlock holds dialog."""
        if refocus_dialog(self._held_dialog, "Failed to focus SponsorBlock holds dialog"):
            return
        dialog = HeldDownloadsDialog(load_pending_queue(self.sponsorblock_hold_path), self)
        dialog.download_now_requested.connect(self._download_held_now)
        dialog.remove_requested.connect(self._remove_held)
        dialog.destroyed.connect(self._on_held_dialog_destroyed)
        dialog.show()
        self._held_dialog = dialog

    def _on_held_dialog_destroyed(self) -> None:
        self._held_dialog = None

    def _shutdown_hold_threads(self) -> None:
        """
        Stop running triage/recheck workers on window close.

        Store writes are atomic and GUI-thread-only, so a terminated worker cannot corrupt
        the store; a drop whose triage is killed is lost (documented, deferred in the strategy).
        """
        for thread in list(self._hold_threads):
            shutdown_qthread(thread, name=thread.objectName(), log=self.logEdit.appendPlainText)
