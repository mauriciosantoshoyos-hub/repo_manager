"""A repo's note: in the title line when it fits there, on a line of its own otherwise."""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QFocusEvent, QFontMetrics, QKeyEvent, QResizeEvent
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QSizePolicy, QVBoxLayout, QWidget

from .controls import LongText, Title
from .theme import tip

ADD_NOTE = "Add note"
MOST_LINES = 12
_GAP = 14
_PADDING = 8


def natural_width(text: str) -> int:
    """Return the width of a line of text in the app's font."""
    return QFontMetrics(QApplication.font()).horizontalAdvance(text)


class NoteText(Title):
    """A note, or the words that invite one. Clicking it starts editing."""

    def __init__(self) -> None:
        """Start without a note."""
        super().__init__("")
        self.setToolTip("Click to edit")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def show_note(self, note: str) -> None:
        """Show a note, or quiet words when there is none."""
        self.setText(note or ADD_NOTE)
        self.setAccessibleName(f"Note: {note}" if note else ADD_NOTE)
        self.setToolTip(tip(note) if note else "Write a note about this repo, only for you")
        # Style rules can't do this: a label doesn't notice when its padding changes.
        self.setIndent(_PADDING if note else 0)
        name = "note" if note else "nonote"
        if self.objectName() != name:
            self.setObjectName(name)
            self.style().unpolish(self)
            self.style().polish(self)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Start editing with Enter or Space too."""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)


class NoteEditor(QPlainTextEdit):
    """Edits a note. Enter or clicking away saves it, and Esc leaves it as it was."""

    done = Signal(str)
    cancelled = Signal()

    def __init__(self) -> None:
        """Build an empty editor that is as tall as its text."""
        super().__init__()
        self.setPlaceholderText("Enter saves, Shift+Enter adds a line, Esc cancels")
        self.setAccessibleName("Note")
        self.setTabChangesFocus(True)
        self.textChanged.connect(self._fit)

    def start(self, note: str) -> None:
        """Begin with a note's text and put the cursor at its end."""
        self.setPlainText(note)
        self.moveCursor(self.textCursor().MoveOperation.End)
        self._fit()
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def _fit(self) -> None:
        lines = max(1, min(MOST_LINES, round(self.document().size().height())))
        around = 2 * (self.frameWidth() + round(self.document().documentMargin())) + 2
        self.setFixedHeight(lines * self.fontMetrics().lineSpacing() + around)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Get taller when a narrower box wraps the text into more lines."""
        super().resizeEvent(event)
        self._fit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle the keys that save, cancel or add a line."""
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
        elif event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            super().keyPressEvent(event)
        elif event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.insertPlainText("\n")
        else:
            self.done.emit(self.toPlainText())

    def focusOutEvent(self, event: QFocusEvent) -> None:
        """Save when the user clicks somewhere else, but not for the editor's own menu."""
        super().focusOutEvent(event)
        if event.reason() is not Qt.FocusReason.PopupFocusReason:
            self.done.emit(self.toPlainText())


class TitleSpace(QWidget):
    """The room between a repo's name and its controls: where it is, then its note."""

    fits_changed = Signal()

    def __init__(self, place: str) -> None:
        """Build it for a repo.

        Args:
            place: Where the repo is below the scanned folder, or empty when its name says so.
        """
        super().__init__()
        self._place = LongText(place, dim=True)
        self._place.setParent(self)
        self.note = NoteText()
        self.note.setParent(self)
        self._text, self._least, self._start, self._editing = "", 0, 0, False
        self.fits = True
        self.setSizePolicy(QSizePolicy.Policy.MinimumExpanding, QSizePolicy.Policy.Preferred)

    def place_width(self) -> int:
        """Return how much room the repo's place takes, with the gap before it."""
        words = self._place.text()
        return natural_width(words) + 2 if words else 0

    def sizeHint(self) -> QSize:
        """Return room for the words that invite a note, so one can always be added."""
        return QSize(self._least + natural_width(ADD_NOTE) + 4, self.fontMetrics().height() + 8)

    def minimumSizeHint(self) -> QSize:
        """Return the same size. Any room left over is added to it."""
        return self.sizeHint()

    def show_note(self, note: str, editing: bool) -> None:
        """Show a note, unless it is being edited below."""
        self._text, self._editing = note, editing
        self.note.show_note(note)
        self.arrange()

    def reserve(self, least: int, start: int) -> None:
        """Set where the note begins, so that notes line up across repos.

        Args:
            least: How much shorter this repo's name is than the widest one.
            start: The distance from this widget's left edge to the note, when there is room.
        """
        self._least, self._start = least, start
        self.updateGeometry()
        self.arrange()

    def arrange(self) -> None:
        """Lay out the place and the note, and report when the note stops or starts to fit."""
        tall, place = self.height(), self.place_width()
        need = natural_width(self._text or ADD_NOTE) + (2 * _PADDING if self._text else 4)
        nearest = max(self._least, place + _GAP if place else 0)
        # Lined up with the other notes if there is room for that, and by the name otherwise.
        aligned = max(self._start, nearest)
        start = aligned if aligned + need <= self.width() else nearest
        fits = "\n" not in self._text and start + need <= self.width()
        if not self._text:
            # The invitation always fits: it moves left, over a long place if it must.
            start, fits = max(self._least, min(aligned, self.width() - need)), True
        inside = fits and not self._editing
        self._place.setGeometry(QRect(0, 0, min(place, start) if inside else self.width(), tall))
        self.note.setGeometry(QRect(start, 0, need, tall))
        self.note.setVisible(inside)
        if fits != self.fits:
            self.fits = fits
            self.fits_changed.emit()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """See again whether the note fits."""
        super().resizeEvent(event)
        self.arrange()


class NoteLine(QWidget):
    """The line under the title: a note that didn't fit there, or the editor."""

    def __init__(self) -> None:
        """Build it hidden, since most notes fit in the title line."""
        super().__init__()
        self.note, self.editor = NoteText(), NoteEditor()
        self.note.setWordWrap(True)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 2)
        column.addWidget(self.note)
        column.addWidget(self.editor)
        self.hide()

    def show_note(self, note: str, editing: bool, fits: bool) -> None:
        """Show what belongs here, or hide when there is nothing.

        Args:
            note: The note.
            editing: Whether the editor is open.
            fits: Whether the note is already in the title line.
        """
        self.note.show_note(note)
        self.note.setVisible(not editing)
        self.editor.setVisible(editing)
        self.setVisible(editing or (bool(note) and not fits))
