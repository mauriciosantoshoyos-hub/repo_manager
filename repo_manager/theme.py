"""The look: colors, the font, style rules and the painted status lights.

Everything except the status lights and the Sync buttons is a quiet blue-grey ink, so those are
the only bright colors on screen.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from html import escape
from pathlib import Path
from types import MappingProxyType

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QIcon,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
)

from .model import Light

FONT = "Figtree"


@dataclass(frozen=True, slots=True)
class Colors:
    """One look, as color codes.

    frame is the bars around the list, sheet the list itself, field anything you can press
    or type in, and accent the color of what is switched on.
    """

    frame: str
    sheet: str
    field: str
    hover: str
    text: str
    dim: str
    line: str
    accent: str
    on_accent: str


LIGHT_LOOK = Colors(
    frame="#e6e9f1",
    sheet="#fafbfd",
    field="#edf0f6",
    hover="#dfe4ee",
    text="#1f2440",
    dim="#626a88",
    line="#d3d8e5",
    accent="#30396e",
    on_accent="#ffffff",
)
DARK_LOOK = Colors(
    frame="#191d2b",
    sheet="#212637",
    field="#2e3449",
    hover="#3b425b",
    text="#e8eaf4",
    dim="#a0a7c1",
    line="#3a415a",
    accent="#c3ccf7",
    on_accent="#1b2036",
)

LAMPS: Mapping[Light, str] = MappingProxyType(
    {
        Light.GREEN: "#1fa06a",
        Light.AMBER: "#f0a91b",
        Light.RED: "#dd4650",
        Light.GREY: "#878fa9",
    }
)
SYNC, SYNC_HOVER = "#2268dc", "#3b7fee"
# White on amber is too faint to read.
_MARKS: Mapping[Light, str] = MappingProxyType(
    {Light.GREEN: "#ffffff", Light.AMBER: "#3a2600", Light.RED: "#ffffff", Light.GREY: "#ffffff"}
)


def load_font() -> QFont:
    """Return the bundled font, so the app looks the same on every machine."""
    for path in sorted((Path(__file__).parent / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(path))
    return QFont(FONT)


def sized(font: QFont, change: int, weight: QFont.Weight) -> QFont:
    """Return a copy of a font that is some points larger or smaller, in another weight."""
    made = QFont(font)
    made.setPointSize(max(6, font.pointSize() + change))
    made.setWeight(weight)
    return made


def palette(colors: Colors) -> QPalette:
    """Return the Qt palette for a look. The hand-painted controls take their colors from it."""
    made = QPalette()
    role = QPalette.ColorRole
    roles = (
        (role.Window, colors.frame),
        (role.Base, colors.sheet),
        (role.AlternateBase, colors.hover),
        (role.Button, colors.field),
        (role.Mid, colors.line),
        (role.ToolTipBase, colors.sheet),
        (role.WindowText, colors.text),
        (role.Text, colors.text),
        (role.ButtonText, colors.text),
        (role.ToolTipText, colors.text),
        (role.PlaceholderText, colors.dim),
        (role.Highlight, colors.accent),
        (role.HighlightedText, colors.on_accent),
        (role.Link, colors.accent),
    )
    for name, code in roles:
        made.setColor(name, QColor(code))
    faded = QColor(colors.dim)
    faded.setAlpha(140)
    for name in (role.WindowText, role.Text, role.ButtonText):
        made.setColor(QPalette.ColorGroup.Disabled, name, faded)
    return made


def style_sheet(c: Colors) -> str:
    """Return the style rules for the controls Qt draws itself."""
    return f"""
    QWidget#sheet, QFrame#repo {{ background: {c.sheet}; }}
    QFrame#repo {{ border: none; border-bottom: 1px solid {c.line}; }}
    QFrame#bar {{ background: {c.frame}; border: none; }}
    QFrame#top {{ background: {c.frame}; border: none; border-bottom: 1px solid {c.line}; }}
    QFrame#columns {{ background: {c.sheet}; border: none; border-bottom: 1px solid {c.line}; }}
    QScrollArea {{ background: {c.sheet}; border: none; }}
    QLabel {{ background: transparent; }}
    QLabel[dim="true"] {{ color: {c.dim}; }}
    QLabel#banner {{ background: {LAMPS[Light.RED]}; color: #ffffff; padding: 8px 16px; }}

    QLabel#link {{ color: {c.accent}; text-decoration: underline; }}

    QTabBar {{ background: transparent; }}
    QTabBar::tab {{ background: transparent; color: {c.dim}; padding: 6px 12px; margin-right: 2px;
        border: none; border-bottom: 2px solid transparent; }}
    QTabBar::tab:hover {{ color: {c.text}; }}
    QTabBar::tab:selected {{ color: {c.text}; border-bottom-color: {SYNC}; }}
    QTabBar::tab:focus {{ color: {c.accent}; }}

    QWidget#helpbody {{ background: {c.sheet}; }}
    QFrame#snippet {{ background: {c.field}; border: 1px solid {c.line}; border-radius: 6px; }}
    QFrame#tour {{ background: {c.frame}; border: 1px solid {c.line}; border-radius: 6px; }}
    QTreeWidget {{ background: {c.frame}; border: none; border-left: 1px solid {c.line};
        padding: 10px 4px 10px 8px; outline: none; show-decoration-selected: 0; }}
    QTreeWidget::item {{ padding: 4px 6px; border-radius: 4px; }}
    QTreeWidget::branch {{ background: transparent; }}
    QTreeWidget::item:hover {{ background: {c.hover}; }}
    QTreeWidget::item:selected {{ background: {c.accent}; color: {c.on_accent}; }}

    QPushButton, QToolButton {{ background: {c.field}; color: {c.text}; padding: 5px 12px;
        border: 1px solid {c.line}; border-radius: 6px; }}
    QPushButton:hover, QToolButton:hover {{ background: {c.hover}; }}
    QPushButton:pressed, QToolButton:pressed {{ background: {c.line}; }}
    QPushButton:focus, QToolButton:focus {{ border-color: {c.accent}; }}
    QPushButton:disabled, QToolButton:disabled {{ color: {c.dim}; background: transparent; }}
    QToolButton::menu-indicator {{ image: none; width: 0; }}

    QPushButton[quiet="true"], QToolButton[quiet="true"] {{ background: transparent;
        border-color: transparent; padding: 5px 9px; }}
    QPushButton[quiet="true"]:hover, QToolButton[quiet="true"]:hover {{ background: {c.hover}; }}
    QPushButton[quiet="true"]:focus, QToolButton[quiet="true"]:focus {{ border-color: {c.accent}; }}

    QPushButton[row="true"] {{ padding: 2px 8px; color: {c.dim}; }}
    QPushButton[row="true"]:hover, QPushButton[row="true"]:focus {{ color: {c.text}; }}
    QPushButton[row="true"]:disabled {{ color: {c.line}; }}

    QLabel#note {{ background: {c.field}; border-radius: 5px; padding: 2px 0; }}
    QLabel#nonote {{ color: {c.dim}; padding: 2px 0; }}
    QLabel#note:hover, QLabel#note:focus {{ background: {c.hover}; }}
    QLabel#nonote:hover, QLabel#nonote:focus {{ color: {c.text}; }}
    QPlainTextEdit {{ background: {c.sheet}; color: {c.text}; border: 1px solid {c.line};
        border-radius: 6px; padding: 2px 4px; selection-background-color: {c.accent};
        selection-color: {c.on_accent}; }}
    QPlainTextEdit:focus {{ border-color: {c.accent}; }}
    QTreeWidget#files {{ background: {c.sheet}; border: 1px solid {c.line}; border-radius: 6px;
        padding: 6px; }}
    QSplitter::handle {{ background: transparent; }}

    QPushButton[solo="true"] {{ background: {SYNC}; color: #ffffff; padding: 4px 14px;
        border-color: {SYNC}; }}
    QPushButton[solo="true"]:hover {{ background: {SYNC_HOVER}; border-color: {SYNC_HOVER}; }}
    QPushButton[solo="true"]:focus {{ border-color: {c.text}; }}
    QPushButton[solo="true"]:disabled {{ background: {c.line}; border-color: {c.line};
        color: {c.dim}; }}

    QPushButton[part] {{ border-radius: 0; margin: 0; padding: 4px 11px; border-right: none; }}
    QPushButton[part="first"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
    QPushButton[part="last"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px;
        border-right: 1px solid {c.line}; }}
    QPushButton[part]:checked {{ background: {c.accent}; color: {c.on_accent};
        border-color: {c.accent}; }}
    QPushButton[part]:checked:disabled {{ background: {c.line}; color: {c.dim};
        border-color: {c.line}; }}
    QPushButton[part]:focus {{ text-decoration: underline; }}

    QPushButton#sync {{ background: {SYNC}; color: #ffffff; border: 2px solid {SYNC};
        border-radius: 8px; padding: 7px 30px; }}
    QPushButton#sync:hover {{ background: {SYNC_HOVER}; border-color: {SYNC_HOVER}; }}
    QPushButton#sync:focus {{ border-color: {c.text}; }}
    QPushButton#sync:disabled {{ background: {c.line}; border-color: {c.line}; color: {c.dim}; }}

    QProgressBar {{ background: {c.line}; border: none; min-height: 2px; max-height: 2px; }}
    QProgressBar::chunk {{ background: {c.accent}; }}
    QTextBrowser {{ background: {c.frame}; color: {c.text}; border: none; padding: 0 12px;
        selection-background-color: {c.accent}; selection-color: {c.on_accent}; }}
    QLineEdit {{ background: {c.sheet}; border: 1px solid {c.line}; border-radius: 6px;
        padding: 6px 8px; selection-background-color: {c.accent};
        selection-color: {c.on_accent}; }}
    QLineEdit:focus {{ border-color: {c.accent}; }}
    QMenu, QComboBox QAbstractItemView {{ background: {c.sheet}; color: {c.text};
        border: 1px solid {c.line}; padding: 4px; outline: none;
        selection-background-color: {c.accent}; selection-color: {c.on_accent}; }}
    QMenu::item {{ padding: 6px 22px 6px 22px; border-radius: 4px; }}
    QMenu::item:selected {{ background: {c.accent}; color: {c.on_accent}; }}
    QToolTip {{ background: {c.sheet}; color: {c.text}; border: 1px solid {c.line};
        padding: 5px 7px; }}
    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {c.line}; border-radius: 4px; min-height: 36px;
        margin: 2px; }}
    QScrollBar::handle:vertical:hover {{ background: {c.dim}; }}
    QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
    QScrollBar::handle:horizontal {{ background: {c.line}; border-radius: 4px; min-width: 36px;
        margin: 2px; }}
    QScrollBar::handle:horizontal:hover {{ background: {c.dim}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    """


def _draw_mark(painter: QPainter, light: Light, size: float, color: QColor) -> None:
    """Draw the shape that tells the lights apart without seeing their color."""
    pen = QPen(color, size * 0.11)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def at(x: float, y: float) -> QPointF:
        return QPointF(x * size, y * size)

    if light is Light.GREEN:
        painter.drawPolyline([at(0.31, 0.52), at(0.45, 0.65), at(0.69, 0.37)])
    elif light is Light.AMBER:
        painter.drawPolyline([at(0.35, 0.46), at(0.5, 0.31), at(0.65, 0.46)])
        painter.drawLine(at(0.5, 0.33), at(0.5, 0.69))
    elif light is Light.RED:
        painter.drawLine(at(0.5, 0.29), at(0.5, 0.53))
        painter.drawPoint(at(0.5, 0.71))
    else:
        painter.drawLine(at(0.35, 0.5), at(0.65, 0.5))


def canvas(size: int, scale: float) -> QPixmap:
    """Return an empty see-through square picture, sharp at the given screen scale."""
    picture = QPixmap(round(size * scale), round(size * scale))
    picture.setDevicePixelRatio(scale)
    picture.fill(Qt.GlobalColor.transparent)
    return picture


def lamp(light: Light, size: int, solid: bool = True) -> QPixmap:
    """Return a status light picture.

    Args:
        light: Which light to draw.
        size: Its width and height before screen scaling.
        solid: False draws only an outline, for something Sync leaves out.
    """
    picture = canvas(size, QGuiApplication.primaryScreen().devicePixelRatio())
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor(LAMPS[light])
    width = size * 0.09
    painter.setPen(Qt.PenStyle.NoPen if solid else QPen(color, width))
    painter.setBrush(color if solid else Qt.BrushStyle.NoBrush)
    edge = 0.5 if solid else 0.5 + width / 2
    painter.drawEllipse(QRectF(edge, edge, size - 2 * edge, size - 2 * edge))
    _draw_mark(painter, light, float(size), QColor(_MARKS[light]) if solid else color)
    painter.end()
    return picture


def app_icon() -> QIcon:
    """Return the window icon."""
    return QIcon(str(Path(__file__).parent / "repo-manager.svg"))


def tip(text: str) -> str:
    """Return tooltip text that shows exactly as written, even if it looks like HTML."""
    return f"<p style='white-space: pre-wrap'>{escape(text)}</p>" if text else ""
