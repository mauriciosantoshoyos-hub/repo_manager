"""Deciding how conflicts are settled. All pure: git's text in, decisions out."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .model import GitFail, Winner


@dataclass(frozen=True, slots=True)
class Entry:
    """A file inside a git tree: its mode and content id."""

    mode: str
    oid: str


@dataclass(frozen=True, slots=True)
class Stage:
    """One side's version of a conflicted path: 1 is the common base, 2 ours, 3 theirs."""

    path: str
    number: int
    entry: Entry


@dataclass(frozen=True, slots=True)
class MergeResult:
    """What git merge-tree made: the merged tree and what it couldn't settle."""

    tree: str
    stages: tuple[Stage, ...]


@dataclass(frozen=True, slots=True)
class Fix:
    """The settled version of a path; an entry of None means the file is removed."""

    path: str
    entry: Entry | None


Tree = Mapping[str, Entry]


def pull_order(by_priority: Sequence[str], winner: Winner) -> tuple[str, ...]:
    """Return the order to merge remotes in so the higher priority one wins conflicts.

    When remotes win, the last one merged has the final say, so priority A goes last.
    When local wins, whatever is merged first is kept, so priority A goes first.

    Args:
        by_priority: The remotes to pull, priority A first.
        winner: Which side wins a conflict.
    """
    ordered = tuple(by_priority)
    return ordered[::-1] if winner is Winner.REMOTE else ordered


def _parse_stage(field: str) -> Stage:
    """Return the stage in one "mode oid number<TAB>path" field."""
    info, path = field.split("\t", 1)
    mode, oid, number = info.split(" ")
    return Stage(path, int(number), Entry(mode, oid))


def parse_merge_tree(text: str) -> MergeResult:
    """Return the result printed by "merge-tree --write-tree -z --no-messages"."""
    tree, *rest = [field for field in text.split("\0") if field]
    return MergeResult(tree, tuple(_parse_stage(field) for field in rest))


def parse_ls_tree(text: str) -> dict[str, Entry]:
    """Return path to entry for every file printed by "ls-tree -r -z"."""
    rows = (field.split("\t", 1) for field in text.split("\0") if field)
    return {path: Entry(info.split(" ")[0], info.split(" ")[2]) for info, path in rows}


def _settle(path: str, side: Entry | None, winning: Tree, known: bool) -> Fix | GitFail:
    """Return the winning side's whole file for one conflicted path.

    Args:
        path: The conflicted path.
        side: The winning side's version as git reported it, or None if it has none.
        winning: Every file on the winning side.
        known: Whether the path really exists on either side.
    """
    if known and path in winning:
        return Fix(path, winning[path])
    if known and side is None:
        return Fix(path, None)
    # A file renamed by the losing side: the winner's content lives under its old name.
    if known and side in winning.values():
        return Fix(path, side)
    # Git makes up names such as "docs~HEAD" when a file and a folder clash, and there is
    # no single whole file to keep. Stopping is safer than losing one of them.
    return GitFail("structure", f"{path}: a file and a folder clash; merge this one by hand")


def settle(
    merged: MergeResult, ours: Tree, theirs: Tree, winner: Winner
) -> tuple[Fix, ...] | GitFail:
    """Return the whole-file choice for every conflicted path.

    Args:
        merged: What git merged, with the conflicts it left.
        ours: Every file on the local branch.
        theirs: Every file on the remote's branch.
        winner: The side whose files are kept.

    Returns:
        One fix per conflicted path, or a "structure" failure when a conflict isn't about
        whole files.
    """
    winning, number = (ours, 2) if winner is Winner.LOCAL else (theirs, 3)
    sides = {s.path: s.entry for s in merged.stages if s.number == number}
    paths = tuple(dict.fromkeys(stage.path for stage in merged.stages))
    results = tuple(
        # The base side's paths count as known: a rename leaves its old name conflicted.
        _settle(p, sides.get(p), winning, p in ours or p in theirs or _only_base(merged, p))
        for p in paths
    )
    problem = next((r for r in results if isinstance(r, GitFail)), None)
    return problem or tuple(r for r in results if isinstance(r, Fix))


def _only_base(merged: MergeResult, path: str) -> bool:
    """Return whether only the common base still has a version of this path."""
    return all(stage.number == 1 for stage in merged.stages if stage.path == path)


def index_info(fixes: Sequence[Fix], id_length: int) -> str:
    """Return the fixes as input for "update-index -z --index-info", removals first.

    Args:
        fixes: The settled paths.
        id_length: How long this repo's content ids are (40, or 64 in newer SHA-256 repos).
    """
    blank = "0" * id_length
    removed = tuple(f"0 {blank}\t{fix.path}\0" for fix in fixes)
    # Every path is cleared first so a new file can't collide with an old one's folder.
    added = tuple(f"{f.entry.mode} {f.entry.oid}\t{f.path}\0" for f in fixes if f.entry)
    return "".join(removed + added)
