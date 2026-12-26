"""The main window: it gathers choices, runs git work on other threads, and shows results."""

from __future__ import annotations

import platform
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from pathlib import Path

from PySide6 import __version__ as pyside_version
from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .applog import Log, save_diagnostics
from .files import save_settings, stamp
from .git import Git
from .model import Contact, Contacts, GitFail, Outcome, RepoState, SyncReport, Winner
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
    with_repo,
    with_tick,
)
from .read import add_remote, fetch_all, read_repo
from .scan import find_repos
from .section import AddRemote, LongText, Section, Text
from .status import count
from .sync import sync_repo
from .theme import DARK_LOOK, LIGHT_LOOK, palette, style_sheet

HELPERS = 6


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
    report = sync_repo(git, before, ticked, prefs.winner, time)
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


class Bridge(QObject):
    """Carries results from helper threads to the window's thread."""

    finished = Signal(object, object)


class Window(QWidget):
    """The whole app window."""

    def __init__(self, git: Git, settings: Settings, settings_path: Path, log: Log) -> None:
        """Build the window; call open_folder to fill it.

        Args:
            git: Runs git commands.
            settings: The remembered choices.
            settings_path: Where to save them.
            log: The app's log.
        """
        super().__init__()
        self.setWindowTitle("Repo Manager")
        self._git, self._log, self._settings_path = git, log, settings_path
        self._settings = settings
        self._helpers = ThreadPoolExecutor(HELPERS, thread_name_prefix="git")
        self._bridge = Bridge()
        self._bridge.finished.connect(self._deliver)
        self._sections: dict[Path, Section] = {}
        self._states: dict[Path, RepoState | GitFail] = {}
        self._contacts: dict[Path, dict[str, Contact]] = {}
        self._asked: dict[Path, int] = {}
        self._shown: dict[Path, int] = {}
        self._generation = 0
        self._running = 0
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
        self._folder = LongText(self._settings.folder or "No folder chosen")
        self._banner = QLabel()
        self._banner.setObjectName("banner")
        self._banner.setWordWrap(True)
        self._banner.setTextFormat(Qt.TextFormat.PlainText)
        self._retry = QPushButton("Retry")
        self._retry.clicked.connect(self._check_log)
        self._list = QVBoxLayout()
        self._list.setSpacing(8)
        self._message = Text(dim=True)
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inside = QWidget()
        column = QVBoxLayout(inside)
        column.addLayout(self._list)
        column.addWidget(self._message)
        column.addStretch(1)
        self._scroll = QScrollArea(widgetResizable=True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidget(inside)
        self._report = QPlainTextEdit(readOnly=True)
        self._report.setAccessibleName("Sync report")
        self._report.setMaximumHeight(170)
        self._report.hide()
        whole = QVBoxLayout(self)
        whole.addLayout(self._top_bar())
        alarm = QHBoxLayout()
        alarm.addWidget(self._banner, 1)
        alarm.addWidget(self._retry)
        whole.addLayout(alarm)
        whole.addWidget(self._scroll, 1)
        whole.addWidget(self._report)
        whole.addLayout(self._bottom_bar())

    def _button(self, words: str, action: Callable[[], object], hint: str = "") -> QPushButton:
        button = QPushButton(words)
        button.setToolTip(hint)
        button.clicked.connect(lambda: action())
        return button

    def _top_bar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        self._choose = self._button("Choose folder…", self._pick_folder)
        self._refresh = self._button(
            "Refresh", self.rescan, "Look for repos and check every remote (F5)"
        )
        self._refresh.setShortcut(QKeySequence("F5"))
        self._look = self._button("", self._switch_look)
        bar.addWidget(self._choose)
        bar.addWidget(self._folder, 1)
        bar.addWidget(self._refresh)
        smaller = self._button("A−", partial(self._change_font, -1), "Smaller text")
        larger = self._button("A+", partial(self._change_font, 1), "Larger text")
        normal = self._button("A", partial(self._change_font, 0), "Normal text size")
        self._short = (smaller, normal, larger)
        for button in (*self._short, self._look):
            bar.addWidget(button)
        bar.addWidget(self._more_menu())
        return bar

    def _more_menu(self) -> QToolButton:
        menu = QMenu(self)
        debug = menu.addAction("Detailed logging")
        debug.setCheckable(True)
        debug.toggled.connect(self._log.set_debug)
        menu.addAction("Open log folder", self._open_logs)
        menu.addAction("Save diagnostics", self._diagnostics)
        more = QToolButton()
        more.setText("Logs")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more.setMenu(menu)
        return more

    def _bottom_bar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        self._sync = self._button("Sync", self.sync, "Pull, merge and push every ticked repo")
        self._sync.setObjectName("sync")
        self._progress = Text(dim=True)
        groups: tuple[tuple[str, str, Callable[[], None], str], ...] = (
            ("Repos", "All", partial(self._include_all, True), "Tick every repo"),
            ("", "None", partial(self._include_all, False), "Untick every repo"),
            ("Remotes", "All", partial(self._tick_all, True), "Tick every remote"),
            ("", "None", partial(self._tick_all, False), "Untick every remote"),
            (
                "Conflicts",
                "All Local",
                partial(self._all_winner, Winner.LOCAL),
                "Always keep local files",
            ),
            (
                "",
                "All Remote",
                partial(self._all_winner, Winner.REMOTE),
                "Always keep remote files",
            ),
        )
        self._bulk: list[QPushButton] = []
        for title, words, action, hint in groups:
            if title:
                bar.addSpacing(12 if self._bulk else 0)
                bar.addWidget(Text(title))
            button = self._button(words, action, hint)
            button.setAccessibleName(hint)
            self._bulk.append(button)
            bar.addWidget(button)
        bar.addStretch(1)
        bar.addWidget(self._progress)
        bar.addWidget(self._sync)
        return bar

    # Running work on helper threads

    def _run(self, work: Callable[[], object], then: Callable[[object], None]) -> None:
        """Run work on a helper thread, then hand its result over on this thread."""
        self._running += 1
        self._submit(work, partial(self._finished, then))
        self._show_busy()

    def _submit(self, work: Callable[[], object], then: Callable[[Future[object]], None]) -> None:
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
            self._show_busy()

    def _show_busy(self) -> None:
        busy, halted = self._running > 0, self._log.file.halted
        for button in (self._sync, self._refresh, self._choose):
            button.setEnabled(not busy and not halted)
        for widget in (*self._sections.values(), *self._bulk):
            widget.setEnabled(not self.syncing and not halted)
        doing = "Syncing" if self.syncing else "Checking"
        self._progress.setText(f"{doing}… {self._running} left" if busy else "")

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
        self._folder.show_text(str(folder))
        self._generation += 1
        self._message.setText("Looking for repos…")
        self._run(partial(find_repos, folder), partial(self._found, folder, self._generation))

    def _found(self, folder: Path, generation: int, result: object) -> None:
        if generation != self._generation or not isinstance(result, tuple):
            return
        repos: tuple[Path, ...] = result
        self._log.info("scan.done", "Scan finished", repos=len(repos))
        for path in tuple(self._sections):
            if path not in repos:
                self._drop(path)
        for place, path in enumerate(repos):
            if path not in self._sections:
                self._add_section(path, folder)
            self._list.insertWidget(place, self._sections[path])
            self._read(path)
            self._refresh_repo(path)
        words = "No git repos here, or in the three levels of folders below it."
        self._message.setText("" if repos else words)

    def _drop(self, path: Path) -> None:
        self._sections.pop(path).deleteLater()
        for known in (self._states, self._contacts, self._asked, self._shown):
            known.pop(path, None)

    def _add_section(self, path: Path, folder: Path) -> None:
        inside = path != folder
        place = str(path.relative_to(folder)) if inside else str(path)
        section = Section(path.name, "" if place == path.name else place)
        section.included.connect(lambda on: self._edit(path, lambda p: replace(p, included=on)))
        section.winner.connect(lambda side: self._edit(path, lambda p: replace(p, winner=side)))
        section.ticked.connect(lambda n, on: self._edit(path, lambda p: with_tick(p, n, on)))
        section.priority.connect(lambda n, at: self._edit(path, lambda p: with_priority(p, n, at)))
        section.branch.connect(partial(self._pick_branch, path))
        section.add_clicked.connect(partial(self._ask_remote, path))
        self._sections[path] = section
        section.show_repo(None, self._prefs(path))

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
        old = self._contacts.get(path, {})
        for name, contact in result.contacts.items():
            if not contact.ok and old.get(name) != contact:
                reason = contact.message
                self._log.warn("remote.unreachable", "A remote didn't answer", reason=reason)
        self._contacts[path] = {**old, **result.contacts}
        if ticket < self._shown.get(path, 0):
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

    def _draw(self, path: Path) -> None:
        self._sections[path].show_repo(self._states.get(path), self._prefs(path))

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
        for path in self._sections:
            self._edit(path, change)

    def _include_all(self, on: bool) -> None:
        self._edit_all(lambda prefs: replace(prefs, included=on))

    def _tick_all(self, on: bool) -> None:
        self._edit_all(lambda prefs: with_all_ticks(prefs, on))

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
        dialog = AddRemote(path.name, tuple(remote.name for remote in state.remotes), self)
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
            self._sections[path].show_result(f"Not added: {result.message}", result.message)
            return
        self._log.info("remote.added", "A remote was added")
        prefs = with_new_remote(self._prefs(path), name)
        self._change(with_repo(self._settings, str(path), prefs))
        self._read(path)
        self._refresh_repo(path)

    # Sync

    def sync(self) -> None:
        """Sync every included repo."""
        chosen = tuple(path for path in self._sections if self._prefs(path).included)
        self._report.setVisible(True)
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
        self._report.appendPlainText(text)
        dropped = len(report.overridden)
        check = f"; check {count(dropped, 'file')} below" if dropped else ""
        self._sections[path].show_result("; ".join(report.lines) + check, text)
        self._show(path, ticket, result.after)

    # Look, logs and closing

    def _apply_look(self) -> None:
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return
        dark = self._is_dark()
        colors = DARK_LOOK if dark else LIGHT_LOOK
        font = app.font()
        font.setPointSize(self._settings.font)
        app.setFont(font)
        app.setPalette(palette(colors))
        app.setStyleSheet(style_sheet(colors))
        self._look.setText("Light" if dark else "Dark")
        self._look.setToolTip(f"Switch to the {'light' if dark else 'dark'} look")
        # Qt gives every button room for a long word; these hold one or two letters.
        for button in self._short:
            button.setFixedWidth(button.fontMetrics().horizontalAdvance("A+") + 22)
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
        self._report.show()
        problem = isinstance(saved, str)
        self._report.appendPlainText(f"{'Not saved' if problem else 'Diagnostics saved'}: {saved}")

    def _save(self) -> None:
        problem = save_settings(self._settings_path, self._settings)
        if problem:
            self._log.warn("settings.save_failed", "Settings weren't saved", reason=problem)
            self._report.show()
            self._report.appendPlainText(f"Your choices can't be saved: {problem}")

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
        """Save the choices and the window's size."""
        self._saver.stop()
        self._save()
        QSettings().setValue("window", self.saveGeometry())
        super().closeEvent(event)

    def finish(self) -> None:
        """Drop waiting work, but let a running sync end so no push is cut off."""
        self._helpers.shutdown(wait=self.syncing, cancel_futures=not self.syncing)
