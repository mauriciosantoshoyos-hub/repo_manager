"""Pure logic, plus scanning and reading."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from repo_manager.applog import (
    LIVE,
    Backup,
    Limits,
    Log,
    LogFile,
    backup_name,
    save_diagnostics,
    to_delete,
)
from repo_manager.commit import (
    Kind,
    Saving,
    commit_message,
    committed_words,
    looks_private,
    parse_changes,
)
from repo_manager.files import load_settings, save_settings
from repo_manager.git import git_environment, hide_login, run_git, with_login
from repo_manager.listing import Column, Order, Row, in_order, matches, next_order
from repo_manager.model import Contact, GitFail, Light, RemoteState, RepoState, Winner
from repo_manager.prefs import (
    RepoPrefs,
    Settings,
    from_json,
    match_remotes,
    sync_remotes,
    to_json,
    with_new_remote,
    with_priority,
    with_renamed_remote,
    with_saving,
    with_tick,
)
from repo_manager.read import (
    add_remote,
    edit_remote,
    fetch_all,
    read_repo,
    remote_problem,
)
from repo_manager.scan import find_repos
from repo_manager.status import remote_light, repo_light

from .helpers import g, new_repo, remote_edit, save, state_of, with_remotes


def test_scan_stops_at_repos_and_at_three_levels(tmp_path: Path) -> None:
    for name in ("top/.git", "top/inner/.git", "a/b/three/.git", "a/b/c/four/.git", "plain/x"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "linked").mkdir()
    (tmp_path / "linked/.git").write_text("gitdir: elsewhere")
    (tmp_path / "loop").symlink_to(tmp_path)
    assert find_repos(tmp_path) == (tmp_path / "a/b/three", tmp_path / "top")
    assert find_repos(tmp_path / "top") == (tmp_path / "top",)


OK = Contact(True)


def remote(
    contact: Contact | None = OK, ahead: int = 0, behind: int = 0, has: bool = True
) -> RemoteState:
    return RemoteState("r", "url", contact, has, ahead, behind)


@pytest.mark.parametrize(
    ("item", "light"),
    [
        (remote(), Light.GREEN),
        (remote(ahead=1), Light.AMBER),
        (remote(behind=1), Light.AMBER),
        (remote(has=False), Light.AMBER),
        (remote(None, ahead=1), Light.GREY),
        (remote(Contact(False, "x")), Light.GREY),
    ],
)
def test_lights(item: RemoteState, light: Light) -> None:
    clean = RepoState(Path("/r"), "main", "main", (), 0, "", (item,))
    dirty = RepoState(Path("/r"), "main", "main", (), 2, "", (item,))
    assert remote_light(item)[0] is light
    assert repo_light(clean, {"r"})[0] is light
    assert repo_light(clean, ())[0] is Light.GREEN
    assert repo_light(dirty, {"r"})[0] is Light.RED


def test_read_real_repo(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a",), {"f": "0\n", "g": "g\n"})
    g(repo, "branch", "other")
    remote_edit(tmp_path, "a", {"f": "1\n"})
    save(repo, 'mine | "odd"', {"g": "2\n"})
    contacts = fetch_all(run_git, repo)
    state = read_repo(run_git, repo, None, contacts)
    assert not isinstance(state, GitFail)
    assert (state.branch, state.changes, state.operation) == ("main", 0, "")
    assert [b.name for b in state.branches] == ["main", "other"]
    assert state.branches[0].commit.author == "Ann"
    assert (state.remotes[0].ahead, state.remotes[0].behind) == (1, 1)
    g(repo, "mv", "f", "renamed")
    (repo / "new").write_text("x")
    assert state_of(repo).changes == 2
    assert state_of(repo, "other").branch == "other"
    assert state_of(repo, "deleted").branch == "main"


def test_unfinished_merge_and_empty_and_broken(tmp_path: Path) -> None:
    repo = new_repo(tmp_path / "r")
    assert state_of(repo).branch is None
    save(repo, "one", {"f": "1"})
    (repo / ".git/MERGE_HEAD").write_text("")
    assert repo_light(state_of(repo), ())[0] is Light.RED
    (tmp_path / "bad/.git").mkdir(parents=True)
    assert isinstance(read_repo(run_git, tmp_path / "bad", None, {}), GitFail)


def test_parse_changes() -> None:
    text = "R  new\0old\0?? x\0 M y\0A  z\0AM w\0 D gone\0UU both\0"
    changes = parse_changes(text)
    assert [(c.path, c.kind.value, c.verb, c.waiting) for c in changes] == [
        ("new", "modified", "rename", False),
        ("x", "new", "add", True),
        ("y", "modified", "update", True),
        ("z", "new", "add", False),
        ("w", "new", "add", True),
        ("gone", "modified", "delete", True),
        ("both", "modified", "update", True),
    ]
    assert [c.unsettled for c in changes].count(True) == 1
    assert changes[0].old == "old"


def test_add_remote(tmp_path: Path) -> None:
    repo = new_repo(tmp_path / "r")
    assert add_remote(run_git, repo, "hub", "https://me:tok@example.com/x.git") is None
    assert state_of(repo).remotes[0].url == "https://•••@example.com/x.git"
    assert isinstance(add_remote(run_git, repo, "hub", "x"), GitFail)
    assert remote_problem("ok-1", "git@h:x", ()) == ""
    for name in ("", "-x", "a/b", "a b", "a..b", "x.lock", "taken"):
        assert remote_problem(name, "u", ("taken",))
    assert remote_problem("x", "--upload-pack=evil", ()) and remote_problem("x", "", ())


def test_logins_are_hidden() -> None:
    assert hide_login("https://tok@h/x and http://a:b@h") == "https://•••@h/x and http://•••@h"
    assert hide_login("git@github.com:me/x") == "git@github.com:me/x"


def test_environment_drops_redirects() -> None:
    env = git_environment({"GIT_DIR": "/x", "PATH": "p"}, {"A": "1"})
    assert "GIT_DIR" not in env and env["PATH"] == "p" and env["A"] == "1"


def test_prefs() -> None:
    first = match_remotes(RepoPrefs(), ("fork", "origin"))
    assert (first.order, first.ticked) == (("origin", "fork"), frozenset({"origin"}))
    assert (
        match_remotes(with_tick(first, "origin", False), ("fork", "origin")).ticked == frozenset()
    )
    added = with_new_remote(first, "lab")
    assert (added.order[-1], sync_remotes(added)) == ("lab", ("origin", "lab"))
    moved = with_priority(added, "lab", 0)
    assert moved.order == ("lab", "fork", "origin")
    assert match_remotes(moved, ("origin", "new")).order == ("origin", "new")


def test_settings_round_trip(tmp_path: Path) -> None:
    prefs = RepoPrefs(
        False,
        Winner.REMOTE,
        "dev",
        ("b", "a"),
        frozenset({"a"}),
        True,
        Saving(False, True),
        "a\nnote",
    )
    order = Order(Column.STATUS, True)
    settings = Settings("/x", 12, True, order, {"/x/r": prefs})
    path = tmp_path / "deep/settings.json"
    assert from_json(to_json(settings)) == settings
    assert save_settings(path, settings) == ""
    assert load_settings(path, datetime(2026, 1, 2)) == settings
    path.write_text("{broken")
    assert load_settings(path, datetime(2026, 1, 2, 3, 4, 5)) == Settings()
    assert (path.parent / "2026-01-02T030405-settings.json.bak").exists()
    assert from_json('{"font": "x", "repos": {"/a": 3}}') == Settings(repos={"/a": RepoPrefs()})


def test_log_limits() -> None:
    old = [Backup(f"2026-01-0{n}T000000-{LIVE}", 10, float(n)) for n in range(1, 6)]
    names = [b.name for b in old]
    assert to_delete(old, 0, Limits(backups=2), 5) == tuple(names[:3])
    assert to_delete(old, 5, Limits(folder_bytes=35), 5) == tuple(names[:2])
    assert to_delete(old, 0, Limits(days=0), 3) == tuple(names[:2])
    now = datetime(2026, 1, 1)
    first = backup_name((), now)
    assert backup_name((first,), now) == f"2026-01-01T000000-2-{LIVE}"


def test_log_rotates_and_halts(tmp_path: Path) -> None:
    log = Log(LogFile(tmp_path / "logs", Limits(file_bytes=300, backups=2)))
    for _ in range(30):
        log.info("app.start", "hello", detail="x" * 50)
        log.debug("app.start", "not shown")
    files = sorted(p.name for p in (tmp_path / "logs").iterdir())
    assert len(files) == 3 and "not shown" not in (tmp_path / "logs" / LIVE).read_text()
    assert isinstance(save_diagnostics(tmp_path / "logs", "v", datetime.now()), Path)
    (tmp_path / "blocked").write_text("a file, not a folder")
    broken = LogFile(tmp_path / "blocked", Limits())
    assert broken.halted
    (tmp_path / "blocked").unlink()
    assert broken.clean() and not broken.halted


def test_hidden_logins_stay_with_their_server() -> None:
    saved = "https://me:tok@example.com/x.git"
    assert with_login("https://•••@example.com/y.git", saved) == "https://me:tok@example.com/y.git"
    assert with_login("https://•••@evil.com/x.git", saved) is None
    assert with_login("https://•••@example.com/x", "git@example.com:x") is None
    assert with_login("git@h:x", saved) == "git@h:x"
    old = remote_with("https://•••@example.com/x.git")
    assert remote_problem("r", "https://•••@example.com/y.git", ("r",), old) == ""
    assert remote_problem("r", "https://•••@other.com/y.git", ("r",), old)
    assert remote_problem("taken", "u", ("r", "taken"), old)


def remote_with(address: str) -> RemoteState:
    return RemoteState("r", address, None, True, 0, 0, address)


def test_edit_remote(tmp_path: Path) -> None:
    repo = with_remotes(tmp_path, ("a", "b"), {"f": "0\n"})
    saved = "https://me:tok@example.com/x.git"
    g(repo, "remote", "set-url", "a", saved)
    assert edit_remote(run_git, repo, "a", "a", "https://•••@example.com/y.git") is None
    assert g(repo, "remote", "get-url", "a") == "https://me:tok@example.com/y.git"
    assert isinstance(edit_remote(run_git, repo, "a", "b", "elsewhere"), GitFail)
    assert g(repo, "remote", "get-url", "a") == "https://me:tok@example.com/y.git"
    assert edit_remote(run_git, repo, "a", "c", "elsewhere") is None
    assert g(repo, "remote").split() == ["b", "c"]
    assert g(repo, "remote", "get-url", "c") == "elsewhere"
    g(repo, "config", "remote.c.pushurl", "https://t@h/p")
    assert state_of(repo).remotes[1].push_url == "https://•••@h/p"
    g(repo, "config", "url.https://long.example/.insteadOf", "short:")
    assert edit_remote(run_git, repo, "c", "c", "short:x") is None
    state = state_of(repo).remotes[1]
    assert (state.address, state.url) == ("short:x", "https://long.example/x")


def test_rename_keeps_place_and_tick() -> None:
    prefs = RepoPrefs(order=("a", "b"), ticked=frozenset({"a"}))
    assert with_renamed_remote(prefs, "a", "z") == RepoPrefs(
        order=("z", "b"), ticked=frozenset({"z"})
    )
    assert with_renamed_remote(prefs, "b", "z").ticked == {"a"}


def row(name: str, light: Light = Light.GREEN, *remotes: str, winner: Winner = Winner.LOCAL) -> Row:
    status = {Light.RED: "2 unsaved or untracked files", Light.GREEN: "Up to date"}
    about = ("git@github.com:me/x.git", "GitHub", "private")
    place = f"web/{name}"
    return Row(Path(name), name, place, remotes, winner, light, status.get(light, ""), about)


def names(rows: tuple[Row, ...]) -> str:
    return " ".join(item.name for item in rows)


def test_sorting() -> None:
    rows = (
        row("b", Light.GREEN, "origin", winner=Winner.REMOTE),
        row("A", Light.AMBER, "github", "origin"),
        row("d", Light.RED),
        row("c", Light.GREEN, "github"),
    )
    assert names(in_order(rows, Order())) == "A b c d"
    assert names(in_order(rows, Order(Column.NAME, True))) == "d c b A"
    assert names(in_order(rows, Order(Column.STATUS))) == "d A b c"
    # Equal rows stay in order of name even backwards.
    assert names(in_order(rows, Order(Column.STATUS, True))) == "b c A d"
    assert names(in_order(rows, Order(Column.REMOTES))) == "d c A b"
    assert names(in_order(rows, Order(Column.CONFLICTS))) == "A c d b"
    assert next_order(Order(), Column.NAME) == Order(Column.NAME, True)
    assert next_order(Order(Column.NAME, True), Column.NAME) == Order()
    assert next_order(Order(Column.NAME, True), Column.STATUS) == Order(Column.STATUS)


def test_filter() -> None:
    item = row("Weather", Light.RED, "origin", "nas")
    for wanted in ("", "weath", "WEB/w", "nas", "unsaved", "github private"):
        assert matches(item, wanted), wanted
    for wanted in ("weather gitlab", "public", "up to date"):
        assert not matches(item, wanted), wanted


def test_odd_saved_order() -> None:
    for text in ('{"order": 3}', '{"order": {"column": "nope"}}', "{}"):
        assert from_json(text) == Settings()


def test_commit_messages() -> None:
    few = parse_changes(" M docs/a.md\0?? src/b.py\0 M c\0 D d\0")
    title, _, *body = commit_message(few).splitlines()
    assert title == "Update a.md, c; add b.py; delete d"
    assert body == ["update docs/a.md", "add src/b.py", "update c", "delete d"]
    assert committed_words(few) == "Committed 3 modified and 1 new file"
    many = parse_changes("".join(f"?? a-rather-long-name-{n}\0" for n in range(60)))
    lines = commit_message(many).splitlines()
    assert lines[0] == "Add 60 files" and lines[-1] == "and 10 more"
    assert committed_words(many[:1]) == "Committed 1 new file"


def test_private_names() -> None:
    for path in (".env", "a/.env.local", "id_ed25519", "x/server.KEY", "c.pem", "p.kdbx"):
        assert looks_private(path), path
    for path in (".env.example", "id_ed25519.pub", "keys.py", "env", "monkey", ".environment"):
        assert not looks_private(path), path


def test_saving_is_on_unless_turned_off() -> None:
    assert from_json('{"repos": {"/a": {}}}') == Settings(repos={"/a": RepoPrefs()})
    assert RepoPrefs().saving == Saving(True, True)
    assert with_saving(RepoPrefs(), Kind.NEW, False).saving == Saving(True, False)
