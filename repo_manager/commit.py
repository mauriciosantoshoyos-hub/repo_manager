"""Committing modified and new files as the first step of a sync."""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path, PurePosixPath

from .git import Git, failure
from .model import GitFail
from .status import count

HOOK_TIMEOUT = 300.0
TOO_BIG = 100 * 1024 * 1024

_UNSETTLED = frozenset({"DD", "AU", "UD", "UA", "DU", "AA", "UU"})
_PRIVATE_NAMES = frozenset(
    {
        ".env",
        ".netrc",
        ".pgpass",
        ".git-credentials",
        ".htpasswd",
        "credentials.json",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
    }
)
_PRIVATE_ENDINGS = (".pem", ".key", ".p12", ".pfx", ".ppk", ".jks", ".keystore", ".kdbx")
_EXAMPLE_ENDINGS = (".example", ".sample", ".template")


class Kind(Enum):
    """The two kinds of files that Sync can commit; the value is the word shown to people."""

    MODIFIED = "modified"
    NEW = "new"


@dataclass(frozen=True, slots=True)
class Saving:
    """Which kinds of files Sync commits before it pulls."""

    modified: bool = True
    new: bool = True

    def has(self, kind: Kind) -> bool:
        """Return whether Sync commits files of a kind."""
        return self.modified if kind is Kind.MODIFIED else self.new


@dataclass(frozen=True, slots=True)
class Change:
    """One file that differs from the last commit.

    verb says what happened to it. waiting is False when the user already staged all of it.
    unsettled marks a file that still has a conflict in it. old is a renamed file's old name.
    """

    path: str
    kind: Kind
    verb: str
    waiting: bool
    unsettled: bool = False
    old: str = ""


def _change(code: str, path: str, old: str) -> Change:
    """Return the change behind git's two-letter code."""
    if code in _UNSETTLED:
        return Change(path, Kind.MODIFIED, "update", True, unsettled=True)
    if code == "??" or "A" in code:
        return Change(path, Kind.NEW, "add", code[1] != " ")
    verb = "delete" if "D" in code else "rename" if code[0] in "RC" else "update"
    return Change(path, Kind.MODIFIED, verb, code[1] != " ", old=old)


def parse_changes(text: str) -> tuple[Change, ...]:
    """Return the changes listed by "status --porcelain -z", counting a rename once."""
    fields = [field for field in text.split("\0") if field]
    found: list[Change] = []
    index = 0
    while index < len(fields):
        code, path = fields[index][:2], fields[index][3:]
        # A rename or copy is followed by one more field holding its old name.
        renamed = code[0] in "RC" or code[1] in "RC"
        found.append(_change(code, path, fields[index + 1] if renamed else ""))
        index += 2 if renamed else 1
    return tuple(found)


def looks_private(path: str) -> bool:
    """Return whether a file's name suggests that it holds a password or a key."""
    name = PurePosixPath(path).name.lower()
    if name.endswith(_EXAMPLE_ENDINGS):
        return False
    return name in _PRIVATE_NAMES or name.startswith(".env.") or name.endswith(_PRIVATE_ENDINGS)


def commit_message(changes: Sequence[Change]) -> str:
    """Return a commit message that names the files, or counts them when there are many.

    Args:
        changes: What is being committed; at least one.
    """
    verbs = tuple(dict.fromkeys(change.verb for change in changes))
    by_verb = {verb: [c.path for c in changes if c.verb == verb] for verb in verbs}
    named = "; ".join(
        f"{verb} {', '.join(PurePosixPath(path).name for path in paths)}"
        for verb, paths in by_verb.items()
    )
    counted = "; ".join(f"{verb} {count(len(p), 'file')}" for verb, p in by_verb.items())
    title = named if len(named) <= 68 else counted
    lines = [f"{change.verb} {change.path}" for change in changes[:50]]
    more = [f"and {len(changes) - 50} more"] if len(changes) > 50 else []
    body = "\n".join(lines + more)
    return f"{title[0].upper()}{title[1:]}\n\n{body}\n"


def committed_words(changes: Sequence[Change]) -> str:
    """Return the report's line about a commit, such as "Committed 2 modified and 1 new file"."""
    numbers = tuple((kind, sum(c.kind is kind for c in changes)) for kind in Kind)
    found = tuple((kind, number) for kind, number in numbers if number)
    parts = " and ".join(f"{number} {kind.value}" for kind, number in found)
    return f"Committed {parts} {'file' if found[-1][1] == 1 else 'files'}"


def _held_back(git: Git, repo: Path, changes: Sequence[Change]) -> str:
    """Return why a change must not be committed without the user, or an empty string."""
    for change in changes:
        # Someone who staged a file by hand has already decided about it.
        if not change.waiting or change.verb == "delete":
            continue
        if change.path.endswith("/"):
            return f"{change.path} is a repo inside this one"
        if change.kind is Kind.NEW and looks_private(change.path):
            return f"{change.path} looks private"
        try:
            size = os.lstat(repo / change.path).st_size
        except OSError:
            continue
        if size > TOO_BIG and not _uses_lfs(git, repo, change.path):
            return f"{change.path} is over 100 MB"
    return ""


def _uses_lfs(git: Git, repo: Path, path: str) -> bool:
    """Return whether git stores a file outside the history, where size doesn't matter."""
    answer = git(repo, ["check-attr", "-z", "filter", "--", path]).out
    return answer.split("\0")[2:3] == ["lfs"]


def read_changes(git: Git, repo: Path) -> tuple[Change, ...] | GitFail:
    """Return every changed file by itself, not whole new folders."""
    status = git(repo, ["status", "--porcelain", "-z", "--untracked-files=all"])
    return failure("commit", status) if status.code != 0 else parse_changes(status.out)


def commit_all(git: Git, repo: Path) -> tuple[Change, ...] | GitFail:
    """Commit every modified and new file on the checked-out branch.

    Args:
        git: Runs git commands.
        repo: The repo's folder. Its branch must be the one being synced.

    Returns:
        What was committed; nothing when there was nothing to do. A "held" failure means that a
        file needs the user's decision, and nothing was committed.
    """
    changes = read_changes(git, repo)
    if isinstance(changes, GitFail) or not changes:
        return changes
    held = _held_back(git, repo, changes)
    if held:
        return GitFail("held", f"{held}, so nothing was committed")
    # Only the files that were just checked are added, in case another one appears meanwhile.
    paths = "".join(f"{change.path}\0" for change in changes if change.waiting)
    if paths:
        args = ["--literal-pathspecs", "add", "--all", "--pathspec-from-file=-"]
        added = git(repo, [*args, "--pathspec-file-nul"], stdin=paths)
        if added.code != 0:
            return failure("commit", added)
    if git(repo, ["diff", "--cached", "--quiet"]).code != 0:
        args = ["commit", "--quiet", "--cleanup=whitespace", "--file=-"]
        done = git(repo, args, stdin=commit_message(changes), timeout=HOOK_TIMEOUT)
        if done.code != 0:
            return failure("commit", done)
    left = read_changes(git, repo)
    if isinstance(left, GitFail):
        return left
    if left:
        # A changed repo inside this one, or a commit hook that rewrites files.
        number = count(len(left), "unsaved or untracked file")
        return GitFail("left", f"There are still {number} after the commit")
    return changes
