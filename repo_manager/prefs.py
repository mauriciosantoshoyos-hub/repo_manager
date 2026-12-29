"""The user's choices for each repo, and pure functions that change them."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from .commit import Kind, Saving
from .listing import Column, Order
from .model import Winner

DEFAULT_FONT = 10
MIN_FONT, MAX_FONT = 7, 24


@dataclass(frozen=True, slots=True)
class RepoPrefs:
    """Choices for one repo.

    order lists the remotes by priority, A first. ticked holds the remotes included in
    Sync. branch is None until the user picks one, which means "the checked-out branch".
    collapsed shows the repo as a single line. saving says which files Sync commits.
    note is the user's own text about the repo; it stays on this computer.
    """

    included: bool = True
    winner: Winner = Winner.LOCAL
    branch: str | None = None
    order: tuple[str, ...] = ()
    ticked: frozenset[str] = frozenset()
    collapsed: bool = False
    saving: Saving = Saving()
    note: str = ""


@dataclass(frozen=True, slots=True)
class Settings:
    """Everything remembered between launches. repos is keyed by the repo's full path."""

    folder: str = ""
    font: int = DEFAULT_FONT
    dark: bool | None = None
    order: Order = Order()
    repos: Mapping[str, RepoPrefs] = field(default_factory=dict)


def match_remotes(prefs: RepoPrefs, names: tuple[str, ...]) -> RepoPrefs:
    """Return the choices updated for the remotes a repo really has.

    Only the first remote starts ticked, so a repo with an extra remote (such as the
    project it was forked from) is never pushed there until the user asks for it.

    Args:
        prefs: The choices so far.
        names: The repo's remotes now.
    """
    kept = tuple(name for name in prefs.order if name in names)
    fresh = tuple(sorted((n for n in names if n not in kept), key=lambda n: n != "origin"))
    order = kept + fresh
    ticked = prefs.ticked & frozenset(names) if prefs.order else frozenset(order[:1])
    return replace(prefs, order=order, ticked=ticked)


def with_new_remote(prefs: RepoPrefs, name: str) -> RepoPrefs:
    """Return the choices with a just-added remote ticked and given the lowest priority."""
    order = (*(n for n in prefs.order if n != name), name)
    return replace(prefs, order=order, ticked=prefs.ticked | {name})


def with_renamed_remote(prefs: RepoPrefs, old: str, new: str) -> RepoPrefs:
    """Return the choices with a remote's new name in the old one's place."""
    ticked = prefs.ticked - {old} | {new} if old in prefs.ticked else prefs.ticked
    return replace(prefs, order=tuple(new if n == old else n for n in prefs.order), ticked=ticked)


def with_tick(prefs: RepoPrefs, name: str, on: bool) -> RepoPrefs:
    """Return the choices with one remote ticked or unticked."""
    return replace(prefs, ticked=prefs.ticked | {name} if on else prefs.ticked - {name})


def with_saving(prefs: RepoPrefs, kind: Kind, on: bool) -> RepoPrefs:
    """Return the choices with one kind of file committed by Sync, or left alone."""
    changed = replace(prefs.saving, **{kind.value: on})
    return replace(prefs, saving=changed)


def with_all_ticks(prefs: RepoPrefs, on: bool) -> RepoPrefs:
    """Return the choices with every remote ticked or unticked."""
    return replace(prefs, ticked=frozenset(prefs.order) if on else frozenset())


def with_priority(prefs: RepoPrefs, name: str, place: int) -> RepoPrefs:
    """Return the choices with a remote moved to a priority, swapping with who had it.

    Args:
        prefs: The choices so far.
        name: The remote to move.
        place: Its new priority, where 0 is A.
    """
    old, other = prefs.order.index(name), prefs.order[place]
    swapped = {old: other, place: name}
    return replace(prefs, order=tuple(swapped.get(i, n) for i, n in enumerate(prefs.order)))


def sync_remotes(prefs: RepoPrefs) -> tuple[str, ...]:
    """Return the ticked remotes, priority A first."""
    return tuple(name for name in prefs.order if name in prefs.ticked)


def priority_letter(place: int) -> str:
    """Return A for 0, B for 1 and so on, then plain numbers after Z."""
    return chr(ord("A") + place) if place < 26 else str(place + 1)


def with_repo(settings: Settings, path: str, prefs: RepoPrefs) -> Settings:
    """Return the settings with one repo's choices replaced."""
    return replace(settings, repos={**settings.repos, path: prefs})


def to_json(settings: Settings) -> str:
    """Return the settings as readable JSON."""
    repos = {
        path: {
            "included": p.included,
            "winner": p.winner.value,
            "branch": p.branch,
            "order": list(p.order),
            "ticked": sorted(p.ticked),
            "collapsed": p.collapsed,
            "commit_modified": p.saving.modified,
            "commit_new": p.saving.new,
            "note": p.note,
        }
        for path, p in sorted(settings.repos.items())
    }
    order = {"column": settings.order.column.name.lower(), "backwards": settings.order.backwards}
    top = {
        "folder": settings.folder,
        "font": settings.font,
        "dark": settings.dark,
        "order": order,
    }
    return json.dumps({"version": 1, **top, "repos": repos}, indent=2) + "\n"


def _names(value: object) -> tuple[str, ...]:
    """Return the distinct strings in a JSON list, or nothing when it isn't one."""
    items = value if isinstance(value, list) else []
    return tuple(dict.fromkeys(item for item in items if isinstance(item, str)))


def _repo_from(value: object) -> RepoPrefs:
    """Return one repo's choices, using the default for anything missing or odd."""
    raw = value if isinstance(value, dict) else {}
    branch, note, order = raw.get("branch"), raw.get("note"), _names(raw.get("order"))
    return RepoPrefs(
        included=raw.get("included") is not False,
        winner=Winner.REMOTE if raw.get("winner") == "remote" else Winner.LOCAL,
        branch=branch if isinstance(branch, str) else None,
        order=order,
        ticked=frozenset(_names(raw.get("ticked"))) & frozenset(order),
        collapsed=raw.get("collapsed") is True,
        note=note if isinstance(note, str) else "",
        saving=Saving(raw.get("commit_modified") is not False, raw.get("commit_new") is not False),
    )


def _order_from(value: object) -> Order:
    """Return the saved sorting, or the usual one when it is missing or odd."""
    raw = value if isinstance(value, dict) else {}
    named = (column for column in Column if column.name.lower() == raw.get("column"))
    column = next(named, None)
    return Order() if column is None else Order(column, raw.get("backwards") is True)


def from_json(text: str) -> Settings | None:
    """Return the settings in a file's text, or None when it isn't a settings file."""
    try:
        raw = json.loads(text)
    except ValueError:
        return None
    if not isinstance(raw, dict):
        return None
    folder, font, dark, repos = (raw.get(key) for key in ("folder", "font", "dark", "repos"))
    return Settings(
        folder=folder if isinstance(folder, str) else "",
        font=clamp_font(font) if isinstance(font, int) else DEFAULT_FONT,
        dark=dark if isinstance(dark, bool) else None,
        order=_order_from(raw.get("order")),
        repos={str(k): _repo_from(v) for k, v in repos.items()} if isinstance(repos, dict) else {},
    )


def clamp_font(size: int) -> int:
    """Return a font size kept within readable limits."""
    return max(MIN_FONT, min(MAX_FONT, size))
