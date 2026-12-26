"""Startup checks that must not delay the main window: yt-dlp version and PO-token provider."""

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QMessageBox

from src.pot_provider import PotProviderStatus, check_pot_provider, start_deno_warmup
from src.qt_threads import start_daemon_call
from src.version_utils import is_yt_dlp_update_available, yt_dlp_update_tooltip
from src.window_base import WindowState


class StartupChecksMixin(WindowState):
    """
    Runs the network and subprocess startup checks once the event loop is up.

    Invariant: nothing here blocks the GUI thread. The PyPI lookup can take its whole
    timeout on a bad connection and a cold ``deno.exe`` takes about a second, so running
    either before ``window.show()`` delays the window, and running either between ``show()``
    and ``app.exec()`` costs the taskbar icon (see tests/test_startup_order.py).
    """

    def _schedule_startup_checks(self) -> None:
        """Queue the checks for the first event-loop turn."""
        QTimer.singleShot(0, self._start_startup_checks)

    def _start_startup_checks(self) -> None:
        """Start every check on its own daemon thread."""
        # First: this marks the warm-up as started before control returns to the event loop,
        # and downloads only wait for a warm-up that has started (QYTQueue._await_deno_warm).
        # It is a no-op when the provider's files are missing.
        start_deno_warmup()
        start_daemon_call(
            self, check_pot_provider, self._on_pot_provider_checked, name="PotProviderCheck"
        )
        start_daemon_call(
            self,
            is_yt_dlp_update_available,
            self._on_ytdlp_update_checked,
            name="YtDlpUpdateCheck",
        )

    def _on_ytdlp_update_checked(self, result: object) -> None:
        """Show the update button if a newer yt-dlp exists; it starts hidden."""
        if not isinstance(result, tuple):  # the check raised; start_daemon_call logged it
            return
        update_available, current, latest = result
        self.buttonUpdate.setToolTip(yt_dlp_update_tooltip(current, latest))
        self.buttonUpdate.setVisible(update_available)

    def _on_pot_provider_checked(self, status: object) -> None:
        """Warn when the PO-token provider is incomplete."""
        if not isinstance(status, PotProviderStatus) or status.ok or self._pending_closing:
            return
        QMessageBox.warning(
            self,
            "PO Token Providers: none",
            "The YouTube PO-token provider is not fully set up "
            f"(missing: {status.summary()}).\n\n"
            "High-resolution downloads (1080p and above) will fail with HTTP 403 "
            '("unable to download video data"). Lower resolutions still work.\n\n'
            "See the README PO-token setup section to fix this.",
        )
