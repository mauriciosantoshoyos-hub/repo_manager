"""What the status and log windows show: changed files, commits, and what is in them."""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

from .commit import Change, Kind, read_changes
from .git import Git, failure
from .model import GitFail, RepoState

MOST_COMMITS = 50
MOST_LOG = 500
MOST_TEXT = 300_000


@dataclass(frozen=True, slots=True)
class Entry:
    """One line in the list. Exactly one of change, commit and stash is set."""

    label: str
    change: Change | None = None
    commit: str = ""
    stash: str = ""


@dataclass(frozen=True, slots=True)
class Group:
    """Lines that belong together, under a title."""

    title: str
    entries: tuple[Entry, ...]


@dataclass(frozen=True, slots=True)
class Details:
    """Everything a window lists. about introduces it, and empty is said when there is nothing."""

    about: str
    groups: tuple[Group, ...]
    empty: str


NOTHING_NEW = "Everything is committed, and every remote is up to date."
NOTHING_YET = "Nothing has been committed yet."
_FILE_GROUPS = (
    ("update", "Modified"),
    ("rename", "Renamed"),
    ("delete", "Deleted"),
    ("add", "New"),
)


def clean(text: str) -> str:
    """Return text that is safe to show, with a mark where a byte isn't valid text."""
    return os.fsencode(text).decode("utf-8", "replace").replace("\0", "\ufffd")


def _file_entry(change: Change) -> Entry:
    """Return a changed file's line, saying so when it is already staged."""
    name = f"{change.old} is now {change.path}" if change.old else change.path
    return Entry(clean(name) + ("" if change.waiting else "  (staged)"), change=change)


def file_groups(changes: Sequence[Change]) -> tuple[Group, ...]:
    """Return the changed files by what happened to them, conflicts first.

    Args:
        changes: Every changed file.
    """
    unsettled = tuple(_file_entry(c) for c in changes if c.unsettled)
    by_verb = (
        (title, tuple(_file_entry(c) for c in changes if c.verb == verb and not c.unsettled))
        for verb, title in _FILE_GROUPS
    )
    groups = (("Unsettled conflicts", unsettled), *by_verb)
    return tuple(Group(title, entries) for title, entries in groups if entries)


def about_branches(state: RepoState) -> str:
    """Return a sentence on which branch the files are on, and which one Sync works on."""
    if state.branch is None:
        return "There are no commits yet."
    here = f"on {state.checked_out}" if state.checked_out else "on no branch"
    if state.checked_out == state.branch:
        return f"Your files are {here}."
    return f"Your files are {here}, but {state.branch} is the branch picked for Sync."


def _commits(git: Git, repo: Path, span: str) -> tuple[Entry, ...]:
    """Return the commits in a span such as "main..origin/main", newest first."""
    form = "--format=%H%x00%h %cs %an: %s"
    listed = git(repo, ["log", f"--max-count={MOST_COMMITS}", form, span, "--"]).out
    pairs = (line.split("\0", 1) for line in listed.splitlines() if "\0" in line)
    return tuple(Entry(clean(label), commit=sha) for sha, label in pairs)


def _commit_groups(git: Git, state: RepoState) -> tuple[Group, ...]:
    """Return the commits that each remote is missing, and the ones it has that we don't."""
    ours = f"refs/heads/{state.branch}"
    found: tuple[Group, ...] = ()
    for remote in state.remotes:
        if not remote.has_branch:
            continue
        theirs = f"refs/remotes/{remote.name}/{state.branch}"
        ways = (
            (f"To push to {remote.name}", remote.ahead, f"{theirs}..{ours}"),
            (f"To pull from {remote.name}", remote.behind, f"{ours}..{theirs}"),
        )
        found += tuple(
            Group(title, _commits(git, state.path, span)) for title, number, span in ways if number
        )
    return found


def _stashes(git: Git, repo: Path) -> tuple[Entry, ...]:
    """Return the work that was set aside with "git stash"."""
    listed = git(repo, ["stash", "list", "--format=%gd%x00%gd %cs: %gs"]).out
    pairs = (line.split("\0", 1) for line in listed.splitlines() if "\0" in line)
    return tuple(Entry(clean(label), stash=name) for name, label in pairs)


def read_details(git: Git, state: RepoState) -> Details | GitFail:
    """Return everything the status window lists, without using the network.

    Args:
        git: Runs git commands.
        state: The repo as last read.
    """
    changes = read_changes(git, state.path)
    if isinstance(changes, GitFail):
        return changes
    stashes = _stashes(git, state.path)
    aside = (Group("Set aside (stash)", stashes),) if stashes else ()
    commits = _commit_groups(git, state) if state.branch else ()
    groups = (*file_groups(changes), *commits, *aside)
    return Details(about_branches(state), groups, NOTHING_NEW)


def by_day(rows: Sequence[tuple[str, Entry]]) -> tuple[Group, ...]:
    """Return log lines grouped under their days, in the order given.

    Args:
        rows: Each commit's day and its line.
    """
    days = groupby(rows, key=lambda row: row[0])
    return tuple(Group(day, tuple(entry for _, entry in lines)) for day, lines in days)


def read_log(git: Git, state: RepoState) -> Details | GitFail:
    """Return the newest commits on the selected branch, by day.

    Args:
        git: Runs git commands.
        state: The repo as last read.
    """
    if state.branch is None:
        return Details(about_branches(state), (), NOTHING_YET)
    # %D names the branches and tags that end at a commit, which shows how far each remote is.
    form = "--format=%H%x00%cs%x00%cd%x00%an%x00%s%x00%D"
    args = ["log", f"--max-count={MOST_LOG}", "--date=format:%H:%M", form]
    listed = git(state.path, [*args, f"refs/heads/{state.branch}", "--"])
    if listed.code != 0:
        return failure("log", listed)
    fields = (line.split("\0") for line in listed.out.splitlines())
    rows = tuple(
        (day, Entry(clean(f"{time} {who}: {title}") + _at(refs), commit=sha))
        for sha, day, time, who, title, refs in (f for f in fields if len(f) == 6)
    )
    newest = f"The newest {MOST_LOG} commits" if len(rows) == MOST_LOG else "Every commit"
    return Details(f"{newest} on {state.branch}.", by_day(rows), NOTHING_YET)


def _at(refs: str) -> str:
    """Return the names that end at a commit, in brackets, or an empty string."""
    names = [name.replace("HEAD -> ", "") for name in refs.split(", ") if name]
    shown = ", ".join(name for name in names if name != "HEAD" and not name.endswith("/HEAD"))
    return f"  [{shown}]" if shown else ""


def _file_text(git: Git, repo: Path, change: Change) -> str:
    """Return what changed in a file since the last commit."""
    if change.path.endswith("/"):
        return "This is a repo inside this one. Its files aren't part of this repo."
    plain = ["--no-color", "--no-ext-diff", "--no-textconv"]
    if change.kind is Kind.NEW and change.waiting:
        # Git only compares files it knows, so a new one is compared with nothing.
        args = ["diff", *plain, "--no-index", "--", os.devnull, change.path]
        return git(repo, args).out
    paths = [change.old, change.path] if change.old else [change.path]
    has_commits = git(repo, ["rev-parse", "--verify", "--quiet", "HEAD"]).code == 0
    base = "HEAD" if has_commits else "--cached"
    return git(repo, ["--literal-pathspecs", "diff", *plain, "-M", base, "--", *paths]).out


def entry_text(git: Git, repo: Path, entry: Entry) -> str:
    """Return the full text behind a line: a file's changes, or a whole commit.

    Args:
        git: Runs git commands.
        repo: The repo's folder.
        entry: The line that was picked.
    """
    if entry.change is not None:
        text = _file_text(git, repo, entry.change)
    elif entry.stash:
        text = git(repo, ["stash", "show", "--no-color", "--patch", entry.stash]).out
    else:
        args = ["show", "--no-color", "--no-ext-diff", "--stat", "--patch", entry.commit, "--"]
        text = git(repo, args).out
    if not text.strip():
        return "Nothing to show: the file is empty, or only its settings changed."
    if len(text) > MOST_TEXT:
        return clean(text[:MOST_TEXT]) + "\n\nThe rest is too long to show here."
    return clean(text)
