"""
Invariants for the Settings dialog's HELP_TEXT popups.

QMessageBox turns on word-wrap and clamps its label to a soft width limit as soon
as any line exceeds it, so a hard line break placed mid-sentence (pre-wrapped to
an assumed width) gets soft-wrapped first and then leaves a one-word stub line.
"""

import pytest

from src.settings_dialog import HELP_TEXT

_SENTENCE_END = (".", ":", "!", "?")


@pytest.mark.parametrize("key", sorted(HELP_TEXT))
def test_hard_line_breaks_only_end_sentences(key: str) -> None:
    """Every newline must close a sentence or paragraph; QMessageBox does the wrapping."""
    broken_lines = HELP_TEXT[key].split("\n")[:-1]
    mid_sentence = [line for line in broken_lines if line and not line.endswith(_SENTENCE_END)]
    assert not mid_sentence, f"{key} breaks lines mid-sentence: {mid_sentence}"
