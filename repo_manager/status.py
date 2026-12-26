"""Turning what was read from a repo into lights and short sentences. All pure."""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from .model import Commit, Light, RemoteState, RepoState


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
        return Light.GREY, "No commits yet"
    lights = tuple(remote_light(r)[0] for r in state.remotes if r.name in ticked)
    if not lights:
        return Light.GREEN, "Saved locally, no remote ticked"
    if Light.AMBER in lights:
        return Light.AMBER, "Not synced with every ticked remote"
    if Light.GREY in lights:
        return Light.GREY, "Can't tell: a ticked remote isn't checked"
    return Light.GREEN, "Up to date"


def commit_text(commit: Commit | None) -> str:
    """Return the "last commit" line, with the date in the commit's own time zone.

    Args:
        commit: The newest commit on the selected branch, or None when there is none.
    """
    if commit is None:
        return "No commits yet"
    when = datetime.fromisoformat(commit.date.replace("Z", "+00:00"))
    return f"{when:%Y-%m-%d %H:%M} by {commit.author}: {commit.subject}"
