"""Open a local file or folder with the OS default handler (Explorer, Finder, xdg-open)."""

import logging
import os
from pathlib import Path

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices

logger = logging.getLogger(__name__)


def open_local_path(path: str | os.PathLike[str]) -> bool:
    """
    Open *path* with the desktop's default handler; return False (and log) on failure.

    Cross-platform replacement for ``os.startfile`` (Windows-only, ImportError on POSIX).
    On Windows Qt routes a file URL through ShellExecute "open", i.e. the same call.
    Requires a QGuiApplication. The path is made absolute first: QUrl.fromLocalFile
    of a relative path yields a relative URL the handler cannot open.
    """
    target = Path(path).absolute()
    if QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
        return True
    logger.warning("Could not open %s with the desktop handler", target)
    return False
