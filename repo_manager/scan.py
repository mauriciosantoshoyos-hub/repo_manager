"""Finding git repos under a folder."""

from __future__ import annotations

import os
from pathlib import Path

MAX_LEVELS = 3


def _subfolders(folder: Path) -> tuple[Path, ...]:
    """Return the real folders directly inside a folder; none when it can't be read."""
    try:
        with os.scandir(folder) as entries:
            # Links are skipped so a link back to a parent can't list a repo twice.
            names = sorted(e.name for e in entries if e.is_dir(follow_symlinks=False))
    except OSError:
        return ()
    return tuple(folder / name for name in names)


def find_repos(folder: Path, levels: int = MAX_LEVELS) -> tuple[Path, ...]:
    """Return every folder holding a .git subfolder, never looking inside a found repo.

    Args:
        folder: Where to start. When it is a repo itself, it is the only result.
        levels: How many levels of subfolders below it may still be searched.
    """
    if (folder / ".git").is_dir():
        return (folder,)
    if levels == 0:
        return ()
    return tuple(repo for sub in _subfolders(folder) for repo in find_repos(sub, levels - 1))
