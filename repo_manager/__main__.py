"""Start Repo Manager: repo-manager [folder]."""

from __future__ import annotations

import os
import re
import sys
import traceback
from datetime import datetime
from functools import partial
from pathlib import Path
from types import TracebackType

from PySide6.QtCore import QByteArray, QLockFile, QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from .applog import Limits, Log, LogFile
from .files import load_settings, log_folder, settings_file
from .git import run_git
from .server import look_up, ssh_name, web_get
from .theme import app_icon, load_font
from .window import Window

OLDEST_GIT = (2, 40)


def git_problem(version_text: str) -> str:
    """Return why git can't be used, or an empty string when it is new enough.

    Args:
        version_text: What "git --version" printed; empty when git is missing.
    """
    needed = ".".join(str(n) for n in OLDEST_GIT)
    found = re.search(r"(\d+)\.(\d+)", version_text)
    if found is None:
        return f"Repo Manager needs git {needed} or newer, and git isn't installed."
    if (int(found[1]), int(found[2])) < OLDEST_GIT:
        return f"Repo Manager needs git {needed} or newer; this is {found[0]}."
    return ""


def _show_crashes(log: Log) -> None:
    """Log any bug that reaches the top, and say so, instead of failing silently."""

    def crashed(
        kind: type[BaseException], error: BaseException, trace: TracebackType | None
    ) -> None:
        traceback.print_exception(kind, error, trace)
        last = traceback.extract_tb(trace)[-1:] if trace else []
        where = "".join(f"{Path(f.filename).name}:{f.lineno}" for f in last)
        log.error("app.crash", "An unexpected error", err=kind.__name__, where=where)
        QMessageBox.critical(
            None, "Repo Manager", f"Something went wrong ({kind.__name__}, {where})."
        )

    sys.excepthook = crashed


def main() -> None:
    """Run the app until its window closes."""
    app = QApplication(sys.argv)
    app.setApplicationName("repo-manager")
    app.setOrganizationName("repo-manager")
    app.setDesktopFileName("repo-manager")
    app.setStyle("Fusion")
    app.setFont(load_font())
    app.setWindowIcon(app_icon())
    log = Log(LogFile(log_folder(os.environ), Limits()))
    _show_crashes(log)
    problem = git_problem(run_git(Path("/"), ["--version"]).out)
    if problem:
        QMessageBox.critical(None, "Repo Manager", problem)
        sys.exit(1)
    settings_path = settings_file(os.environ)
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    # Two copies would overwrite each other's choices and sync the same repo at once.
    lock = QLockFile(str(settings_path.with_name("lock")))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, "Repo Manager", "Repo Manager is already open.")
        sys.exit(1)
    find_server = partial(look_up, get=web_get, resolve=ssh_name)
    settings = load_settings(settings_path, datetime.now())
    window = Window(run_git, settings, settings_path, log, find_server)
    geometry = QSettings().value("window")
    if not (isinstance(geometry, QByteArray) and window.restoreGeometry(geometry)):
        window.resize(980, 720)
    window.show()
    log.info("app.start", "Started")
    if len(app.arguments()) > 1:
        window.open_folder(Path(app.arguments()[1]).expanduser().resolve())
    else:
        window.rescan()
    code = app.exec()
    window.finish()
    log.info("app.stop", "Closed by the user")
    lock.unlock()
    # A fetch that is still waiting on the network is harmless; don't keep the app alive for it.
    sys.stdout.flush()
    os._exit(code)


if __name__ == "__main__":
    main()
