"""The status and log windows: a list of files or commits, and what is in the picked one."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QKeySequence,
    QPalette,
    QSyntaxHighlighter,
    QTextCharFormat,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .controls import Text
from .details import Details, Entry
from .model import GitFail, Light
from .theme import LAMPS, sized

_ENTRY = Qt.ItemDataRole.UserRole


class DiffColors(QSyntaxHighlighter):
    """Colors added lines green and removed lines red, and dims what git adds around them."""

    def highlightBlock(self, text: str) -> None:
        """Color one line by how it starts."""
        colors, form = QApplication.palette(), QTextCharFormat()
        if text.startswith(("+++", "---", "diff ", "index ", "@@", "new file", "similarity")):
            form.setForeground(colors.color(QPalette.ColorRole.PlaceholderText))
        elif text.startswith(("+", "-")):
            shade = QColor(LAMPS[Light.GREEN if text[0] == "+" else Light.RED])
            dark = colors.color(QPalette.ColorRole.Window).lightness() < 128
            form.setForeground(shade.lighter(135) if dark else shade.darker(125))
        else:
            return
        self.setFormat(0, len(text), form)


class DetailsWindow(QDialog):
    """Lists things about a repo. It asks for its contents and changes nothing."""

    wanted = Signal()
    picked = Signal(object)

    def __init__(self, title: str, repo: str, parent: QWidget) -> None:
        """Build an empty window.

        Args:
            title: What it is about, such as "Status".
            repo: The repo's name.
            parent: The window it belongs to.
        """
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(f"{title} of {repo}")
        self.resize(980, 620)
        self._title, self._about = Text(f"{title} of {repo}"), Text("Reading…", dim=True)
        self._about.setWordWrap(True)
        self.list = QTreeWidget()
        self.list.setObjectName("files")
        self.list.setHeaderHidden(True)
        self.list.setIndentation(0)
        self.list.setAccessibleName("Changed files and commits")
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setAccessibleName("What changed")
        self._colors = DiffColors(self.text.document())
        self.again = QPushButton("Refresh")
        self.again.setShortcut(QKeySequence("F5"))
        close = QPushButton("Close")
        halves = QSplitter()
        halves.addWidget(self.list)
        halves.addWidget(self.text)
        halves.setSizes([360, 620])
        halves.setChildrenCollapsible(False)
        halves.setHandleWidth(12)
        words, head = QVBoxLayout(), QHBoxLayout()
        words.setSpacing(2)
        words.addWidget(self._title)
        words.addWidget(self._about)
        head.addLayout(words, 1)
        head.addWidget(self.again, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(16, 14, 16, 16)
        whole.setSpacing(12)
        whole.addLayout(head)
        whole.addWidget(halves, 1)
        self.list.currentItemChanged.connect(self._pick)
        self.again.clicked.connect(self.wanted)
        close.clicked.connect(self.close)
        self._shown: Entry | None = None
        self._fit()

    def _fit(self) -> None:
        font = QApplication.font()
        self._title.setFont(sized(font, 3, QFont.Weight.DemiBold))
        fixed = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        fixed.setPointSize(font.pointSize())
        self.text.setFont(fixed)

    def show_details(self, details: Details | GitFail) -> None:
        """Fill the list, keeping the line that was picked when it is still there.

        Args:
            details: What to list, or why it couldn't be read.
        """
        before, self._shown = self._shown, None
        # While it empties, the list would pick each next line, and their texts would arrive late.
        with QSignalBlocker(self.list):
            self.list.clear()
        self.text.clear()
        if isinstance(details, GitFail):
            self._about.setText(details.message)
            return
        self._about.setText(details.about)
        items: list[QTreeWidgetItem] = []
        for group in details.groups:
            title = QTreeWidgetItem(self.list, [f"{group.title} ({len(group.entries)})"])
            title.setFont(0, sized(QApplication.font(), 0, QFont.Weight.DemiBold))
            title.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for entry in group.entries:
                item = QTreeWidgetItem(self.list, [f"    {entry.label}"])
                item.setData(0, _ENTRY, entry)
                item.setToolTip(0, entry.label)
                items.append(item)
        if not items:
            self.text.setPlainText(details.empty)
            return
        same = (item for item in items if item.data(0, _ENTRY) == before)
        self.list.setCurrentItem(next(same, items[0]))

    def _pick(self, item: QTreeWidgetItem | None) -> None:
        entry = item.data(0, _ENTRY) if item is not None else None
        if isinstance(entry, Entry):
            self._shown = entry
            self.picked.emit(entry)

    def show_text(self, entry: Entry, text: str) -> None:
        """Show what is behind a line, unless another one was picked meanwhile.

        Args:
            entry: The line the text belongs to.
            text: What changed.
        """
        if entry == self._shown:
            self.text.setPlainText(text)
