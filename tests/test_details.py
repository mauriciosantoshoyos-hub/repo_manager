"""What the status and log windows list, read from real repos."""

from __future__ import annotations

from pathlib import Path

from repo_manager.details import Details, Entry, entry_text, read_details, read_log
from repo_manager.git import run_git
from repo_manager.model import GitFail

from .helpers import g, new_repo, remote_edit, save, state_of, with_remotes


def status(repo: Path, branch: str | None = None) -> Details:
    details = read_details(run_git, state_of(repo, branch))
    assert not isinstance(details, GitFail)
    return details


def log(repo: Path) -> Details:
    details = read_log(run_git, state_of(repo))
    assert not isinstance(details, GitFail)
    return details


def labels(details: Details) -> dict[str, list[str]]:
    return {group.title: [entry.label for entry in group.entries] for group in details.groups}


def text(repo: Path, details: Details, label: str) -> str:
    found = [e for group in details.groups for e in group.entries if label in e.label]
    assert len(found) == 1, found
    return entry_text(run_git, repo, found[0])


def test_status_lists_every_kind_of_change(tmp_path: Path) -> None:
    files = {"f": "0\n", "old": "text\n" * 9, "gone": "gone\n", "t *": "0\n"}
    repo = with_remotes(tmp_path, ("a",), files)
    save(repo, "mine", {"m": "m\n"})
    remote_edit(tmp_path, "a", {"r": "r\n"})
    g(repo, "fetch", "-q", "a")
    (repo / "f").write_text("set aside\n")
    g(repo, "stash", "-q")
    (repo / "f").write_text("1\n")
    (repo / "t *").write_text("1\n")
    (repo / "gone").unlink()
    g(repo, "mv", "old", "renamed")
    (repo / "d").mkdir()
    (repo / "d/\u00fc new").write_text("fresh\n")
    (repo / "ready").write_text("ready\n")
    g(repo, "add", "ready")
    details = status(repo)
    shown = labels(details)
    assert details.about == "Your files are on main."
    assert shown["Modified"] == ["f", "t *"]
    assert shown["Renamed"] == ["old is now renamed  (staged)"]
    assert shown["Deleted"] == ["gone"]
    assert sorted(shown["New"]) == ["d/\u00fc new", "ready  (staged)"]
    assert [x.endswith("Ann: mine") for x in shown["To push to a"]] == [True]
    assert [x.endswith("edit on a") for x in shown["To pull from a"]] == [True]
    assert len(shown["Set aside (stash)"]) == 1
    assert "-0\n+1\n" in text(repo, details, "t *")
    assert "+fresh" in text(repo, details, "new") and "+ready" in text(repo, details, "ready")
    assert "rename from old" in text(repo, details, "renamed")
    assert "-gone" in text(repo, details, "gone")
    assert "+m" in text(repo, details, "Ann: mine")
    assert "+set aside" in text(repo, details, "stash@{0}")


def test_status_of_a_clean_repo_and_another_branch(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    assert status(repo).groups == ()
    g(repo, "branch", "dev")
    assert status(repo, "dev").about == (
        "Your files are on main, but dev is the branch picked for Sync."
    )


def test_status_before_the_first_commit(tmp_path: Path) -> None:
    repo = new_repo(tmp_path / "r")
    (repo / "f").write_text("x\n")
    g(repo, "add", "f")
    details = status(repo)
    assert labels(details) == {"New": ["f  (staged)"]}
    assert "+x" in text(repo, details, "f")
    assert log(repo).groups == ()


def test_odd_files_can_be_shown(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, (), {"f": "0\n"})
    (repo / "binary").write_bytes(bytes(range(256)))
    (repo / "latin").write_bytes(b"caf\xe9\n")
    (repo / "empty").write_text("")
    (repo / "big").write_text("line\n" * 200_000)
    save(new_repo(repo / "inner"), "one", {"x": "x"})
    details = status(repo)
    assert "Binary files" in text(repo, details, "binary")
    assert "caf\ufffd" in text(repo, details, "latin")
    assert "new file" in text(repo, details, "empty")
    assert text(repo, details, "big").endswith("too long to show here.")
    assert "a repo inside this one" in text(repo, details, "inner/")


def test_log_goes_by_day_and_marks_remotes(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n"})
    save(repo, "second | <b>", {"f": "1\n"})
    details = log(repo)
    assert details.about == "Every commit on main."
    entries: list[Entry] = [entry for group in details.groups for entry in group.entries]
    assert "Ann: second | <b>  [main]" in entries[0].label
    assert "Ann: first  [a/main]" in entries[1].label
    assert "-0\n+1" in entry_text(run_git, repo, entries[0])
