"""The main window: it gathers choices, runs git work on other threads, and shows results."""

from __future__ import annotations

import platform
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from html import escape
from pathlib import Path
from typing import TypeVar

from PySide6 import __version__ as pyside_version
from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from .applog import Log, save_diagnostics
from .bars import BottomBar, ColumnBar, TopBar
from .commit import Saving
from .controls import Text
from .details import Details, Entry, entry_text, read_details, read_log
from .details_window import DetailsWindow
from .files import save_settings, stamp
from .git import Git
from .help import HelpPage
from .helptext import topic_for
from .listing import Column, Row, in_order, matches, next_order
from .model import Contact, Contacts, GitFail, Light, Outcome, RepoState, SyncReport, Winner
from .prefs import (
    DEFAULT_FONT,
    RepoPrefs,
    Settings,
    clamp_font,
    match_remotes,
    sync_remotes,
    with_all_ticks,
    with_new_remote,
    with_priority,
    with_renamed_remote,
    with_repo,
    with_saving,
    with_tick,
)
from .read import add_remote, edit_remote, fetch_all, read_repo
from .scan import find_repos
from .section import RemoteDialog, Section, slot_widths
from .server import Server, in_name_order, seen, server_of
from .status import CANT_READ, count, repo_light
from .sync import sync_repo
from .theme import DARK_LOOK, LIGHT_LOOK, palette, sized, style_sheet

Found = TypeVar("Found")
Reader = Callable[[Git, RepoState], Details | GitFail]

HELPERS = 6
LOOKERS = 3


@dataclass(frozen=True, slots=True)
class Reading:
    """A repo read by a helper thread. contacts is empty for a quick, offline read."""

    contacts: Contacts
    state: RepoState | GitFail


@dataclass(frozen=True, slots=True)
class Synced:
    """A finished sync with the repo as it is afterwards."""

    report: SyncReport
    after: Reading


def refresh(git: Git, repo: Path, branch: str | None) -> Reading:
    """Contact every remote of a repo, then read it.

    Args:
        git: Runs git commands.
        repo: The repo's folder.
        branch: The user's picked branch, or None.
    """
    contacts = fetch_all(git, repo)
    return Reading(contacts, read_repo(git, repo, branch, contacts))


def sync_and_read(git: Git, repo: Path, prefs: RepoPrefs, known: Contacts, time: str) -> Synced:
    """Sync a repo from its state right now, then read it again.

    Args:
        git: Runs git commands.
        repo: The repo's folder.
        prefs: The user's choices for it.
        known: How reaching each remote last went.
        time: The stamp that names the restore point.
    """
    before = read_repo(git, repo, prefs.branch, known)
    if isinstance(before, GitFail):
        report = SyncReport(repo, Outcome.FAILED, (before.message,), (), "", {})
        return Synced(report, Reading({}, before))
    if prefs.branch is not None and before.branch != prefs.branch:
        words = f"Skipped: the branch {prefs.branch} is gone"
        report = SyncReport(repo, Outcome.SKIPPED, (words,), (), "", {})
        return Synced(report, Reading({}, before))
    present = {remote.name for remote in before.remotes}
    ticked = tuple(name for name in sync_remotes(prefs) if name in present)
    report = sync_repo(git, before, ticked, prefs.winner, time, prefs.saving)
    contacts = {**known, **report.contacts}
    return Synced(report, Reading(report.contacts, read_repo(git, repo, prefs.branch, contacts)))


def report_text(name: str, report: SyncReport) -> str:
    """Return a sync's full report for people.

    Args:
        name: The repo's name.
        report: What the sync did.
    """
    dropped = tuple(
        f"    {item.path}  (kept {item.kept.value}, {item.remote} differed)"
        for item in report.overridden
    )
    return "\n".join(
        (
            f"{name}: {'; '.join(report.lines)}",
            *(
                ("  Check these files, one side's version was dropped:", *dropped)
                if dropped
                else ()
            ),
            *((f"  Restore point: {report.backup}",) if report.backup else ()),
        )
    )


def tally(lights: Sequence[Light]) -> tuple[tuple[Light, str, int], ...]:
    """Return each light in use with its meaning and how many repos show it, worst first.

    Args:
        lights: One light per repo.
    """
    meanings = (
        (Light.RED, "unsaved or untracked files"),
        (Light.AMBER, "not synced with every ticked remote"),
        (Light.GREY, "can't tell yet"),
        (Light.GREEN, "up to date"),
    )
    return tuple(
        (light, words, lights.count(light)) for light, words in meanings if light in lights
    )


def _set_text_size(points: int) -> None:
    """Set the text size of the whole app."""
    font = QApplication.font()
    font.setPointSize(points)
    QApplication.setFont(font)


class Bridge(QObject):
    """Carries results from helper threads to the window's thread."""

    finished = Signal(object, object)


class Sheet(QWidget):
    """What the list scrolls. It says when its rows have been laid out again."""

    laid_out = Signal()

    def __init__(self) -> None:
        """Build an empty sheet."""
        super().__init__()
        self.setObjectName("sheet")

    def event(self, event: QEvent) -> bool:
        """Handle an event, then report a change of layout or size."""
        handled = super().event(event)
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Resize):
            self.laid_out.emit()
        return handled


class Window(QWidget):
    """The whole app window."""

    def __init__(
        self,
        git: Git,
        settings: Settings,
        settings_path: Path,
        log: Log,
        find_server: Callable[[str], Server],
    ) -> None:
        """Build the window; call open_folder to fill it.

        Args:
            git: Runs git commands.
            settings: The remembered choices.
            settings_path: Where to save them.
            log: The app's log.
            find_server: Finds out about the server behind a remote's address.
        """
        # Set first, because a window keeps the text size it was made with.
        _set_text_size(settings.font)
        super().__init__()
        self.setWindowTitle("Repo Manager")
        self._git, self._log, self._settings_path = git, log, settings_path
        self._find_server = find_server
        self._settings = settings
        self._helpers = ThreadPoolExecutor(HELPERS, thread_name_prefix="git")
        # Kept apart so a slow server never holds up a sync.
        self._lookers = ThreadPoolExecutor(LOOKERS, thread_name_prefix="web")
        self._servers: dict[str, Server] = {}
        self._looked: frozenset[str] = frozenset()
        self._bridge = Bridge()
        self._bridge.finished.connect(self._deliver)
        self._sections: dict[Path, Section] = {}
        self._states: dict[Path, RepoState | GitFail] = {}
        self._contacts: dict[Path, dict[str, Contact]] = {}
        self._asked: dict[Path, int] = {}
        self._shown: dict[Path, int] = {}
        self._oldest: dict[Path, int] = {}
        self._editing: frozenset[Path] = frozenset()
        self._tally_shown: tuple[int, tuple[tuple[Light, str, int], ...]] = (0, ())
        self._generation = 0
        self._shown_order: tuple[Path, ...] = ()
        self._running = 0
        self._started = 0
        self.syncing = False
        self._build()
        self._apply_look()
        self._saver = QTimer(self, singleShot=True, interval=300)
        self._saver.timeout.connect(self._save)
        self._cleaner = QTimer(self)
        self._cleaner.timeout.connect(self._check_log)
        self._check_log()

    # Building the window

    def _build(self) -> None:
        self._top, self._bottom = self._top_bar(), self._bottom_bar()
        self._show_folder(self._settings.folder)
        self._banner = QLabel()
        self._banner.setObjectName("banner")
        self._banner.setWordWrap(True)
        self._banner.setTextFormat(Qt.TextFormat.PlainText)
        self._retry = QPushButton("Retry")
        self._retry.clicked.connect(self._check_log)
        self._message = Text(dim=True)
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message.setContentsMargins(16, 48, 16, 48)
        alarm = QHBoxLayout()
        alarm.addWidget(self._banner, 1)
        alarm.addWidget(self._retry)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(0)
        whole.addWidget(self._top)
        whole.addLayout(alarm)
        self._help = HelpPage(self._settings_path.parent / "icons")
        self._pages = QStackedWidget()
        self._pages.addWidget(self._repos_page())
        self._pages.addWidget(self._help)
        whole.addWidget(self._pages, 1)
        QShortcut(QKeySequence("F1"), self, self.show_help)

    def _repos_page(self) -> QWidget:
        self._meter = QProgressBar()
        self._meter.setTextVisible(False)
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self._columns = ColumnBar()
        self._columns.clicked.connect(self._sort)
        self._columns.show_order(self._settings.order)
        self._columns.hide()
        column.addWidget(self._columns)
        self._scroll = self._repo_list()
        self._scroll.horizontalScrollBar().valueChanged.connect(self._place_columns)
        column.addWidget(self._scroll, 1)
        column.addWidget(self._meter)
        column.addWidget(self._report_panel())
        column.addWidget(self._bottom)
        return page

    def _repo_list(self) -> QScrollArea:
        self._list = QVBoxLayout()
        self._list.setSpacing(0)
        inside = Sheet()
        inside.laid_out.connect(self._place_columns)
        column = QVBoxLayout(inside)
        column.setContentsMargins(0, 0, 0, 0)
        column.addLayout(self._list)
        column.addWidget(self._message)
        column.addStretch(1)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(inside)
        return scroll

    def _report_panel(self) -> QFrame:
        self._report = QTextBrowser()
        self._report.setOpenLinks(False)
        self._report.anchorClicked.connect(self._report_link)
        self._report.setAccessibleName("Sync report")
        self._report.setFrameShape(QFrame.Shape.NoFrame)
        self._report_box = QFrame()
        self._report_box.setObjectName("top")
        head = QHBoxLayout()
        head.setContentsMargins(16, 8, 10, 0)
        self._report_title = Text("Report")
        hide = QPushButton("Hide")
        hide.setToolTip("Hide the report")
        hide.clicked.connect(self._report_box.hide)
        hide.setProperty("quiet", True)
        head.addWidget(self._report_title, 1)
        head.addWidget(hide)
        column = QVBoxLayout(self._report_box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        column.addLayout(head)
        column.addWidget(self._report)
        self._report_box.hide()
        return self._report_box

    def _top_bar(self) -> TopBar:
        bar = TopBar()
        self._folder, self._look = bar.folder, bar.look
        self._choose, self._refresh = bar.choose, bar.refresh
        self._refresh.setShortcut(QKeySequence("F5"))
        self._choose.clicked.connect(self._pick_folder)
        self._refresh.clicked.connect(self.rescan)
        self._look.clicked.connect(self._switch_look)
        bar.font_step.connect(self._change_font)
        bar.folded.connect(self._fold_all)
        bar.page_picked.connect(self._show_page)
        bar.logs.setMenu(self._more_menu())
        bar.filter.textChanged.connect(self._arrange)
        QShortcut(QKeySequence.StandardKey.Find, self, self._start_filter)
        return bar

    def _start_filter(self) -> None:
        self._show_page(0)
        self._top.filter.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self._top.filter.selectAll()

    def _more_menu(self) -> QMenu:
        menu = QMenu(self)
        debug = menu.addAction("Detailed logging")
        debug.setCheckable(True)
        debug.toggled.connect(self._log.set_debug)
        menu.addAction("Open log folder", self._open_logs)
        menu.addAction("Save diagnostics", self._diagnostics)
        return menu

    def _bottom_bar(self) -> BottomBar:
        bar = BottomBar()
        self._sync, self._progress, self._bulk = bar.sync, bar.progress, bar.bulk
        self._sync.clicked.connect(self.sync)
        bar.included.connect(self._include_all)
        bar.ticked.connect(self._tick_all)
        bar.winner.connect(self._all_winner)
        bar.saving.connect(self._save_all)
        return bar

    # Help

    def _show_page(self, page: int) -> None:
        """Show the repos or the help."""
        self._top.show_page(page)
        self._pages.setCurrentIndex(page)

    def show_help(self, topic: str = "") -> None:
        """Open the Help tab, at a topic when one is named."""
        self._show_page(1)
        if topic:
            self._help.go_to(topic)

    def _report_link(self, link: QUrl) -> None:
        """Follow a "How to fix this" link in the report."""
        self.show_help(link.fragment())

    def _say(self, text: str, topic: str = "") -> None:
        """Add lines to the report, with a link to the help topic that explains them."""
        link = f' <a href="#{topic}">How to fix this</a>' if topic else ""
        self._report.append(f'<p style="margin: 0; white-space: pre-wrap">{escape(text)}{link}</p>')

    # Running work on helper threads

    def _run(self, work: Callable[[], object], then: Callable[[object], None]) -> None:
        """Run work on a helper thread, then hand its result over on this thread."""
        self._running += 1
        self._started += 1
        self._submit(work, partial(self._finished, then))
        self._show_busy()

    def _submit(self, work: Callable[[], Found], then: Callable[[Future[Found]], None]) -> None:
        self._helpers.submit(work).add_done_callback(
            lambda done: self._bridge.finished.emit(then, done)
        )

    def _deliver(self, then: Callable[[Future[object]], None], done: Future[object]) -> None:
        then(done)

    def _finished(self, then: Callable[[object], None], done: Future[object]) -> None:
        self._running -= 1
        try:
            # result() raises a helper's bug here, where the crash handler can show it.
            then(done.result())
        finally:
            if self._running == 0:
                self.syncing = False
                self._started = 0
                # Rows only move once everything is done, never while they are being watched.
                self._arrange()
            self._show_busy()

    def _show_busy(self) -> None:
        busy, halted = self._running > 0, self._log.file.halted
        for button in (self._sync, self._refresh, self._choose):
            button.setEnabled(not busy and not halted)
        locked = self.syncing or halted
        for button in self._bulk:
            button.setEnabled(not locked)
        for section in self._sections.values():
            section.lock(locked, can_sync=not busy and not halted)
        doing = "Syncing" if self.syncing else "Checking"
        self._progress.show_text(f"{doing}… {self._running} left" if busy else self._shown_words())
        self._meter.setRange(0, max(1, self._started))
        self._meter.setValue(self._started - self._running)

    # Folder and reading

    def _pick_folder(self) -> None:
        start = self._settings.folder or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Choose a folder to scan", start)
        if chosen:
            self.open_folder(Path(chosen))

    def rescan(self) -> None:
        """Scan the current folder again and contact every remote."""
        if self._settings.folder:
            self.open_folder(Path(self._settings.folder))

    def open_folder(self, folder: Path) -> None:
        """Find the repos in a folder and show them."""
        self._change(replace(self._settings, folder=str(folder)))
        self._show_folder(str(folder))
        self._generation += 1
        self._looked = frozenset()
        self._message.setText("" if self._sections else "Looking for repos…")
        self._run(partial(find_repos, folder), partial(self._found, folder, self._generation))

    def _show_folder(self, folder: str) -> None:
        self._folder.show_text(folder or "Choose the folder that holds your git repos")

    def _show_tally(self) -> None:
        """Show how many repos have each light."""
        lights = tuple(
            repo_light(state, self._prefs(path).ticked)[0]
            if isinstance(state, RepoState)
            else Light.GREY
            for path, state in self._states.items()
        )
        wanted = (max(14, self.fontMetrics().height()), tally(lights))
        # Every repo that is redrawn asks for this; rebuilding equal counts would make them blink.
        if wanted == self._tally_shown:
            return
        self._tally_shown = wanted
        self._top.show_tally(wanted[1], wanted[0])

    def _found(self, folder: Path, generation: int, result: object) -> None:
        if generation != self._generation or not isinstance(result, tuple):
            return
        repos: tuple[Path, ...] = result
        self._log.info("scan.done", "Scan finished", repos=len(repos))
        for path in tuple(self._sections):
            if path not in repos:
                self._drop(path)
        for path in repos:
            if path not in self._sections:
                self._add_section(path, folder)
                self._list.addWidget(self._sections[path])
            self._read(path)
            self._refresh_repo(path)
        self._show_tally()
        self._line_up()
        self._arrange()

    # Sorting and filtering

    def _row(self, path: Path) -> Row:
        """Return what sorting and filtering need to know about a repo."""
        state, prefs = self._states.get(path), self._prefs(path)
        folder = self._settings.folder
        # Right after another folder is picked, the old folder's repos are still listed.
        below = path.relative_to(folder) if path.is_relative_to(folder) else path
        if not isinstance(state, RepoState):
            status = "Reading…" if state is None else CANT_READ
            return Row(path, path.name, str(below), (), prefs.winner, Light.GREY, status, ())
        light, status = repo_light(state, prefs.ticked)
        remotes = in_name_order(state.remotes)
        hosts = tuple(server_of(remote, self._servers).host.value for remote in remotes)
        known = tuple(who.value for r in remotes if (who := seen(r, self._servers)) is not None)
        urls = (remote.url for remote in remotes)
        about = (*urls, *hosts, *known, state.branch or "", prefs.note)
        names = tuple(remote.name for remote in remotes)
        return Row(path, path.name, str(below), names, prefs.winner, light, status, about)

    def _filter(self) -> str:
        return self._top.filter.text().strip()

    def _visible(self) -> tuple[Path, ...]:
        """Return the repos that the filter lets through, in the order shown."""
        return tuple(path for path in self._shown_order if path in self._sections)

    def _shown_words(self) -> str:
        """Return how many repos the filter shows, or nothing without a filter."""
        return f"{len(self._visible())} of {len(self._sections)}" if self._filter() else ""

    def _arrange(self) -> None:
        """Sort the list and hide what the filter leaves out."""
        rows = in_order(tuple(self._row(path) for path in self._sections), self._settings.order)
        wanted = self._filter()
        self._shown_order = tuple(row.path for row in rows if matches(row, wanted))
        for place, row in enumerate(rows):
            section = self._sections[row.path]
            if self._list.indexOf(section) != place:
                self._list.insertWidget(place, section)
            section.setVisible(row.path in self._shown_order)
        empty = "No git repos here, or in the three levels of folders below it."
        words = f"No repo matches “{wanted}”." if rows else empty
        self._message.setVisible(not self._shown_order)
        self._message.setText("" if self._shown_order else words)
        self._columns.setVisible(bool(rows))
        self._bottom.show_filtered(bool(wanted))
        self._show_busy()
        self._place_columns()

    def _sort(self, column: Column) -> None:
        """Sort by a column; clicking the same one again turns the order around."""
        self._change(replace(self._settings, order=next_order(self._settings.order, column)))
        self._columns.show_order(self._settings.order)
        self._arrange()

    def _place_columns(self) -> None:
        """Put the column titles above the columns, wherever the rows have them now."""
        shown = self._visible()
        if shown:
            across = self._scroll.horizontalScrollBar().value()
            self._columns.place(self._sections[shown[0]].columns(), across)

    def _drop(self, path: Path) -> None:
        section = self._sections.pop(path)
        self._list.removeWidget(section)
        section.hide()
        section.deleteLater()
        for known in (self._states, self._contacts, self._asked, self._shown, self._oldest):
            known.pop(path, None)

    def _add_section(self, path: Path, folder: Path) -> None:
        inside = path != folder
        place = str(path.relative_to(folder)) if inside else str(path)
        icons = self._settings_path.parent / "icons"
        section = Section(path.name, "" if place == path.name else place, icons)
        section.included.connect(lambda on: self._edit(path, lambda p: replace(p, included=on)))
        section.winner.connect(lambda side: self._edit(path, lambda p: replace(p, winner=side)))
        section.ticked.connect(lambda n, on: self._edit(path, lambda p: with_tick(p, n, on)))
        section.priority.connect(lambda n, at: self._edit(path, lambda p: with_priority(p, n, at)))
        section.branch.connect(partial(self._pick_branch, path))
        section.collapsed.connect(lambda on: self._edit(path, lambda p: replace(p, collapsed=on)))
        section.edit_clicked.connect(partial(self._ask_edit, path))
        section.sync_clicked.connect(lambda: self._sync_repos((path,)))
        section.help_clicked.connect(self.show_help)
        section.note.connect(lambda text: self._edit(path, lambda p: replace(p, note=text)))
        section.status_clicked.connect(lambda: self.show_details(path, "Status", read_details))
        section.log_clicked.connect(lambda: self.show_details(path, "Log", read_log))
        section.saving.connect(lambda k, on: self._edit(path, lambda p: with_saving(p, k, on)))
        section.add_clicked.connect(partial(self._ask_remote, path))
        self._sections[path] = section
        section.show_repo(None, self._prefs(path), self._servers)

    def _ticket(self, path: Path) -> int:
        """Return the next number for work on a repo, so late answers can be told apart."""
        self._asked[path] = self._asked.get(path, 0) + 1
        return self._asked[path]

    def _read(self, path: Path) -> None:
        """Read a repo again without using the network.

        This doesn't count as busy: it runs when the window is clicked, and disabling the
        buttons then would swallow that very click.
        """
        branch, contacts = self._prefs(path).branch, dict(self._contacts.get(path, {}))
        ticket = self._ticket(path)
        self._submit(
            lambda: Reading({}, read_repo(self._git, path, branch, contacts)),
            lambda done: self._show(path, ticket, done.result()),
        )

    def _refresh_repo(self, path: Path) -> None:
        """Contact a repo's remotes and read it again."""
        branch = self._prefs(path).branch
        self._run(
            partial(refresh, self._git, path, branch), partial(self._show, path, self._ticket(path))
        )

    def _show(self, path: Path, ticket: int, result: object) -> None:
        """Show a reading, unless the repo is gone or something newer is already shown."""
        if path not in self._sections or not isinstance(result, Reading):
            return
        # Work that overlapped an edit may hold the remote's old name or address.
        if path in self._editing or ticket < self._oldest.get(path, 0):
            return
        old = self._contacts.get(path, {})
        for name, contact in result.contacts.items():
            if not contact.ok and old.get(name) != contact:
                reason = contact.message
                self._log.warn("remote.unreachable", "A remote didn't answer", reason=reason)
        self._contacts[path] = {**old, **result.contacts}
        if ticket < self._shown.get(path, 0):
            if result.contacts:
                # A quick read overtook this check, so it was drawn without what we just learned.
                self._read(path)
            return
        self._shown[path] = ticket
        if isinstance(result.state, GitFail):
            self._log.warn("repo.read_failed", "A repo can't be read", reason=result.state.message)
        state, prefs = result.state, self._prefs(path)
        if isinstance(state, RepoState):
            # Contacts may have arrived while this quick read was running.
            latest = self._contacts[path]
            state = replace(
                state,
                remotes=tuple(replace(r, contact=latest.get(r.name)) for r in state.remotes),
            )
            names = tuple(remote.name for remote in state.remotes)
            self._change(with_repo(self._settings, str(path), match_remotes(prefs, names)))
        # Redrawing replaces the rows, which would lose a click in progress; skip it if we can.
        if self._states.get(path) != state or self._prefs(path) != prefs:
            self._states[path] = state
            self._draw(path)
        if result.contacts and isinstance(state, RepoState):
            self._look_up(tuple(remote.url for remote in state.remotes))

    def _look_up(self, urls: tuple[str, ...]) -> None:
        """Find out about the servers behind some addresses, once per scan."""
        for url in urls:
            if url in self._looked:
                continue
            self._looked = self._looked | {url}
            self._lookers.submit(self._find_server, url).add_done_callback(
                partial(self._send_server, url)
            )

    def _send_server(self, url: str, done: Future[Server]) -> None:
        """Pass a finished lookup from its own thread to the window's thread."""
        self._bridge.finished.emit(partial(self._know_server, url), done)

    def _know_server(self, url: str, done: Future[Server]) -> None:
        """Remember what a lookup found and redraw the repos it is about."""
        found = done.result()
        if self._servers.get(url) == found:
            return
        self._servers[url] = found
        for path, state in self._states.items():
            if isinstance(state, RepoState) and url in {remote.url for remote in state.remotes}:
                self._draw(path)

    def _draw(self, path: Path) -> None:
        self._sections[path].show_repo(self._states.get(path), self._prefs(path), self._servers)
        self._show_tally()
        self._line_up()

    def _line_up(self) -> None:
        """Give every repo the room that the longest remote names and status need."""
        slots = slot_widths(section.name_widths() for section in self._sections.values())
        widest = max((section.brief_width() for section in self._sections.values()), default=0)
        titles = max((section.title_width() for section in self._sections.values()), default=0)
        names = max((section.name_end() for section in self._sections.values()), default=0)
        for section in self._sections.values():
            section.reserve(slots)
            section.reserve_brief(widest)
            section.reserve_name(titles, names)

    # The user's choices

    def _prefs(self, path: Path) -> RepoPrefs:
        return self._settings.repos.get(str(path), RepoPrefs())

    def _change(self, settings: Settings) -> None:
        if settings != self._settings:
            self._settings = settings
            self._saver.start()

    def _edit(self, path: Path, change: Callable[[RepoPrefs], RepoPrefs]) -> None:
        self._change(with_repo(self._settings, str(path), change(self._prefs(path))))
        # Redrawing deletes the very widget whose click is being handled, so wait a moment.
        QTimer.singleShot(0, lambda: self._draw(path) if path in self._sections else None)

    def _edit_all(self, change: Callable[[RepoPrefs], RepoPrefs]) -> None:
        """Change every repo that is shown; ones the filter hides stay as they are."""
        for path in self._visible():
            self._edit(path, change)

    def _include_all(self, on: bool) -> None:
        self._edit_all(lambda prefs: replace(prefs, included=on))

    def _fold_all(self, collapsed: bool) -> None:
        self._edit_all(lambda prefs: replace(prefs, collapsed=collapsed))

    def _tick_all(self, on: bool) -> None:
        self._edit_all(lambda prefs: with_all_ticks(prefs, on))

    def _save_all(self, on: bool) -> None:
        self._edit_all(lambda prefs: replace(prefs, saving=Saving(on, on)))

    def _all_winner(self, winner: Winner) -> None:
        self._edit_all(lambda prefs: replace(prefs, winner=winner))

    def _pick_branch(self, path: Path, branch: str) -> None:
        prefs = replace(self._prefs(path), branch=branch)
        self._change(with_repo(self._settings, str(path), prefs))
        self._read(path)

    def _ask_remote(self, path: Path) -> None:
        state = self._states.get(path)
        if not isinstance(state, RepoState):
            return
        dialog = RemoteDialog(path.name, tuple(remote.name for remote in state.remotes), self)
        if dialog.exec():
            self.add_remote(path, *dialog.answer())

    def add_remote(self, path: Path, name: str, url: str) -> None:
        """Add a remote to a repo right away, then contact it."""
        self._run(partial(add_remote, self._git, path, name, url), partial(self._added, path, name))

    def _added(self, path: Path, name: str, result: object) -> None:
        if path not in self._sections:
            return
        if isinstance(result, GitFail):
            self._log.warn("remote.add_failed", "A remote wasn't added", reason=result.message)
            self._sections[path].show_result(
                f"Not added: {result.message}", result.message, topic_for(result.message)
            )
            return
        self._log.info("remote.added", "A remote was added")
        prefs = with_new_remote(self._prefs(path), name)
        self._change(with_repo(self._settings, str(path), prefs))
        self._read(path)
        self._refresh_repo(path)

    def _ask_edit(self, path: Path, name: str) -> None:
        state = self._states.get(path)
        remotes = state.remotes if isinstance(state, RepoState) else ()
        old = next((remote for remote in remotes if remote.name == name), None)
        if old is None:
            return
        dialog = RemoteDialog(path.name, tuple(remote.name for remote in remotes), self, old)
        if dialog.exec() and dialog.answer() != (old.name, old.address):
            self.edit_remote(path, name, *dialog.answer())

    def edit_remote(self, path: Path, old: str, name: str, url: str) -> None:
        """Change a remote's name and address in its repo right away, then contact it."""
        self._editing = self._editing | {path}
        self._run(
            partial(edit_remote, self._git, path, old, name, url),
            partial(self._edited, path, old, name),
        )

    def _edited(self, path: Path, old: str, name: str, result: object) -> None:
        self._editing = self._editing - {path}
        if path not in self._sections:
            return
        self._oldest[path] = self._ticket(path)
        if isinstance(result, GitFail):
            self._log.warn("remote.edit_failed", "A remote wasn't changed", reason=result.message)
            self._sections[path].show_result(
                f"Not changed: {result.message}", result.message, topic_for(result.message)
            )
        else:
            self._log.info("remote.edited", "A remote was changed")
            self._sections[path].show_result("", "")
            prefs = with_renamed_remote(self._prefs(path), old, name)
            self._change(with_repo(self._settings, str(path), prefs))
            # The last contact was with the old address, so it says nothing about the new one.
            known = self._contacts.get(path, {})
            self._contacts[path] = {n: c for n, c in known.items() if n not in (old, name)}
        self._read(path)
        self._refresh_repo(path)

    # The status and log windows

    def show_details(self, path: Path, title: str, reader: Reader) -> DetailsWindow:
        """Open a window about a repo and fill it.

        Args:
            path: The repo's folder.
            title: What the window is about, such as "Status".
            reader: Reads what it lists.
        """
        details = DetailsWindow(title, path.name, self)
        details.wanted.connect(lambda: self._fill_details(path, details, reader))
        details.picked.connect(partial(self._fill_text, path, details))
        self._fill_details(path, details, reader)
        details.show()
        return details

    def _fill_details(self, path: Path, details: DetailsWindow, reader: Reader) -> None:
        branch, contacts = self._prefs(path).branch, dict(self._contacts.get(path, {}))

        def read() -> Details | GitFail:
            state = read_repo(self._git, path, branch, contacts)
            return state if isinstance(state, GitFail) else reader(self._git, state)

        def show(done: Future[Details | GitFail]) -> None:
            # The user may have closed it while git was busy.
            if isValid(details):
                details.show_details(done.result())

        self._submit(read, show)

    def _fill_text(self, path: Path, details: DetailsWindow, entry: Entry) -> None:
        def show(done: Future[str]) -> None:
            if isValid(details):
                details.show_text(entry, done.result())

        self._submit(partial(entry_text, self._git, path, entry), show)

    # Sync

    def sync(self) -> None:
        """Sync every included repo that is shown."""
        self._sync_repos(tuple(path for path in self._visible() if self._prefs(path).included))

    def _sync_repos(self, chosen: tuple[Path, ...]) -> None:
        """Sync the given repos and report on them."""
        self._report_box.show()
        self._report.setPlainText("" if chosen else "No repo is ticked.")
        if not chosen:
            return
        self._log.info("sync.start", "Sync started", repos=len(chosen))
        self.syncing = True
        time = stamp(datetime.now())
        for path in chosen:
            self._sections[path].show_result("Syncing…", "")
            known = dict(self._contacts.get(path, {}))
            work = partial(sync_and_read, self._git, path, self._prefs(path), known, time)
            self._run(work, partial(self._synced, path, self._ticket(path)))

    def _synced(self, path: Path, ticket: int, result: object) -> None:
        if not isinstance(result, Synced):
            return
        report = result.report
        reason = "" if report.outcome is Outcome.DONE else "; ".join(report.lines)
        level = self._log.info if report.outcome is not Outcome.FAILED else self._log.warn
        level("sync.repo", "A repo's sync ended", outcome=report.outcome.value, reason=reason)
        text = report_text(path.name, report)
        topic = "" if report.outcome is Outcome.DONE else topic_for("; ".join(report.lines))
        self._say(text, topic)
        dropped = len(report.overridden)
        check = f"; check {count(dropped, 'file')} below" if dropped else ""
        self._sections[path].show_result("; ".join(report.lines) + check, text, topic)
        self._show(path, ticket, result.after)

    # Look, logs and closing

    def _apply_look(self) -> None:
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return
        dark = self._is_dark()
        colors = DARK_LOOK if dark else LIGHT_LOOK
        _set_text_size(self._settings.font)
        font = app.font()
        app.setPalette(palette(colors))
        app.setStyleSheet(style_sheet(colors))
        self._top.fit(font, dark)
        self._bottom.fit(font)
        self._columns.fit(font)
        self._report.setFixedHeight(QFontMetrics(font).lineSpacing() * 8 + 12)
        self._report_title.setFont(sized(font, 0, QFont.Weight.DemiBold))
        self._show_tally()
        self._help.fit()
        for path in self._sections:
            self._draw(path)

    def _is_dark(self) -> bool:
        if self._settings.dark is not None:
            return self._settings.dark
        return QApplication.styleHints().colorScheme() is Qt.ColorScheme.Dark

    def _switch_look(self) -> None:
        self._change(replace(self._settings, dark=not self._is_dark()))
        self._apply_look()

    def _change_font(self, step: int) -> None:
        size = clamp_font(self._settings.font + step) if step else DEFAULT_FONT
        self._change(replace(self._settings, font=size))
        self._apply_look()

    def _check_log(self) -> None:
        was_halted = self._banner.isVisible()
        works = self._log.file.clean()
        if works and was_halted:
            self._log.info("log.resumed", "Logging works again")
        self._banner.setText(f"Logs are full. Please troubleshoot. Folder: {self._log.file.folder}")
        self._banner.setVisible(not works)
        self._retry.setVisible(not works)
        self._cleaner.start(3_600_000 if works else 60_000)
        self._show_busy()

    def _open_logs(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._log.file.folder)))

    def _diagnostics(self) -> None:
        about = "\n".join(
            (
                f"Python {platform.python_version()}, PySide {pyside_version}",
                platform.platform(),
                self._git(Path("/"), ["--version"]).out.strip(),
                f"{count(len(self._sections), 'repo')} shown",
            )
        )
        saved = save_diagnostics(self._log.file.folder, about + "\n", datetime.now())
        self._report_box.show()
        problem = isinstance(saved, str)
        self._say(f"{'Not saved' if problem else 'Diagnostics saved'}: {saved}")

    def _save(self) -> None:
        problem = save_settings(self._settings_path, self._settings)
        if problem:
            self._log.warn("settings.save_failed", "Settings weren't saved", reason=problem)
            self._report_box.show()
            self._say(f"Your choices can't be saved: {problem}")

    def reread_all(self) -> None:
        """Update the lights from what is on disk, when nothing else is running."""
        if self._running == 0:
            for path in tuple(self._sections):
                self._read(path)

    def changeEvent(self, event: QEvent) -> None:
        """Re-read the repos when the user comes back from working somewhere else."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.reread_all()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Save the choices, any note still being written, and the window's size."""
        for section in self._sections.values():
            section.finish_note()
        self._saver.stop()
        self._save()
        QSettings().setValue("window", self.saveGeometry())
        super().closeEvent(event)

    def finish(self) -> None:
        """Drop waiting work, but let a running sync end so no push is cut off."""
        self._lookers.shutdown(wait=False, cancel_futures=True)
        self._helpers.shutdown(wait=self.syncing, cancel_futures=not self.syncing)
