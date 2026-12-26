"""Reading a repo's state through git."""

from __future__ import annotations

from pathlib import Path

from .git import NETWORK_TIMEOUT, Git, failure, hide_login, with_login
from .model import Branch, Commit, Contact, Contacts, GitFail, RemoteState, RepoState

_OPERATIONS = (
    ("MERGE_HEAD", "merge"),
    ("rebase-merge", "rebase"),
    ("rebase-apply", "rebase"),
    ("CHERRY_PICK_HEAD", "cherry-pick"),
    ("REVERT_HEAD", "revert"),
    ("BISECT_LOG", "bisect"),
)
_BRANCH_FORMAT = "%00".join(
    f"%({field})"
    for field in (
        "refname:lstrip=2",
        "objectname",
        "committerdate:iso-strict",
        "authorname",
        "contents:subject",
    )
)


def parse_branches(text: str) -> tuple[Branch, ...]:
    """Return the branches listed by for-each-ref in our format, one per line."""
    rows = (line.split("\0") for line in text.split("\n") if line)
    return tuple(Branch(r[0], Commit(r[1], r[2], r[3], r[4])) for r in rows if len(r) == 5)


def count_changes(text: str) -> int:
    """Return how many files "status --porcelain -z" lists, counting a rename once."""
    fields = [field for field in text.split("\0") if field]
    total, index = 0, 0
    while index < len(fields):
        total += 1
        # A rename or copy is followed by one more field holding its old name.
        index += 2 if fields[index][0] in "RC" or fields[index][1] in "RC" else 1
    return total


def choose_branch(
    wanted: str | None, checked_out: str | None, names: tuple[str, ...]
) -> str | None:
    """Return the branch to work on.

    Args:
        wanted: The user's saved pick; ignored once that branch is gone.
        checked_out: The branch whose files are in the folder now, if any.
        names: Every local branch.
    """
    for name in (wanted, checked_out):
        if name is not None and name in names:
            return name
    return names[0] if names else None


def _operation(git_dir: Path) -> str:
    """Return the name of a half-finished operation, or an empty string."""
    return next((name for file, name in _OPERATIONS if (git_dir / file).exists()), "")


def _compare(git: Git, repo: Path, branch: str, remote: str) -> tuple[bool, int, int]:
    """Return whether the remote has the branch, and the ahead and behind counts."""
    ours, theirs = f"refs/heads/{branch}", f"refs/remotes/{remote}/{branch}"
    result = git(repo, ["rev-list", "--left-right", "--count", f"{ours}...{theirs}", "--"])
    numbers = result.out.split()
    if result.code != 0 or len(numbers) != 2:
        return False, 0, 0
    return True, int(numbers[0]), int(numbers[1])


def _setting(git: Git, repo: Path, remote: str, key: str) -> str:
    """Return the first value of one of a remote's settings, or an empty string."""
    lines = git(repo, ["config", "--get-all", f"remote.{remote}.{key}"]).out.splitlines()
    return lines[0] if lines else ""


def _read_remote(
    git: Git, repo: Path, name: str, branch: str | None, contacts: Contacts
) -> RemoteState:
    """Return one remote compared with the branch."""
    url = hide_login(git(repo, ["remote", "get-url", "--", name]).out.strip())
    found = (False, 0, 0) if branch is None else _compare(git, repo, branch, name)
    address = hide_login(_setting(git, repo, name, "url")) or url
    push_url = hide_login(_setting(git, repo, name, "pushurl"))
    return RemoteState(name, url, contacts.get(name), *found, address, push_url)


def remote_names(git: Git, repo: Path) -> tuple[str, ...]:
    """Return the names of a repo's remotes."""
    return tuple(git(repo, ["remote"]).out.splitlines())


def read_repo(git: Git, repo: Path, wanted: str | None, contacts: Contacts) -> RepoState | GitFail:
    """Read a repo without touching the network or changing anything.

    Args:
        git: Runs git commands.
        repo: The repo's folder.
        wanted: The branch the user picked, or None to follow the checked-out one.
        contacts: How reaching each remote last went.

    Returns:
        The repo's state, or a "read" failure when git can't open the repo.
    """
    git_dir = git(repo, ["rev-parse", "--absolute-git-dir"])
    if git_dir.code != 0:
        return failure("read", git_dir)
    status = git(repo, ["status", "--porcelain", "-z", "--untracked-files=normal"])
    if status.code != 0:
        return failure("read", status)
    listing = git(repo, ["for-each-ref", f"--format={_BRANCH_FORMAT}", "refs/heads"])
    if listing.code != 0:
        return failure("read", listing)
    head = git(repo, ["symbolic-ref", "--quiet", "--short", "HEAD"])
    checked_out = head.out.strip() or None
    branches = parse_branches(listing.out)
    branch = choose_branch(wanted, checked_out, tuple(b.name for b in branches))
    return RepoState(
        path=repo,
        checked_out=checked_out,
        branch=branch,
        branches=branches,
        changes=count_changes(status.out),
        operation=_operation(Path(git_dir.out.rstrip("\n"))),
        remotes=tuple(
            _read_remote(git, repo, name, branch, contacts) for name in remote_names(git, repo)
        ),
    )


def fetch(git: Git, repo: Path, remote: str) -> Contact:
    """Download a remote's branches into refs/remotes, without touching local branches.

    Args:
        git: Runs git commands.
        repo: The repo's folder.
        remote: The remote's name.
    """
    # The refspec is spelled out because some clones are set up to follow only one branch.
    # Pruning keeps a branch deleted on the remote from still looking synced.
    spec = f"+refs/heads/*:refs/remotes/{remote}/*"
    args = ["fetch", "--quiet", "--prune", "--no-recurse-submodules", "--", remote, spec]
    result = git(repo, args, timeout=NETWORK_TIMEOUT)
    return Contact(True) if result.code == 0 else Contact(False, failure("fetch", result).message)


def fetch_all(git: Git, repo: Path) -> dict[str, Contact]:
    """Fetch every remote of a repo and return how each went."""
    return {name: fetch(git, repo, name) for name in remote_names(git, repo)}


def remote_problem(
    name: str, url: str, taken: tuple[str, ...], old: RemoteState | None = None
) -> str:
    """Return why a remote can't be added or changed this way, or an empty string.

    Args:
        name: The name the user typed.
        url: The address the user typed.
        taken: Remote names the repo already has.
        old: The remote being edited, or None for a new one.
    """
    # A name git already accepted stays usable, even if we wouldn't allow it for a new remote.
    keeps_name = old is not None and name == old.name
    problem = "" if keeps_name else _name_problem(name, taken)
    if problem:
        return problem
    if not url or url.startswith("-") or any(c.isspace() and c != " " for c in url):
        return "Enter the remote's address."
    if with_login(url, old.address if old else "") is None:
        return "The hidden login only works for its own server. Type the whole address."
    return ""


def _name_problem(name: str, taken: tuple[str, ...]) -> str:
    """Return why a new remote name can't be used, or an empty string."""
    allowed = all(c.isascii() and (c.isalnum() or c in "-_.") for c in name)
    if not name or not allowed or name[0] in "-." or name.endswith((".", ".lock")) or ".." in name:
        return "Use letters, numbers, dashes and underscores for the name."
    if name in taken:
        return f"There is already a remote called {name}."
    return ""


def add_remote(git: Git, repo: Path, name: str, url: str) -> GitFail | None:
    """Add a remote to the repo's own git settings; return a failure or None.

    Args:
        git: Runs git commands.
        repo: The repo's folder.
        name: A name that remote_problem accepted.
        url: Its address, exactly as git should use it.
    """
    result = git(repo, ["remote", "add", "--", name, url])
    return failure("add_remote", result) if result.code != 0 else None


def edit_remote(git: Git, repo: Path, old: str, name: str, url: str) -> GitFail | None:
    """Change a remote's address and name; return a failure, with nothing changed, or None.

    Args:
        git: Runs git commands.
        repo: The repo's folder.
        old: The remote's current name.
        name: Its new name; the same as old to keep it.
        url: Its new address, in which a login may still be hidden.
    """
    saved = _setting(git, repo, old, "url")
    full = with_login(url, saved)
    if full is None:
        return GitFail("edit_remote", "Type the whole address, including the login")
    if full != saved:
        moved = git(repo, ["remote", "set-url", "--", old, full])
        if moved.code != 0:
            return failure("edit_remote", moved)
    if name != old:
        renamed = git(repo, ["remote", "rename", "--", old, name])
        if renamed.code != 0:
            if full != saved:
                git(repo, ["remote", "set-url", "--", old, saved])
            return failure("edit_remote", renamed)
    if full != saved:
        _forget(git, repo, name)
    return None


def _forget(git: Git, repo: Path, remote: str) -> None:
    """Drop what was last seen on a remote, because its address now leads somewhere else.

    Otherwise a new server that is a little behind would look like a rewritten history.
    """
    listed = git(repo, ["for-each-ref", "--format=%(refname)", f"refs/remotes/{remote}/"]).out
    for ref in listed.splitlines():
        git(repo, ["update-ref", "--no-deref", "-d", ref])
