"""The Help tab: the text, a table of contents, and two pictures drawn by the app."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from PySide6.QtCore import (
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QFont,
    QFontDatabase,
    QFontMetrics,
    QGuiApplication,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPixmap,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .bars import BottomBar, ColumnBar, TopBar
from .controls import Text
from .helptext import Block, Item, Paragraph, Picture, Snippet, Topic, parse_help, to_html
from .listing import Order
from .model import Branch, Commit, Contact, Light, RemoteState, RepoState
from .prefs import RepoPrefs
from .section import Section, slot_widths
from .server import Access, Host, Server
from .theme import sized

_FOLDER = Path(__file__).parent / "help"
_ROLE = QPalette.ColorRole
_WIDE = 1000


def _sample_repo(name: str) -> tuple[RepoState, Mapping[str, Server]]:
    """Return a made-up repo for the tour, and what is known about its servers."""
    commit = Commit("0", "2026-01-31T09:30:00+00:00", "Ann", "Add the lentil soup")
    hub, tea = f"git@github.com:you/{name}.git", f"git@gitea.home:you/{name}.git"
    fine = Contact(True)
    remotes = (
        RemoteState("github", hub, fine, True, 1, 2),
        RemoteState("gitea", tea, fine, True, 0, 0),
    )
    state = RepoState(Path(name), "main", "main", (Branch("main", commit),), 0, "", remotes)
    return state, {hub: Server(Host.GITHUB, Access.OPEN), tea: Server(Host.GITEA, Access.LOGIN)}


def _stage(icons: Path) -> tuple[QWidget, dict[str, QWidget]]:
    """Return a copy of the app's window with made-up repos, and its parts by name.

    It is built from the real bars and sections, so the picture always matches the app.
    """
    top, bottom, titles = TopBar(), BottomBar(), ColumnBar()
    font, dark = QApplication.font(), _is_dark(QApplication.palette())
    top.fit(font, dark)
    bottom.fit(font)
    titles.fit(font)
    titles.show_order(Order())
    top.folder.show_text("~/projects")
    top.show_tally(((Light.AMBER, "", 1), (Light.GREEN, "", 1)), QFontMetrics(font).height())
    sections = (Section("recipes", "", icons), Section("dotfiles", "", icons))
    prefs = RepoPrefs(order=("github", "gitea"), ticked=frozenset({"github"}))
    state, servers = _sample_repo("recipes")
    sections[0].show_repo(state, prefs, servers)
    state, servers = _sample_repo("dotfiles")
    folded = RepoPrefs(order=prefs.order, ticked=frozenset({"gitea"}), collapsed=True)
    sections[1].show_repo(state, folded, servers)
    slots = slot_widths(section.name_widths() for section in sections)
    stage = QWidget()
    column = QVBoxLayout(stage)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(0)
    for widget in (top, titles, *sections, bottom):
        column.addWidget(widget)
    for section in sections:
        section.reserve(slots)
        section.reserve_brief(section.brief_width())
        section.lock(False, can_sync=True)
    stage.resize(max(900, stage.minimumSizeHint().width()), stage.sizeHint().height())
    # The columns only have their places once everything has been laid out.
    stage.grab()
    titles.place(sections[0].columns(), 0)
    # The open repo's parts come last, so it is the one explained where both have a part.
    parts = {
        "columns": titles,
        **top.parts(),
        **bottom.parts(),
        **sections[1].parts(),
        **sections[0].parts(),
    }
    return stage, parts


def _is_dark(colors: QPalette) -> bool:
    return colors.color(_ROLE.Window).lightness() < 128


class Tour(QFrame):
    """A picture of the app that explains whatever is pointed at."""

    def __init__(self, icons: Path) -> None:
        """Load the explanations; the picture is drawn by fit.

        Args:
            icons: The folder for the user's own server pictures.
        """
        super().__init__()
        self.setObjectName("tour")
        self._icons = icons
        topics = parse_help((_FOLDER / "tour.md").read_text(encoding="utf-8"))
        self._words = {topic.key: topic for topic in topics}
        self.picture = Hotspots()
        self._name, self._about = Text("Point at any part of the picture"), QLabel()
        self._about.setWordWrap(True)
        self._about.setTextFormat(Qt.TextFormat.RichText)
        self._about.setAlignment(Qt.AlignmentFlag.AlignTop)
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 12, 12, 12)
        column.setSpacing(6)
        column.addWidget(self.picture)
        column.addSpacing(4)
        column.addWidget(self._name)
        column.addWidget(self._about)
        self.picture.pointed.connect(self._explain)

    def fit(self) -> None:
        """Draw the picture again in the current look and text size."""
        stage, parts = _stage(self._icons)
        image = stage.grab()
        spots = {
            key: QRect(part.mapTo(stage, QPoint(0, 0)), part.size()) for key, part in parts.items()
        }
        stage.deleteLater()
        self.picture.show_picture(image, spots)
        font = QApplication.font()
        self._name.setFont(sized(font, 1, QFont.Weight.DemiBold))
        # Room for the longest explanation, so the page doesn't jump while pointing around.
        self._about.setMinimumHeight(QFontMetrics(font).lineSpacing() * 3)

    def _explain(self, key: str) -> None:
        topic = self._words.get(key)
        if topic is None:
            return
        self._name.setText(topic.title)
        text = " ".join(block.text for block in topic.blocks if isinstance(block, Paragraph))
        self._about.setText(to_html(text, _code_color()))


class Hotspots(QWidget):
    """A picture that reports which of its marked places the mouse is over."""

    pointed = Signal(str)

    def __init__(self) -> None:
        """Start without a picture."""
        super().__init__()
        self._image = QPixmap()
        self._spots: Mapping[str, QRect] = {}
        self.key = ""
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Picture of the app. Use the arrow keys to hear about each part.")
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def show_picture(self, image: QPixmap, spots: Mapping[str, QRect]) -> None:
        """Replace the picture.

        Args:
            image: The picture.
            spots: Its marked places, by name, before any scaling.
        """
        self._image = image
        # Reading order, for the arrow keys. Rows are a few pixels uneven, so round them.
        ordered = sorted(spots.items(), key=lambda s: (s[1].center().y() // 14, s[1].x()))
        self._spots = dict(ordered)
        self.updateGeometry()
        self.update()

    def _full(self) -> QSize:
        return self._image.deviceIndependentSize().toSize()

    def _scale(self) -> float:
        return min(1.0, self.width() / max(1, self._full().width()))

    def sizeHint(self) -> QSize:
        """Return the picture's own size."""
        return self._full()

    def minimumSizeHint(self) -> QSize:
        """Return a small size, because the picture shrinks to fit."""
        return QSize(320, 40)

    def heightForWidth(self, width: int) -> int:
        """Return the height that keeps the picture's shape."""
        full = self._full()
        return round(full.height() * min(1.0, width / max(1, full.width())))

    def spot_at(self, at: QPointF) -> str:
        """Return the name of the smallest marked place under a point, or an empty string."""
        point = (at / self._scale()).toPoint()
        hit = [(r.width() * r.height(), key) for key, r in self._spots.items() if r.contains(point)]
        return min(hit)[1] if hit else ""

    def point_to(self, key: str) -> None:
        """Mark a place and report it."""
        if key and key != self.key:
            self.key = key
            self.update()
            self.pointed.emit(key)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Explain what the mouse is over; between places, keep the last one."""
        self.point_to(self.spot_at(event.position()))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Do the same for a click or a tap."""
        self.point_to(self.spot_at(event.position()))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Step through the places with the left and right arrow keys."""
        step = {Qt.Key.Key_Right: 1, Qt.Key.Key_Left: -1}.get(Qt.Key(event.key()))
        keys = tuple(self._spots)
        if step is None or not keys:
            super().keyPressEvent(event)
            return
        now = keys.index(self.key) if self.key in keys else (-1 if step > 0 else 0)
        self.point_to(keys[(now + step) % len(keys)])

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the picture, and a frame around the marked place."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale, full = self._scale(), self._full()
        target = QRectF(0, 0, full.width() * scale, full.height() * scale)
        painter.drawPixmap(target, self._image, QRectF(self._image.rect()))
        spot = self._spots.get(self.key)
        if spot is None:
            return
        around = QRectF(spot).adjusted(-4, -4, 4, 4)
        frame = QRectF(around.topLeft() * scale, around.size() * scale).intersected(target)
        color = self.palette().color(_ROLE.Highlight)
        fill = self.palette().color(_ROLE.Highlight)
        fill.setAlpha(38)
        painter.setPen(QPen(color, 2))
        painter.setBrush(fill)
        painter.drawRoundedRect(frame.adjusted(1, 1, -1, -1), 5, 5)


class Flow(QWidget):
    """The four places a change goes through, with the commands between them."""

    _PLACES = ("Your files", "Staged", "Committed", "Remote")
    _FORWARD = ("git add", "git commit", "git push")

    def sizeHint(self) -> QSize:
        """Return room for the boxes and for a line of text above and below the arrows."""
        metrics = self.fontMetrics()
        return QSize(metrics.averageCharWidth() * 96, metrics.height() * 5)

    def minimumSizeHint(self) -> QSize:
        """Return a small width, because the drawing shrinks to fit."""
        return QSize(240, self.sizeHint().height())

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the boxes and arrows."""
        painter, colors, metrics = QPainter(self), self.palette(), self.fontMetrics()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        full = self.sizeHint().width()
        shrink = min(1.0, self.width() / full)
        painter.scale(shrink, shrink)
        width = full - 2
        box = metrics.horizontalAdvance("Committed") + 26
        gap = (width - 4 * box) / 3
        top, tall = metrics.height() * 1.3, metrics.height() * 2.2
        for number, place in enumerate(self._PLACES):
            frame = QRectF(1 + number * (box + gap), top, box, tall)
            painter.setPen(QPen(colors.color(_ROLE.Mid), 1.4))
            painter.setBrush(colors.color(_ROLE.Button))
            painter.drawRoundedRect(frame, 7, 7)
            painter.setPen(colors.color(_ROLE.WindowText))
            painter.drawText(frame, Qt.AlignmentFlag.AlignCenter, place)
            if number < 3:
                self._arrow(painter, frame.right() + 7, frame.right() + gap - 7, top + tall * 0.36)
                room = QRectF(frame.right(), top - metrics.height() * 0.75, gap, metrics.height())
                painter.drawText(room, Qt.AlignmentFlag.AlignCenter, self._FORWARD[number])
        back = 1 + 2 * (box + gap) + box
        self._arrow(painter, back + gap - 7, back + 7, top + tall * 0.7)
        room = QRectF(back, top + tall * 0.78, gap, metrics.height())
        painter.drawText(room, Qt.AlignmentFlag.AlignCenter, "git pull")

    def _arrow(self, painter: QPainter, start: float, end: float, y: float) -> None:
        painter.setPen(QPen(self.palette().color(_ROLE.PlaceholderText), 1.8))
        back = 5 if start < end else -5
        painter.drawLine(QPointF(start, y), QPointF(end, y))
        painter.drawPolyline(
            [QPointF(end - back, y - 4), QPointF(end, y), QPointF(end - back, y + 4)]
        )


class Code(QFrame):
    """Commands with a Copy button."""

    def __init__(self, text: str) -> None:
        """Show the commands exactly as written."""
        super().__init__()
        self.setObjectName("snippet")
        self._text = text
        self._words = Text(text, selectable=True)
        # Only the view wraps in a narrow window; Copy always gives the commands as written.
        self._words.setWordWrap(True)
        self.copy = QPushButton("Copy")
        self.copy.setProperty("quiet", True)
        self.copy.setProperty("row", True)
        self.copy.setToolTip("Copy these commands")
        self.copy.clicked.connect(self._copy)
        self._reset = QTimer(self, singleShot=True)
        self._reset.timeout.connect(lambda: self.copy.setText("Copy"))
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 6, 8)
        row.addWidget(self._words, 1)
        row.addWidget(self.copy, 0, Qt.AlignmentFlag.AlignTop)

    def fit(self) -> None:
        """Follow the text size."""
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(QApplication.font().pointSize())
        self._words.setFont(font)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self._text)
        self.copy.setText("Copied")
        self._reset.start(1500)


class HelpPage(QWidget):
    """The help text with its table of contents on the right."""

    def __init__(self, icons: Path) -> None:
        """Build the page from the help files.

        Args:
            icons: The folder for the user's own server pictures.
        """
        super().__init__()
        self.topics = parse_help((_FOLDER / "help.md").read_text(encoding="utf-8"))
        self.tour = Tour(icons)
        self._pictures: Mapping[str, Callable[[], QWidget]] = {
            "tour": lambda: self.tour,
            "flow": Flow,
        }
        self._labels: tuple[tuple[QLabel, str], ...] = ()
        self._headings: dict[str, tuple[Text, int]] = {}
        self._codes: tuple[Code, ...] = ()
        self._stale = True
        body = QWidget()
        body.setObjectName("helpbody")
        self._column = QVBoxLayout(body)
        self._column.setContentsMargins(24, 10, 24, 40)
        self._column.setSpacing(8)
        for topic in self.topics:
            self._add_topic(topic)
        self._column.addStretch(1)
        self.reader = QScrollArea(widgetResizable=True)
        self.reader.setFrameShape(QFrame.Shape.NoFrame)
        self.reader.setWidget(body)
        self.contents = self._contents()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self.reader, 1)
        row.addWidget(self.contents)
        self.reader.verticalScrollBar().valueChanged.connect(self._mark_place)

    # Building the page

    def _add_topic(self, topic: Topic) -> None:
        heading = Text(topic.title)
        heading.setWordWrap(True)
        heading.setContentsMargins(0, 26 if topic.level == 1 else 16, 0, 0)
        self._headings[topic.key] = (heading, topic.level)
        self._column.addWidget(heading)
        in_list = False
        for block in topic.blocks:
            self._add_block(block, in_list)
            # A snippet belongs to the numbered step above it, so it is indented like the step.
            in_list = isinstance(block, Item) or (in_list and isinstance(block, Snippet))

    def _add_block(self, block: Block, in_list: bool) -> None:
        row = QHBoxLayout()
        row.setSpacing(0)
        if isinstance(block, Picture):
            self._column.addWidget(self._pictures[block.name]())
            return
        if isinstance(block, Snippet):
            code = Code(block.text)
            self._codes = (*self._codes, code)
            row.addSpacing(26 if in_list else 0)
            row.addWidget(code, _WIDE)
        else:
            if isinstance(block, Item):
                mark = Text(block.mark, dim=True)
                mark.setFixedWidth(26)
                row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(self._label(block.text), _WIDE)
        # Takes the room beyond the longest comfortable line, which keeps the text on the left.
        row.addStretch(1)
        self._column.addLayout(row)

    def _label(self, text: str) -> QLabel:
        label = QLabel()
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        label.linkActivated.connect(lambda link: self.go_to(link.removeprefix("#")))
        self._labels = (*self._labels, (label, text))
        return label

    def _contents(self) -> QTreeWidget:
        tree = QTreeWidget()
        tree.setHeaderHidden(True)
        # Qt would highlight an indent as a separate block, so topics are indented by spaces.
        tree.setIndentation(0)
        tree.setRootIsDecorated(False)
        tree.setAccessibleName("Table of contents")
        tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        parent: QTreeWidget | QTreeWidgetItem = tree
        self._entries: dict[str, QTreeWidgetItem] = {}
        for topic in self.topics:
            entry = QTreeWidgetItem(
                tree if topic.level == 1 else parent, ["" if topic.level == 1 else "    "]
            )
            entry.setText(0, entry.text(0) + topic.title)
            entry.setData(0, Qt.ItemDataRole.UserRole, topic.key)
            entry.setToolTip(0, topic.title)
            self._entries[topic.key] = entry
            parent = entry if topic.level == 1 else parent
        tree.expandAll()
        tree.itemClicked.connect(self._picked)
        tree.itemActivated.connect(self._picked)
        return tree

    # Moving around

    def _picked(self, entry: QTreeWidgetItem) -> None:
        self.go_to(entry.data(0, Qt.ItemDataRole.UserRole))

    def go_to(self, key: str) -> None:
        """Scroll to a topic.

        Args:
            key: The topic's key, as written after its title in help.md.
        """
        if key not in self._headings:
            return
        self._draw_if_stale()
        self._scroll_to(key)
        # Wrapped text only gets its final height once the page is on screen, so aim again then.
        for wait in (0, 60):
            QTimer.singleShot(wait, lambda: self._scroll_to(key))
        self._select(key)

    def _scroll_to(self, key: str) -> None:
        self.reader.verticalScrollBar().setValue(self._headings[key][0].y())

    def _mark_place(self, position: int) -> None:
        """Mark the topic being read in the table of contents."""
        above = [key for key, (label, _) in self._headings.items() if label.y() <= position + 40]
        self._select(above[-1] if above else self.topics[0].key)

    def _select(self, key: str) -> None:
        entry = self._entries[key]
        self.contents.setCurrentItem(entry)
        self.contents.scrollToItem(entry)

    # The look

    def fit(self) -> None:
        """Follow a change of look or text size, now or when the page is next shown."""
        self._stale = True
        if self.isVisible():
            entry = self.contents.currentItem()
            self._draw_if_stale()
            # Everything above has a new height, so go back to what was being read.
            if entry is not None:
                self._picked(entry)

    def showEvent(self, event: QShowEvent) -> None:
        """Bring the page up to date; it isn't drawn while hidden."""
        self._draw_if_stale()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Keep the table of contents from crowding out the text in a narrow window."""
        super().resizeEvent(event)
        self._fit_contents()
        entry = self.contents.currentItem()
        if entry is not None:
            self.contents.scrollToItem(entry)

    def _fit_contents(self) -> None:
        usual = QFontMetrics(QApplication.font()).averageCharWidth() * 38
        self.contents.setFixedWidth(min(usual, round(self.width() * 0.32)))

    def _draw_if_stale(self) -> None:
        if not self._stale:
            return
        self._stale = False
        font, code = QApplication.font(), _code_color()
        for heading, level in self._headings.values():
            grow = 7 if level == 1 else 3
            heading.setFont(sized(font, grow, QFont.Weight.DemiBold))
        metrics = QFontMetrics(font)
        for label, text in self._labels:
            label.setText(f'<p style="line-height: 130%">{to_html(text, code)}</p>')
            # Long lines are hard to follow.
            label.setMaximumWidth(metrics.averageCharWidth() * 100)
        for snippet in self._codes:
            snippet.fit()
            snippet.setMaximumWidth(metrics.averageCharWidth() * 104)
        self._fit_contents()
        for topic in self.topics:
            weight = QFont.Weight.DemiBold if topic.level == 1 else QFont.Weight.Normal
            self._entries[topic.key].setFont(0, sized(font, 0, weight))
        self.tour.fit()


def _code_color() -> str:
    return QApplication.palette().color(_ROLE.Button).name()
