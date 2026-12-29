"""The bars above and below the repo list. They report clicks and decide nothing."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .controls import ColumnTitle, FilterBox, LongText, Text, joined
from .listing import Column, Order
from .model import Light, Winner
from .section import Columns
from .status import count
from .theme import lamp, sized

Count = tuple[Light, str, int]
PAGES = ("Repos", "Help")


def _button(words: str, hint: str, *, quiet: bool = False) -> QPushButton:
    """Return a push button with a tooltip; a quiet one has no border."""
    button = QPushButton(words)
    button.setToolTip(hint)
    button.setProperty("quiet", quiet)
    return button


class TopBar(QFrame):
    """The title, the tabs, the light counts, and the controls for the whole window."""

    page_picked = Signal(int)
    folded = Signal(bool)
    font_step = Signal(int)

    def __init__(self) -> None:
        """Build the bar with no folder and no counts."""
        super().__init__()
        self.setObjectName("top")
        self._title = Text("Repo Manager")
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setUsesScrollButtons(False)
        self.tabs.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        for page in PAGES:
            self.tabs.addTab(page)
        self._tally = QWidget()
        self._tally_row = QHBoxLayout(self._tally)
        self._tally_row.setContentsMargins(0, 0, 0, 0)
        self._tally_row.setSpacing(6)
        self.look = _button("", "", quiet=True)
        self.logs = QToolButton()
        self.logs.setText("App logs")
        self.logs.setProperty("quiet", True)
        self.logs.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        sizes = (
            _button("A−", "Smaller text"),
            _button("A", "Normal text size"),
            _button("A+", "Larger text"),
        )
        self._sizes = joined(sizes)
        self.folder = LongText()
        self.filter = FilterBox()
        self.filter.setPlaceholderText("Filter repos")
        self.filter.setToolTip("Show only repos with these words (Ctrl+F). Esc clears it.")
        self.filter.setAccessibleName("Filter repos")
        self.filter.setClearButtonEnabled(True)
        folds = (
            _button("Expand all", "Show every repo in full"),
            _button("Collapse all", "Show one line per repo"),
        )
        self._folds = joined(folds)
        self.choose = _button("Choose folder…", "Pick the folder that holds your repos")
        self.refresh = _button("Refresh", "Look for repos and check every remote (F5)")
        self._arrange()
        self.tabs.currentChanged.connect(self.page_picked)
        for button, step in zip(sizes, (-1, 0, 1), strict=True):
            button.clicked.connect(lambda _=False, by=step: self.font_step.emit(by))
        for button, collapsed in zip(folds, (False, True), strict=True):
            button.clicked.connect(lambda _=False, on=collapsed: self.folded.emit(on))

    def _arrange(self) -> None:
        first, second = QHBoxLayout(), QHBoxLayout()
        first.setSpacing(8)
        first.addWidget(self._title)
        first.addSpacing(10)
        first.addWidget(self.tabs)
        first.addSpacing(10)
        first.addWidget(self._tally)
        first.addStretch(1)
        for widget in (self._sizes, self.look, self.logs):
            first.addWidget(widget)
        self._repo_tools = QWidget()
        self._repo_tools.setLayout(second)
        second.setContentsMargins(0, 0, 0, 0)
        second.setSpacing(8)
        second.addWidget(self.folder, 1)
        second.addWidget(self.filter)
        for widget in (self._folds, self.choose, self.refresh):
            second.addWidget(widget)
        column = QVBoxLayout(self)
        column.setContentsMargins(16, 10, 12, 10)
        column.setSpacing(6)
        column.addLayout(first)
        column.addWidget(self._repo_tools)

    def show_page(self, page: int) -> None:
        """Pick a tab; the row of repo tools only shows with the repos."""
        self.tabs.setCurrentIndex(page)
        self._repo_tools.setVisible(page == 0)

    def show_tally(self, counts: Sequence[Count], size: int) -> None:
        """Show how many repos have each light.

        Args:
            counts: Each light in use, its meaning, and how many repos show it.
            size: The width of the lights.
        """
        while (item := self._tally_row.takeAt(0)) is not None:
            if (old := item.widget()) is not None:
                old.hide()
                old.deleteLater()
        for light, words, number in counts:
            picture, total = QLabel(), Text(str(number))
            picture.setPixmap(lamp(light, size))
            total.setContentsMargins(0, 0, 8, 0)
            for widget in (picture, total):
                widget.setToolTip(f"{count(number, 'repo')}: {words}")
                self._tally_row.addWidget(widget)
                widget.show()

    def fit(self, font: QFont, dark: bool) -> None:
        """Follow the text size and say which look the button switches to."""
        self._title.setFont(sized(font, 5, QFont.Weight.DemiBold))
        self.filter.setFixedWidth(QFontMetrics(font).averageCharWidth() * 26)
        self.look.setText("Light look" if dark else "Dark look")
        self.look.setToolTip(f"Switch to the {'light' if dark else 'dark'} look")

    def parts(self) -> Mapping[str, QWidget]:
        """Return the parts that the Help tab explains, by their name in tour.md."""
        return {
            "tabs": self.tabs,
            "tally": self._tally,
            "sizes": self._sizes,
            "look": self.look,
            "logs": self.logs,
            "folder": self.folder,
            "filter": self.filter,
            "folds": self._folds,
            "choose": self.choose,
            "refresh": self.refresh,
        }


class ColumnBar(QFrame):
    """The column titles above the list. They follow the columns of the sections below."""

    clicked = Signal(object)

    def __init__(self) -> None:
        """Build the titles; place puts them where the columns are."""
        super().__init__()
        self.setObjectName("columns")
        self._titles = {column: ColumnTitle(column.value) for column in Column}
        for column, title in self._titles.items():
            title.setParent(self)
            title.clicked.connect(lambda _=False, which=column: self.clicked.emit(which))

    def show_order(self, order: Order) -> None:
        """Mark the column that the list is sorted by."""
        for column, title in self._titles.items():
            title.set_sorted(column is order.column, order.backwards)

    def fit(self, font: QFont) -> None:
        """Follow the text size."""
        for title in self._titles.values():
            title.setFont(sized(font, -1, QFont.Weight.Medium))
            title.resize(title.sizeHint())
        self.setFixedHeight(next(iter(self._titles.values())).height() + 1)

    def place(self, columns: Columns, scrolled: int) -> None:
        """Line the titles up with the columns.

        Args:
            columns: Where the columns are in every section.
            scrolled: How far the list is scrolled sideways.
        """
        conflicts = self._titles[Column.CONFLICTS]
        lefts = {
            Column.REMOTES: columns.remotes,
            Column.NAME: columns.name,
            Column.CONFLICTS: columns.conflicts_end - conflicts.width(),
            Column.STATUS: columns.status,
        }
        for column, left in lefts.items():
            self._titles[column].move(left - scrolled, 0)


class BottomBar(QFrame):
    """The buttons that change every repo at once, and the big Sync button."""

    included = Signal(bool)
    ticked = Signal(bool)
    winner = Signal(object)
    saving = Signal(bool)

    def __init__(self) -> None:
        """Build the bar."""
        super().__init__()
        self.setObjectName("bar")
        self.sync = QPushButton("Sync")
        self.sync.setObjectName("sync")
        self.progress = LongText(dim=True)
        self.progress.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.show_filtered(False)
        repos = (_button("All", "Tick every repo"), _button("None", "Untick every repo"))
        remotes = (_button("All", "Tick every remote"), _button("None", "Untick every remote"))
        sides = (
            _button("All Local", "Always keep local files"),
            _button("All Remote", "Always keep remote files"),
        )
        saves = (
            _button("All", "Commit modified and new files before syncing"),
            _button("None", "Never commit files, and skip repos that have unsaved ones"),
        )
        self.bulk = (*repos, *remotes, *sides, *saves)
        for button in self.bulk:
            button.setAccessibleName(button.toolTip())
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 12, 12, 12)
        row.setSpacing(8)
        groups = {
            name: joined(two)
            for name, two in zip(
                ("repos", "remotes", "conflicts", "commit"),
                (repos, remotes, sides, saves),
                strict=True,
            )
        }
        for name, group in groups.items():
            row.addWidget(Text(name.capitalize(), dim=True))
            row.addWidget(group)
            row.addSpacing(12)
        self._groups = groups
        row.addWidget(self.progress, 1)
        row.addSpacing(6)
        row.addWidget(self.sync)
        for button, on in zip(repos, (True, False), strict=True):
            button.clicked.connect(lambda _=False, yes=on: self.included.emit(yes))
        for button, on in zip(remotes, (True, False), strict=True):
            button.clicked.connect(lambda _=False, yes=on: self.ticked.emit(yes))
        for button, on in zip(saves, (True, False), strict=True):
            button.clicked.connect(lambda _=False, yes=on: self.saving.emit(yes))
        for button, side in zip(sides, (Winner.LOCAL, Winner.REMOTE), strict=True):
            button.clicked.connect(lambda _=False, which=side: self.winner.emit(which))

    def show_filtered(self, on: bool) -> None:
        """Say whether the buttons work on every repo, or only on those the filter shows."""
        which = "ticked repo that is shown" if on else "ticked repo"
        self.sync.setText("Sync shown" if on else "Sync")
        self.sync.setToolTip(f"Commit, pull, merge and push every {which}")

    def fit(self, font: QFont) -> None:
        """Follow the text size."""
        self.sync.setFont(sized(font, 1, QFont.Weight.DemiBold))

    def parts(self) -> Mapping[str, QWidget]:
        """Return the parts that the Help tab explains, by their name in tour.md."""
        return {f"all-{name}": group for name, group in self._groups.items()} | {
            "sync-all": self.sync
        }
