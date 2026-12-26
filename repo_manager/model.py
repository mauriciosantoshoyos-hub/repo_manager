"""The words the whole program shares, as immutable types."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class Winner(Enum):
    """Whose whole file is kept when a merge conflicts."""

    LOCAL = "local"
    REMOTE = "remote"


class Light(Enum):
    """The color of a status light."""

    GREEN = "green"
    AMBER = "amber"
    RED = "red"
    GREY = "grey"


@dataclass(frozen=True, slots=True)
class GitFail:
    """An expected git failure: a short machine-readable kind and git's own words."""

    kind: str
    message: str


@dataclass(frozen=True, slots=True)
class Contact:
    """How the last attempt to reach a remote went; message is empty when it worked."""

    ok: bool
    message: str = ""


Contacts = Mapping[str, Contact]
"""Remote name to its last contact. A missing name was never tried in this session."""


@dataclass(frozen=True, slots=True)
class Commit:
    """The newest commit on a branch. date is ISO 8601."""

    sha: str
    date: str
    author: str
    subject: str


@dataclass(frozen=True, slots=True)
class Branch:
    """A local branch and its newest commit."""

    name: str
    commit: Commit


@dataclass(frozen=True, slots=True)
class RemoteState:
    """One remote compared with the selected branch.

    ahead counts commits only we have, behind counts commits only the remote has.
    has_branch is False when the remote doesn't have the selected branch. address is what
    the repo's settings say, which can be a short form of url. push_url is the separate
    address pushes go to, or empty for the usual case of using the same one.
    """

    name: str
    url: str
    contact: Contact | None
    has_branch: bool
    ahead: int
    behind: int
    address: str = ""
    push_url: str = ""


@dataclass(frozen=True, slots=True)
class RepoState:
    """Everything read from one repo at one moment.

    checked_out is None on a detached HEAD. branch is the selected branch, or None in a
    repo without commits. changes counts unsaved and untracked files; new is how many of them
    git isn't saving yet, and unsettled how many have a conflict in them. operation names a
    half-finished merge, rebase or similar, or is empty.
    """

    path: Path
    checked_out: str | None
    branch: str | None
    branches: tuple[Branch, ...]
    changes: int
    operation: str
    remotes: tuple[RemoteState, ...]
    new: int = 0
    unsettled: int = 0


@dataclass(frozen=True, slots=True)
class Overridden:
    """A file whose version from one side was dropped because of a conflict."""

    path: str
    remote: str
    kept: Winner


class Outcome(Enum):
    """How a repo's sync ended."""

    DONE = "done"
    SKIPPED = "skipped"
    PARTIAL = "partial"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class SyncReport:
    """What a sync did to one repo. backup is the restore point's ref, or empty."""

    path: Path
    outcome: Outcome
    lines: tuple[str, ...]
    overridden: tuple[Overridden, ...]
    backup: str
    contacts: Contacts
