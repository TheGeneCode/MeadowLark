"""SponsorBlockHoldMixin: drop triage, store ownership and release, with a synchronous worker."""

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from src import window_sponsorblock_hold as mod
from src.pending_queue import load_pending_queue, save_pending_queue, upsert_pending
from src.sponsorblock_hold import HoldOutcome, TriageResult

URL_X = "https://www.youtube.com/watch?v=XXXXXXXXXXX"
URL_Y = "https://www.youtube.com/watch?v=YYYYYYYYYYY"
URL_Z = "https://www.youtube.com/watch?v=ZZZZZZZZZZZ"
VIMEO = "https://vimeo.com/12345"


class _Host(mod.SponsorBlockHoldMixin):
    def __init__(self, path):
        self.sponsorblock_hold_path = path
        self.checkSkipDownload = Mock(isChecked=Mock(return_value=False))
        self.checkIgnoreArchive = Mock(isChecked=Mock(return_value=False))
        self.request_detected = Mock()
        self.log = Mock()
        self.handle_log_entry = self.log
        self._hold_threads = {}
        self._hold_recheck_running = False
        self.buttonHeld = Mock()
        self._held_dialog = None

    def logged(self) -> str:
        return "\n".join(c.args[0] for c in self.log.call_args_list)


def _record(url, **extra):
    video_id = url.rsplit("=", 1)[1]
    return {
        "url": url,
        "source": "1080",
        "video_id": video_id,
        "title": f"title {video_id}",
        "first_seen": "2026-01-01 00:00:00",
        "release_after": datetime(2099, 1, 1, tzinfo=UTC).isoformat(),
        "last_checked": None,
        **extra,
    }


def _urls(path):
    return [r["url"] for r in load_pending_queue(path)]


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setattr(
        mod,
        "start_call_thread",
        lambda _parent, fn, on_done, **_kwargs: on_done(fn()),
    )
    monkeypatch.setattr(mod, "get_setting", lambda _key: True)
    monkeypatch.setattr(mod, "get_int_setting", lambda _key, default: default)
    monkeypatch.setattr(mod, "load_downloaded_video_ids", lambda _path: set())
    monkeypatch.setattr(mod, "resolve_cookiefile", lambda: "")
    return _Host(tmp_path / "holds.json")


@pytest.fixture
def triage(monkeypatch):
    fake = Mock(
        side_effect=lambda url, source, **_kw: TriageResult(url, source, HoldOutcome.READY_AGED),
    )
    monkeypatch.setattr(mod, "triage_drop", fake)
    return fake


@pytest.mark.parametrize(("enabled", "skip"), [(False, False), (True, True)])
def test_drop_inactive_passes_everything(host, triage, monkeypatch, enabled, skip):
    monkeypatch.setattr(mod, "get_setting", lambda _key: enabled)
    host.checkSkipDownload.isChecked.return_value = skip
    host.on_urls_dropped([URL_X, URL_Y], "1080")
    host.request_detected.assert_called_once_with([URL_X, URL_Y], "1080")
    triage.assert_not_called()


def test_drop_partitions_eligible_and_passthrough(host, triage):
    host.on_urls_dropped([URL_X, VIMEO], "1080")
    assert host.request_detected.call_args_list[0].args == ([VIMEO], "1080")
    assert [c.args[0] for c in triage.call_args_list] == [URL_X]


def test_drop_watch_later_url_stripped_before_triage(host, triage):
    host.on_urls_dropped([f"{URL_X}&list=WL"], "1080")
    assert triage.call_args.args[0] == URL_X


def test_triage_hold_persists_record(host, triage):
    triage.side_effect = lambda url, source, **_kw: TriageResult(
        url, source, HoldOutcome.HOLD, record=_record(url)
    )
    host.on_urls_dropped([URL_X], "1080")
    assert _urls(host.sponsorblock_hold_path) == [URL_X]
    assert "Held for SponsorBlock" in host.logged()
    host.request_detected.assert_not_called()


def test_triage_ready_goes_to_request_detected(host, triage):
    outcomes = {URL_X: HoldOutcome.READY_SEGMENTS, URL_Y: HoldOutcome.READY_AGED}
    triage.side_effect = lambda url, source, **_kw: TriageResult(url, source, outcomes[url])
    host.on_urls_dropped([URL_X, URL_Y], "1080")
    host.request_detected.assert_called_once_with([URL_X, URL_Y], "1080")
    assert _urls(host.sponsorblock_hold_path) == []


def test_triage_worker_crash_fails_open(host, monkeypatch):
    monkeypatch.setattr(
        mod,
        "start_call_thread",
        lambda _parent, _fn, on_done, **_kwargs: on_done(None),
    )
    host.on_urls_dropped([URL_X, URL_Y], "1080")
    host.request_detected.assert_called_once_with([URL_X, URL_Y], "1080")


def test_drop_already_held_video_skipped(host, triage):
    save_pending_queue(host.sponsorblock_hold_path, [_record(URL_X)])
    host.on_urls_dropped([URL_X], "1080")
    triage.assert_not_called()
    host.request_detected.assert_not_called()
    assert "Already held" in host.logged()


def test_drop_archived_video_passes_through(host, triage, monkeypatch):
    monkeypatch.setattr(mod, "load_downloaded_video_ids", lambda _path: {"XXXXXXXXXXX"})
    host.on_urls_dropped([URL_X], "1080")
    host.request_detected.assert_called_once_with([URL_X], "1080")
    triage.assert_not_called()


def test_recheck_releases_due_and_stamps_rest(host, monkeypatch):
    path = host.sponsorblock_hold_path
    save_pending_queue(path, [_record(URL_X), _record(URL_Y)])
    monkeypatch.setattr(
        mod,
        "due_holds",
        lambda snapshot, **_kw: [(snapshot[0], HoldOutcome.READY_SEGMENTS)],
    )
    host.check_sponsorblock_holds()
    host.request_detected.assert_called_once_with([URL_X], "1080")
    (remaining,) = load_pending_queue(path)
    assert remaining["url"] == URL_Y
    assert remaining["last_checked"]


def test_recheck_does_not_release_record_removed_meanwhile(host, monkeypatch):
    path = host.sponsorblock_hold_path
    save_pending_queue(path, [_record(URL_X)])

    def fake_due(snapshot, **_kw):
        save_pending_queue(path, [])
        return [(snapshot[0], HoldOutcome.READY_AGED)]

    monkeypatch.setattr(mod, "due_holds", fake_due)
    host.check_sponsorblock_holds()
    host.request_detected.assert_not_called()


def test_recheck_preserves_hold_added_meanwhile(host, monkeypatch):
    path = host.sponsorblock_hold_path
    save_pending_queue(path, [_record(URL_X)])

    def fake_due(_snapshot, **_kw):
        upsert_pending(path, _record(URL_Z))
        return []

    monkeypatch.setattr(mod, "due_holds", fake_due)
    host.check_sponsorblock_holds()
    assert _urls(path) == [URL_X, URL_Z]


@pytest.mark.parametrize("running", [True, False])
def test_recheck_skips_when_running_or_empty(host, monkeypatch, running):
    if running:
        save_pending_queue(host.sponsorblock_hold_path, [_record(URL_X)])
    host._hold_recheck_running = running
    fake = Mock(return_value=[])
    monkeypatch.setattr(mod, "due_holds", fake)
    host.check_sponsorblock_holds()
    fake.assert_not_called()


def test_recheck_failure_resets_running_flag(host, monkeypatch):
    path = host.sponsorblock_hold_path
    save_pending_queue(path, [_record(URL_X)])
    monkeypatch.setattr(
        mod,
        "start_call_thread",
        lambda _parent, _fn, on_done, **_kwargs: on_done(None),
    )
    before = load_pending_queue(path)
    host.check_sponsorblock_holds()
    assert host._hold_recheck_running is False
    assert load_pending_queue(path) == before


def _hold_result(url, source, **_kw):
    return TriageResult(url, source, HoldOutcome.HOLD, record=_record(url))


def test_drop_corrupt_store_downloads_original_urls(host, triage):
    host.sponsorblock_hold_path.write_bytes(b"\xff\xfe\x00bad")
    original = f"{URL_X}&list=WL"
    host.on_urls_dropped([original, VIMEO], "1080")
    host.request_detected.assert_called_once_with([original, VIMEO], "1080")
    triage.assert_not_called()


def test_drop_corrupt_wait_setting_downloads_once(host, triage, monkeypatch):
    monkeypatch.setattr(mod, "get_int_setting", Mock(side_effect=ValueError("bad int")))
    host.on_urls_dropped([URL_X], "1080")
    host.request_detected.assert_called_once_with([URL_X], "1080")
    triage.assert_not_called()


def test_triage_hold_with_failed_save_downloads_now(host, triage, monkeypatch):
    triage.side_effect = _hold_result
    monkeypatch.setattr(
        "src.pending_queue.atomic_write_text",
        Mock(side_effect=OSError("disk full")),
    )
    host.on_urls_dropped([URL_X], "1080")
    host.request_detected.assert_called_once_with([URL_X], "1080")
    assert "Held for SponsorBlock" not in host.logged()


def test_start_triage_error_after_delivery_does_not_request_twice(host, triage, monkeypatch):
    def deliver_then_raise(_parent, fn, on_done, **_kwargs):
        on_done(fn())
        msg = "late failure"
        raise RuntimeError(msg)

    monkeypatch.setattr(mod, "start_call_thread", deliver_then_raise)
    host.on_urls_dropped([URL_X], "1080")
    host.request_detected.assert_called_once_with([URL_X], "1080")


def test_same_video_dropped_twice_while_triage_in_flight_holds_once(host, triage, monkeypatch):
    triage.side_effect = _hold_result
    pending = []
    monkeypatch.setattr(
        mod,
        "start_call_thread",
        lambda _parent, fn, on_done, **_kwargs: pending.append((fn, on_done)),
    )
    host.on_urls_dropped([URL_X], "1080")
    host.on_urls_dropped([URL_X], "1080")
    for fn, on_done in pending:
        on_done(fn())
    assert _urls(host.sponsorblock_hold_path) == [URL_X]
    host.request_detected.assert_not_called()


def test_release_request_raising_reholds_only_that_record(host):
    path = host.sponsorblock_hold_path
    records = [_record(URL_X), _record(URL_Y)]
    save_pending_queue(path, records)
    host.request_detected.side_effect = [RuntimeError("boom"), None]
    host._release_held(records, "download now")
    assert [c.args[0] for c in host.request_detected.call_args_list] == [[URL_X], [URL_Y]]
    assert _urls(path) == [URL_X]


def test_release_held_removal_failure_requests_nothing(host):
    path = host.sponsorblock_hold_path
    path.write_bytes(b"\xff\xfe\x00bad")
    host._release_held([_record(URL_X)], "download now")
    host.request_detected.assert_not_called()


def test_release_held_removes_before_requesting(host):
    path = host.sponsorblock_hold_path
    save_pending_queue(path, [_record(URL_X)])
    seen = []
    host.request_detected.side_effect = lambda _urls_arg, _source: seen.append(_urls(path))
    host._release_held([_record(URL_X)], "download now")
    assert seen == [[]]


@pytest.mark.parametrize(("hours", "expected"), [(0, 1), (1, 1), (168, 168), (169, 168)])
def test_clamp_wait_hours(hours, expected):
    assert mod.clamp_wait_hours(hours) == expected


# --- UI glue ------------------------------------------------------------------


class _FakeHeldDialog:
    def __init__(self, *, raises: bool = False) -> None:
        self.raises = raises
        self.set_records_calls: list = []

    def set_records(self, records) -> None:
        if self.raises:
            msg = "deleted"
            raise RuntimeError(msg)
        self.set_records_calls.append(records)


def test_holds_changed_updates_button_and_dialog(host):
    dialog = _FakeHeldDialog()
    host._held_dialog = dialog
    records = [_record(URL_X), _record(URL_Y)]

    host._on_holds_changed(records)

    host.buttonHeld.setText.assert_called_with("SB 2")
    host.buttonHeld.setVisible.assert_called_with(True)
    assert dialog.set_records_calls == [records]


def test_holds_changed_empty_hides_button(host):
    host._on_holds_changed([])

    host.buttonHeld.setVisible.assert_called_with(False)


def test_holds_changed_dead_dialog_cleared(host):
    host._held_dialog = _FakeHeldDialog(raises=True)

    host._on_holds_changed([_record(URL_X)])

    assert host._held_dialog is None


def test_show_held_downloads_creates_wires_and_reuses_dialog(host, monkeypatch):
    save_pending_queue(host.sponsorblock_hold_path, [_record(URL_X)])
    dialog = Mock()
    factory = Mock(return_value=dialog)
    monkeypatch.setattr(mod, "HeldDownloadsDialog", factory)

    host._show_held_downloads()

    factory.assert_called_once_with([_record(URL_X)], host)
    dialog.download_now_requested.connect.assert_called_once_with(host._download_held_now)
    dialog.remove_requested.connect.assert_called_once_with(host._remove_held)
    dialog.destroyed.connect.assert_called_once_with(host._on_held_dialog_destroyed)
    dialog.show.assert_called_once()
    assert host._held_dialog is dialog

    host._show_held_downloads()

    factory.assert_called_once()
    assert dialog.raise_.called


def test_show_held_downloads_dead_dialog_is_recreated(host, monkeypatch):
    dead = Mock()
    dead.show.side_effect = RuntimeError("deleted")
    host._held_dialog = dead
    fresh = Mock()
    monkeypatch.setattr(mod, "HeldDownloadsDialog", Mock(return_value=fresh))
    monkeypatch.setattr("src.record_table_dialog.log_exception", Mock())

    host._show_held_downloads()

    assert host._held_dialog is fresh


def test_held_dialog_destroyed_clears_reference(host):
    host._held_dialog = _FakeHeldDialog()

    host._on_held_dialog_destroyed()

    assert host._held_dialog is None


def test_download_held_now_releases(host, monkeypatch):
    monkeypatch.setattr(mod, "enabled_heights", lambda: (1080,))
    a = _record(URL_X)
    upsert_pending(host.sponsorblock_hold_path, a)

    host._download_held_now([a])

    assert _urls(host.sponsorblock_hold_path) == []
    host.request_detected.assert_called_once_with([URL_X], "1080")


def test_download_held_now_skips_records_no_longer_stored(host, monkeypatch):
    monkeypatch.setattr(mod, "enabled_heights", lambda: (1080,))

    host._download_held_now([_record(URL_X)])

    host.request_detected.assert_not_called()
