"""About tab: icon artist credit, icon scaling, license row."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from PyQt6.QtCore import QDir
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

import src.settings_dialog as sd

_app = QApplication.instance() or QApplication([])

_ICONS_DIR = Path(__file__).resolve().parent.parent / "resources" / "icons"


@pytest.fixture
def icons_path(request: pytest.FixtureRequest) -> Iterator[None]:
    """Register (param True) or clear (False) the ``icons`` search path, then restore."""
    saved = QDir.searchPaths("icons")
    QDir.setSearchPaths("icons", [str(_ICONS_DIR)] if request.param else [])
    yield
    QDir.setSearchPaths("icons", saved)


@pytest.fixture
def dialog() -> sd.SettingsDialog:
    sd._init_runtime_settings()
    return sd.SettingsDialog()


def _about_tab(dialog: sd.SettingsDialog) -> QWidget:
    return dialog._build_about_tab()


@pytest.mark.parametrize(
    "icons_path", [True, False], ids=["registered", "unregistered"], indirect=True
)
def test_about_tab_credit_always_links_artist(icons_path: None, dialog: sd.SettingsDialog) -> None:
    tab = _about_tab(dialog)
    credit = tab.findChild(QLabel, "aboutArtCredit")
    assert credit is not None
    assert sd.ARTIST_URL in credit.text()
    assert sd.ARTIST_NAME in credit.text()
    assert credit.openExternalLinks()


@pytest.mark.parametrize("icons_path", [True], indirect=True)
def test_about_tab_icon_registered_scaled_within_bound(
    icons_path: None, dialog: sd.SettingsDialog
) -> None:
    tab = _about_tab(dialog)
    icon = tab.findChild(QLabel, "aboutIcon")
    assert icon is not None
    pix = icon.pixmap()
    assert not pix.isNull()
    assert max(pix.width(), pix.height()) == sd.ABOUT_ICON_SIZE


@pytest.mark.parametrize("icons_path", [False], indirect=True)
def test_about_tab_icon_unregistered_omits_icon_label(
    icons_path: None, dialog: sd.SettingsDialog
) -> None:
    tab = _about_tab(dialog)
    assert tab.findChild(QLabel, "aboutIcon") is None


@pytest.mark.parametrize("icons_path", [False], indirect=True)
def test_about_tab_license_row_is_gpl(icons_path: None, dialog: sd.SettingsDialog) -> None:
    tab = _about_tab(dialog)
    texts = [label.text() for label in tab.findChildren(QLabel)]
    assert "GPL-3.0" in texts
    assert "MIT License" not in texts
