"""Colors for the light and dark looks, and the status light icons."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from html import escape
from types import MappingProxyType

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPalette, QPen, QPixmap

from .model import Light


@dataclass(frozen=True, slots=True)
class Colors:
    """One look, as color codes."""

    window: str
    card: str
    field: str
    text: str
    dim: str
    line: str
    accent: str
    on_accent: str


LIGHT_LOOK = Colors(
    "#f3f4f6", "#ffffff", "#ffffff", "#1b1f24", "#5b6470", "#cfd4da", "#1f5fbf", "#ffffff"
)
DARK_LOOK = Colors(
    "#1c1f24", "#272b31", "#454d58", "#e7eaee", "#a3acb8", "#434a54", "#6ea8ff", "#10151c"
)

LAMPS: Mapping[Light, str] = MappingProxyType(
    {
        Light.GREEN: "#2e9e4f",
        Light.AMBER: "#e59a0c",
        Light.RED: "#d23b3b",
        Light.GREY: "#7f8894",
    }
)


def palette(colors: Colors) -> QPalette:
    """Return the Qt palette for a look."""
    made = QPalette()
    roles = (
        (QPalette.ColorRole.Window, colors.window),
        (QPalette.ColorRole.Base, colors.field),
        (QPalette.ColorRole.AlternateBase, colors.window),
        (QPalette.ColorRole.Button, colors.card),
        (QPalette.ColorRole.ToolTipBase, colors.card),
        (QPalette.ColorRole.WindowText, colors.text),
        (QPalette.ColorRole.Text, colors.text),
        (QPalette.ColorRole.ButtonText, colors.text),
        (QPalette.ColorRole.ToolTipText, colors.text),
        (QPalette.ColorRole.PlaceholderText, colors.dim),
        (QPalette.ColorRole.Highlight, colors.accent),
        (QPalette.ColorRole.HighlightedText, colors.on_accent),
    )
    for role, code in roles:
        made.setColor(role, QColor(code))
    faded = QColor(colors.dim)
    faded.setAlpha(150)
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
    ):
        made.setColor(QPalette.ColorGroup.Disabled, role, faded)
    return made


def style_sheet(colors: Colors) -> str:
    """Return the style rules that a palette can't express."""
    return f"""
    QFrame#card {{ background: {colors.card}; border: 1px solid {colors.line};
                   border-radius: 6px; }}
    QPushButton[side="true"] {{ background: {colors.field}; color: {colors.text};
                                border: 1px solid {colors.line}; padding: 3px 10px; }}
    QPushButton[side="true"]:checked {{ background: {colors.accent}; color: {colors.on_accent};
                                        font-weight: bold; }}
    QPushButton[side="true"]:focus {{ border: 1px solid {colors.text}; }}
    QPlainTextEdit {{ background: {colors.card}; }}
    QLabel[dim="true"] {{ color: {colors.dim}; }}
    QPushButton#sync {{ background: {colors.accent}; color: {colors.on_accent};
                        border: none; border-radius: 4px; padding: 6px 22px; font-weight: bold; }}
    QPushButton#sync:disabled {{ background: {colors.line}; color: {colors.dim}; }}
    QPushButton#sync:focus {{ border: 2px solid {colors.text}; }}
    QLabel#banner {{ background: {LAMPS[Light.RED]}; color: #ffffff; padding: 6px; }}
    """


def _draw_mark(painter: QPainter, light: Light, size: float) -> None:
    """Draw the shape that tells the lights apart without seeing their color."""
    pen = QPen(QColor("#ffffff"), size * 0.12)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)

    def at(x: float, y: float) -> QPointF:
        return QPointF(x * size, y * size)

    if light is Light.GREEN:
        painter.drawPolyline([at(0.28, 0.52), at(0.44, 0.67), at(0.72, 0.35)])
    elif light is Light.AMBER:
        painter.drawPolyline([at(0.34, 0.45), at(0.5, 0.28), at(0.66, 0.45)])
        painter.drawLine(at(0.5, 0.3), at(0.5, 0.72))
    elif light is Light.RED:
        painter.drawLine(at(0.5, 0.26), at(0.5, 0.54))
        painter.drawPoint(at(0.5, 0.74))
    else:
        painter.drawLine(at(0.32, 0.5), at(0.68, 0.5))


def lamp(light: Light, size: int) -> QPixmap:
    """Return a status light picture.

    Args:
        light: Which light to draw.
        size: Its width and height before screen scaling.
    """
    scale = QGuiApplication.primaryScreen().devicePixelRatio()
    picture = QPixmap(round(size * scale), round(size * scale))
    picture.setDevicePixelRatio(scale)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(LAMPS[light]))
    painter.drawEllipse(QRectF(0.5, 0.5, size - 1, size - 1))
    _draw_mark(painter, light, float(size))
    painter.end()
    return picture


def tip(text: str) -> str:
    """Return tooltip text that shows exactly as written, even if it looks like HTML."""
    return f"<p style='white-space: pre-wrap'>{escape(text)}</p>" if text else ""
