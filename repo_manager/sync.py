"""Syncing one repo.

Merges are worked out inside git's own storage, away from the user's files. The branch only
moves once every merge has worked, so a failed sync leaves the repo exactly as it was.
"""

from __future__ import annotations

import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .commit import Kind, Saving, commit_all, committed_words
from .git import NETWORK_TIMEOUT, Git, failure
from .merge import index_info, parse_ls_tree, parse_merge_tree, pull_order, settle
from .model import Contact, GitFail, Outcome, Overridden, RepoState, SyncReport, Winner
from .read import fetch
from .status import count

BACKUP_PREFIX = "refs/repo-manager/backup/"


@dataclass(frozen=True, slots=True)
class Merged:
    """The branch's tip after merging, with what happened on the way."""

    tip: str
    lines: tuple[str, ...]
    overridden: tuple[Overridden, ...]


def _tip(git: Git, repo: Path, ref: str) -> str:
    """Return the commit a ref points at, or an empty string when there is no such ref."""
    return git(repo, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"]).out.strip()


def _contains(git: Git, repo: Path, newer: str, older: str) -> bool:
    """Return whether the newer commit already includes the older one."""
    return git(repo, ["merge-base", "--is-ancestor", older, newer]).code == 0


def _tree_with_fixes(git: Git, repo: Path, tree: str, fixes: str) -> str | GitFail:
    """Return a new tree: the given one with "update-index --index-info" text applied."""
    with tempfile.TemporaryDirectory(prefix="repo-manager-") as scratch:
        # A private index keeps the user's own staged files out of this.
        env = {"GIT_INDEX_FILE": str(Path(scratch) / "index")}
        for args, text in (
            (["read-tree", tree], ""),
            (["update-index", "-z", "--index-info"], fixes),
        ):
            step = git(repo, args, stdin=text, env=env)
            if step.code != 0:
                return failure("merge", step)
        written = git(repo, ["write-tree"], env=env)
    return failure("merge", written) if written.code != 0 else written.out.strip()


def _merge_trees(
    git: Git, repo: Path, ours: str, theirs: str, remote: str, winner: Winner
) -> tuple[str, tuple[Overridden, ...]] | GitFail:
    """Return the merged tree and the files whose losing version was dropped."""
    # Guessing that a new file should follow a renamed folder is reported as a conflict
    # that isn't one, so that guess is switched off.
    args = ["-c", "merge.directoryRenames=false", "merge-tree", "--write-tree", "-z"]
    result = git(repo, [*args, "--no-messages", ours, theirs])
    if result.code not in (0, 1) or not result.out:
        return failure("merge", result)
    merged = parse_merge_tree(result.out)
    if result.code == 0:
        return merged.tree, ()
    sides = tuple(git(repo, ["ls-tree", "-r", "-z", commit]) for commit in (ours, theirs))
    fixes = settle(merged, parse_ls_tree(sides[0].out), parse_ls_tree(sides[1].out), winner)
    if isinstance(fixes, GitFail):
        return fixes
    tree = _tree_with_fixes(git, repo, merged.tree, index_info(fixes, len(ours)))
    if isinstance(tree, GitFail):
        return tree
    return tree, tuple(Overridden(fix.path, remote, winner) for fix in fixes)


def _merge_remote(
    git: Git, repo: Path, branch: str, so_far: Merged, remote: str, winner: Winner
) -> Merged | GitFail:
    """Return the tip after bringing in one remote's branch."""
    theirs = _tip(git, repo, f"refs/remotes/{remote}/{branch}")
    if not theirs or _contains(git, repo, so_far.tip, theirs):
        return so_far
    if _contains(git, repo, theirs, so_far.tip):
        return Merged(theirs, (*so_far.lines, f"Pulled {remote}"), so_far.overridden)
    merged = _merge_trees(git, repo, so_far.tip, theirs, remote, winner)
    if isinstance(merged, GitFail):
        return GitFail(merged.kind, f"Can't merge {remote}: {merged.message}")
    tree, overridden = merged
    title = f"Merge {remote}/{branch} into {branch}"
    note = f"Repo Manager kept the {winner.value} version of: " + ", ".join(
        item.path for item in overridden
    )
    message = f"{title}\n\n{note}\n" if overridden else f"{title}\n"
    args = ["commit-tree", tree, "-p", so_far.tip, "-p", theirs]
    commit = git(repo, args, stdin=message)
    if commit.code != 0:
        return failure("commit", commit)
    conflicts = f", settled {count(len(overridden), 'conflict')}" if overridden else ""
    return Merged(
        commit.out.strip(),
        (*so_far.lines, f"Pulled and merged {remote}{conflicts}"),
        (*so_far.overridden, *overridden),
    )


def _dropped(git: Git, repo: Path, branch: str, remote: str, holder: str) -> bool:
    """Return whether a copy still has commits that a remote once had and has since dropped.

    Git notes every tip it has seen a remote's branch at. A tip that the remote no longer
    contains was taken out by rewriting its history, often to remove something private.

    Args:
        git: Runs git commands.
        repo: The repo's folder.
        branch: The branch being synced.
        remote: The remote whose history may have been rewritten.
        holder: The ref of the copy that may still have the old commits.
    """
    ref = f"refs/remotes/{remote}/{branch}"
    seen = git(repo, ["reflog", "show", "--format=%H", ref, "--"]).out.split()
    if len(set(seen)) < 2:
        return False
    extra = git(repo, ["rev-list", holder, f"^{ref}", "--"]).out.split()
    return not set(seen).isdisjoint(extra)


def _rewritten(git: Git, repo: Path, branch: str, remotes: Sequence[str]) -> str:
    """Return why syncing would undo a rewritten history, or an empty string.

    Args:
        git: Runs git commands.
        repo: The repo's folder.
        branch: The branch being synced.
        remotes: The remotes that were just fetched.
    """
    known = tuple(r for r in remotes if _tip(git, repo, f"refs/remotes/{r}/{branch}"))
    for remote in known:
        copies = (
            ("this computer", f"refs/heads/{branch}"),
            *((other, f"refs/remotes/{other}/{branch}") for other in known if other != remote),
        )
        for name, ref in copies:
            if _dropped(git, repo, branch, remote, ref):
                return f"The history on {remote} was rewritten, and {name} still has the old one"
    return ""


def _move_branch(git: Git, repo: Path, branch: str, old: str, new: str) -> GitFail | None:
    """Move the branch forward, updating the folder's files when it is checked out."""
    head = git(repo, ["symbolic-ref", "--quiet", "HEAD"]).out.strip()
    if head == f"refs/heads/{branch}":
        if _tip(git, repo, "HEAD") != old:
            return GitFail("moved", "The branch changed while syncing; try again")
        # Git refuses this, changing nothing, if it would overwrite an unsaved file.
        args = ["merge", "--ff-only", "--no-overwrite-ignore", "--no-autostash", "--quiet", new]
        result = git(repo, args)
    else:
        # Fetching from the repo itself refuses to move a branch that another worktree uses.
        args = ["fetch", "--quiet", "--no-write-fetch-head", "--no-recurse-submodules", "."]
        result = git(repo, [*args, f"{new}:refs/heads/{branch}"])
    return failure("update", result) if result.code != 0 else None


def _push(git: Git, repo: Path, branch: str, remote: str) -> GitFail | None:
    """Push the branch to one remote, never forcing."""
    spec = f"refs/heads/{branch}:refs/heads/{branch}"
    result = git(repo, ["push", "--quiet", "--", remote, spec], timeout=NETWORK_TIMEOUT)
    return failure("push", result) if result.code != 0 else None


def _unsaved_reason(state: RepoState, saving: Saving) -> str:
    """Return why unsaved files stop a sync, or an empty string when Sync may commit them."""
    numbers = {Kind.MODIFIED: state.changes - state.new, Kind.NEW: state.new}
    left_out = tuple(k.value for k, number in numbers.items() if number and not saving.has(k))
    files = count(state.changes, "unsaved or untracked file")
    if left_out:
        return f"{files}, and {' and '.join(left_out)} files aren't ticked to be committed"
    if state.changes and state.checked_out != state.branch:
        where = state.checked_out or "no branch"
        return f"{files} on {where}, but {state.branch} is the branch picked here"
    return ""


def skip_reason(state: RepoState, ticked: Sequence[str], saving: Saving) -> str:
    """Return why Sync must leave a repo alone, or an empty string when it may go ahead.

    Args:
        state: The repo, read just now.
        ticked: The remotes included in Sync.
        saving: Which kinds of files Sync may commit.
    """
    if state.operation:
        return f"an unfinished {state.operation} is in the way"
    if state.branch is None:
        return "it has no commits yet"
    if state.unsettled:
        return f"{count(state.unsettled, 'file')} with an unsettled conflict"
    return _unsaved_reason(state, saving) or ("" if ticked else "no remote is ticked")


def sync_repo(
    git: Git,
    state: RepoState,
    ticked: Sequence[str],
    winner: Winner,
    stamp: str,
    saving: Saving,
) -> SyncReport:
    """Commit, then pull and merge the ticked remotes by priority, then push to all of them.

    Args:
        git: Runs git commands.
        state: The repo, read just now; its selected branch is the one synced.
        ticked: The remotes to sync with, priority A first.
        winner: Whose whole file is kept in a conflict.
        stamp: The current time as used in file names, naming the restore point.
        saving: Which kinds of files to commit first.

    Returns:
        What happened. Expected problems are in the report, never raised.
    """
    repo, reason = state.path, skip_reason(state, ticked, saving)
    if reason or state.branch is None:
        return SyncReport(repo, Outcome.SKIPPED, (f"Skipped: {reason}",), (), "", {})
    branch = state.branch
    contacts = {name: fetch(git, repo, name) for name in ticked}
    unreachable = tuple(
        f"Can't reach {name}: {contact.message}"
        for name, contact in contacts.items()
        if not contact.ok
    )
    reached = tuple(name for name in ticked if contacts[name].ok)

    def stopped(problem: str) -> SyncReport:
        return SyncReport(repo, Outcome.FAILED, (*unreachable, problem), (), "", contacts)

    if not reached:
        return stopped("Nothing was changed")
    rewritten = _rewritten(git, repo, branch, reached)
    if rewritten:
        return stopped(f"{rewritten}. Nothing was changed")
    # Last before the merges, so a repo that can't be synced anyway isn't given a commit.
    committed = commit_all(git, repo) if state.changes else ()
    if isinstance(committed, GitFail):
        if committed.kind == "held":
            words = f"Skipped: {committed.message}"
            return SyncReport(repo, Outcome.SKIPPED, (words,), (), "", contacts)
        return stopped(f"Can't commit: {committed.message}")
    first = (committed_words(committed),) if committed else ()
    unchanged = f"{first[0]}. Nothing else was changed" if first else "Nothing was changed"
    start = _tip(git, repo, f"refs/heads/{branch}")
    merged = Merged(start, first, ())
    for remote in pull_order(reached, winner):
        step = _merge_remote(git, repo, branch, merged, remote, winner)
        if isinstance(step, GitFail):
            return stopped(f"{step.message}. {unchanged}")
        merged = step
    backup = ""
    if merged.tip != start:
        backup = f"{BACKUP_PREFIX}{stamp}-{branch}"
        saved = git(repo, ["update-ref", backup, start])
        if saved.code != 0:
            return stopped(f"No restore point: {failure('backup', saved).message}. {unchanged}")
        problem = _move_branch(git, repo, branch, start, merged.tip)
        if problem is not None:
            git(repo, ["update-ref", "-d", backup])
            return stopped(f"{problem.message}. {unchanged}")
    pushed, refused, push_contacts = _push_all(git, repo, branch, reached)
    troubles = (*unreachable, *refused)
    return SyncReport(
        path=repo,
        outcome=Outcome.PARTIAL if troubles else Outcome.DONE,
        lines=(*merged.lines, *pushed, *troubles) or ("Already up to date",),
        overridden=merged.overridden,
        backup=backup,
        contacts={**contacts, **push_contacts},
    )


def _push_all(
    git: Git, repo: Path, branch: str, remotes: Sequence[str]
) -> tuple[tuple[str, ...], tuple[str, ...], dict[str, Contact]]:
    """Push to every remote that is behind; return the successes, the refusals and contacts."""
    tip = _tip(git, repo, f"refs/heads/{branch}")
    behind = tuple(r for r in remotes if _tip(git, repo, f"refs/remotes/{r}/{branch}") != tip)
    results = tuple((name, _push(git, repo, branch, name)) for name in behind)
    # Git records a push only for branches the clone follows, so ask the remote itself.
    contacts = {name: fetch(git, repo, name) for name, problem in results if problem is None}
    return (
        tuple(f"Pushed to {name}" for name, problem in results if problem is None),
        tuple(f"{name} refused the push: {p.message}" for name, p in results if p is not None),
        contacts,
    )
