"""
Status indicators must not depend on the platform having a colour-emoji font.

Linux (and WSL) ships no emoji font by default and the app bundles none, so emoji
code points such as U+2705 rendered as an empty box there. The indicators are
painted icons instead; these tests pin that no state is carried by a glyph.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication, QPushButton, QWidget

from src.status_icons import StatusIcon, status_icon
from src.window_download_lists import DownloadListsMixin
from src.window_layout import LayoutMixin
from src.window_podcast_check import PodcastCheckMixin

_app = QApplication.instance() or QApplication([])

_PODCAST_STATES = ["checking", "busy", "pending", "all_good", "error", "something-unknown"]


@pytest.mark.parametrize("kind", list(StatusIcon))
def test_status_icon_paints_visible_pixels(kind: StatusIcon) -> None:
    """Every icon kind renders something opaque, not a blank pixmap."""
    image = status_icon(kind).pixmap(32, 32).toImage()
    assert not image.isNull()
    opaque = sum(
        1
        for x in range(image.width())
        for y in range(image.height())
        if QColor(image.pixel(x, y)).alpha() > 0
    )
    assert opaque > image.width() * image.height() // 10


def test_status_icons_are_distinct() -> None:
    """Each state is visually distinguishable from the others."""
    images = {kind: status_icon(kind).pixmap(32, 32).toImage() for kind in StatusIcon}
    kinds = list(images)
    for i, a in enumerate(kinds):
        for b in kinds[i + 1 :]:
            assert images[a] != images[b], f"{a} and {b} render identically"


@pytest.mark.parametrize("state", _PODCAST_STATES)
def test_podcast_indicator_state_is_an_icon_not_a_glyph(state: str) -> None:
    """The indicator shows its state as an icon and carries no text glyph at all."""
    host = SimpleNamespace(podcastIndicator=QPushButton())
    PodcastCheckMixin._set_podcast_indicator(host, state)  # pyright: ignore[reportArgumentType]
    assert host.podcastIndicator.text() == ""
    assert not host.podcastIndicator.icon().isNull()
    assert host.podcastIndicator.toolTip()


class _RealLayoutHost(QWidget):
    """Real LayoutMixin builders on a QWidget, with only the click slots stubbed."""

    _build_top_buttons = LayoutMixin._build_top_buttons
    _build_podcast_container = LayoutMixin._build_podcast_container
    _set_podcast_indicator = PodcastCheckMixin._set_podcast_indicator
    _refresh_pending_button = DownloadListsMixin._refresh_pending_button

    def __init__(self) -> None:
        super().__init__()
        self._pending_dialog = None
        self.playlist_button_clicked = lambda _name: None
        for slot in (
            "_open_settings",
            "_show_failed_downloads",
            "_show_pending_downloads",
            "_show_held_downloads",
        ):
            setattr(self, slot, lambda: None)
        self._show_podcast_status = lambda: None


def test_real_pending_button_keeps_icon_with_count_text() -> None:
    """The built buttonPending carries the hourglass icon and no text until a count arrives."""
    host = _RealLayoutHost()
    host._keep = host._build_top_buttons()  # pyright: ignore[reportAttributeAccessIssue]
    button = host.buttonPending  # pyright: ignore[reportAttributeAccessIssue]
    assert not button.icon().isNull()
    assert button.text() == ""

    host._refresh_pending_button([object(), object(), object()])  # pyright: ignore[reportAttributeAccessIssue, reportArgumentType]
    assert button.text() == "3"
    assert not button.icon().isNull()


@pytest.mark.parametrize("state", _PODCAST_STATES)
def test_real_podcast_indicator_icon_fits_its_button(state: str) -> None:
    """On the built indicator every state yields an icon, drawn within the fixed button size."""
    host = _RealLayoutHost()
    host._keep = host._build_podcast_container()  # pyright: ignore[reportAttributeAccessIssue]
    indicator = host.podcastIndicator  # pyright: ignore[reportAttributeAccessIssue]
    host._set_podcast_indicator(state)  # pyright: ignore[reportAttributeAccessIssue]
    assert not indicator.icon().isNull()
    assert indicator.text() == ""
    assert indicator.iconSize().width() <= indicator.width()
    assert indicator.iconSize().height() <= indicator.height()


def test_no_emoji_only_code_points_in_ui_sources() -> None:
    """No source file re-introduces emoji (astral pictographs or the four retired BMP ones)."""
    root = Path(__file__).resolve().parent.parent
    files = [*(root / "src").rglob("*.py"), *root.glob("*.pyw")]
    retired = {0x2705, 0x23F3, 0x2754}
    offenders = [
        f"{path.relative_to(root)}: U+{ord(ch):04X}"
        for path in files
        for ch in path.read_text(encoding="utf-8")
        if 0x1F000 <= ord(ch) <= 0x1FFFF or ord(ch) in retired
    ]
    assert offenders == []


def test_pending_button_text_is_ascii_count() -> None:
    """The pending count stays ASCII; the hourglass comes from the button's icon."""
    texts: list[str] = []
    host = SimpleNamespace(
        buttonPending=SimpleNamespace(setText=texts.append, setVisible=lambda _v: None),
        _pending_dialog=None,
    )
    DownloadListsMixin._refresh_pending_button(host, [object(), object()])  # pyright: ignore[reportArgumentType]
    assert texts == ["2"]
