"""Sync against real repos and remotes on disk."""

from __future__ import annotations

from pathlib import Path

import pytest

from repo_manager.git import run_git
from repo_manager.model import Outcome, Winner
from repo_manager.read import edit_remote

from .helpers import bare, g, remote_edit, save, sync, with_remotes

LOCAL, REMOTE = Winner.LOCAL, Winner.REMOTE


def tips(folder: Path, *names: str) -> set[str]:
    return {g(folder / f"{name}.git", "rev-parse", "main") for name in names}


def test_pull_then_push_everywhere(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a", "b"), {"f": "1\n"})
    new = remote_edit(tmp_path, "a", {"g": "from a\n"})
    report = sync(repo, ("a", "b"), LOCAL)
    assert report.outcome is Outcome.DONE
    assert g(repo, "rev-parse", "main") == new
    assert tips(tmp_path, "a", "b") == {new}
    assert (repo / "g").read_text() == "from a\n"
    assert g(repo, "status", "--porcelain") == ""


def test_nothing_to_do(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "1\n"})
    report = sync(repo, ("a",), LOCAL)
    assert (report.outcome, report.lines, report.backup) == (
        Outcome.DONE,
        ("Already up to date",),
        "",
    )


BODY = "".join(f"line {n}\n" for n in range(30))


@pytest.mark.parametrize("winner", [LOCAL, REMOTE])
def test_conflict_keeps_the_whole_file(tmp_path: Path, winner: Winner) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": BODY, "same": "x\n"})
    # The last line changes only on one side, yet the losing file must vanish completely.
    ours = BODY.replace("line 0\n", "OURS\n")
    theirs = BODY.replace("line 0\n", "THEIRS\n").replace("line 29\n", "extra\n")
    before = save(repo, "mine", {"f": ours, "only-ours": "o\n"})
    remote_edit(tmp_path, "a", {"f": theirs, "only-theirs": "t\n"})
    report = sync(repo, ("a",), winner)
    assert report.outcome is Outcome.DONE, report.lines
    assert (repo / "f").read_text() == (ours if winner is LOCAL else theirs)
    assert (repo / "only-ours").exists() and (repo / "only-theirs").exists()
    assert [(o.path, o.remote) for o in report.overridden] == [("f", "a")]
    assert g(repo, "rev-parse", report.backup) == before
    assert tips(tmp_path, "a") == {g(repo, "rev-parse", "main")}
    assert "f" in g(repo, "log", "-1", "--format=%b")
    assert g(repo, "status", "--porcelain") == ""


@pytest.mark.parametrize(("winner", "kept"), [(LOCAL, "ours\n"), (REMOTE, "A\n")])
def test_priority_a_beats_b(tmp_path: Path, winner: Winner, kept: str) -> None:
    repo = with_remotes(tmp_path, ("a", "b"), {"f": "0\n"})
    save(repo, "mine", {"f": "ours\n"})
    remote_edit(tmp_path, "a", {"f": "A\n"})
    remote_edit(tmp_path, "b", {"f": "B\n"})
    assert sync(repo, ("a", "b"), winner).outcome is Outcome.DONE
    assert (repo / "f").read_text() == kept
    assert len(tips(tmp_path, "a", "b")) == 1


@pytest.mark.parametrize("winner", [LOCAL, REMOTE])
def test_priority_a_beats_b_without_local_edits(tmp_path: Path, winner: Winner) -> None:
    repo = with_remotes(tmp_path, ("a", "b"), {"f": "0\n"})
    remote_edit(tmp_path, "a", {"f": "A\n"})
    remote_edit(tmp_path, "b", {"f": "B\n"})
    sync(repo, ("a", "b"), winner)
    assert (repo / "f").read_text() == "A\n"


@pytest.mark.parametrize("winner", [LOCAL, REMOTE])
@pytest.mark.parametrize("local_deletes", [True, False])
def test_edit_against_delete(tmp_path: Path, winner: Winner, local_deletes: bool) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n", "keep": "k\n"})
    save(repo, "mine", {"f": None if local_deletes else "edit\n"})
    remote_edit(tmp_path, "a", {"f": "edit\n" if local_deletes else None})
    assert sync(repo, ("a",), winner).outcome is Outcome.DONE
    deleter_wins = local_deletes == (winner is LOCAL)
    assert (repo / "f").exists() is not deleter_wins


@pytest.mark.parametrize("winner", [LOCAL, REMOTE])
def test_rename_against_edit_loses_nothing(tmp_path: Path, winner: Winner) -> None:
    repo = with_remotes(tmp_path, ("a",), {"old": BODY})
    ours = BODY.replace("line 0\n", "OURS\n")
    theirs = BODY.replace("line 0\n", "THEIRS\n")
    save(repo, "rename", {"old": None, "new": ours})
    remote_edit(tmp_path, "a", {"old": theirs})
    assert sync(repo, ("a",), winner).outcome is Outcome.DONE
    assert (repo / "new").read_text() == (ours if winner is LOCAL else theirs)
    assert not (repo / "old").exists()


@pytest.mark.parametrize("winner", [LOCAL, REMOTE])
def test_both_rename_differently(tmp_path: Path, winner: Winner) -> None:
    repo = with_remotes(tmp_path, ("a",), {"old": BODY})
    ours = BODY.replace("line 0\n", "OURS\n")
    theirs = BODY.replace("line 0\n", "THEIRS\n")
    save(repo, "rename", {"old": None, "mine": ours})
    remote_edit(tmp_path, "a", {"old": None, "yours": theirs})
    assert sync(repo, ("a",), winner).outcome is Outcome.DONE
    left = {p.name: p.read_text() for p in repo.iterdir() if p.is_file()}
    assert left == ({"mine": ours} if winner is LOCAL else {"yours": theirs})


@pytest.mark.parametrize("winner", [LOCAL, REMOTE])
def test_binary_conflict(tmp_path: Path, winner: Winner) -> None:
    repo = with_remotes(tmp_path, ("a",), {"b": "\0base"})
    save(repo, "mine", {"b": "\0ours"})
    remote_edit(tmp_path, "a", {"b": "\0theirs"})
    sync(repo, ("a",), winner)
    assert (repo / "b").read_text() == ("\0ours" if winner is LOCAL else "\0theirs")


@pytest.mark.parametrize("winner", [LOCAL, REMOTE])
def test_both_add_a_file_with_an_odd_name(tmp_path: Path, winner: Winner) -> None:
    name = 'dir/ünï "q" name.txt'
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    save(repo, "mine", {name: "ours\n"})
    remote_edit(tmp_path, "a", {name: "theirs\n"})
    report = sync(repo, ("a",), winner)
    assert report.overridden[0].path == name
    assert (repo / name).read_text() == ("ours\n" if winner is LOCAL else "theirs\n")


@pytest.mark.parametrize("winner", [LOCAL, REMOTE])
def test_file_against_folder_stops_untouched(tmp_path: Path, winner: Winner) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    before = save(repo, "mine", {"thing": "a file\n"})
    there = remote_edit(tmp_path, "a", {"thing/inside": "in a folder\n"})
    report = sync(repo, ("a",), winner)
    assert report.outcome is Outcome.FAILED
    assert g(repo, "rev-parse", "main") == before
    assert tips(tmp_path, "a") == {there}
    assert g(repo, "status", "--porcelain") == ""


@pytest.mark.parametrize("name", ["f", "untracked"])
def test_unsaved_repo_is_skipped(tmp_path: Path, name: str) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    before = g(repo, "rev-parse", "main")
    remote_edit(tmp_path, "a", {"g": "new\n"})
    (repo / name).write_text("not saved\n")
    report = sync(repo, ("a",), REMOTE)
    assert report.outcome is Outcome.SKIPPED
    assert g(repo, "rev-parse", "main") == before
    assert (repo / name).read_text() == "not saved\n"


def test_ignored_file_is_never_overwritten(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {".gitignore": "secret\n"})
    (repo / "secret").write_text("mine\n")
    before = g(repo, "rev-parse", "main")
    clone = tmp_path / "a-clone"
    remote_edit(tmp_path, "a", {".gitignore": "secret\n#\n"})
    (clone / "secret").write_text("theirs\n")
    g(clone, "add", "-f", "secret")
    g(clone, "commit", "-q", "-m", "tracked now")
    g(clone, "push", "-q", "origin", "main")
    report = sync(repo, ("a",), REMOTE)
    assert report.outcome is Outcome.FAILED
    assert (repo / "secret").read_text() == "mine\n"
    assert g(repo, "rev-parse", "main") == before
    assert g(repo, "for-each-ref", "refs/repo-manager") == ""


def test_other_branch_syncs_without_touching_files(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    g(repo, "switch", "-q", "-c", "dev")
    dev = save(repo, "dev work", {"d": "d\n"})
    new = remote_edit(tmp_path, "a", {"g": "new\n"})
    assert sync(repo, ("a",), LOCAL, branch="main").outcome is Outcome.DONE
    assert g(repo, "rev-parse", "main") == new
    assert g(repo, "rev-parse", "HEAD") == dev
    assert not (repo / "g").exists()
    assert g(repo, "status", "--porcelain") == ""
    assert "dev" not in g(tmp_path / "a.git", "branch", "--list")


def test_new_empty_remote_gets_the_branch(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    g(repo, "remote", "add", "b", str(bare(tmp_path / "b.git")))
    assert sync(repo, ("a", "b"), LOCAL).outcome is Outcome.DONE
    assert len(tips(tmp_path, "a", "b")) == 1


def test_unreachable_remote_doesnt_stop_the_other(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    g(repo, "remote", "add", "gone", str(tmp_path / "missing.git"))
    mine = save(repo, "mine", {"f": "1\n"})
    report = sync(repo, ("gone", "a"), LOCAL)
    assert report.outcome is Outcome.PARTIAL
    assert not report.contacts["gone"].ok and report.contacts["a"].ok
    assert tips(tmp_path, "a") == {mine}


def test_refused_push_is_reported_and_never_forced(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    before = tips(tmp_path, "a")
    g(tmp_path / "a.git", "config", "receive.hideRefs", "refs/heads/main")
    save(repo, "mine", {"f": "1\n"})
    report = sync(repo, ("a",), LOCAL)
    assert report.outcome is Outcome.PARTIAL
    assert "refused the push" in report.lines[-1]
    assert tips(tmp_path, "a") == before


def test_unrelated_history_stops_untouched(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    with_remotes(tmp_path / "other", ("b",), {"z": "z\n"})
    g(repo, "remote", "add", "b", str(tmp_path / "other/b.git"))
    before = g(repo, "rev-parse", "main")
    report = sync(repo, ("a", "b"), REMOTE)
    assert report.outcome is Outcome.FAILED
    assert g(repo, "rev-parse", "main") == before


def test_clone_that_follows_one_branch_still_syncs_another(tmp_path: Path) -> None:
    source = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    g(source, "push", "-q", "a", "main:dev")
    narrow = tmp_path / "narrow"
    g(tmp_path, "clone", "-q", "--single-branch", str(tmp_path / "a.git"), str(narrow))
    g(narrow, "config", "user.name", "Ann")
    g(narrow, "config", "user.email", "ann@example.com")
    g(narrow, "switch", "-q", "-c", "dev")
    mine = save(narrow, "mine", {"d": "1\n"})
    assert sync(narrow, ("origin",), LOCAL).outcome is Outcome.DONE
    assert g(narrow, "rev-parse", "refs/remotes/origin/dev") == mine


def rewrite(folder: Path, name: str, back: int) -> str:
    """Replace a remote's newest commits with one new commit, as somebody else would."""
    clone = folder / f"{name}-clone"
    if not clone.exists():
        g(folder, "clone", "-q", str(folder / f"{name}.git"), str(clone))
        g(clone, "config", "user.name", "Bob")
        g(clone, "config", "user.email", "bob@example.com")
    g(clone, "fetch", "-q")
    g(clone, "reset", "-q", "--hard", f"origin/main~{back}")
    commit = save(clone, "clean", {"clean": "yes\n"})
    g(clone, "push", "-q", "--force", "origin", "main")
    return commit


@pytest.mark.parametrize("winner", [LOCAL, REMOTE])
def test_rewritten_history_is_never_undone(tmp_path: Path, winner: Winner) -> None:
    repo = with_remotes(tmp_path, ("a", "b"), {"f": "0\n"})
    old = save(repo, "secret", {"secret": "x\n"})
    assert sync(repo, ("a", "b"), winner).outcome is Outcome.DONE
    clean = rewrite(tmp_path, "a", 1)
    report = sync(repo, ("a", "b"), winner)
    assert report.outcome is Outcome.FAILED
    assert report.lines == (
        "The history on a was rewritten, and this computer still has the old one. "
        "Nothing was changed",
    )
    assert tips(tmp_path, "a") == {clean} and tips(tmp_path, "b") == {old}
    # With this computer fixed, the other remote must not bring the old commits back either.
    g(repo, "reset", "-q", "--hard", "a/main")
    report = sync(repo, ("a", "b"), winner)
    assert "and b still has the old one" in report.lines[0]
    assert tips(tmp_path, "a") == {clean} == {g(repo, "rev-parse", "main")}
    g(repo, "push", "-q", "--force", "b", "main")
    assert sync(repo, ("a", "b"), winner).lines == ("Already up to date",)
    save(repo, "more", {"g": "1\n"})
    assert sync(repo, ("a", "b"), winner).outcome is Outcome.DONE


def test_dropped_newest_commit_is_not_pushed_again(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    first = g(repo, "rev-parse", "main")
    save(repo, "secret", {"secret": "x\n"})
    sync(repo, ("a",), LOCAL)
    g(tmp_path / "a.git", "update-ref", "refs/heads/main", first)
    assert sync(repo, ("a",), LOCAL).outcome is Outcome.FAILED
    assert tips(tmp_path, "a") == {first}
    # The way back for someone who does want the old commits.
    g(repo, "push", "-q", "--force", "a", "main")
    assert sync(repo, ("a",), LOCAL).lines == ("Already up to date",)


def test_undoing_a_sync_is_not_a_rewrite(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    new = remote_edit(tmp_path, "a", {"g": "1\n"})
    backup = sync(repo, ("a",), LOCAL).backup
    g(repo, "reset", "-q", "--hard", backup)
    assert sync(repo, ("a",), LOCAL).outcome is Outcome.DONE
    assert g(repo, "rev-parse", "main") == new


def test_moving_a_remote_to_a_server_that_is_behind(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a", "late"), {"f": "0\n"})
    g(repo, "remote", "remove", "late")
    mine = save(repo, "mine", {"f": "1\n"})
    sync(repo, ("a",), LOCAL)
    assert edit_remote(run_git, repo, "a", "home", str(tmp_path / "late.git")) is None
    assert sync(repo, ("home",), LOCAL).outcome is Outcome.DONE
    assert tips(tmp_path, "late") == {mine}
