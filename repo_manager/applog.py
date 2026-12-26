"""The app's log: one JSON object per line, rotated and capped.

Commit text and file contents are never logged. A failure's reason is git's own message, which
can name a remote's address or a file; logins are removed from it before it gets here.

Events: app.start, app.stop, app.crash, settings.reset, settings.save_failed, scan.done,
repo.read_failed, remote.unreachable, remote.added, remote.add_failed, remote.edited,
remote.edit_failed, sync.start, sync.repo,
log.rotated, log.cleaned, log.halted, log.resumed.
"""

from __future__ import annotations

import json
import logging
import os
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .files import stamp

LIVE = "repo-manager.log"


@dataclass(frozen=True, slots=True)
class Limits:
    """How much log to keep; whichever limit is hit first wins."""

    file_bytes: int = 5_000_000
    days: int = 10
    backups: int = 20
    folder_bytes: int = 50_000_000


@dataclass(frozen=True, slots=True)
class Backup:
    """A rotated log file."""

    name: str
    size: int
    modified: float


def log_line(
    level: str, event: str, message: str, fields: dict[str, str | int], now: datetime
) -> str:
    """Return one log line.

    Args:
        level: error, warn, info or debug.
        event: A name from this module's event list.
        message: A short sentence for people.
        fields: Extra values; long ones are cut so a line stays near 1 KB.
        now: The local time, with its zone.
    """
    cut = {key: v[:300] if isinstance(v, str) else v for key, v in fields.items()}
    head = {"t": now.isoformat(timespec="milliseconds"), "lvl": level, "src": "app"}
    return json.dumps({**head, "ev": event, "msg": message[:300], **cut}, ensure_ascii=True)


def to_delete(
    backups: Sequence[Backup], live_size: int, limits: Limits, now: float
) -> tuple[str, ...]:
    """Return the backups to delete, oldest first, so that every limit holds.

    Args:
        backups: Every rotated log.
        live_size: Bytes in the log being written.
        limits: The limits to meet.
        now: The time in seconds since 1970.
    """
    newest_first = sorted(backups, key=lambda b: b.name, reverse=True)
    oldest_allowed = now - timedelta(days=limits.days).total_seconds()
    total, kept = live_size, 0
    doomed: list[str] = []
    for backup in newest_first:
        total += backup.size
        fits = total <= limits.folder_bytes and kept < limits.backups
        if fits and backup.modified >= oldest_allowed:
            kept += 1
        else:
            doomed.append(backup.name)
    return tuple(reversed(doomed))


def backup_name(taken: Sequence[str], now: datetime) -> str:
    """Return a free, timestamp-first name for a rotated log."""
    start = stamp(now)
    names = (f"{start}-{LIVE}", *(f"{start}-{n}-{LIVE}" for n in range(2, len(taken) + 3)))
    return next(name for name in names if name not in taken)


class LogFile(logging.Handler):
    """Owns the live log file. halted is True while the logs can't be written or trimmed."""

    def __init__(self, folder: Path, limits: Limits) -> None:
        """Open the log in a folder, making the folder when needed."""
        super().__init__()
        self.folder = folder
        self.limits = limits
        self.halted = False
        self._failures = 0
        self.clean()

    def emit(self, record: logging.LogRecord) -> None:
        """Write one record; a failed write is counted and never raised."""
        try:
            self._rotate_if_full()
            with open(self.folder / LIVE, "a", encoding="utf-8", opener=_private) as file:
                file.write(record.getMessage() + "\n")
            self._failures = 0
        except OSError:
            self._failures += 1
            if self._failures == 3:
                self.clean()

    def _rotate_if_full(self) -> None:
        live = self.folder / LIVE
        if live.exists() and live.stat().st_size >= self.limits.file_bytes:
            taken = tuple(p.name for p in self.folder.iterdir())
            live.rename(self.folder / backup_name(taken, datetime.now()))
            self.clean()

    def clean(self) -> bool:
        """Delete old logs until every limit holds; return whether that worked."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            live = self.folder / LIVE
            files = tuple(self.folder.glob(f"*-{LIVE}"))
            backups = tuple(Backup(p.name, p.stat().st_size, p.stat().st_mtime) for p in files)
            size = live.stat().st_size if live.exists() else 0
            for name in to_delete(backups, size, self.limits, datetime.now().timestamp()):
                (self.folder / name).unlink()
            with open(live, "a", encoding="utf-8", opener=_private):
                self.halted = False
        except OSError:
            self.halted = True
        return not self.halted


def _private(path: str, flags: int) -> int:
    """Open a file that only its owner can read."""
    return os.open(path, flags, 0o600)


class Log:
    """What the rest of the app calls to log an event."""

    def __init__(self, handler: LogFile) -> None:
        """Send events to a log file."""
        self.file = handler
        self._logger = logging.Logger("repo-manager", logging.INFO)
        self._logger.addHandler(handler)

    def set_debug(self, on: bool) -> None:
        """Switch detailed logging on or off at once."""
        self._logger.setLevel(logging.DEBUG if on else logging.INFO)

    def _write(
        self, level: int, name: str, event: str, message: str, fields: dict[str, str | int]
    ) -> None:
        if self._logger.isEnabledFor(level):
            now = datetime.now().astimezone()
            self._logger.log(level, "%s", log_line(name, event, message, fields, now))

    def info(self, event: str, message: str, **fields: str | int) -> None:
        """Log something worth knowing."""
        self._write(logging.INFO, "info", event, message, fields)

    def debug(self, event: str, message: str, **fields: str | int) -> None:
        """Log routine detail, kept only while debug is on."""
        self._write(logging.DEBUG, "debug", event, message, fields)

    def warn(self, event: str, message: str, **fields: str | int) -> None:
        """Log an expected failure."""
        self._write(logging.WARNING, "warn", event, message, fields)

    def error(self, event: str, message: str, **fields: str | int) -> None:
        """Log a bug or a failure that stops something."""
        self._write(logging.ERROR, "error", event, message, fields)


def save_diagnostics(folder: Path, about: str, now: datetime) -> Path | str:
    """Zip the logs with a short description; return the zip's path, or the problem.

    Args:
        folder: The log folder; the zip is saved there too.
        about: Versions and current state, as text.
        now: Used in the zip's name.
    """
    target = folder / f"{stamp(now)}-repo-manager-diagnostics.zip"
    try:
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("about.txt", about)
            for path in sorted(folder.glob(f"*{LIVE}")):
                bundle.write(path, path.name)
    except OSError as error:
        return str(error)
    return target
