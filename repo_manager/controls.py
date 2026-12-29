"""Small painted controls shared by the window and its sections.

They take their colors from the palette, so switching the look needs no extra work here.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from .theme import tip

_ROLE = QPalette.ColorRole


class Text(QLabel):
    """A label that never treats a repo's text as HTML."""

    def __init__(self, text: str = "", *, dim: bool = False, selectable: bool = False) -> None:
        """Show text, optionally dimmed or selectable for copying."""
        super().__init__(text)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setProperty("dim", dim)
        if selectable:
            self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    def set_dim(self, dim: bool) -> None:
        """Dim the text or bring it back."""
        if self.property("dim") != dim:
            self.setProperty("dim", dim)
            self.style().unpolish(self)
            self.style().polish(self)


class Title(Text):
    """Text that can be clicked, such as a repo's name."""

    clicked = Signal()

    def __init__(self, text: str) -> None:
        """Show the name."""
        super().__init__(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Take the press, so the release comes here too."""
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Report a click that also ended on the name."""
        if event.button() is Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.clicked.emit()


class LinkText(Title):
    """Underlined words that open something."""

    def __init__(self, text: str) -> None:
        """Show the words."""
        super().__init__(text)
        self.setObjectName("link")


class LongText(Text):
    """A label that gives up width instead of forcing the window wider."""

    def __init__(self, text: str = "", *, dim: bool = False) -> None:
        """Show text that may be shortened; the tooltip always has all of it."""
        super().__init__(text, dim=dim, selectable=True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.show_text(text)

    def show_text(self, text: str) -> None:
        """Replace the text and its tooltip."""
        self.setText(text)
        self.setToolTip(tip(text))

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the text, ending in an ellipsis when it doesn't fit."""
        room, metrics = self.contentsRect(), self.fontMetrics()
        if metrics.horizontalAdvance(self.text()) <= room.width():
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        short = metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, room.width())
        painter.drawText(room, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, short)


class Tick(QCheckBox):
    """A checkbox, with or without words, drawn to match the rest."""

    def _side(self) -> int:
        return max(16, round(self.fontMetrics().height() * 0.95))

    def sizeHint(self) -> QSize:
        """Return the box's size with a little room around it, and room for the words."""
        words = self.fontMetrics().horizontalAdvance(self.text())
        return QSize(self._side() + 6 + (words + 6 if words else 0), self._side() + 6)

    def hitButton(self, pos: object) -> bool:
        """Accept a click anywhere on the control."""
        return True

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the box, and the tick when it is on."""
        colors, side = self.palette(), self._side()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.45)
        if self.text():
            painter.setPen(colors.color(_ROLE.WindowText))
            room = self.rect().adjusted(side + 9, 0, 0, 0)
            painter.drawText(room, Qt.AlignmentFlag.AlignVCenter, self.text())
        painter.translate(
            3 if self.text() else (self.width() - side) / 2, (self.height() - side) / 2
        )
        on, lively = self.isChecked(), self.underMouse() or self.hasFocus()
        edge = colors.color(_ROLE.Highlight if on or lively else _ROLE.PlaceholderText)
        painter.setPen(QPen(edge, 1.4))
        painter.setBrush(colors.color(_ROLE.Highlight if on else _ROLE.Base))
        painter.drawRoundedRect(QRectF(0.7, 0.7, side - 1.4, side - 1.4), 4, 4)
        if on:
            pen = QPen(colors.color(_ROLE.HighlightedText), side * 0.12)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            points = ((0.27, 0.52), (0.43, 0.68), (0.74, 0.34))
            painter.drawPolyline([QPointF(x * side, y * side) for x, y in points])


class Choice(QComboBox):
    """A dropdown that ignores the mouse wheel, so scrolling the list can't change it."""

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Pass the wheel on to the scrolling list."""
        event.ignore()

    def sizeHint(self) -> QSize:
        """Return room for the longest choice, up to a sensible width."""
        metrics = self.fontMetrics()
        widths = [metrics.horizontalAdvance(self.itemText(n)) for n in range(self.count())]
        most = metrics.averageCharWidth() * 26
        return QSize(min(max(widths, default=0), most) + 36, metrics.height() + 11)

    def minimumSizeHint(self) -> QSize:
        """Return room for the start of a choice, for when the window is narrow."""
        hint = self.sizeHint()
        return QSize(
            min(hint.width(), self.fontMetrics().averageCharWidth() * 9 + 36), hint.height()
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the field, the current choice and a small arrow."""
        colors, painter = self.palette(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        lively = self.underMouse() and self.isEnabled()
        painter.setPen(QPen(colors.color(_ROLE.Highlight if self.hasFocus() else _ROLE.Mid), 1))
        painter.setBrush(colors.color(_ROLE.AlternateBase if lively else _ROLE.Button))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        painter.setPen(colors.color(_ROLE.ButtonText))
        room = self.rect().adjusted(10, 0, -24, 0)
        words = self.fontMetrics().elidedText(
            self.currentText(), Qt.TextElideMode.ElideRight, room.width()
        )
        painter.drawText(room, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, words)
        x, y = self.width() - 14.0, self.height() / 2
        pen = QPen(colors.color(_ROLE.PlaceholderText), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawPolyline(
            [QPointF(x - 3.5, y - 1.7), QPointF(x, y + 1.8), QPointF(x + 3.5, y - 1.7)]
        )


class Fold(QAbstractButton):
    """A small arrow: down while a repo is open, right while it is collapsed."""

    def __init__(self) -> None:
        """Build an arrow for an open repo; checked means collapsed."""
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        """Return room enough to click easily."""
        side = max(18, self.fontMetrics().height() + 2)
        return QSize(side, side)

    def enterEvent(self, event: QEnterEvent) -> None:
        """Redraw in the brighter color while the mouse is over it."""
        self.update()

    def leaveEvent(self, event: QEvent) -> None:
        """Go back to the quiet color."""
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the arrow."""
        lively = self.underMouse() or self.hasFocus()
        pen = QPen(self.palette().color(_ROLE.Highlight if lively else _ROLE.PlaceholderText), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(pen)
        painter.translate(self.width() / 2, self.height() / 2)
        if self.isChecked():
            painter.rotate(-90)
        reach = self.height() * 0.22
        painter.drawPolyline(
            [QPointF(-reach, -reach / 2), QPointF(0, reach / 2), QPointF(reach, -reach / 2)]
        )


class FilterBox(QLineEdit):
    """A search box that Esc clears."""

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Clear the box on Esc, and type as usual otherwise."""
        if event.key() == Qt.Key.Key_Escape:
            self.clear()
        else:
            super().keyPressEvent(event)


class ColumnTitle(QAbstractButton):
    """A column's title; clicking it sorts by that column. An arrow marks the current one."""

    def __init__(self, text: str) -> None:
        """Show the title, not sorted yet."""
        super().__init__()
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sorted, self._backwards = False, False

    def set_sorted(self, on: bool, backwards: bool) -> None:
        """Show or hide the arrow, which points up for A to Z and down for Z to A."""
        self._sorted, self._backwards = on, backwards
        way = "reversed" if backwards else "in order"
        self.setAccessibleName(f"{self.text()}, sorted {way}" if on else self.text())
        self.setToolTip("Click to reverse" if on else f"Sort by {self.text().lower()}")
        self.update()

    def sizeHint(self) -> QSize:
        """Return room for the title and the arrow."""
        metrics = self.fontMetrics()
        return QSize(metrics.horizontalAdvance(self.text()) + 18, metrics.height() + 10)

    def enterEvent(self, event: QEnterEvent) -> None:
        """Redraw in the brighter color while the mouse is over it."""
        self.update()

    def leaveEvent(self, event: QEvent) -> None:
        """Go back to the quiet color."""
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the title, then the arrow when the list is sorted by it."""
        lively = self._sorted or self.underMouse() or self.hasFocus()
        color = self.palette().color(_ROLE.WindowText if lively else _ROLE.PlaceholderText)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(color, 1.6))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, self.text())
        if self.hasFocus():
            under = self.height() - 4
            painter.drawLine(0, under, self.fontMetrics().horizontalAdvance(self.text()), under)
        if not self._sorted:
            return
        painter.translate(self.width() - 9, self.height() / 2)
        tip_y = 2.0 if self._backwards else -2.0
        painter.drawPolyline([QPointF(-4, -tip_y), QPointF(0, tip_y), QPointF(4, -tip_y)])


class AddNode(QAbstractButton):
    """The "Add remote" button: an empty stop at the end of a repo's line."""

    def __init__(self, size: int, indent: int) -> None:
        """Build the button.

        Args:
            size: The stop's width.
            indent: How far the stop sits from the left edge.
        """
        super().__init__()
        self.setText("Add remote")
        self._size, self._indent = size, indent
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_shape(self, size: int, indent: int) -> None:
        """Follow a change of text size."""
        self._size, self._indent = size, indent
        self.updateGeometry()
        self.update()

    def stop_center(self) -> QPointF:
        """Return the middle of the stop, inside this button."""
        return QPointF(self._indent + self._size / 2, self.height() / 2)

    def _words_at(self) -> int:
        return self._indent + self._size + 12

    def sizeHint(self) -> QSize:
        """Return room for the stop and the words."""
        metrics = self.fontMetrics()
        width = self._words_at() + metrics.horizontalAdvance(self.text()) + 6
        return QSize(width, max(self._size, metrics.height()) + 8)

    def enterEvent(self, event: QEnterEvent) -> None:
        """Redraw in the brighter color while the mouse is over it."""
        self.update()

    def leaveEvent(self, event: QEvent) -> None:
        """Go back to the quiet color."""
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the empty stop with a plus in it, then the words."""
        lively = self.isEnabled() and (self.underMouse() or self.hasFocus())
        color = QColor(self.palette().color(_ROLE.Highlight if lively else _ROLE.PlaceholderText))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.5)
        middle, reach = self.stop_center(), self._size / 2 - 1
        painter.setPen(QPen(color, 1.4))
        painter.drawEllipse(middle, reach, reach)
        arm = self._size * 0.2
        painter.drawLine(middle - QPointF(arm, 0), middle + QPointF(arm, 0))
        painter.drawLine(middle - QPointF(0, arm), middle + QPointF(0, arm))
        room = self.rect().adjusted(self._words_at(), 0, 0, 0)
        painter.drawText(room, Qt.AlignmentFlag.AlignVCenter, self.text())


def joined(buttons: Sequence[QPushButton]) -> QWidget:
    """Return a widget showing buttons as one connected control.

    Args:
        buttons: At least two buttons, left to right.
    """
    whole = QWidget()
    row = QHBoxLayout(whole)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(0)
    last = len(buttons) - 1
    for place, button in enumerate(buttons):
        button.setProperty("part", "first" if place == 0 else "last" if place == last else "middle")
        row.addWidget(button)
    return whole
