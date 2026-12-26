"""Finding out what kind of server a remote is on, and whether anyone can read it.

The question is asked the way a stranger would: a plain web request to the remote's own server,
with no login. If that works the repo is public. No saved password or token is ever used.
"""

from __future__ import annotations

import http.client
import json
import re
import subprocess
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from enum import Enum
from urllib.parse import quote

from .model import RemoteState

TIMEOUT = 8.0
_GIT_ANSWER = "application/x-git-upload-pack-advertisement"


class Host(Enum):
    """The kind of server a remote is on; the value is its name for people."""

    GITHUB = "GitHub"
    GITEA = "Gitea"
    FORGEJO = "Forgejo"
    GITLAB = "GitLab"
    BITBUCKET = "Bitbucket"
    SERVER = "Git server"
    FOLDER = "Folder on this computer"


class Access(Enum):
    """What happened when we asked for a repo without logging in."""

    OPEN = "open"
    LOGIN = "login"
    UNKNOWN = "unknown"


class Seen(Enum):
    """Who can read a repo; the value is the word shown to people."""

    PUBLIC = "public"
    PRIVATE = "private"


@dataclass(frozen=True, slots=True)
class Server:
    """What is known about the server behind one address."""

    host: Host
    access: Access = Access.UNKNOWN


@dataclass(frozen=True, slots=True)
class Address:
    """The parts of a remote's address. host is empty for a folder on this computer."""

    scheme: str
    host: str
    port: str
    path: str


@dataclass(frozen=True, slots=True)
class Answer:
    """A web server's reply. status is 0 when there was none; realm names what wants a login."""

    status: int
    content: str = ""
    realm: str = ""
    body: str = ""


# The scheme, then a login that is skipped, then the server, its port and the path.
_FULL = re.compile(r"(?i)([a-z][a-z0-9+.-]*)://(?:[^/@]*@)?(\[[^]]*\]|[^/:]*)(?::(\d*))?/*(.*)")

Get = Callable[[str], Answer]
Resolve = Callable[[str], str]

_KNOWN = (
    ("github", Host.GITHUB),
    ("gitlab", Host.GITLAB),
    ("bitbucket", Host.BITBUCKET),
    ("codeberg", Host.FORGEJO),
    ("forgejo", Host.FORGEJO),
    ("gitea", Host.GITEA),
)
_PUBLIC_SITES = ("github.com", "gitlab.com", "bitbucket.org", "codeberg.org", "gitea.com")


def parse_address(url: str) -> Address:
    """Return the parts of a remote's address, leaving out any login.

    Args:
        url: The address in any form git accepts.
    """
    full = _FULL.match(url)
    if full is not None:
        scheme = full[1].lower()
        host = "" if scheme == "file" else full[2].lower()
        return Address(scheme, host, full[3] or "", full[4].rstrip("/"))
    # The short ssh form is "user@host:path"; a slash before the colon means a plain folder.
    short = re.match(r"(?:[^/@:]+@)?([^/:]+):(?!:)/*(.*)", url)
    if short is not None:
        return Address("ssh", short[1].lower(), "", short[2].rstrip("/"))
    return Address("other", "?", "", "") if "::" in url else Address("file", "", "", url)


def guess_host(address: Address) -> Host:
    """Return the kind of server, judged only by its name."""
    if not address.host:
        return Host.FOLDER
    return next((host for word, host in _KNOWN if word in address.host), Host.SERVER)


def web_addresses(address: Address) -> tuple[tuple[str, bool], ...]:
    """Return where the same repo may be on the web, each with whether that is certain.

    Args:
        address: The remote's address, its host already looked up in the ssh settings.
    """
    path = quote(address.path, safe="/~%")
    if address.scheme in ("http", "https"):
        port = f":{address.port}" if address.port else ""
        return ((f"{address.scheme}://{address.host}{port}/{path}", True),)
    if address.scheme not in ("ssh", "git", "git+ssh", "ssh+git") or not path:
        return ()
    # GitHub also takes ssh on this name, for networks that block the usual port.
    host = "github.com" if address.host == "ssh.github.com" else address.host
    if host in _PUBLIC_SITES:
        return ((f"https://{host}/{path}", True),)
    # An ssh address doesn't say where the website is, so try the usual places. Gitea and
    # Forgejo use port 3000 unless told otherwise.
    return ((f"https://{host}/{path}", False), (f"http://{host}:3000/{path}", False))


def host_from_answers(login: Answer, version: Answer) -> Host | None:
    """Return the kind of server its own replies give away, or None.

    Args:
        login: Its reply to a request for the repo.
        version: Its reply to Gitea's and Forgejo's "which version are you" address.
    """
    try:
        told = json.loads(version.body) if version.status == 200 else None
    except ValueError:
        told = None
    number = told.get("version") if isinstance(told, dict) else None
    if isinstance(number, str):
        # Forgejo adds the Gitea version it matches, as in "9.0.0+gitea-1.22.0".
        return Host.FORGEJO if "gitea-" in number or "forgejo" in number else Host.GITEA
    return next((host for word, host in _KNOWN if word in login.realm.lower()), None)


def _ask(web: str, sure: bool, guess: Host, get: Get) -> Server | None:
    """Return what one web address tells about the repo, or None when it isn't the right place."""
    answer = get(f"{web}/info/refs?service=git-upload-pack")
    is_open = answer.status == 200 and answer.content.startswith(_GIT_ANSWER)
    refused = answer.status in (401, 403, 404)
    if not is_open and not refused:
        return None
    told = None
    if guess is Host.SERVER:
        site = web.rsplit("/", 2)[0]
        told = host_from_answers(answer, get(f"{site}/api/v1/version"))
    if is_open:
        return Server(told or guess, Access.OPEN)
    # Something else entirely may answer at a guessed address, so its refusal means little.
    if sure or (answer.status != 404 and (told is not None or guess is not Host.SERVER)):
        return Server(told or guess, Access.LOGIN)
    return None


def look_up(url: str, get: Get, resolve: Resolve) -> Server:
    """Return what kind of server a remote is on and whether it can be read without a login.

    Args:
        url: The remote's address; a login in it is ignored.
        get: Makes a web request without any login.
        resolve: Turns a name from the user's ssh settings into the real server name.
    """
    address = parse_address(url)
    if "ssh" in address.scheme:
        address = replace(address, host=resolve(address.host).lower())
    guess = guess_host(address)
    tries = (_ask(web, sure, guess, get) for web, sure in web_addresses(address))
    return next((found for found in tries if found is not None), Server(guess))


def in_name_order(remotes: Iterable[RemoteState]) -> tuple[RemoteState, ...]:
    """Return remotes in the order their names are shown."""
    return tuple(sorted(remotes, key=lambda remote: (remote.name.casefold(), remote.name)))


def server_of(remote: RemoteState, servers: Mapping[str, Server]) -> Server:
    """Return a remote's server, judged by its name until more is known.

    Args:
        remote: The remote.
        servers: What has been found out so far, by address.
    """
    return servers.get(remote.url) or Server(guess_host(parse_address(remote.url)))


def seen(remote: RemoteState, servers: Mapping[str, Server]) -> Seen | None:
    """Return who can read a remote, or None when that isn't known.

    Args:
        remote: The remote.
        servers: What has been found out so far, by address.
    """
    access = servers.get(remote.url, Server(Host.SERVER)).access
    if access is Access.OPEN:
        return Seen.PUBLIC
    # A missing repo is refused just like a private one; reaching it with a login tells them apart.
    reached = remote.contact is not None and remote.contact.ok
    return Seen.PRIVATE if access is Access.LOGIN and reached else None


def web_get(url: str) -> Answer:
    """Make one web request without a login. Never raises for a server or network problem."""
    try:
        # Some servers only answer programs that call themselves git.
        request = urllib.request.Request(url, headers={"User-Agent": "git/2 (Repo Manager)"})
        with urllib.request.urlopen(request, timeout=TIMEOUT) as reply:
            content = reply.headers.get("Content-Type", "")
            body = reply.read(2000).decode("utf-8", "replace") if "json" in content else ""
            return Answer(reply.status, content, "", body)
    except urllib.error.HTTPError as error:
        return Answer(error.code, realm=error.headers.get("WWW-Authenticate", ""))
    except (OSError, http.client.HTTPException, ValueError):
        return Answer(0)


def ssh_name(host: str) -> str:
    """Return the real server name behind a name in the user's ssh settings."""
    if host.startswith("-"):
        return host
    try:
        asked = subprocess.run(
            ["ssh", "-G", host], capture_output=True, text=True, timeout=TIMEOUT, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return host
    found = re.search(r"(?m)^hostname (\S+)$", asked.stdout)
    return found[1] if found else host
