"""Tests for HeldDownloadsDialog."""

from datetime import datetime, timedelta
from unittest.mock import patch

from PyQt6.QtCore import QItemSelectionModel
from PyQt6.QtWidgets import QApplication, QMenu, QTableWidgetItem

from src.held_downloads_dialog import HeldDownloadsDialog
from src.release_status import format_release_at, to_release_at

_app = QApplication.instance() or QApplication([])

URL_A = "https://www.youtube.com/watch?v=AAAAAAAAAAA"
URL_B = "https://www.youtube.com/watch?v=BBBBBBBBBBB"


def _in(hours: float) -> str:
    return to_release_at(datetime.now().astimezone() + timedelta(hours=hours)) or ""


def _record(url: str = URL_A, **extra: object) -> dict:
    return {
        "url": url,
        "source": "1080",
        "title": "A Title",
        "first_seen": "2026-12-02 10:15:42",
        "release_after": _in(5),
        "last_checked": None,
        **extra,
    }


def _cell(dialog: HeldDownloadsDialog, row: int, col: int) -> QTableWidgetItem:
    item = dialog._table.item(row, col)
    assert item is not None
    return item


def _header_text(dialog: HeldDownloadsDialog, col: int) -> str:
    item = dialog._table.horizontalHeaderItem(col)
    assert item is not None
    return item.text()


def _select_all(dialog: HeldDownloadsDialog) -> None:
    selection = dialog._table.selectionModel()
    model = dialog._table.model()
    assert selection is not None
    assert model is not None
    flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
    for row in range(dialog._table.rowCount()):
        selection.select(model.index(row, 0), flags)


def test_held_columns_and_values() -> None:
    record = _record()
    dialog = HeldDownloadsDialog([record])

    headers = [_header_text(dialog, c) for c in range(4)]
    cells = [_cell(dialog, 0, c).text() for c in range(4)]
    assert headers == ["Title", "Dropped At", "Downloads By", "Target"]
    expected = ["A Title", "2026-12-02 10:15", format_release_at(record["release_after"]), "1080"]
    assert cells == expected


def test_held_sorted_soonest_download_first() -> None:
    dialog = HeldDownloadsDialog(
        [
            _record("https://x/1", title="late", release_after=_in(10)),
            _record("https://x/2", title="none", release_after=None),
            _record("https://x/3", title="soon", release_after=_in(1)),
        ],
    )

    titles = [_cell(dialog, r, 0).text() for r in range(3)]
    assert titles == ["soon", "late", "none"]


def test_held_title_falls_back_to_url() -> None:
    dialog = HeldDownloadsDialog([_record(title="")])

    assert _cell(dialog, 0, 0).text() == URL_A


def test_held_tooltip_shows_url_and_last_check() -> None:
    fresh = HeldDownloadsDialog([_record()])
    checked = HeldDownloadsDialog([_record(last_checked="2026-12-02 11:00:00")])

    tip = _cell(fresh, 0, 0).toolTip()
    assert URL_A in tip
    assert "not yet" in tip
    assert "2026-12-02 11:00:00" in _cell(checked, 0, 0).toolTip()


def test_held_context_menu_actions() -> None:
    dialog = HeldDownloadsDialog([_record(URL_A), _record(URL_B)])
    _select_all(dialog)
    captured: list[list[tuple[str, bool]]] = []

    def fake_exec(menu: QMenu, *_a: object) -> None:
        captured.append([(a.text(), a.isEnabled()) for a in menu.actions()])

    with patch.object(QMenu, "exec", fake_exec):
        dialog._show_context_menu(dialog._table.rect().center())

    assert captured == [
        [("Download Now (2)", True), ("Remove (2)", True), ("Open in Browser (2)", True)],
    ]


def test_held_download_now_emits_records() -> None:
    record = _record()
    dialog = HeldDownloadsDialog([record])
    _select_all(dialog)
    received: list = []
    dialog.download_now_requested.connect(received.append)

    dialog._download_selected()

    assert received == [[record]]


def test_held_count_label() -> None:
    dialog = HeldDownloadsDialog([_record(f"https://x/{i}") for i in range(3)])

    assert dialog._count_label.text() == "3 video(s) held for SponsorBlock"
