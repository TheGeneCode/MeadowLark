"""Settings dialog rows for the drop-target SponsorBlock hold."""

from unittest.mock import patch

from PyQt6.QtWidgets import QApplication, QCheckBox, QSpinBox

import src.settings_dialog as sd

_app = QApplication.instance() or QApplication([])

_HOLD = "VID_DL_DROP_SPONSORBLOCK_HOLD"
_HOURS = "VID_DL_DROP_SPONSORBLOCK_WAIT_HOURS"


def test_hold_rows_enable_wait_and_apply_persists_both() -> None:
    sd._init_runtime_settings()
    with (
        patch.dict(sd._runtime, {_HOLD: False, _HOURS: 24}),
        patch.object(sd, "_persist_setting") as persist,
    ):
        dialog = sd.SettingsDialog()
        check = dialog._edits[_HOLD]
        hours = dialog._edits[_HOURS]
        assert isinstance(check, QCheckBox)
        assert isinstance(hours, QSpinBox)
        assert not hours.isEnabled()
        check.setChecked(True)
        assert hours.isEnabled()
        hours.setValue(48)
        dialog._apply()

    persist.assert_any_call(_HOLD, True)
    persist.assert_any_call(_HOURS, 48)
