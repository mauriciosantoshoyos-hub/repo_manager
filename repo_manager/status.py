"""Turning what was read from a repo into lights and short sentences. All pure."""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from .model import Commit, Light, RemoteState, RepoState

NO_COMMITS = "No commits yet"
NO_REMOTE = "Saved locally, no remote ticked"
NOT_SYNCED = "Not synced with every ticked remote"
NOT_CHECKED = "A ticked remote wasn't checked"
UP_TO_DATE = "Up to date"
CANT_READ = "Can't read this repo"
# Room is kept for all of these, so the status column stays put while statuses change.
USUAL_STATUSES = (NO_COMMITS, NO_REMOTE, NOT_SYNCED, NOT_CHECKED, UP_TO_DATE)


def count(number: int, noun: str) -> str:
    """Return a number with its noun, plural when needed ("1 file", "2 files")."""
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def remote_light(remote: RemoteState) -> tuple[Light, str]:
    """Return a remote's light and the words beside it.

    Args:
        remote: The remote, already compared with the selected branch.
    """
    if remote.contact is None:
        return Light.GREY, "Not checked yet"
    if not remote.contact.ok:
        return Light.GREY, "Can't reach it"
    if not remote.has_branch:
        return Light.AMBER, "Doesn't have this branch"
    if remote.ahead == 0 and remote.behind == 0:
        return Light.GREEN, "Synced"
    parts = (
        (f"{remote.ahead} to push",) if remote.ahead else (),
        (f"{remote.behind} to pull",) if remote.behind else (),
    )
    return Light.AMBER, ", ".join(text for part in parts for text in part)


def repo_light(state: RepoState, ticked: Collection[str]) -> tuple[Light, str]:
    """Return a repo's light and the words beside it.

    Args:
        state: The repo as last read.
        ticked: Names of the remotes included in Sync; the others don't affect the light.
    """
    if state.operation:
        return Light.RED, f"Unfinished {state.operation}"
    if state.changes:
        return Light.RED, f"{count(state.changes, 'unsaved or untracked file')}"
    if state.branch is None:
        return Light.GREY, NO_COMMITS
    lights = tuple(remote_light(r)[0] for r in state.remotes if r.name in ticked)
    if not lights:
        return Light.GREEN, NO_REMOTE
    if Light.AMBER in lights:
        return Light.AMBER, NOT_SYNCED
    if Light.GREY in lights:
        return Light.GREY, NOT_CHECKED
    return Light.GREEN, UP_TO_DATE


def commit_text(commit: Commit | None) -> str:
    """Return the "last commit" line, with the date in the commit's own time zone.

    Args:
        commit: The newest commit on the selected branch, or None when there is none.
    """
    if commit is None:
        return NO_COMMITS
    when = datetime.fromisoformat(commit.date.replace("Z", "+00:00"))
    return f"{when:%Y-%m-%d %H:%M} by {commit.author}: {commit.subject}"
