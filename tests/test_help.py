"""The help: its text, its links, its fixes on real repos, and the page itself."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

from repo_manager import helptext
from repo_manager.commit import Saving
from repo_manager.git import run_git
from repo_manager.helptext import (
    Item,
    Paragraph,
    Picture,
    Snippet,
    Topic,
    parse_help,
    to_html,
    topic_for,
)
from repo_manager.model import GitFail, Outcome, Winner
from repo_manager.read import fetch, read_repo

from .helpers import bare, g, new_repo, remote_edit, save, sync, with_remotes

HELP = Path(__file__).parent.parent / "repo_manager/help/help.md"
TOPICS = parse_help(HELP.read_text(encoding="utf-8"))


def test_parse() -> None:
    text = (
        "# Part {#a}\nOne\ntwo.\n\n## Topic {#b}\n1. Do\n   this\n\n"
        "```\ncd x\n\n- y\n```\n[[pic]]\n- z"
    )
    assert parse_help(text) == (
        Topic("a", "Part", 1, (Paragraph("One two."),)),
        Topic(
            "b",
            "Topic",
            2,
            (Item("1.", "Do this"), Snippet("cd x\n\n- y"), Picture("pic"), Item("•", "z")),
        ),
    )


def test_html_is_safe_and_leaves_code_alone() -> None:
    made = to_html("<b> **x** `a **b** <c>` [y](#z)", "#111")
    assert made.startswith('&lt;b&gt; <span style="font-weight: 600">x</span> ')
    assert "a **b** &lt;c&gt;" in made and '<a href="#z">y</a>' in made


def test_every_link_and_problem_leads_somewhere() -> None:
    keys = [topic.key for topic in TOPICS]
    assert len(keys) == len(set(keys))
    links = re.findall(r"\]\(#([a-z0-9-]+)\)", HELP.read_text(encoding="utf-8"))
    assert set(links) | {topic for _, topic in helptext._PROBLEMS} <= set(keys)
    assert [t.title for t in TOPICS if t.level == 1][-1] == "Git 101"


@pytest.mark.parametrize(
    ("message", "topic"),
    [
        ("Can't merge github: fatal: refusing to merge unrelated histories", "unrelated"),
        ("The history on github was rewritten, and gitea still has the old one", "rewritten"),
        ("Skipped: 2 unsaved or untracked files", "unsaved"),
        ("Skipped: an unfinished merge is in the way", "unfinished"),
        ("git@github.com: Permission denied (publickey). fatal: Could not read", "login"),
        ("fatal: could not read Username for 'https://x': terminal prompts disabled", "login"),
        ("remote: Permission to a/b.git denied to me. fatal: unable to access", "no-rights"),
        ("Host key verification failed. fatal: Could not read from remote", "host-key"),
        ("ssh: Could not resolve hostname nas: Name or service not known", "offline"),
        ("remote: Repository not found. fatal: repository 'x' not found", "not-found"),
        ("remote: error: GH006: Protected branch update failed", "protected"),
        ("remote: error: GH013: Repository rule violations. Push protection", "push-protection"),
        ("remote: error: File a is 120 MB; this exceeds GitHub's file size limit", "too-big"),
        ("! [rejected] main -> main (fetch first)", "rejected"),
        ("Unable to create '/r/.git/index.lock': File exists.", "lock"),
        ("Already up to date", ""),
    ],
)
def test_problems_are_recognized(message: str, topic: str) -> None:
    assert topic_for(message) == topic


# The fixes themselves, run exactly as the help gives them.


def fix(key: str, holding: str, repo: Path, **names: str) -> None:
    """Run the one snippet of a topic that holds some text, with the example names changed."""
    blocks = next(topic.blocks for topic in TOPICS if topic.key == key)
    found = [b.text for b in blocks if isinstance(b, Snippet) and holding in b.text]
    assert len(found) == 1, found
    script = found[0].replace("~/projects/my-repo", str(repo))
    for old, new in names.items():
        script = script.replace(old.replace("_", "-"), new)
    home = repo.parent / "home"
    home.mkdir(exist_ok=True)
    # Some fixes change the user's own git settings, so they get a file of their own to change.
    env = {
        **os.environ,
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_EDITOR": "true",
    }
    done = subprocess.run(
        ["bash", "-e", "-c", script], cwd=repo, env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


def strangers(folder: Path) -> Path:
    """Make a repo whose remote has a different project, and check that Sync refuses it."""
    repo = with_remotes(folder / "mine", (), {"f": "mine\n"})
    with_remotes(folder / "theirs", ("origin",), {"readme": "theirs\n"})
    g(repo, "remote", "add", "origin", str(folder / "theirs/origin.git"))
    report = sync(repo, ("origin",), Winner.LOCAL)
    assert report.outcome is Outcome.FAILED
    assert topic_for("; ".join(report.lines)) == "unrelated"
    return repo


def is_synced(repo: Path) -> bool:
    report = sync(repo, ("origin",), Winner.LOCAL)
    return report.outcome is Outcome.DONE and report.lines == ("Already up to date",)


def test_unrelated_take_the_remote(tmp_path: Path) -> None:
    repo = strangers(tmp_path)
    fix("unrelated", "git log", repo)
    fix("unrelated", "cp -a", repo)
    assert [p.name for p in repo.iterdir() if p.is_file()] == ["readme"]
    assert (repo.parent / "home/my-repo-backup/f").exists()
    assert is_synced(repo)


def test_unrelated_keep_mine(tmp_path: Path) -> None:
    repo = strangers(tmp_path)
    fix("unrelated", "--force", repo)
    assert is_synced(repo) and not (repo / "readme").exists()


def test_unrelated_join(tmp_path: Path) -> None:
    repo = strangers(tmp_path)
    fix("unrelated", "--allow-unrelated", repo)
    assert (repo / "readme").exists() and (repo / "f").exists()
    assert sync(repo, ("origin",), Winner.LOCAL).outcome is Outcome.DONE


@pytest.mark.parametrize(
    ("winner", "parent"),
    [(Winner.LOCAL, "HEAD^2"), (Winner.REMOTE, "HEAD^1")],
)
def test_bring_back_the_dropped_version(tmp_path: Path, winner: Winner, parent: str) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    save(repo, "mine", {"f": "mine\n"})
    remote_edit(tmp_path, "origin", {"f": "theirs\n"})
    sync(repo, ("origin",), winner)
    fix("wrong-side", parent, repo, **{"path/to/file": "f"})
    assert (repo / "f").read_text() == ("theirs\n" if winner is Winner.LOCAL else "mine\n")
    fix("wrong-side", "git commit", repo)
    assert sync(repo, ("origin",), winner).outcome is Outcome.DONE


def test_undo_a_sync(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    before = g(repo, "rev-parse", "HEAD")
    remote_edit(tmp_path, "origin", {"f": "1\n"})
    backup = sync(repo, ("origin",), Winner.LOCAL).backup
    fix("undo", "for-each-ref", repo)
    fix("undo", "reset", repo, **{"refs/repo_manager/backup/2026_01_31T093000_main": backup})
    assert g(repo, "rev-parse", "HEAD") == before


def test_unsaved(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    (repo / "f").write_text("1\n")
    (repo / "debug.log").write_text("x\n")
    fix("unsaved", "stash", repo)
    fix("unsaved", "restore", repo, **{"path/to/file": "f"})
    assert (repo / "f").read_text() == "0\n"
    fix("unsaved", "gitignore", repo)
    assert g(repo, "status", "--porcelain") == ""
    (repo / "f").write_text("2\n")
    fix("unsaved", "git add -A", repo)
    assert sync(repo, ("origin",), Winner.LOCAL).outcome is Outcome.DONE


def test_held_back(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    (repo / ".env").write_text("x\n")
    report = sync(repo, ("origin",), Winner.LOCAL, None, Saving())
    assert topic_for("; ".join(report.lines)) == "held-back"
    fix("held-back", "git add", repo)
    g(repo, "rm", "-q", "--cached", ".env")
    fix("held-back", "gitignore", repo)
    assert sync(repo, ("origin",), Winner.LOCAL, None, Saving()).outcome is Outcome.DONE
    assert g(repo, "ls-files").split() == [".gitignore", "f"]


def test_unfinished_merge(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    save(repo, "mine", {"f": "mine\n"})
    remote_edit(tmp_path, "origin", {"f": "theirs\n"})
    g(repo, "fetch", "-q", "origin")
    assert run_git(repo, ["merge", "origin/main"]).code != 0
    report = sync(repo, ("origin",), Winner.LOCAL)
    assert topic_for("; ".join(report.lines)) == "unfinished"
    (repo / "f").write_text("both\n")
    fix("unfinished", "git commit", repo)
    assert sync(repo, ("origin",), Winner.LOCAL).outcome is Outcome.DONE


@pytest.mark.parametrize("mine_is_a_folder", [True, False])
def test_clash(tmp_path: Path, mine_is_a_folder: bool) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    file, inside = {"notes": "a file\n"}, {"notes/a": "in a folder\n"}
    save(repo, "mine", dict(inside if mine_is_a_folder else file))
    remote_edit(tmp_path, "origin", dict(file if mine_is_a_folder else inside))
    report = sync(repo, ("origin",), Winner.LOCAL)
    assert topic_for("; ".join(report.lines)) == "clash"
    fix("clash", "git mv", repo)
    assert sync(repo, ("origin",), Winner.LOCAL).outcome is Outcome.DONE
    assert (repo / "notes").exists() and (repo / "notes-old").exists()


def test_file_in_the_way(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin",), {".gitignore": "settings.local\n"})
    (repo / "settings.local").write_text("same\n")
    clone = tmp_path / "origin-clone"
    remote_edit(tmp_path, "origin", {"x": "x\n"})
    (clone / "settings.local").write_text("same\n")
    g(clone, "add", "-f", "settings.local")
    g(clone, "commit", "-q", "-m", "tracked")
    g(clone, "push", "-q", "origin", "main")
    report = sync(repo, ("origin",), Winner.LOCAL)
    assert topic_for("; ".join(report.lines)) == "overwritten", report.lines
    fix("overwritten", "mv ", repo)
    assert sync(repo, ("origin",), Winner.LOCAL).outcome is Outcome.DONE
    fix("overwritten", "diff", repo)


def test_too_big_in_the_last_commit(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    save(repo, "big", {"big-file.zip": "big\n", "g": "g\n"})
    fix("too-big", "--cached", repo)
    assert (repo / "big-file.zip").exists()
    assert "big-file.zip" not in g(repo, "log", "--all", "--name-only", "--format=", "main")
    assert g(repo, "status", "--porcelain") == ""


def test_branch_names(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    g(repo, "branch", "-m", "main", "master")
    fix("main-master", "ls-remote", repo)
    fix("main-master", "branch -m", repo)
    assert is_synced(repo)


def test_deleted_branch(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    g(repo, "switch", "-q", "-c", "old-branch")
    g(repo, "push", "-q", "origin", "old-branch")
    fix("deleted-branch", "branch -d", repo)
    assert "old-branch" not in g(repo, "branch", "-a")


def test_detached(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    g(repo, "switch", "-q", "--detach")
    fix("detached", "switch main", repo)
    g(repo, "switch", "-q", "--detach")
    fix("detached", "switch -c", repo)
    assert g(repo, "branch", "--show-current") == "my-new-branch"


def test_shallow(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    save(repo, "two", {"f": "2\n"})
    g(repo, "push", "-q", "origin", "main")
    thin = tmp_path / "thin"
    g(tmp_path, "clone", "-q", "--depth=1", f"file://{tmp_path}/origin.git", str(thin))
    fix("shallow", "--unshallow", thin)
    assert g(thin, "rev-list", "--count", "HEAD") == "2"


def test_identity_and_lock_and_first_commit(tmp_path: Path) -> None:
    repo = new_repo(tmp_path / "r")
    (repo / "f").write_text("x")
    fix("identity", "user.name", repo)
    assert "Your Name" in (tmp_path / "home/.gitconfig").read_text()
    (repo / ".git/index.lock").write_text("")
    held = run_git(repo, ["add", "-A"])
    assert topic_for(held.err) == "lock"
    fix("lock", "index.lock", repo)
    fix("no-commits", "First commit", repo)
    assert g(repo, "log", "--format=%s") == "First commit"


def test_git_messages_name_the_real_reason(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin",), {"f": "0\n"})
    g(repo, "remote", "add", "gone", str(tmp_path / "missing.git"))
    assert topic_for(fetch(run_git, repo, "gone").message) == "not-found"
    g(repo, "remote", "add", "far", "https://127.0.0.1:1/x.git")
    assert topic_for(fetch(run_git, repo, "far").message) == "offline"
    # A stand-in for ssh, whose own complaint comes before git's vaguer one.
    g(repo, "remote", "add", "locked", "git@example.com:x")
    complaint = "git@example.com: Permission denied (publickey)."
    g(repo, "config", "core.sshCommand", f"bash -c 'echo \"{complaint}\" >&2; exit 255'")
    assert topic_for(fetch(run_git, repo, "locked").message) == "login"


def test_merges_in_a_terminal(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, (), {"f": "0\n"})
    fix("use-branches", "switch -c", repo)
    save(repo, "try", {"g": "1\n"})
    fix("use-branches", "git merge", repo)
    assert (repo / "g").exists() and g(repo, "branch", "--format=%(refname:short)") == "main"
    g(repo, "remote", "add", "origin", str(bare(tmp_path / "o.git")))
    assert not isinstance(read_repo(run_git, repo, None, {}), GitFail)


def test_rewritten_history(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("origin", "other"), {"f": "0\n"})
    first = g(repo, "rev-parse", "main")
    save(repo, "secret", {"secret": "x\n"})
    both = ("origin", "other")
    sync(repo, both, Winner.LOCAL)
    g(tmp_path / "origin.git", "update-ref", "refs/heads/main", first)
    assert topic_for("; ".join(sync(repo, both, Winner.LOCAL).lines)) == "rewritten"
    fix("rewritten", "git log", repo)
    fix("rewritten", "cp -a", repo)
    fix("rewritten", "--force other", repo)
    assert sync(repo, both, Winner.LOCAL).lines == ("Already up to date",)
    assert g(tmp_path / "other.git", "rev-parse", "main") == first
