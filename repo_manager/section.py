"""One repo's section in the window. It shows what it is given and reports clicks."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .model import GitFail, Light, RemoteState, RepoState, Winner
from .prefs import RepoPrefs, priority_letter
from .read import remote_problem
from .status import commit_text, remote_light, repo_light
from .theme import lamp, tip


class Text(QLabel):
    """A label that never treats a repo's text as HTML."""

    def __init__(self, text: str = "", *, dim: bool = False, selectable: bool = False) -> None:
        """Show text, optionally dimmed or selectable for copying."""
        super().__init__(text)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setProperty("dim", dim)
        if selectable:
            self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)


class LongText(Text):
    """A label that gives up width instead of forcing the window wider."""

    def __init__(self, text: str = "", *, dim: bool = False) -> None:
        """Show text that may be cut off; the tooltip always has all of it."""
        super().__init__(text, dim=dim, selectable=True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.show_text(text)

    def show_text(self, text: str) -> None:
        """Replace the text and its tooltip."""
        self.setText(text)
        self.setToolTip(tip(text))


class Choice(QComboBox):
    """A dropdown that ignores the mouse wheel, so scrolling the list can't change it."""

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Pass the wheel on to the scrolling list."""
        event.ignore()


class AddRemote(QDialog):
    """Asks for a new remote's name and address."""

    def __init__(self, repo: str, taken: tuple[str, ...], parent: QWidget) -> None:
        """Build the dialog.

        Args:
            repo: The repo's name, for the title.
            taken: Remote names already used in that repo.
            parent: The window it belongs to.
        """
        super().__init__(parent)
        self.setWindowTitle(f"Add a remote to {repo}")
        self._taken = taken
        self.name = QLineEdit("" if "origin" in taken else "origin")
        self.url = QLineEdit()
        self.url.setPlaceholderText("git@github.com:you/project.git")
        self.url.setMinimumWidth(420)
        self._problem = Text()
        self._problem.setWordWrap(True)
        self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self._add = self._buttons.addButton("Add remote", QDialogButtonBox.ButtonRole.AcceptRole)
        form = QFormLayout(self)
        form.addRow("Name", self.name)
        form.addRow("Address", self.url)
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
        problem = remote_problem(*self.answer(), self._taken)
        self._add.setEnabled(not problem)
        started = bool(self.name.text() and self.url.text())
        self._problem.setText(problem if started else "")


class Section(QFrame):
    """A repo's section. Signals carry the user's choices; nothing is changed here."""

    included = Signal(bool)
    winner = Signal(object)
    branch = Signal(str)
    ticked = Signal(str, bool)
    priority = Signal(str, int)
    add_clicked = Signal()

    def __init__(self, name: str, place: str) -> None:
        """Build an empty section.

        Args:
            name: The repo's name.
            place: Where it is, relative to the scanned folder.
        """
        super().__init__()
        self.setObjectName("card")
        self._include = QCheckBox()
        self._include.setToolTip("Include this repo in Sync")
        self._include.setAccessibleName(f"Include {name} in Sync")
        self._lamp, self._status = QLabel(), Text("Reading…")
        title = Text(name, selectable=True)
        bold = title.font()
        bold.setBold(True)
        title.setFont(bold)
        self._branch = Choice()
        self._branch.setMinimumContentsLength(14)
        self._branch.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._branch.setAccessibleName("Branch to sync")
        self._local, self._remote = QPushButton("Local"), QPushButton("Remote")
        for side in (self._local, self._remote):
            side.setCheckable(True)
            side.setProperty("side", True)
        self._local.setToolTip("In a conflict, keep the whole file from this computer")
        self._remote.setToolTip("In a conflict, keep the whole file from the remote")
        self._sides = QButtonGroup(self)
        self._sides.addButton(self._local)
        self._sides.addButton(self._remote)
        self._commit, self._result = LongText("", dim=True), LongText()
        self._result.hide()
        self._add = QPushButton("+ Add remote")
        self._rows = QGridLayout()
        self._rows.setColumnStretch(3, 1)
        self._rows.setHorizontalSpacing(10)
        self._arrange(title, LongText(place, dim=True))
        self._connect()

    def _arrange(self, title: QWidget, place: QWidget) -> None:
        head, options, foot = QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
        for widget in (self._include, self._lamp, title):
            head.addWidget(widget)
        head.addWidget(place, 1)
        head.addWidget(self._status)
        options.addWidget(Text("Branch"))
        options.addWidget(self._branch)
        options.addSpacing(16)
        options.addWidget(Text("On conflict keep"))
        sides = QHBoxLayout()
        sides.setSpacing(0)
        sides.addWidget(self._local)
        sides.addWidget(self._remote)
        options.addLayout(sides)
        options.addStretch(1)
        options.addWidget(self._add)
        foot.addWidget(Text("Last commit", dim=True))
        foot.addWidget(self._commit, 1)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(12, 10, 12, 10)
        for part in (head, options, foot, self._rows):
            whole.addLayout(part)
        whole.addWidget(self._result)

    def _connect(self) -> None:
        # "clicked" and "activated" fire only for the user, never when we fill things in.
        self._include.clicked.connect(self.included)
        self._local.clicked.connect(lambda: self.winner.emit(Winner.LOCAL))
        self._remote.clicked.connect(lambda: self.winner.emit(Winner.REMOTE))
        self._branch.activated.connect(lambda i: self.branch.emit(self._branch.itemData(i)))
        self._add.clicked.connect(self.add_clicked)

    def show_repo(self, state: RepoState | GitFail | None, prefs: RepoPrefs) -> None:
        """Show a repo as last read.

        Args:
            state: The repo, why it couldn't be read, or None while it is being read.
            prefs: The user's choices, already matched to the repo's remotes.
        """
        self._include.setChecked(prefs.included)
        self._local.setChecked(prefs.winner is Winner.LOCAL)
        self._remote.setChecked(prefs.winner is Winner.REMOTE)
        ready = isinstance(state, RepoState)
        for widget in (self._branch, self._add, self._local, self._remote):
            widget.setEnabled(ready)
        if isinstance(state, RepoState):
            self._show_light(*repo_light(state, prefs.ticked))
            self._show_branches(state)
            self._show_remotes(state.remotes, prefs)
        elif state is not None:
            self._show_light(Light.GREY, "Can't read this repo")
            self._commit.show_text(state.message)
        else:
            self._show_light(Light.GREY, "Reading…")

    def show_result(self, text: str, details: str) -> None:
        """Show the outcome of the last sync or change; empty text hides it."""
        self._result.show_text(text)
        self._result.setToolTip(tip(details))
        self._result.setVisible(bool(text))

    def _lamp_size(self) -> int:
        return max(14, self.fontMetrics().height())

    def _show_light(self, light: Light, words: str) -> None:
        self._lamp.setPixmap(lamp(light, self._lamp_size()))
        self._lamp.setAccessibleName(f"{light.value}: {words}")
        self._lamp.setToolTip(tip(words))
        self._status.setText(words)

    def _show_branches(self, state: RepoState) -> None:
        self._branch.clear()
        for item in state.branches:
            here = " (checked out)" if item.name == state.checked_out else ""
            self._branch.addItem(item.name + here, item.name)
        self._branch.setCurrentIndex(self._branch.findData(state.branch))
        self._branch.setEnabled(bool(state.branches))
        commits = {item.name: item.commit for item in state.branches}
        self._commit.show_text(commit_text(commits.get(state.branch or "")))

    def _show_remotes(self, remotes: tuple[RemoteState, ...], prefs: RepoPrefs) -> None:
        while (item := self._rows.takeAt(0)) is not None:
            if (old := item.widget()) is not None:
                old.hide()
                old.deleteLater()
        by_name = {remote.name: remote for remote in remotes}
        for row, name in enumerate(n for n in prefs.order if n in by_name):
            self._add_row(row, by_name[name], prefs)
        if not remotes:
            self._rows.addWidget(Text("No remotes yet", dim=True), 0, 0, 1, 4)

    def _add_row(self, row: int, remote: RemoteState, prefs: RepoPrefs) -> None:
        name = remote.name
        tick = QCheckBox()
        tick.setChecked(name in prefs.ticked)
        tick.setToolTip("Include this remote in Sync")
        tick.setAccessibleName(f"Include {name} in Sync")
        tick.clicked.connect(lambda on: self.ticked.emit(name, on))
        light, words = remote_light(remote)
        why = remote.contact.message if remote.contact is not None else ""
        picture, status = QLabel(), Text(words)
        picture.setPixmap(lamp(light, self._lamp_size()))
        picture.setAccessibleName(f"{light.value}: {words}")
        for widget in (picture, status):
            widget.setToolTip(tip(why or words))
        cells: tuple[QWidget, ...] = (
            tick,
            picture,
            Text(name, selectable=True),
            LongText(remote.url, dim=True),
            status,
        )
        for column, cell in enumerate(cells):
            self._rows.addWidget(cell, row, column)
        if len(prefs.order) > 1:
            self._rows.addWidget(self._priority_choice(name, row, len(prefs.order)), row, 5)

    def _priority_choice(self, name: str, place: int, total: int) -> Choice:
        choice = Choice()
        choice.addItems([f"Priority {priority_letter(n)}" for n in range(total)])
        choice.setCurrentIndex(place)
        choice.setToolTip("Priority A wins when remotes disagree")
        choice.setAccessibleName(f"Priority of {name}")
        choice.activated.connect(lambda new: self.priority.emit(name, new))
        return choice
