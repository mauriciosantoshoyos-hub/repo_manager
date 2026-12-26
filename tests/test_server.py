"""Working out a remote's server and who can read it."""

from __future__ import annotations

import threading
from collections.abc import Iterator, Mapping
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from repo_manager.model import Contact, RemoteState
from repo_manager.server import (
    Access,
    Address,
    Answer,
    Host,
    Seen,
    Server,
    guess_host,
    look_up,
    parse_address,
    seen,
    seen_words,
    ssh_name,
    web_addresses,
    web_get,
)

GIT = "application/x-git-upload-pack-advertisement"
OPEN = Answer(200, GIT)
LOGIN = Answer(401, realm='Basic realm="Something"')
GITEA = Answer(200, "application/json", "", '{"version":"1.22.3"}')
FORGEJO = Answer(200, "application/json", "", '{"version":"9.0.0+gitea-1.22.0"}')


@pytest.mark.parametrize(
    ("url", "expected", "host"),
    [
        ("git@github.com:me/x.git", Address("ssh", "github.com", "", "me/x.git"), Host.GITHUB),
        ("https://•••@GitHub.com/me/x/", Address("https", "github.com", "", "me/x"), Host.GITHUB),
        ("ssh://git@nas:222/me/x.git", Address("ssh", "nas", "222", "me/x.git"), Host.SERVER),
        ("http://[::1]:3000/me/x", Address("http", "[::1]", "3000", "me/x"), Host.SERVER),
        ("gitea.home:me/x", Address("ssh", "gitea.home", "", "me/x"), Host.GITEA),
        ("/srv/a:b/x.git", Address("file", "", "", "/srv/a:b/x.git"), Host.FOLDER),
        ("../x", Address("file", "", "", "../x"), Host.FOLDER),
        ("file:///srv/x", Address("file", "", "", "srv/x"), Host.FOLDER),
        ("ext::sh -c x", Address("other", "?", "", ""), Host.SERVER),
    ],
)
def test_addresses(url: str, expected: Address, host: Host) -> None:
    assert parse_address(url) == expected
    assert guess_host(expected) is host


def test_where_to_look() -> None:
    assert web_addresses(parse_address("git@github.com:me/x.git")) == (
        ("https://github.com/me/x.git", True),
    )
    assert web_addresses(parse_address("ssh://git@nas:222/me/a b")) == (
        ("https://nas/me/a%20b", False),
        ("http://nas:3000/me/a%20b", False),
    )
    assert web_addresses(parse_address("/srv/x")) == ()
    assert web_addresses(parse_address("ext::x")) == ()


def find(url: str, answers: Mapping[str, Answer]) -> Server:
    """Look an address up on a pretend web, where "work" is an ssh name for GitHub."""
    names = {"work": "github.com"}
    refs = "/info/refs?service=git-upload-pack"
    return look_up(
        url,
        lambda asked: answers.get(asked.removesuffix(refs), Answer(0)),
        lambda host: names.get(host, host),
    )


def test_look_up() -> None:
    hub = "https://github.com/me/x"
    assert find("git@github.com:me/x", {hub: OPEN}) == Server(Host.GITHUB, Access.OPEN)
    assert find("work:me/x", {hub: LOGIN}) == Server(Host.GITHUB, Access.LOGIN)
    assert find(hub, {}) == Server(Host.GITHUB, Access.UNKNOWN)
    assert find("/srv/x", {}) == Server(Host.FOLDER, Access.UNKNOWN)
    nas = "http://nas:3000"
    private = {f"{nas}/me/x": LOGIN, f"{nas}/api/v1/version": GITEA}
    assert find("git@nas:me/x", private) == Server(Host.GITEA, Access.LOGIN)
    below = {"https://h/git/me/x": OPEN, "https://h/git/api/v1/version": FORGEJO}
    assert find("https://h/git/me/x", below) == Server(Host.FORGEJO, Access.OPEN)


def test_an_unrelated_website_proves_nothing() -> None:
    # A router page, a login wall or a missing page at a guessed address isn't our repo.
    for answer in (Answer(200, "text/html"), LOGIN, Answer(404)):
        assert find("git@nas:me/x", {"https://nas/me/x": answer}).access is Access.UNKNOWN


def remote(name: str, ok: bool = True) -> RemoteState:
    return RemoteState(name, name, Contact(ok), True, 0, 0)


def test_seen() -> None:
    servers = {
        "a": Server(Host.GITHUB, Access.OPEN),
        "b": Server(Host.GITEA, Access.LOGIN),
        "c": Server(Host.GITEA),
    }
    assert seen(remote("a"), servers) is Seen.PUBLIC
    assert seen(remote("b"), servers) is Seen.PRIVATE
    assert seen(remote("b", ok=False), servers) is None
    assert seen(remote("c"), servers) is None
    words = seen_words(tuple(remote(name) for name in "abcd"), servers)
    assert words == "a is public\nb is private"


class Pretend(BaseHTTPRequestHandler):
    """A tiny Gitea with one public and one private repo."""

    def do_GET(self) -> None:
        assert "Authorization" not in self.headers
        if self.path.startswith("/me/open/info/refs"):
            self._reply(200, GIT, b"")
        elif self.path == "/api/v1/version":
            self._reply(200, "application/json", b'{"version":"1.22.3"}')
        else:
            self._reply(401, "text/plain", b"")

    def _reply(self, status: int, content: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        """Stay quiet during tests."""


@pytest.fixture
def gitea(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    server = HTTPServer(("127.0.0.1", 0), Pretend)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_real_web_requests(gitea: str) -> None:
    def ask(path: str) -> Server:
        return look_up(f"http://me:secret@{gitea}/{path}", web_get, ssh_name)

    assert ask("me/open") == Server(Host.GITEA, Access.OPEN)
    assert ask("me/hidden") == Server(Host.GITEA, Access.LOGIN)
    assert web_get("http://127.0.0.1:1/x") == Answer(0)
    assert web_get("nonsense") == Answer(0)
