"""The small pictures that say who can read a repo and what kind of server a remote is on."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)

from .model import Winner
from .server import Host, Seen
from .theme import FONT, canvas

# Each has its letters, and a tile color of its own where the default would look too alike.
_LETTERS: Mapping[Host, str] = MappingProxyType(
    {
        Host.GITHUB: "GH",
        Host.GITEA: "GT",
        Host.FORGEJO: "FJ",
        Host.GITLAB: "GL",
        Host.BITBUCKET: "BB",
    }
)
_TILES: Mapping[Host, str] = MappingProxyType(
    {
        Host.GITHUB: "#4b5478",
        Host.GITEA: "#5b7f3c",
        Host.FORGEJO: "#a3552f",
        Host.GITLAB: "#7a4fa3",
        Host.BITBUCKET: "#2f6f9f",
    }
)
_ROLE = QPalette.ColorRole


def _scale() -> float:
    return QGuiApplication.primaryScreen().devicePixelRatio()


def _start(picture: QPixmap, color: QColor, size: float) -> QPainter:
    """Return a painter set up to draw thin round-ended lines."""
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, size * 0.095)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    return painter


def _box(size: float, left: float, top: float, width: float, height: float) -> QRectF:
    """Return a rectangle given in fractions of the picture's size."""
    return QRectF(left * size, top * size, width * size, height * size)


def seen_icon(who: Seen | None, size: int, color: QColor) -> QPixmap:
    """Return a globe for public, a closed padlock for private, or a question mark.

    Args:
        who: Who can read the repo, or None when that isn't known.
        size: The width and height before screen scaling.
        color: What to draw it in.
    """
    picture, side = canvas(size, _scale()), float(size)
    painter = _start(picture, color, side)
    if who is Seen.PUBLIC:
        painter.drawEllipse(_box(side, 0.1, 0.1, 0.8, 0.8))
        painter.drawEllipse(_box(side, 0.32, 0.1, 0.36, 0.8))
        painter.drawLine(QPointF(0.12 * side, 0.5 * side), QPointF(0.88 * side, 0.5 * side))
    elif who is None:
        painter.drawEllipse(_box(side, 0.1, 0.1, 0.8, 0.8))
        painter.drawArc(_box(side, 0.37, 0.27, 0.26, 0.26), -80 * 16, 250 * 16)
        painter.drawPoint(QPointF(0.5 * side, 0.71 * side))
    else:
        painter.drawLine(QPointF(0.31 * side, 0.36 * side), QPointF(0.31 * side, 0.46 * side))
        painter.drawLine(QPointF(0.69 * side, 0.36 * side), QPointF(0.69 * side, 0.46 * side))
        painter.drawArc(_box(side, 0.31, 0.12, 0.38, 0.46), 0, 180 * 16)
        painter.setBrush(color)
        painter.drawRoundedRect(_box(side, 0.2, 0.47, 0.6, 0.41), side * 0.08, side * 0.08)
    painter.end()
    return picture


def winner_icon(winner: Winner, size: int, color: QColor) -> QPixmap:
    """Return a computer when local files win conflicts, or a cloud when the remote's do.

    Args:
        winner: The side whose files are kept.
        size: The width and height before screen scaling.
        color: What to draw it in.
    """
    picture, side = canvas(size, _scale()), float(size)
    painter = _start(picture, color, side)
    if winner is Winner.LOCAL:
        painter.drawRoundedRect(_box(side, 0.08, 0.14, 0.84, 0.54), side * 0.08, side * 0.08)
        painter.drawLine(QPointF(0.5 * side, 0.68 * side), QPointF(0.5 * side, 0.88 * side))
        painter.drawLine(QPointF(0.3 * side, 0.88 * side), QPointF(0.7 * side, 0.88 * side))
    else:
        parts = (
            _box(side, 0.07, 0.42, 0.38, 0.38),
            _box(side, 0.24, 0.18, 0.46, 0.46),
            _box(side, 0.55, 0.4, 0.4, 0.4),
            _box(side, 0.26, 0.5, 0.49, 0.3),
        )
        cloud = QPainterPath()
        for number, part in enumerate(parts):
            piece = QPainterPath()
            # The last part is the flat bottom that joins the round ones.
            if number == len(parts) - 1:
                piece.addRect(part)
            else:
                piece.addEllipse(part)
            cloud = cloud.united(piece)
        painter.drawPath(cloud.simplified())
    painter.end()
    return picture


def folder_icon(size: int, color: QColor) -> QPixmap:
    """Return a folder, for a remote that is a folder on this computer."""
    picture, side = canvas(size, _scale()), float(size)
    painter = _start(picture, color, side)
    corners = ((0.1, 0.8), (0.1, 0.22), (0.4, 0.22), (0.5, 0.34), (0.9, 0.34), (0.9, 0.8))
    painter.drawPolygon([QPointF(x * side, y * side) for x, y in corners])
    painter.end()
    return picture


def _own_picture(host: Host, size: int, folder: Path) -> QPixmap | None:
    """Return the user's own picture for a kind of server, or None when there isn't one."""
    names = (f"{host.name.lower()}.{ending}" for ending in ("png", "svg"))
    path = next((folder / name for name in names if (folder / name).is_file()), None)
    picture = QPixmap(str(path)) if path is not None else QPixmap()
    if picture.isNull():
        return None
    scale = _scale()
    fitted = picture.scaled(
        round(size * scale),
        round(size * scale),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    fitted.setDevicePixelRatio(scale)
    return fitted


def host_icon(host: Host, size: int, colors: QPalette, folder: Path) -> QPixmap:
    """Return the picture for a kind of server.

    Args:
        host: The kind of server.
        size: The width and height before screen scaling.
        colors: The current look.
        folder: Where the user may keep pictures of their own, such as "github.png".
    """
    own = _own_picture(host, size, folder)
    if own is not None:
        return own
    dim = colors.color(_ROLE.PlaceholderText)
    if host is Host.FOLDER:
        return folder_icon(size, dim)
    picture, side = canvas(size, _scale()), float(size)
    painter = _start(picture, dim, side)
    if host in _LETTERS:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_TILES[host]))
        painter.drawRoundedRect(QRectF(0, 0, side, side), side * 0.24, side * 0.24)
        font = QFont(FONT)
        font.setPixelSize(round(side * 0.56))
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(QRectF(0, 0, side, side), Qt.AlignmentFlag.AlignCenter, _LETTERS[host])
    else:
        for top in (0.14, 0.54):
            painter.drawRoundedRect(_box(side, 0.1, top, 0.8, 0.32), side * 0.07, side * 0.07)
            painter.drawPoint(QPointF(0.27 * side, (top + 0.16) * side))
    painter.end()
    return picture
