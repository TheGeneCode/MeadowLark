"""
Painted status icons for the main window's indicators.

The indicators used to be emoji text (U+2705, U+23F3, U+1F504, U+2754). Those code
points exist only in colour-emoji fonts: Windows and macOS ship one, but Linux
(and WSL) does not by default and the app bundles none, so Qt found no glyph and
drew an empty box. Painting the icons with QPainter removes the font dependency
and looks the same on every platform. Plain text glyphs that DejaVu Sans covers
(such as U+26A0 and U+2699 on the top buttons) render fine and stay as text.
"""

import math
from collections.abc import Callable
from enum import Enum

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QPolygonF

# Painted at a generous size and scaled down by QIcon, so it stays crisp on HiDPI.
_SIZE = 64
_CENTER = QPointF(_SIZE / 2, _SIZE / 2)


class StatusIcon(Enum):
    """The distinct status pictures an indicator can show."""

    OK = "ok"
    WAITING = "waiting"
    BUSY = "busy"
    WARNING = "warning"
    UNKNOWN = "unknown"
    UPDATE = "update"
    UPDATE_FAILED = "update_failed"


def _round_pen(color: QColor, width: float) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _disc(painter: QPainter, color: str) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(QRectF(4, 4, _SIZE - 8, _SIZE - 8))


def _paint_ok(painter: QPainter) -> None:
    """Green disc with a white tick."""
    _disc(painter, "#2e9d4f")
    painter.setPen(_round_pen(QColor("white"), 7))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPolyline(QPolygonF([QPointF(18, 33), QPointF(28, 43), QPointF(46, 22)]))


def _paint_waiting(painter: QPainter) -> None:
    """Amber hourglass with sand in both bulbs."""
    color = QColor("#c8891c")
    painter.setPen(_round_pen(color, 5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawLine(QPointF(16, 8), QPointF(48, 8))
    painter.drawLine(QPointF(16, 56), QPointF(48, 56))
    glass = [(20, 10), (44, 10), (35, 32), (44, 54), (20, 54), (29, 32)]
    painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in glass]))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    for sand in ([(25, 16), (39, 16), (32, 27)], [(32, 40), (40, 51), (24, 51)]):
        painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in sand]))


def _paint_busy(painter: QPainter) -> None:
    """Blue clockwise circular arrow."""
    color = QColor("#2f7fd1")
    radius = 20.0
    start_deg, span_deg = 90.0, -300.0  # Qt arcs: 0 = 3 o'clock, positive = counter-clockwise.
    painter.setPen(_round_pen(color, 6))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    arc_rect = QRectF(_CENTER.x() - radius, _CENTER.y() - radius, 2 * radius, 2 * radius)
    painter.drawArc(arc_rect, int(start_deg * 16), int(span_deg * 16))
    # Arrowhead at the arc's end, pointing along the clockwise tangent (screen coords, y down).
    end = math.radians(start_deg + span_deg)
    tip_base = QPointF(_CENTER.x() + radius * math.cos(end), _CENTER.y() - radius * math.sin(end))
    direction = QPointF(math.sin(end), math.cos(end))
    normal = QPointF(-direction.y(), direction.x())
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPolygon(
        QPolygonF([tip_base + direction * 11, tip_base + normal * 9, tip_base - normal * 9]),
    )


def _paint_warning(painter: QPainter) -> None:
    """Amber triangle with a dark exclamation mark."""
    amber = QColor("#f0ad4e")
    painter.setPen(_round_pen(amber, 4))
    painter.setBrush(amber)
    painter.drawPolygon(QPolygonF([QPointF(32, 6), QPointF(59, 56), QPointF(5, 56)]))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#3b2a00"))
    painter.drawRoundedRect(QRectF(29, 20, 6, 22), 3, 3)
    painter.drawEllipse(QRectF(29, 46, 6, 6))


def _paint_unknown(painter: QPainter) -> None:
    """Grey disc with a white question mark (ASCII, present in every font)."""
    _disc(painter, "#8c8c8c")
    font = QFont()
    font.setPixelSize(40)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("white"))
    painter.drawText(QRectF(0, 0, _SIZE, _SIZE), Qt.AlignmentFlag.AlignCenter, "?")


def _paint_download_arrow(painter: QPainter, color_name: str) -> None:
    """Heavy filled down arrow resting on a tray bar; reads clearly at 16-24 px."""
    color = QColor(color_name)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    arrow = [(24, 6), (40, 6), (40, 28), (52, 28), (32, 46), (12, 28), (24, 28)]
    painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in arrow]))
    painter.drawRoundedRect(QRectF(10, 51, 44, 8), 4, 4)


def _paint_update(painter: QPainter) -> None:
    """Blue download arrow: a yt-dlp update is available."""
    _paint_download_arrow(painter, "#2f7fd1")


def _paint_update_failed(painter: QPainter) -> None:
    """Red download arrow: the update attempt failed."""
    _paint_download_arrow(painter, "#d9534f")


_PAINTERS: dict[StatusIcon, Callable[[QPainter], None]] = {
    StatusIcon.UPDATE: _paint_update,
    StatusIcon.UPDATE_FAILED: _paint_update_failed,
    StatusIcon.OK: _paint_ok,
    StatusIcon.WAITING: _paint_waiting,
    StatusIcon.BUSY: _paint_busy,
    StatusIcon.WARNING: _paint_warning,
    StatusIcon.UNKNOWN: _paint_unknown,
}


def status_icon(kind: StatusIcon) -> QIcon:
    """
    Paint the icon for ``kind``. Needs a live QGuiApplication (QPixmap does).

    Not cached: a module-level QIcon would outlive the QApplication at interpreter
    exit, and painting a 64px pixmap on an indicator state change is negligible.
    """
    pixmap = QPixmap(_SIZE, _SIZE)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _PAINTERS[kind](painter)
    finally:
        painter.end()
    return QIcon(pixmap)
