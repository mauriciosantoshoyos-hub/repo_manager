"""Sync committing files first, against real repos."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from repo_manager.commit import TOO_BIG, Saving
from repo_manager.git import run_git
from repo_manager.helptext import topic_for
from repo_manager.model import Outcome, SyncReport, Winner

from .helpers import g, new_repo, remote_edit, save, state_of, sync, with_remotes

BOTH, MODIFIED, NEW = Saving(), Saving(True, False), Saving(False, True)


def synced(repo: Path, saving: Saving = BOTH, branch: str | None = None) -> SyncReport:
    return sync(repo, ("a",), Winner.LOCAL, branch, saving)


def start(folder: Path) -> Path:
    files = {"f": "0\n", "old": "old text\n" * 9, "gone": "gone\n"}
    return with_remotes(folder, ("a",), files)


def on_remote(folder: Path) -> set[str]:
    listed = g(folder / "a.git", "ls-tree", "-r", "-z", "--name-only", "main")
    return set(listed.split("\0")) - {""}


def test_modified_and_new_files_are_committed_and_sent(tmp_path: Path) -> None:
    repo = start(tmp_path)
    remote_edit(tmp_path, "a", {"theirs": "t\n"})
    odd = 'new dir/\u00fc "q" *.txt'
    (repo / "f").write_text("1\n")
    (repo / "gone").unlink()
    (repo / "new dir").mkdir()
    (repo / odd).write_text("new\n")
    (repo / "# hash").write_text("new\n")
    g(repo, "mv", "old", "renamed")
    state = state_of(repo)
    assert (state.changes, state.new) == (5, 2)
    report = synced(repo)
    assert report.outcome is Outcome.DONE, report.lines
    assert report.lines[0] == "Committed 3 modified and 2 new files"
    assert on_remote(tmp_path) == {"f", "renamed", "theirs", odd, "# hash"}
    assert g(repo, "status", "--porcelain") == ""
    message = g(repo, "log", "-1", "--format=%B", "--author=Ann", "--no-merges")
    assert "add # hash" in message and "delete gone" in message


@pytest.mark.parametrize(("saving", "blocked"), [(MODIFIED, "new"), (NEW, "modified")])
def test_an_unticked_kind_keeps_the_repo_out(tmp_path: Path, saving: Saving, blocked: str) -> None:
    repo = start(tmp_path)
    before = g(repo, "rev-parse", "main")
    (repo / "f").write_text("1\n")
    (repo / "n").write_text("1\n")
    report = synced(repo, saving)
    assert report.outcome is Outcome.SKIPPED
    assert f"and {blocked} files aren't ticked" in report.lines[0]
    assert topic_for(report.lines[0]) == "unsaved"
    assert g(repo, "rev-parse", "main") == before
    if blocked == "modified":
        g(repo, "restore", "f")
    else:
        (repo / "n").unlink()
    assert synced(repo, saving).outcome is Outcome.DONE
    assert g(repo, "status", "--porcelain") == ""


@pytest.mark.parametrize("name", [".env", "deploy/server.key"])
def test_private_files_are_left_for_the_user(tmp_path: Path, name: str) -> None:
    repo = start(tmp_path)
    (repo / "f").write_text("1\n")
    (repo / name).parent.mkdir(exist_ok=True)
    (repo / name).write_text("password\n")
    report = synced(repo)
    assert report.outcome is Outcome.SKIPPED and f"{name} looks private" in report.lines[0]
    assert topic_for(report.lines[0]) == "held-back"
    assert g(repo, "diff", "--cached", "--name-only") == ""
    assert name not in on_remote(tmp_path)
    # Staging it by hand is how the user says that it is fine.
    g(repo, "add", name)
    assert synced(repo).outcome is Outcome.DONE
    assert name in on_remote(tmp_path)


def test_ignored_files_stay_out(tmp_path: Path) -> None:
    repo = start(tmp_path)
    (repo / ".env").write_text("password\n")
    (repo / ".gitignore").write_text(".env\n")
    assert synced(repo).outcome is Outcome.DONE
    assert ".gitignore" in on_remote(tmp_path) and ".env" not in on_remote(tmp_path)


def test_huge_files_and_inner_repos_are_left_for_the_user(tmp_path: Path) -> None:
    repo = start(tmp_path)
    with open(repo / "video", "wb") as file:
        file.truncate(TOO_BIG + 1)
    assert "video is over 100 MB" in synced(repo).lines[0]
    (repo / "video").unlink()
    inner = new_repo(repo / "inner")
    save(inner, "one", {"x": "x"})
    report = synced(repo)
    assert "inner/ is a repo inside this one" in report.lines[0]
    assert topic_for(report.lines[0]) == "held-back"
    assert g(repo, "diff", "--cached", "--name-only") == ""


def test_only_the_checked_out_branch_gets_commits(tmp_path: Path) -> None:
    repo = start(tmp_path)
    g(repo, "switch", "-q", "-c", "dev")
    (repo / "f").write_text("for dev\n")
    report = synced(repo, branch="main")
    assert report.outcome is Outcome.SKIPPED
    assert "on dev, but main is the branch picked here" in report.lines[0]
    assert (repo / "f").read_text() == "for dev\n"


def test_conflict_marks_are_never_committed(tmp_path: Path) -> None:
    repo = start(tmp_path)
    (repo / "f").write_text("mine\n")
    g(repo, "stash", "-q")
    save(repo, "other", {"f": "other\n"})
    assert run_git(repo, ["stash", "pop"]).code != 0
    report = synced(repo)
    assert report.outcome is Outcome.SKIPPED
    assert report.lines == ("Skipped: 1 file with an unsettled conflict",)
    assert topic_for(report.lines[0]) == "unfinished"


def test_a_failing_hook_stops_the_sync(tmp_path: Path) -> None:
    repo = start(tmp_path)
    before = g(repo, "rev-parse", "main")
    hook = repo / ".git/hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f"#!{shutil.which('bash')}\necho 'tests are failing' >&2\nexit 1\n")
    hook.chmod(0o755)
    (repo / "f").write_text("1\n")
    report = synced(repo)
    assert report.outcome is Outcome.FAILED
    assert report.lines == ("Can't commit: tests are failing",)
    assert g(repo, "rev-parse", "main") == before == g(tmp_path / "a.git", "rev-parse", "main")


def test_nothing_is_committed_when_no_remote_answers(tmp_path: Path) -> None:
    repo = start(tmp_path)
    before = g(repo, "rev-parse", "main")
    g(repo, "remote", "set-url", "a", str(tmp_path / "missing.git"))
    (repo / "f").write_text("1\n")
    assert synced(repo).outcome is Outcome.FAILED
    assert g(repo, "rev-parse", "main") == before and (repo / "f").read_text() == "1\n"


def test_a_failed_merge_says_that_files_were_committed(tmp_path: Path) -> None:
    repo = start(tmp_path)
    remote_edit(tmp_path, "a", {"thing/inside": "x\n"})
    (repo / "thing").write_text("a file\n")
    report = synced(repo)
    assert report.outcome is Outcome.FAILED
    assert report.lines[0].endswith("Committed 1 new file. Nothing else was changed")
    assert g(repo, "status", "--porcelain") == ""


def test_conflicts_use_the_fresh_commit_and_can_be_undone(tmp_path: Path) -> None:
    repo = start(tmp_path)
    remote_edit(tmp_path, "a", {"f": "theirs\n"})
    (repo / "f").write_text("mine\n")
    report = sync(repo, ("a",), Winner.REMOTE, None, BOTH)
    assert (repo / "f").read_text() == "theirs\n"
    assert g(repo, "show", f"{report.backup}:f") == "mine"
