"""One repo's section in the window. It shows what it is given and reports clicks."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPalette,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

from .commit import Kind
from .controls import AddNode, Choice, Fold, LinkText, LongText, Text, Tick, Title, joined
from .helptext import topic_for
from .icons import folder_icon, host_icon, seen_icon, winner_icon
from .model import GitFail, Light, RemoteState, RepoState, Winner
from .notes import NoteLine, TitleSpace
from .prefs import RepoPrefs, priority_letter
from .read import remote_problem
from .server import Host, Server, in_name_order, seen, server_of
from .status import CANT_READ, USUAL_STATUSES, commit_text, remote_light, repo_light
from .theme import lamp, sized, tip


class RemoteDialog(QDialog):
    """Asks for the name and address of a new remote, or changes those of an existing one."""

    def __init__(
        self, repo: str, taken: tuple[str, ...], parent: QWidget, old: RemoteState | None = None
    ) -> None:
        """Build the dialog.

        Args:
            repo: The repo's name, for the title.
            taken: Remote names already used in that repo.
            parent: The window it belongs to.
            old: The remote to edit, or None to add one.
        """
        super().__init__(parent)
        self.setWindowTitle(f"Edit {old.name} in {repo}" if old else f"Add a remote to {repo}")
        self._taken, self._old = taken, old
        self.name = QLineEdit(old.name if old else "" if "origin" in taken else "origin")
        self.url = QLineEdit(old.address if old else "")
        self.url.setPlaceholderText("git@github.com:you/project.git")
        self.url.setMinimumWidth(420)
        self._problem = Text()
        self._problem.setWordWrap(True)
        self._buttons = QDialogButtonBox()
        self._buttons.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        self._add = self._buttons.addButton(
            "Save" if old else "Add remote", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self._add.setObjectName("sync")
        form = QFormLayout(self)
        form.setContentsMargins(20, 20, 20, 16)
        form.setVerticalSpacing(12)
        form.setHorizontalSpacing(14)
        form.addRow("Name", self.name)
        form.addRow("Address", self.url)
        if old is not None and old.push_url:
            note = Text(f"Pushes go to {old.push_url}, and that stays as it is.", dim=True)
            note.setWordWrap(True)
            form.addRow(note)
        form.addRow(self._problem)
        form.addRow(self._buttons)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        self.name.textChanged.connect(self._check)
        self.url.textChanged.connect(self._check)
        self._check()

    def answer(self) -> tuple[str, str]:
        """Return the name and address, with a leading ~ meaning the home folder."""
        url = self.url.text().strip()
        full = str(Path(url).expanduser()) if url.startswith("~/") else url
        return self.name.text().strip(), full

    def _check(self) -> None:
        problem = remote_problem(*self.answer(), self._taken, self._old)
        self._add.setEnabled(not problem)
        started = self._old is not None or bool(self.name.text() and self.url.text())
        self._problem.setText(problem if started else "")


_ROW_GAP, _SYNC_GAP, _NOTE_GAP = 9, 4, 8
# Between a picture and its name, and between one remote and the next, in the title line.
_NAME_GAP, _MARK_GAP = 4, 14


def slot_widths(rows: Iterable[Sequence[int]]) -> tuple[int, ...]:
    """Return the width each place needs so that names line up down the page.

    Args:
        rows: For each repo, the widths of its remotes' names, left to right.
    """
    return tuple(max(widths) for widths in zip_longest(*rows, fillvalue=0))


@dataclass(frozen=True, slots=True)
class Columns:
    """Where a section's columns start, or for conflicts, where that column ends."""

    remotes: int
    name: int
    conflicts_end: int
    status: int


class Section(QFrame):
    """A repo's section. Signals carry the user's choices; nothing is changed here.

    The repo and its remotes are drawn as stops on a line, like a git graph. A solid branch
    leads to each remote that Sync includes, and a dotted one to each that it leaves out.
    """

    included = Signal(bool)
    winner = Signal(object)
    branch = Signal(str)
    ticked = Signal(str, bool)
    priority = Signal(str, int)
    add_clicked = Signal()
    sync_clicked = Signal()
    edit_clicked = Signal(str)
    collapsed = Signal(bool)
    help_clicked = Signal(str)
    saving = Signal(object, bool)
    note = Signal(str)
    status_clicked = Signal()
    log_clicked = Signal()

    _FIRST_REMOTE, _ADD, _RESULT = 3, 98, 99

    def __init__(self, name: str, place: str, icons: Path) -> None:
        """Build an empty section.

        Args:
            name: The repo's name.
            place: Where it is, relative to the scanned folder.
            icons: The folder for the user's own server pictures.
        """
        super().__init__()
        self.setObjectName("repo")
        self._icons = icons
        self._marks: tuple[QWidget, ...] = ()
        self._names: tuple[Text, ...] = ()
        self._slots: tuple[int, ...] = ()
        self._marks_row = QHBoxLayout()
        self._marks_row.setSpacing(0)
        # Takes up any spare room, so the remotes sit side by side on the left.
        self._marks_row.addStretch(1)
        self._stops: tuple[tuple[QLabel, bool], ...] = ()
        self._cells: tuple[QWidget, ...] = ()
        self._locked, self._can_sync, self._ready = False, False, False
        self._include = Tick()
        self._include.setToolTip("Include this repo in Sync")
        self._include.setAccessibleName(f"Include {name} in Sync")
        self._fold = Fold()
        self._fold.setAccessibleName(f"Collapse {name}")
        self._lamp, self._status = QLabel(), Text("Reading…")
        self._winner_mark, self._brief, self._brief_room = QLabel(), Text(), 0
        self._title = Title(name)
        self._branch = Choice()
        self._branch.setAccessibleName("Branch to sync")
        self._branch.setToolTip("The branch Sync works on")
        self._local, self._remote = QPushButton("Local"), QPushButton("Remote")
        self._local.setToolTip("In a conflict, keep the whole file from this computer")
        self._remote.setToolTip("In a conflict, keep the whole file from the remote")
        self._sides = QButtonGroup(self)
        for side in (self._local, self._remote):
            side.setCheckable(True)
            self._sides.addButton(side)
        self._commit, self._result = LongText("", dim=True), LongText()
        self._fix, self._fix_topic = LinkText("How to fix this"), ""
        self._result.hide()
        self._fix.hide()
        self._add = AddNode(16, 20)
        self._grid = QGridLayout(self)
        self._sync = QPushButton("Sync")
        self._sync.setProperty("solo", True)
        self._sync.setToolTip("Sync only this repo, with its ticked remotes")
        self._sync.setAccessibleName(f"Sync {name}")
        self._conflict = Text("On conflict keep", dim=True)
        # Without this, showing these words would stop the window from getting narrower.
        self._conflict.setMinimumWidth(1)
        self._winner_switch = joined((self._local, self._remote))
        self._saves = {kind: Tick() for kind in Kind}
        self._save_words = Text("Sync commits", dim=True)
        for kind, tick in self._saves.items():
            tick.setToolTip(f"Commit {kind.value} files before syncing")
            tick.setAccessibleName(f"Commit {kind.value} files of {name} before syncing")
        self._save_box = QWidget()
        self._space, self._note_line = TitleSpace(place), NoteLine()
        self._note, self._editing = "", False
        self._status_button, self._log_button = QPushButton("Status"), QPushButton("Log")
        self._status_button.setToolTip("See the changed files and the commits not shared yet")
        self._status_button.setAccessibleName(f"Status of {name}")
        self._log_button.setToolTip("See the commits on this branch, and what each one changed")
        self._log_button.setAccessibleName(f"Log of {name}")
        self._details = joined((self._status_button, self._log_button))
        self._arrange()
        self._connect()

    def _arrange(self) -> None:
        grid = self._grid
        grid.setContentsMargins(10, 12, 16, 12)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(5, 1)
        self._head = head = QHBoxLayout()
        under = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(self._title)
        head.addWidget(self._space, 1)
        head.addWidget(self._branch)
        head.addSpacing(8)
        head.addWidget(self._conflict)
        head.addWidget(self._winner_switch)
        head.addWidget(self._winner_mark)
        head.addWidget(self._brief)
        head.addSpacing(_SYNC_GAP)
        head.addWidget(self._sync)
        head.addWidget(self._details)
        under.setSpacing(14)
        under.setContentsMargins(0, 0, 0, 4)
        under.addWidget(self._status)
        under.addWidget(self._commit, 1)
        under.addWidget(self._save_box)
        saves = QHBoxLayout(self._save_box)
        saves.setContentsMargins(0, 0, 0, 0)
        saves.setSpacing(10)
        for widget in (self._save_words, *self._saves.values()):
            saves.addWidget(widget)
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        grid.addWidget(self._fold, 0, 0)
        grid.addWidget(self._include, 0, 1)
        grid.addWidget(self._lamp, 0, 2, left)
        grid.addLayout(self._marks_row, 0, 3)
        grid.addLayout(head, 0, 4, 1, 5)
        grid.addWidget(self._note_line, 1, 4, 1, 5)
        grid.addLayout(under, 2, 4, 1, 5)
        grid.addWidget(self._add, self._ADD, 2, 1, 4, left)
        foot = QHBoxLayout()
        foot.setSpacing(12)
        foot.addWidget(self._result, 1)
        foot.addWidget(self._fix)
        grid.addLayout(foot, self._RESULT, 4, 1, 5)

    def _connect(self) -> None:
        # "clicked" and "activated" fire only for the user, never when we fill things in.
        self._include.clicked.connect(self.included)
        self._local.clicked.connect(lambda: self.winner.emit(Winner.LOCAL))
        self._remote.clicked.connect(lambda: self.winner.emit(Winner.REMOTE))
        self._branch.activated.connect(lambda i: self.branch.emit(self._branch.itemData(i)))
        self._add.clicked.connect(self.add_clicked)
        for kind, tick in self._saves.items():
            tick.clicked.connect(lambda on, which=kind: self.saving.emit(which, on))
        self._sync.clicked.connect(self.sync_clicked)
        self._status_button.clicked.connect(self.status_clicked)
        self._log_button.clicked.connect(self.log_clicked)
        self._space.note.clicked.connect(self.edit_note)
        self._note_line.note.clicked.connect(self.edit_note)
        self._note_line.editor.done.connect(self._finish_note)
        self._note_line.editor.cancelled.connect(self._close_editor)
        self._space.fits_changed.connect(self._show_note)
        self._fix.clicked.connect(lambda: self.help_clicked.emit(self._fix_topic))
        self._fold.clicked.connect(self.collapsed)
        self._title.clicked.connect(lambda: self.collapsed.emit(not self._fold.isChecked()))

    def show_repo(
        self, state: RepoState | GitFail | None, prefs: RepoPrefs, servers: Mapping[str, Server]
    ) -> None:
        """Show a repo as last read.

        Args:
            state: The repo, why it couldn't be read, or None while it is being read.
            prefs: The user's choices, already matched to the repo's remotes.
            servers: What is known about each remote's server, by address.
        """
        self._fit_text()
        self._show_marks(state.remotes if isinstance(state, RepoState) else (), prefs, servers)
        self._include.setChecked(prefs.included)
        self._title.set_dim(not prefs.included)
        self._local.setChecked(prefs.winner is Winner.LOCAL)
        self._remote.setChecked(prefs.winner is Winner.REMOTE)
        self._show_winner(prefs.winner)
        self._note = prefs.note
        self._show_note()
        self._show_saves(state if isinstance(state, RepoState) else None, prefs)
        self._ready = isinstance(state, RepoState)
        if isinstance(state, RepoState):
            self._show_light(*repo_light(state, prefs.ticked))
            self._show_branches(state)
            self._show_remotes(state.remotes, prefs, servers)
        elif state is not None:
            self._show_light(Light.GREY, CANT_READ)
            self.show_result(state.message, state.message, topic_for(state.message))
        else:
            self._show_light(Light.GREY, "Reading…")
        self.lock(self._locked, self._can_sync)
        self._set_fold(prefs.collapsed)
        self.update()

    # The note

    def edit_note(self) -> None:
        """Open the editor under the title line."""
        self._editing = True
        self._show_note()
        self._note_line.editor.start(self._note)

    def finish_note(self) -> None:
        """Save a note that is still being edited, such as when the app closes."""
        self._finish_note(self._note_line.editor.toPlainText())

    def _finish_note(self, text: str) -> None:
        # Closing the editor takes the focus from it, which would report the same text again.
        if self._editing:
            self._close_editor()
            self.note.emit(text.strip())

    def _close_editor(self) -> None:
        self._editing = False
        self._show_note()

    def _show_note(self) -> None:
        """Put the note in the title line if it fits there, and below it otherwise."""
        self._space.show_note(self._note, self._editing)
        self._note_line.show_note(self._note, self._editing, self._space.fits)

    def name_end(self) -> int:
        """Return how much room the name and place need before a note can start."""
        place = self._space.place_width()
        return self.title_width() + (place + self._head.spacing() if place else 0)

    def title_width(self) -> int:
        """Return how much room the name alone needs."""
        return self._title.sizeHint().width()

    def reserve_name(self, title: int, name_end: int) -> None:
        """Make room for the widest name, so that what follows it lines up across repos.

        Args:
            title: The width of the widest name.
            name_end: The width of the widest name together with its place.
        """
        ours = self.title_width()
        self._space.reserve(title - ours, name_end - ours + _NOTE_GAP)

    def event(self, event: QEvent) -> bool:
        """See after every new layout whether there is room for the less important words."""
        handled = super().event(event)
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self._make_room()
        return handled

    def _make_room(self) -> None:
        """Hide the words beside the Local/Remote switch when the title line is too narrow."""
        if self._fold.isChecked():
            return
        words = self._conflict.sizeHint().width() + self._head.spacing()
        full = self._head.sizeHint().width() + (words if self._conflict.isHidden() else 0)
        self._conflict.setVisible(full <= self._head.geometry().width())

    def _set_fold(self, collapsed: bool) -> None:
        """Show only the repo's own line, or everything."""
        self._fold.setChecked(collapsed)
        self._fold.setToolTip("Expand" if collapsed else "Collapse")
        details = (
            self._winner_switch,
            self._status,
            self._commit,
            self._save_box,
            self._add,
            *self._cells,
        )
        for widget in details:
            widget.setVisible(not collapsed)
        self._branch.setVisible(not collapsed and self._branch.count() > 0)
        if collapsed:
            self._conflict.hide()
        self._show_result_line(collapsed)
        self._brief.setVisible(collapsed)
        self._winner_mark.setVisible(collapsed)

    def lock(self, locked: bool, can_sync: bool) -> None:
        """Stop or allow changes, keeping everything readable meanwhile.

        Args:
            locked: True while a sync is using the choices shown here.
            can_sync: Whether a sync may start now; False while remotes are being checked.
        """
        self._locked, self._can_sync = locked, can_sync
        self._sync.setEnabled(self._ready and can_sync)
        self._details.setEnabled(self._ready)
        self._include.setEnabled(not locked)
        choices = (self._branch, self._add, self._local, self._remote, *self._saves.values())
        for widget in choices:
            widget.setEnabled(self._ready and not locked)
        for cell in self._cells:
            if isinstance(cell, Tick | Choice | QPushButton):
                cell.setEnabled(not locked)

    def show_result(self, text: str, details: str, topic: str = "") -> None:
        """Show the outcome of the last sync or change.

        Args:
            text: One line saying what happened; empty hides it.
            details: Everything there is to say, for the tooltip.
            topic: The help topic that explains how to fix it, or empty.
        """
        self._result.show_text(text)
        self._result.setToolTip(tip(details))
        self._fix_topic = topic
        self._show_result_line(self._fold.isChecked())

    def _show_result_line(self, collapsed: bool) -> None:
        shown = bool(self._result.text()) and not collapsed
        self._result.setVisible(shown)
        self._fix.setVisible(shown and bool(self._fix_topic))

    def _fit_text(self) -> None:
        """Set everything whose size follows the text size."""
        font = QApplication.font()
        self._title.setFont(sized(font, 3, QFont.Weight.DemiBold))
        self._status.setFont(sized(font, 0, QFont.Weight.Medium))
        stop, big = self._stop_size(), self._repo_size()
        self._add.set_shape(stop, self._indent())
        self._grid.setColumnMinimumWidth(2, self._indent() + stop)
        self._lamp.setFixedSize(big, big)
        self.reserve(self._slots)
        # The same widths in every section keep the columns lined up down the page.
        metrics = QFontMetrics(font)
        self._grid.setColumnMinimumWidth(6, metrics.horizontalAdvance("Doesn't have this branch"))
        self._grid.setColumnMinimumWidth(8, metrics.horizontalAdvance("Priority B") + 36)

    def name_widths(self) -> tuple[int, ...]:
        """Return how wide each remote's name is in the title line, left to right."""
        metrics = QFontMetrics(QApplication.font())
        return tuple(metrics.horizontalAdvance(name.text()) + 2 for name in self._names)

    def reserve(self, slots: tuple[int, ...]) -> None:
        """Keep the same room for remotes as every other repo, so everything lines up.

        Args:
            slots: The widest name on screen in each place, left to right.
        """
        self._slots = slots
        for name, width in zip(self._names, slots, strict=False):
            name.setFixedWidth(width)
        places = sum(self._stop_size() + _NAME_GAP + width for width in slots)
        # One gap after the last remote too, so it doesn't crowd the repo's name.
        title_line = places + _MARK_GAP * len(slots)
        # The rows below share this column; they hold one server picture and one name.
        row = self._badge_size() + _ROW_GAP + max(slots, default=0)
        self._grid.setColumnMinimumWidth(3, max(title_line, row) if slots else 0)

    def brief_width(self) -> int:
        """Return how much room the title line's status needs, now or after a usual change."""
        metrics = QFontMetrics(QApplication.font())
        words = (self._brief.text(), *USUAL_STATUSES)
        return max(metrics.horizontalAdvance(text) for text in words) + 2

    def columns(self) -> Columns:
        """Return where the title line's columns are, also while the section is open."""
        spacing = self._head.spacing()
        status = self._sync.x() - spacing - _SYNC_GAP - self._brief_room
        # A cell's own edge moves with the empty space around it, but what is in it doesn't.
        marks = self._grid.itemAtPosition(0, 3)
        left = marks.geometry().x() if marks is not None else 0
        return Columns(left, self._title.x(), status - spacing, status)

    def reserve_brief(self, width: int) -> None:
        """Keep this much room for that status, so it lines up across repos."""
        # Not a minimum width: a label remembers its largest one and wouldn't shrink again.
        self._brief_room = width
        self._brief.setFixedWidth(width)

    def _badge_size(self) -> int:
        return self._stop_size() + 2

    def _stop_size(self) -> int:
        return max(14, round(QFontMetrics(QApplication.font()).height() * 0.95))

    def _repo_size(self) -> int:
        return round(self._stop_size() * 1.4)

    def _indent(self) -> int:
        return round(self._repo_size() * 1.05)

    def _show_light(self, light: Light, words: str) -> None:
        self._lamp.setPixmap(lamp(light, self._repo_size()))
        self._lamp.setAccessibleName(f"{light.value}: {words}")
        self._lamp.setToolTip(tip(words))
        self._status.setText(words)
        self._brief.setText(words)

    def _show_saves(self, state: RepoState | None, prefs: RepoPrefs) -> None:
        """Show which files Sync commits, and how many of each kind there are now."""
        modified, new = (state.changes - state.new, state.new) if state else (0, 0)
        for kind, number in ((Kind.MODIFIED, modified), (Kind.NEW, new)):
            tick = self._saves[kind]
            tick.setText(kind.value.capitalize() + (f" ({number})" if number else ""))
            tick.setChecked(prefs.saving.has(kind))
            tick.updateGeometry()

    def _show_winner(self, winner: Winner) -> None:
        """Show which side wins conflicts, for when the Local/Remote switch is hidden."""
        color = self.palette().color(QPalette.ColorRole.WindowText)
        words = f"On conflict keep {winner.value} files"
        self._winner_mark.setPixmap(winner_icon(winner, self._badge_size(), color))
        self._winner_mark.setToolTip(words)
        self._winner_mark.setAccessibleName(words)

    def _show_marks(
        self, remotes: tuple[RemoteState, ...], prefs: RepoPrefs, servers: Mapping[str, Server]
    ) -> None:
        """Show one small icon per remote beside the repo's name, in alphabetical order."""
        for old in self._marks:
            self._marks_row.removeWidget(old)
            old.hide()
            old.deleteLater()
        # By name, not priority, so the same remotes read the same way in every repo.
        shown = in_name_order(remotes)
        self._names = tuple(self._short_name(r.name, r.name in prefs.ticked) for r in shown)
        self._marks = tuple(
            self._mark(remote, remote.name in prefs.ticked, servers, name)
            for remote, name in zip(shown, self._names, strict=True)
        )
        for place, mark in enumerate(self._marks):
            mark.setContentsMargins(_MARK_GAP if place else 0, 0, 0, 0)
            self._marks_row.insertWidget(place, mark)
            mark.show()

    def _short_name(self, name: str, on: bool) -> Text:
        """Return a remote's name for the title line, cut short when it is very long."""
        metrics = QFontMetrics(QApplication.font())
        room = metrics.averageCharWidth() * 16
        return Text(metrics.elidedText(name, Qt.TextElideMode.ElideRight, room), dim=not on)

    def _mark(
        self, remote: RemoteState, on: bool, servers: Mapping[str, Server], name: Text
    ) -> QWidget:
        """Return a remote's icon and name for the title line.

        The icon says who can read it. Both are dimmed when Sync leaves the remote out.
        """
        host, who = server_of(remote, servers).host, seen(remote, servers)
        role = QPalette.ColorRole.WindowText if on else QPalette.ColorRole.PlaceholderText
        color, size = self.palette().color(role), self._stop_size()
        icon = QLabel()
        icon.setPixmap(
            folder_icon(size, color) if host is Host.FOLDER else seen_icon(who, size, color)
        )
        known = who.value if who else "can't tell if it's public"
        words = host.value if host is Host.FOLDER else f"{host.value}, {known}"
        left_out = "" if on else " (not in Sync)"
        mark = _side_by_side(icon, name, _NAME_GAP)
        mark.setToolTip(tip(f"{remote.name}: {words}{left_out}"))
        mark.setAccessibleName(f"{remote.name}: {words}{left_out}")
        return mark

    def _show_branches(self, state: RepoState) -> None:
        self._branch.clear()
        for item in state.branches:
            here = " (checked out)" if item.name == state.checked_out else ""
            self._branch.addItem(item.name + here, item.name)
        self._branch.setCurrentIndex(self._branch.findData(state.branch))
        self._branch.updateGeometry()
        commits = {item.name: item.commit for item in state.branches}
        self._commit.show_text(commit_text(commits.get(state.branch or "")))

    def _show_remotes(
        self, remotes: tuple[RemoteState, ...], prefs: RepoPrefs, servers: Mapping[str, Server]
    ) -> None:
        for old in self._cells:
            self._grid.removeWidget(old)
            old.hide()
            old.deleteLater()
        self._cells, self._stops = (), ()
        by_name = {remote.name: remote for remote in remotes}
        for place, name in enumerate(n for n in prefs.order if n in by_name):
            self._add_row(place, by_name[name], prefs, servers)

    def _add_row(
        self, place: int, remote: RemoteState, prefs: RepoPrefs, servers: Mapping[str, Server]
    ) -> None:
        name, on = remote.name, remote.name in prefs.ticked
        tick = Tick()
        tick.setChecked(on)
        tick.setToolTip("Include this remote in Sync")
        tick.setAccessibleName(f"Include {name} in Sync")
        tick.clicked.connect(lambda now: self.ticked.emit(name, now))
        light, words = remote_light(remote)
        why = remote.contact.message if remote.contact is not None else ""
        picture, status = QLabel(), self._status_text(remote, words, on)
        picture.setPixmap(lamp(light, self._stop_size(), solid=on))
        picture.setContentsMargins(self._indent(), 0, 0, 0)
        picture.setAccessibleName(f"{light.value}: {words}")
        for widget in (picture, status):
            widget.setToolTip(tip(why or words))
        address = LongText(remote.url, dim=True)
        edit = QPushButton("Edit")
        edit.setProperty("quiet", True)
        edit.setProperty("row", True)
        edit.setToolTip("Change this remote's name or address")
        edit.setAccessibleName(f"Edit {name}")
        edit.clicked.connect(lambda: self.edit_clicked.emit(name))
        title = LongText(name, dim=not on)
        named = _side_by_side(self._badge(remote, servers), title, _ROW_GAP)
        cells = (tick, picture, named, address, status, edit)
        row = self._FIRST_REMOTE + place
        for column, cell in zip((1, 2, 3, 4, 6, 7), cells, strict=True):
            self._grid.addWidget(cell, row, column, 1, 2 if cell is address else 1)
        self._cells = (*self._cells, *cells)
        self._stops = (*self._stops, (picture, on))
        if len(prefs.order) > 1:
            choice = self._priority_choice(name, place, len(prefs.order))
            self._grid.addWidget(choice, row, 8)
            self._cells = (*self._cells, choice)

    def _status_text(self, remote: RemoteState, words: str, on: bool) -> Text:
        """Return a remote's status; one that can't be reached links to the help on why."""
        if remote.contact is None or remote.contact.ok:
            return Text(words, dim=not on)
        topic = topic_for(remote.contact.message) or "offline"
        link = LinkText(words)
        link.clicked.connect(lambda: self.help_clicked.emit(topic))
        return link

    def _badge(self, remote: RemoteState, servers: Mapping[str, Server]) -> QLabel:
        """Return the picture for the kind of server a remote is on."""
        host = server_of(remote, servers).host
        who = seen(remote, servers)
        words = f"{host.value}, {who.value}" if who else host.value
        badge = QLabel()
        badge.setPixmap(host_icon(host, self._badge_size(), self.palette(), self._icons))
        badge.setToolTip(words)
        badge.setAccessibleName(words)
        return badge

    def _priority_choice(self, name: str, place: int, total: int) -> Choice:
        choice = Choice()
        choice.addItems([f"Priority {priority_letter(n)}" for n in range(total)])
        choice.setCurrentIndex(place)
        choice.setToolTip("Priority A wins when remotes disagree")
        choice.setAccessibleName(f"Priority of {name}")
        choice.activated.connect(lambda new: self.priority.emit(name, new))
        return choice

    def parts(self) -> Mapping[str, QWidget]:
        """Return the parts that the Help tab explains, by their name in tour.md."""
        whole = {"include": self._include, "light": self._lamp, "fold": self._fold}
        note = self._space.note if self._space.fits else self._note_line.note
        always = {
            "name": self._title,
            "sync-one": self._sync,
            "show-status": self._status_button,
            "show-log": self._log_button,
        }
        line: dict[str, QWidget] = {**always, "note": note} | dict(
            zip(("marks",), self._marks[:1], strict=False)
        )
        if self._fold.isChecked():
            return {**whole, **line, "winner-mark": self._winner_mark, "status": self._brief}
        names = ("tick", "remote-light", "remote", "address", "remote-status", "edit", "priority")
        return {
            **whole,
            **line,
            "branch": self._branch,
            "keep": self._winner_switch,
            "status": self._status,
            "commit": self._commit,
            "saves": self._save_box,
            "add": self._add,
            **dict(zip(names, self._cells, strict=False)),
        }

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the line from the repo to its remotes, behind everything else."""
        super().paintEvent(event)
        if self._fold.isChecked():
            return
        start = QRectF(self._lamp.geometry()).center()
        half = self._stop_size() / 2
        ends = [
            (QPointF(label.x() + self._indent(), label.geometry().center().y() + 0.5), on)
            for label, on in self._stops
        ]
        add = QPointF(self._add.pos()) + self._add.stop_center() - QPointF(half, 0)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # The dotted branches go first so a solid one always covers the shared stretch.
        for end, on in sorted((*ends, (add, False)), key=lambda item: item[1]):
            color = self.palette().color(
                QPalette.ColorRole.PlaceholderText if on else QPalette.ColorRole.Mid
            )
            pen = QPen(color, 2, Qt.PenStyle.SolidLine if on else Qt.PenStyle.DotLine)
            painter.setPen(pen)
            painter.drawPath(_branch_line(start, end - QPointF(1, 0)))


def _side_by_side(picture: QLabel, name: Text, gap: int) -> QWidget:
    """Return a picture and a name as one widget; the name takes the room that is left."""
    whole = QWidget()
    row = QHBoxLayout(whole)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(gap)
    row.addWidget(picture)
    row.addWidget(name, 1)
    return whole


def _branch_line(start: QPointF, end: QPointF) -> QPainterPath:
    """Return a line that runs straight down from start, then curves right to end."""
    bend = min(9.0, end.x() - start.x())
    path = QPainterPath(start)
    path.lineTo(start.x(), end.y() - bend)
    path.quadTo(QPointF(start.x(), end.y()), QPointF(start.x() + bend, end.y()))
    path.lineTo(end)
    return path
