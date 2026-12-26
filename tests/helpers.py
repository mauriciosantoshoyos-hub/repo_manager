"""Real git repos in temporary folders, for tests."""

from __future__ import annotations

from pathlib import Path

from repo_manager.commit import Saving
from repo_manager.git import run_git
from repo_manager.model import GitFail, RepoState, SyncReport, Winner
from repo_manager.read import read_repo
from repo_manager.sync import sync_repo

NOTHING = Saving(False, False)
_ENV = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Ann",
    "GIT_AUTHOR_EMAIL": "ann@example.com",
    "GIT_COMMITTER_NAME": "Ann",
    "GIT_COMMITTER_EMAIL": "ann@example.com",
}


def g(repo: Path, *args: str) -> str:
    """Run git and return its output, failing the test when git fails."""
    result = run_git(repo, args, env=_ENV)
    assert result.code == 0, result.err
    return result.out.strip()


def new_repo(path: Path) -> Path:
    """Make a repo on main with a name and email set."""
    path.mkdir(parents=True)
    g(path, "init", "-q", "-b", "main")
    g(path, "config", "user.name", "Ann")
    g(path, "config", "user.email", "ann@example.com")
    return path


def save(repo: Path, message: str, files: dict[str, str | None]) -> str:
    """Write (or, for None, delete) files, commit them, and return the commit."""
    for name, text in files.items():
        target = repo / name
        if text is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
    g(repo, "add", "-A")
    g(repo, "commit", "-q", "-m", message)
    return g(repo, "rev-parse", "HEAD")


def bare(path: Path) -> Path:
    """Make an empty remote."""
    path.mkdir(parents=True)
    g(path, "init", "-q", "--bare", "-b", "main")
    return path


def with_remotes(folder: Path, names: tuple[str, ...], files: dict[str, str]) -> Path:
    """Make a repo whose first commit is already on every named remote."""
    repo = new_repo(folder / "work")
    save(repo, "first", dict(files))
    for name in names:
        g(repo, "remote", "add", name, str(bare(folder / f"{name}.git")))
        g(repo, "push", "-q", name, "main")
    return repo


def remote_edit(folder: Path, name: str, files: dict[str, str | None]) -> str:
    """Commit files to a remote as somebody else would."""
    clone = folder / f"{name}-clone"
    if not clone.exists():
        g(folder, "clone", "-q", str(folder / f"{name}.git"), str(clone))
        g(clone, "config", "user.name", "Bob")
        g(clone, "config", "user.email", "bob@example.com")
    g(clone, "pull", "-q", "--ff-only")
    commit = save(clone, f"edit on {name}", files)
    g(clone, "push", "-q", "origin", "main")
    return commit


def state_of(repo: Path, branch: str | None = None) -> RepoState:
    """Read a repo that must be readable."""
    state = read_repo(run_git, repo, branch, {})
    assert not isinstance(state, GitFail)
    return state


def sync(
    repo: Path,
    ticked: tuple[str, ...],
    winner: Winner,
    branch: str | None = None,
    saving: Saving = NOTHING,
) -> SyncReport:
    """Sync a repo with a fixed time stamp, committing nothing unless told to."""
    state = state_of(repo, branch)
    return sync_repo(run_git, state, ticked, winner, "2026-12-26T090000", saving)
