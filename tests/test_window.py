"""The window, driven like a user would, against real repos."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QFontInfo, QPixmap
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QPushButton
from pytestqt.qtbot import QtBot

from repo_manager.__main__ import git_problem
from repo_manager.applog import Limits, Log, LogFile
from repo_manager.commit import Saving
from repo_manager.controls import LinkText
from repo_manager.details import read_details
from repo_manager.details_window import DetailsWindow
from repo_manager.files import load_settings
from repo_manager.git import run_git
from repo_manager.help import HelpPage, _stage
from repo_manager.helptext import parse_help
from repo_manager.icons import host_icon
from repo_manager.listing import Column, Order
from repo_manager.model import Light, RepoState, Winner
from repo_manager.prefs import Settings
from repo_manager.section import RemoteDialog
from repo_manager.server import Access, Host, Server
from repo_manager.theme import app_icon, load_font
from repo_manager.window import Window, tally

from .helpers import bare, g, new_repo, remote_edit, save, with_remotes


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> Iterator[Window]:
    log = Log(LogFile(tmp_path / "log", Limits()))

    def find_server(url: str) -> Server:
        return Server(Host.GITEA, Access.LOGIN if "lab" in url else Access.OPEN)

    made = Window(run_git, Settings(), tmp_path / "cfg/settings.json", log, find_server)
    qtbot.addWidget(made)
    made.show()
    yield made
    made.finish()


def idle(qtbot: QtBot, window: Window) -> None:
    qtbot.waitUntil(lambda: window._running == 0, timeout=20000)
    qtbot.wait(50)


def opened(qtbot: QtBot, window: Window, folder: Path) -> None:
    window.open_folder(folder)
    idle(qtbot, window)


def click(qtbot: QtBot, window: Window, words: str, nth: int = 0) -> None:
    found = [b for b in window.findChildren(QPushButton) if b.text() == words]
    qtbot.mouseClick(found[nth], Qt.MouseButton.LeftButton)  # type: ignore[no-untyped-call]  # pytest-qt


def words_in(window: Window, path: Path) -> set[str]:
    return {x.text() for x in window._sections[path].findChildren(QLabel) if x.isVisible()}


def test_shows_repos_and_syncs(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    home = tmp_path / "home"
    one = with_remotes(home / "one", ("origin", "backup"), {"f": "0\n"})
    save(one, "mine", {"f": "1\n"})
    remote_edit(home / "one", "origin", {"g": "g\n"})
    two = new_repo(home / "two")
    (two / "x").write_text("new")
    opened(qtbot, window, home)
    assert {one, two} <= set(window._sections)
    assert "1 to push, 1 to pull" in words_in(window, one)
    assert "1 unsaved or untracked file" in words_in(window, two)
    assert window._prefs(one).ticked == {"origin"}
    click(qtbot, window, "All", 1)
    assert window._prefs(one).ticked == {"origin", "backup"}
    qtbot.mouseClick(window._sync, Qt.MouseButton.LeftButton)  # type: ignore[no-untyped-call]  # pytest-qt
    assert not window._sync.isEnabled()
    idle(qtbot, window)
    assert "Up to date" in words_in(window, one)
    assert g(home / "one/backup.git", "rev-parse", "main") == g(one, "rev-parse", "main")
    assert (two / "x").exists() and "Skipped" in window._report.toPlainText()


def test_choices_are_remembered(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    repo = with_remotes(tmp_path / "home", ("origin", "lab"), {"f": "0\n"})
    g(repo, "branch", "dev")
    opened(qtbot, window, repo)
    section = window._sections[repo]
    section._remote.click()
    section.findChildren(QCheckBox)[0].click()
    combo = section.findChildren(QComboBox)[0]
    combo.setCurrentIndex(combo.findData("dev"))
    combo.activated.emit(combo.currentIndex())
    qtbot.wait(300)
    section.priority.emit("lab", 0)
    qtbot.wait(500)
    prefs = load_settings(tmp_path / "cfg/settings.json", datetime.now()).repos[str(repo)]
    assert (prefs.included, prefs.winner, prefs.branch) == (False, Winner.REMOTE, "dev")
    assert prefs.order == ("lab", "origin")
    click(qtbot, window, "All Local")
    assert window._prefs(repo).winner is Winner.LOCAL
    click(qtbot, window, "None", 0)
    qtbot.mouseClick(window._sync, Qt.MouseButton.LeftButton)  # type: ignore[no-untyped-call]  # pytest-qt
    assert window._report.toPlainText() == "No repo is ticked."


def test_add_remote(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    repo = with_remotes(tmp_path / "home", ("origin",), {"f": "0\n"})
    opened(qtbot, window, repo)
    dialog = RemoteDialog("work", ("origin",), window)
    dialog.name.setText("origin")
    dialog.url.setText("x")
    assert not dialog._add.isEnabled()
    window.add_remote(repo, "lab", str(bare(tmp_path / "lab.git")))
    idle(qtbot, window)
    assert g(repo, "remote").split() == ["lab", "origin"]
    assert window._prefs(repo).ticked == {"origin", "lab"}
    assert "Doesn't have this branch" in words_in(window, repo)


def test_quick_read_sees_edits_and_ignores_no_change(
    qtbot: QtBot, window: Window, tmp_path: Path
) -> None:
    repo = with_remotes(tmp_path / "home", ("origin",), {"f": "0\n"})
    opened(qtbot, window, repo)
    row = window._sections[repo].findChildren(QCheckBox)[1]
    window.reread_all()
    assert window._sync.isEnabled()
    qtbot.wait(400)
    assert window._sections[repo].findChildren(QCheckBox)[1] is row
    (repo / "f").write_text("edit")
    window.reread_all()
    qtbot.waitUntil(lambda: "1 unsaved or untracked file" in words_in(window, repo))
    state = window._states[repo]
    assert isinstance(state, RepoState) and state.remotes[0].contact is not None


def test_font_and_look(qtbot: QtBot, window: Window) -> None:
    click(qtbot, window, "A+")
    assert QApplication.font().pointSize() == window._settings.font == 11
    click(qtbot, window, "A")
    assert window._settings.font == 10
    before = window._is_dark()
    window._look.click()
    assert window._is_dark() is not before


def test_full_logs_stop_the_app(window: Window, tmp_path: Path) -> None:
    window._log.file.folder = tmp_path / "blocked"
    (tmp_path / "blocked").write_text("")
    window._check_log()
    assert window._banner.isVisible() and not window._sync.isEnabled()
    (tmp_path / "blocked").unlink()
    window._check_log()
    assert not window._banner.isVisible() and window._sync.isEnabled()


def test_git_version() -> None:
    assert git_problem("git version 2.52.0") == ""
    assert git_problem("git version 2.30.1") and git_problem("")


def test_tally_counts_worst_first() -> None:
    lights = (Light.GREEN, Light.RED, Light.GREEN)
    assert [(light, n) for light, _, n in tally(lights)] == [(Light.RED, 1), (Light.GREEN, 2)]


def test_choices_are_locked_during_a_sync(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    repo = with_remotes(tmp_path / "home", ("origin", "lab"), {"f": "0\n"})
    opened(qtbot, window, repo)
    ticks = window._sections[repo].findChildren(QCheckBox)
    window.sync()
    assert not any(tick.isEnabled() for tick in ticks)
    idle(qtbot, window)
    assert all(tick.isEnabled() for tick in window._sections[repo].findChildren(QCheckBox))


def test_bundled_font_and_icon_load(qtbot: QtBot) -> None:
    assert QFontInfo(load_font()).family() == "Figtree"
    assert not app_icon().isNull()


def test_edit_remote(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    repo = with_remotes(tmp_path / "home", ("origin", "lab"), {"f": "0\n"})
    opened(qtbot, window, repo)
    window._sections[repo].priority.emit("lab", 0)
    window._sections[repo].ticked.emit("lab", True)
    state = window._states[repo]
    assert isinstance(state, RepoState)
    old = next(r for r in state.remotes if r.name == "lab")
    dialog = RemoteDialog("work", ("origin", "lab"), window, old)
    assert dialog.answer() == ("lab", old.address) and dialog._add.isEnabled()
    dialog.name.setText("origin")
    assert not dialog._add.isEnabled()
    dialog.name.setText("nas")
    dialog.url.setText(str(bare(tmp_path / "nas.git")))
    assert dialog._add.isEnabled()
    window.edit_remote(repo, "lab", *dialog.answer())
    window._read(repo)  # A read that overlaps the edit must not lose the choices.
    idle(qtbot, window)
    qtbot.wait(300)
    prefs = window._prefs(repo)
    assert (prefs.order, prefs.ticked) == (("nas", "origin"), frozenset({"nas", "origin"}))
    assert g(repo, "remote", "get-url", "nas") == str(tmp_path / "nas.git")
    assert {"nas", "Doesn't have this branch"} <= words_in(window, repo)
    window.edit_remote(repo, "nas", "nas", str(tmp_path / "missing.git"))
    idle(qtbot, window)
    assert "Can't reach it" in words_in(window, repo)


def test_edit_button_opens_the_right_remote(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    repo = with_remotes(tmp_path / "home", ("origin", "lab"), {"f": "0\n"})
    opened(qtbot, window, repo)
    asked: list[str] = []
    window._sections[repo].edit_clicked.disconnect()
    window._sections[repo].edit_clicked.connect(asked.append)
    click(qtbot, window, "Edit", 1)
    assert asked == ["lab"]


def test_collapse(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    home = tmp_path / "home"
    one, two = (with_remotes(home / name, ("origin",), {"f": "0\n"}) for name in ("a", "b"))
    opened(qtbot, window, home)
    tall = window._sections[one].height()
    qtbot.mouseClick(window._sections[one]._title, Qt.MouseButton.LeftButton)  # type: ignore[no-untyped-call]  # pytest-qt
    qtbot.wait(50)
    assert window._sections[one].height() < tall / 2
    address = str(home / "a/origin.git")
    assert words_in(window, one) - {"", "a/work", "Add note"} == {"work", "origin", "Up to date"}
    assert str(home / "b/origin.git") in words_in(window, two)
    window.reread_all()
    (one / "f").write_text("edit")
    window.reread_all()
    qtbot.waitUntil(lambda: "1 unsaved or untracked file" in words_in(window, one))
    assert address not in words_in(window, one)
    click(qtbot, window, "Collapse all")
    qtbot.wait(400)
    saved = load_settings(tmp_path / "cfg/settings.json", datetime.now())
    assert all(saved.repos[str(path)].collapsed for path in (one, two))
    click(qtbot, window, "Expand all")
    qtbot.wait(50)
    assert address in words_in(window, one) and window._sections[one].height() == tall


def test_check_overtaken_by_a_quick_read_still_shows(
    qtbot: QtBot, window: Window, tmp_path: Path
) -> None:
    repo = with_remotes(tmp_path / "home", ("origin",), {"f": "0\n"})
    window.open_folder(repo)
    qtbot.waitUntil(lambda: repo in window._sections, timeout=5000)
    window._shown[repo] = window._ticket(repo)  # As if a later quick read was drawn first.
    idle(qtbot, window)
    qtbot.waitUntil(lambda: "Synced" in words_in(window, repo), timeout=5000)


def test_sync_one_repo(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    home = tmp_path / "home"
    one, two = (with_remotes(home / name, ("origin",), {"f": "0\n"}) for name in ("a", "b"))
    mine = save(one, "mine", {"f": "1\n"})
    save(two, "mine", {"f": "1\n"})
    before = g(home / "b/origin.git", "rev-parse", "main")
    window.open_folder(home)
    qtbot.waitUntil(lambda: one in window._sections, timeout=5000)
    assert not window._sections[one]._sync.isEnabled()
    idle(qtbot, window)
    # Its own button works on a repo that is unticked and collapsed.
    window._include_all(False)
    window._fold_all(True)
    qtbot.wait(50)
    button = window._sections[one]._sync
    assert button.isVisible() and button.isEnabled()
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)  # type: ignore[no-untyped-call]  # pytest-qt
    assert not window._sections[two]._sync.isEnabled()
    idle(qtbot, window)
    assert g(home / "a/origin.git", "rev-parse", "main") == mine
    assert g(home / "b/origin.git", "rev-parse", "main") == before
    assert "Pushed to origin" in window._report.toPlainText()
    assert not window._prefs(one).included


def test_one_icon_per_remote(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    repo = with_remotes(tmp_path / "home", ("origin", "lab", "two"), {"f": "0\n"})
    window.open_folder(repo)
    qtbot.waitUntil(lambda: repo in window._sections, timeout=5000)
    section = window._sections[repo]
    idle(qtbot, window)

    def shown() -> list[str]:
        return [mark.accessibleName() for mark in section._marks if mark.isVisible()]

    wanted = [
        "lab: Gitea, private (not in Sync)",
        "origin: Gitea, public",
        "two: Gitea, public (not in Sync)",
    ]
    qtbot.waitUntil(lambda: shown() == wanted, timeout=5000)
    window._fold_all(True)
    qtbot.wait(50)
    assert shown() == wanted
    section.priority.emit("two", 0)
    section.ticked.emit("two", True)
    qtbot.wait(50)
    # The order is by name, whatever the priorities are.
    assert shown() == [*wanted[:2], "two: Gitea, public"]


def test_own_server_picture_is_used(qtbot: QtBot, tmp_path: Path) -> None:
    drawn = host_icon(Host.GITHUB, 16, QApplication.palette(), tmp_path)
    red = QPixmap(64, 64)
    red.fill(QColor("#ff0000"))
    red.save(str(tmp_path / "github.png"))
    own = host_icon(Host.GITHUB, 16, QApplication.palette(), tmp_path)
    assert own.width() == drawn.width()
    assert own.toImage().pixelColor(8, 8) == QColor("#ff0000")
    assert drawn.toImage().pixelColor(8, 1) != QColor("#ff0000")


def test_names_line_up_whatever_the_number_of_remotes(
    qtbot: QtBot, window: Window, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    many = with_remotes(home / "many", ("origin", "lab", "two"), {"f": "0\n"})
    one = with_remotes(home / "one", ("origin",), {"f": "0\n"})
    none = with_remotes(home / "zero", (), {"f": "0\n"})
    opened(qtbot, window, home)

    def left_edges() -> set[int]:
        return {window._sections[path]._title.x() for path in (many, one, none)}

    qtbot.waitUntil(lambda: len(left_edges()) == 1, timeout=5000)
    marks, title = window._sections[many]._marks, window._sections[many]._title
    assert len(marks) == 3 and max(mark.geometry().right() for mark in marks) < title.x()
    wide = title.x()
    window._fold_all(True)
    qtbot.wait(100)
    assert left_edges() == {wide}
    g(many, "remote", "remove", "two")
    window.reread_all()
    qtbot.waitUntil(lambda: len(left_edges()) == 1 and max(left_edges()) < wide, timeout=5000)


def test_names_line_up_with_one_remote_each(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    home = tmp_path / "home"
    one = with_remotes(home / "one", ("origin",), {"f": "0\n"})
    none = with_remotes(home / "zero", (), {"f": "0\n"})
    opened(qtbot, window, home)
    edges = [window._sections[path]._title.x() for path in (one, none)]
    window._fold_all(True)
    qtbot.wait(100)
    assert edges == [window._sections[path]._title.x() for path in (one, none)]
    assert len(set(edges)) == 1


def test_collapsed_repo_shows_who_wins_conflicts(
    qtbot: QtBot, window: Window, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    one, two = (with_remotes(home / name, ("origin",), {"f": "0\n"}) for name in ("a", "b"))
    (two / "new").write_text("x")
    opened(qtbot, window, home)
    first, second = window._sections[one], window._sections[two]
    assert not first._winner_mark.isVisible()
    window._fold_all(True)
    first.winner.emit(Winner.REMOTE)
    qtbot.wait(100)
    assert first._winner_mark.accessibleName() == "On conflict keep remote files"
    assert second._winner_mark.accessibleName() == "On conflict keep local files"
    assert first._winner_mark.isVisible()
    assert first._brief.text() != second._brief.text()
    assert first._winner_mark.x() == second._winner_mark.x() < first._brief.x()


def test_statuses_stay_lined_up_through_a_sync(
    qtbot: QtBot, window: Window, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    repos = [with_remotes(home / name, ("origin",), {"f": "0\n"}) for name in "abcd"]
    save(repos[1], "mine", {"f": "1\n"})
    opened(qtbot, window, home)
    window._fold_all(True)
    qtbot.wait(100)

    def edges() -> set[int]:
        # From the right, because opening the report can make a scroll bar appear.
        rows = [window._sections[path] for path in repos]
        return {row.width() - row._winner_mark.x() for row in rows}

    usual = edges()
    assert len(usual) == 1
    window.sync()
    idle(qtbot, window)
    qtbot.wait(100)
    assert edges() == usual
    # An unusually long status widens every row, and they all go back when it is gone.
    window._sections[repos[2]]._brief.setText("An unusually long status that needs much more room")
    window._line_up()
    qtbot.wait(100)
    assert len(edges()) == 1 and edges() != usual
    window._sections[repos[2]]._brief.setText("Up to date")
    window._line_up()
    qtbot.wait(100)
    assert edges() == usual


def test_remote_names_line_up_in_the_title_line(
    qtbot: QtBot, window: Window, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    long = "a-remote-with-a-really-long-name"
    names = {"a": ("origin", "lab"), "b": ("origin", "github", "nas"), "c": ("x",), "d": (long,)}
    repos = {key: with_remotes(home / key, value, {"f": "0\n"}) for key, value in names.items()}
    opened(qtbot, window, home)
    window._fold_all(True)
    qtbot.wait(100)

    def places(key: str) -> list[tuple[int, int]]:
        section = window._sections[repos[key]]
        parts = zip(section._marks, section._names, strict=True)
        return [(mark.x(), mark.x() + name.x()) for mark, name in parts]

    shown = [name.text() for name in window._sections[repos["b"]]._names]
    assert shown == ["github", "nas", "origin"]
    assert places("a") == places("b")[:2] and places("c") == places("d") == places("b")[:1]
    assert len({window._sections[path]._title.x() for path in repos.values()}) == 1
    assert window._sections[repos["d"]]._names[0].text().endswith("…")
    # Names follow the text size, and stay lined up in a window too narrow for everything.
    for _ in range(4):
        window._change_font(1)
    window.resize(window.minimumSizeHint())
    qtbot.wait(100)
    assert places("a") == places("b")[:2]
    assert len({window._sections[path]._title.x() for path in repos.values()}) == 1


def test_tour_explains_every_part_and_nothing_else(qtbot: QtBot, tmp_path: Path) -> None:
    stage, parts = _stage(tmp_path)
    qtbot.addWidget(stage)
    text = (Path(__file__).parent.parent / "repo_manager/help/tour.md").read_text(encoding="utf-8")
    assert {topic.key for topic in parse_help(text)} == set(parts)


def test_tour_follows_the_mouse_and_the_keys(qtbot: QtBot, tmp_path: Path) -> None:
    page = HelpPage(tmp_path)
    qtbot.addWidget(page)
    page.resize(900, 700)
    page.show()
    picture = page.tour.picture
    for key, spot in picture._spots.items():
        at = picture.spot_at(QPointF(spot.center()) * picture._scale())
        assert at == key, f"{key} is hidden behind {at}"
        picture.point_to(key)
        assert page.tour._name.text() == page.tour._words[key].title
    first, second = tuple(picture._spots)[:2]
    picture.point_to(first)
    qtbot.keyClick(picture, Qt.Key.Key_Right)  # type: ignore[no-untyped-call]  # pytest-qt
    assert picture.key == second
    qtbot.keyClick(picture, Qt.Key.Key_Left)  # type: ignore[no-untyped-call]  # pytest-qt
    assert picture.key == first


def test_contents_and_page_move_together(qtbot: QtBot, tmp_path: Path) -> None:
    page = HelpPage(tmp_path)
    qtbot.addWidget(page)
    page.resize(700, 500)
    page.show()
    assert [t.title for t in page.topics if t.level == 1] == [
        "How to use this app",
        "Common problems this app can't fix",
        "Git 101",
    ]
    for key in ("unrelated", "flow", "tour"):
        page.go_to(key)
        qtbot.wait(120)
        assert abs(page._headings[key][0].y() - page.reader.verticalScrollBar().value()) <= 2
        assert page.contents.currentItem() is page._entries[key]
    page.reader.verticalScrollBar().setValue(page._headings["routine"][0].y() + 5)
    assert page.contents.currentItem() is page._entries["routine"]
    assert page.reader.horizontalScrollBar().maximum() == 0
    assert page.contents.x() > page.reader.x()


def test_copy_gives_the_exact_commands(qtbot: QtBot, tmp_path: Path) -> None:
    page = HelpPage(tmp_path)
    qtbot.addWidget(page)
    code = next(code for code in page._codes if "--allow-unrelated" in code._text)
    code.copy.click()
    copied = QApplication.clipboard().text()
    assert copied == "git pull --no-rebase --allow-unrelated-histories origin main"


def test_problems_link_to_their_help(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    home = tmp_path / "home"
    repo = with_remotes(home / "mine", (), {"f": "mine\n"})
    with_remotes(tmp_path / "theirs", ("origin",), {"r": "theirs\n"})
    g(repo, "remote", "add", "origin", str(tmp_path / "theirs/origin.git"))
    opened(qtbot, window, home)
    window.sync()
    idle(qtbot, window)
    assert "How to fix this" in window._report.toPlainText()
    assert 'href="#unrelated"' in window._report.toHtml()
    fix = window._sections[repo]._fix
    assert fix.isVisible()
    qtbot.mouseClick(fix, Qt.MouseButton.LeftButton)  # type: ignore[no-untyped-call]  # pytest-qt
    help_page = window._help
    assert help_page.isVisible() and not window._sections[repo].isVisible()
    assert help_page.contents.currentItem() is help_page._entries["unrelated"]
    window._top.tabs.setCurrentIndex(0)
    assert window._sections[repo].isVisible()
    window._report_link(QUrl("#lights"))
    assert help_page.contents.currentItem() is help_page._entries["lights"]
    # Pushing once fixes nothing here, so the link stays; a good sync clears it.
    g(repo, "push", "-q", "--force", "origin", "main")
    window.sync()
    idle(qtbot, window)
    window._show_page(0)
    assert not fix.isVisible()


def test_unreachable_remote_and_broken_repo_link_to_help(
    qtbot: QtBot, window: Window, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    repo = with_remotes(home, (), {"f": "0\n"})
    g(repo, "remote", "add", "gone", str(tmp_path / "missing.git"))
    opened(qtbot, window, home)
    asked: list[str] = []
    window._sections[repo].help_clicked.connect(asked.append)
    links = [x for x in window._sections[repo].findChildren(LinkText) if x.isVisible()]
    assert [link.text() for link in links] == ["Can't reach it"]
    links[0].clicked.emit()
    assert asked == ["not-found"]


def three(folder: Path) -> tuple[Path, Path, Path]:
    """Make a repo that is synced, one with work to push, and one with an unsaved file."""
    made = [with_remotes(folder / name, ("origin",), {"f": "0\n"}) for name in "abc"]
    save(made[1], "mine", {"f": "1\n"})
    (made[2] / "new").write_text("x")
    return made[0], made[1], made[2]


def on_screen(window: Window) -> list[Path]:
    """Return the repos that can be seen, from top to bottom."""
    shown = [(s.y(), path) for path, s in window._sections.items() if s.isVisible()]
    return [path for _, path in sorted(shown)]


def test_sort_by_clicking_titles(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    one, two, three_ = three(tmp_path / "home")
    opened(qtbot, window, tmp_path / "home")
    titles = window._columns._titles

    def after_click(column: Column) -> list[Path]:
        qtbot.mouseClick(titles[column], Qt.MouseButton.LeftButton)  # type: ignore[no-untyped-call]  # pytest-qt
        qtbot.wait(50)
        return on_screen(window)

    assert on_screen(window) == [one, two, three_]
    assert after_click(Column.STATUS) == [three_, two, one]
    assert after_click(Column.STATUS) == [one, two, three_]
    qtbot.wait(400)
    saved = load_settings(tmp_path / "cfg/settings.json", datetime.now())
    assert saved.order == Order(Column.STATUS, True)
    # A choice made on a row must not pull it out from under the mouse.
    after_click(Column.CONFLICTS)
    window._sections[one].winner.emit(Winner.REMOTE)
    qtbot.wait(50)
    assert on_screen(window) == [one, two, three_]


def test_titles_sit_on_their_columns(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    one, *_ = three(tmp_path / "home")
    opened(qtbot, window, tmp_path / "home")
    # Tall enough that no scroll bar comes or goes, which would change the width.
    window.resize(1100, 1000)
    qtbot.wait(50)
    titles, section = window._columns._titles, window._sections[one]
    opened_places = {column: title.x() for column, title in titles.items()}
    window._fold_all(True)
    qtbot.wait(100)
    assert {column: title.x() for column, title in titles.items()} == opened_places
    for step in (0, 3):
        window._change_font(step)
        qtbot.wait(100)
        assert titles[Column.NAME].x() == section._title.x()
        assert titles[Column.STATUS].x() == section._brief.x()
        assert titles[Column.REMOTES].x() == section._marks[0].x()
        ends = titles[Column.CONFLICTS].geometry().right(), section._winner_mark.geometry().right()
        assert abs(ends[0] - ends[1]) <= 1
    window.resize(window.minimumSizeHint())
    window._fold_all(False)
    qtbot.wait(100)
    window._scroll.horizontalScrollBar().setValue(30)
    moved = window._scroll.horizontalScrollBar().value()
    assert titles[Column.NAME].x() == section._title.x() - moved


def test_filter_shows_less_and_limits_the_big_buttons(
    qtbot: QtBot, window: Window, tmp_path: Path
) -> None:
    one, two, three_ = three(tmp_path / "home")
    save(one, "mine", {"f": "2\n"})
    opened(qtbot, window, tmp_path / "home")
    before = g(tmp_path / "home/a/origin.git", "rev-parse", "main")
    window._start_filter()
    assert window._top.filter.hasFocus()
    window._top.filter.setText("b/ NOT synced")
    qtbot.wait(50)
    assert on_screen(window) == [two]
    assert window._sync.text() == "Sync shown"
    assert window._progress.text() == "1 of 3"
    click(qtbot, window, "All Remote")
    qtbot.mouseClick(window._sync, Qt.MouseButton.LeftButton)  # type: ignore[no-untyped-call]  # pytest-qt
    # It stays in sight while it syncs, although it stops matching part of the way through.
    assert on_screen(window) == [two]
    idle(qtbot, window)
    assert g(tmp_path / "home/a/origin.git", "rev-parse", "main") == before
    assert g(tmp_path / "home/b/origin.git", "rev-parse", "main") == g(two, "rev-parse", "main")
    assert [window._prefs(p).winner for p in (one, two)] == [Winner.LOCAL, Winner.REMOTE]
    assert on_screen(window) == [] and "No repo matches" in window._message.text()
    qtbot.keyClick(window._top.filter, Qt.Key.Key_Escape)  # type: ignore[no-untyped-call]  # pytest-qt
    qtbot.wait(50)
    assert on_screen(window) == [one, two, three_]
    assert window._sync.text() == "Sync" and window._progress.text() == ""
    window._top.filter.setText("gitea public")
    qtbot.waitUntil(lambda: on_screen(window) == [one, two, three_], timeout=5000)


def test_another_folder_while_sorted_and_filtered(
    qtbot: QtBot, window: Window, tmp_path: Path
) -> None:
    three(tmp_path / "home")
    opened(qtbot, window, tmp_path / "home")
    other = with_remotes(tmp_path / "else/z", ("origin",), {"f": "0\n"})
    window.open_folder(tmp_path / "else")
    window._top.filter.setText("z")
    window._sort(Column.STATUS)
    idle(qtbot, window)
    assert on_screen(window) == [other]


def test_commit_ticks(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    repo = with_remotes(tmp_path / "home", ("origin",), {"f": "0\n"})
    (repo / "f").write_text("1\n")
    (repo / "n1").write_text("1\n")
    (repo / "n2").write_text("1\n")
    opened(qtbot, window, tmp_path / "home")
    modified, new = window._sections[repo]._saves.values()
    assert (modified.text(), new.text()) == ("Modified (1)", "New (2)")
    assert modified.isChecked() and new.isChecked()
    qtbot.mouseClick(new, Qt.MouseButton.LeftButton)  # type: ignore[no-untyped-call]  # pytest-qt
    qtbot.wait(50)
    assert window._prefs(repo).saving == Saving(True, False)
    window.sync()
    idle(qtbot, window)
    assert "Skipped: 3 unsaved or untracked files" in window._report.toPlainText()
    window._bottom.saving.emit(True)
    window.sync()
    idle(qtbot, window)
    assert "Committed 1 modified and 2 new files" in window._report.toPlainText()
    assert "Up to date" in words_in(window, repo)
    assert (modified.text(), new.text()) == ("Modified", "New")
    click(qtbot, window, "None", 2)
    qtbot.wait(50)
    assert window._prefs(repo).saving == Saving(False, False)
    window._fold_all(True)
    qtbot.wait(50)
    assert not modified.isVisible()


def test_note_moves_between_the_title_line_and_its_own(
    qtbot: QtBot, window: Window, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    one, two = (with_remotes(home / name, ("origin",), {"f": "0\n"}) for name in ("a", "b"))
    window.resize(1200, 700)
    opened(qtbot, window, home)
    window._fold_all(True)
    qtbot.wait(100)
    first, second = window._sections[one], window._sections[two]
    assert first._space.note.text() == "Add note" and not first._note_line.isVisible()
    low = first.height()
    qtbot.mouseClick(first._space.note, Qt.MouseButton.LeftButton)  # type: ignore[no-untyped-call]  # pytest-qt
    editor = first._note_line.editor
    qtbot.keyClicks(editor, "Ship it")  # type: ignore[no-untyped-call]  # pytest-qt
    window.reread_all()  # Reading the repo again must not disturb the typing.
    qtbot.wait(200)
    assert editor.isVisible() and editor.toPlainText() == "Ship it"
    qtbot.keyClick(editor, Qt.Key.Key_Return)  # type: ignore[no-untyped-call]  # pytest-qt
    qtbot.wait(100)
    assert window._prefs(one).note == "Ship it"
    assert first._space.note.isVisible() and first._space.note.text() == "Ship it"
    assert not first._note_line.isVisible() and first.height() == low
    second.note.emit("Later")
    qtbot.wait(100)
    assert first._space.note.x() + first._space.x() == second._space.note.x() + second._space.x()
    window._edit(one, lambda p: replace(p, note="A much longer note " * 12))
    qtbot.wait(100)
    assert not first._space.note.isVisible() and first._note_line.note.isVisible()
    assert first.height() > low
    window._edit(one, lambda p: replace(p, note="one\ntwo"))
    qtbot.wait(100)
    assert first._note_line.note.isVisible()
    window._top.filter.setText("two")
    qtbot.wait(50)
    assert on_screen(window) == [one]


def test_note_keys(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    repo = with_remotes(tmp_path / "home", ("origin",), {"f": "0\n"})
    opened(qtbot, window, repo)
    section = window._sections[repo]
    editor = section._note_line.editor
    section.note.emit("old")
    qtbot.wait(50)
    section.edit_note()
    qtbot.keyClicks(editor, " and new")  # type: ignore[no-untyped-call]  # pytest-qt
    qtbot.keyClick(editor, Qt.Key.Key_Escape)  # type: ignore[no-untyped-call]  # pytest-qt
    qtbot.wait(50)
    assert window._prefs(repo).note == "old" and not editor.isVisible()
    section.edit_note()
    qtbot.keyClick(editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)  # type: ignore[no-untyped-call]  # pytest-qt
    qtbot.keyClicks(editor, "line two")  # type: ignore[no-untyped-call]  # pytest-qt
    window._top.filter.setFocus()
    qtbot.wait(50)
    assert window._prefs(repo).note == "old\nline two"
    section.edit_note()
    editor.setPlainText("  ")
    window.close()
    saved = load_settings(tmp_path / "cfg/settings.json", datetime.now())
    assert saved.repos[str(repo)].note == ""


def test_status_and_log_windows(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    repo = with_remotes(tmp_path / "home", ("origin",), {"f": "0\n", "g": "0\n"})
    (repo / "f").write_text("1\n")
    (repo / "g").write_text("2\n")
    opened(qtbot, window, repo)
    section = window._sections[repo]
    buttons = (section._sync, section._status_button, section._log_button)
    places = [button.mapTo(section, QPoint(0, 0)).x() for button in buttons]
    assert places == sorted(places)
    details = window.show_details(repo, "Status", read_details)
    qtbot.waitUntil(lambda: "+1" in details.text.toPlainText(), timeout=5000)
    assert details.windowTitle() == "Status of work"
    items = [item for n in range(9) if (item := details.list.topLevelItem(n)) is not None]
    assert [item.text(0).strip() for item in items] == ["Modified (2)", "f", "g"]
    details.list.setCurrentItem(items[2])
    qtbot.waitUntil(lambda: "+2" in details.text.toPlainText(), timeout=5000)
    # Refresh keeps the line that was picked, and shows its new contents.
    (repo / "g").write_text("3\n")
    details.again.click()
    qtbot.waitUntil(lambda: "+3" in details.text.toPlainText(), timeout=5000)
    g(repo, "restore", ".")
    details.again.click()
    qtbot.waitUntil(lambda: "Everything is committed" in details.text.toPlainText(), timeout=5000)
    # Closing it while git is busy must not cause trouble.
    details.again.click()
    details.close()
    qtbot.mouseClick(section._log_button, Qt.MouseButton.LeftButton)  # type: ignore[no-untyped-call]  # pytest-qt
    opened_log = window.findChildren(DetailsWindow)[-1]
    qtbot.waitUntil(lambda: "+0" in opened_log.text.toPlainText(), timeout=5000)
    assert opened_log.windowTitle() == "Log of work"
    opened_log.close()


def test_a_narrow_title_line_stays_lined_up(qtbot: QtBot, window: Window, tmp_path: Path) -> None:
    home = tmp_path / "home"
    for name in ("a/long name", "b/x"):
        repo = with_remotes(tmp_path / name, ("origin",), {"f": "0\n"})
        (home / name).parent.mkdir(parents=True)
        repo.rename(home / name)
    opened(qtbot, window, home)
    sections = list(window._sections.values())
    assert len(sections) == 2
    window.resize(1300, 700)
    qtbot.waitUntil(lambda: all(s._conflict.isVisible() for s in sections))
    window.resize(max(s.minimumSizeHint().width() for s in sections) + 30, 700)
    qtbot.waitUntil(lambda: all(s._conflict.isHidden() for s in sections))
    qtbot.wait(50)
    for part in ("branch", "note", "sync-one"):
        assert len({s.parts()[part].mapTo(s, QPoint(0, 0)).x() for s in sections}) == 1
    assert all(s._space.note.isVisible() for s in sections)


def test_column_titles_follow_the_columns_when_a_note_is_long(
    qtbot: QtBot, window: Window, tmp_path: Path
) -> None:
    repo = with_remotes(tmp_path / "home", ("origin",), {"f": "0\n"})
    opened(qtbot, window, repo)
    window._fold_all(True)
    qtbot.wait(50)
    before = window._sections[repo].columns()
    window._edit(repo, lambda p: replace(p, note="words " * 60))
    qtbot.wait(100)
    assert window._sections[repo].columns() == before
