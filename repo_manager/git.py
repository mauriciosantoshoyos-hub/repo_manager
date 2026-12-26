"""The shell around the git program: the only place that starts processes."""

from __future__ import annotations

import os
import re
import signal
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .model import GitFail

LOCAL_TIMEOUT = 60.0
NETWORK_TIMEOUT = 300.0

# The lines that say why git stopped. ssh's own complaint comes before git's vaguer one.
_TELLING = re.compile(
    r"(?i)(fatal|error|!|ssh:|remote: (error|gitea|.*(not found|denied|protected|not allowed))"
    r"|.*(permission denied|host key verification|tell me who you are|connection (refused|timed)))"
)
MASK = "•••"
_HTTP_LOGIN = re.compile(r"(?i)(https?://)[^/@\s]+@")


@dataclass(frozen=True, slots=True)
class GitResult:
    """A finished git command. A code of 124 means it ran out of time."""

    code: int
    out: str
    err: str


class Git(Protocol):
    """Runs one git command in a folder."""

    def __call__(
        self,
        folder: Path,
        args: Sequence[str],
        *,
        stdin: str = "",
        env: Mapping[str, str] | None = None,
        timeout: float = LOCAL_TIMEOUT,
    ) -> GitResult: ...


def hide_login(text: str) -> str:
    """Return text with the login part of web addresses replaced, so tokens never show.

    Args:
        text: An address, or a message that may contain addresses.
    """
    return _HTTP_LOGIN.sub(rf"\1{MASK}@", text)


def _host(url: str) -> str:
    """Return a web address up to its first slash, without the login."""
    return _HTTP_LOGIN.sub(r"\1", url).lower().split("/")[2] if "://" in url else ""


def with_login(typed: str, saved: str) -> str | None:
    """Return an edited address with its hidden login put back.

    Args:
        typed: What the user left in the address box, perhaps with a hidden login in it.
        saved: The remote's address before the edit; its login may be hidden too.

    Returns:
        The full address, or None when there is no saved login for the typed address. A login
        is only ever kept for the server it was saved for.
    """
    if MASK not in typed:
        return typed
    login = re.match(r"(?i)https?://([^/@\s]+)@", saved)
    if login is None or _host(typed) != _host(saved):
        return None
    return typed.replace(MASK, login[1], 1)


def git_environment(base: Mapping[str, str], extra: Mapping[str, str]) -> dict[str, str]:
    """Return the environment git runs in.

    Args:
        base: This program's own environment.
        extra: Values for this one command; they win over everything else.
    """
    # These would point every command at one fixed repo instead of the folder we ask for.
    redirecting = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX"}
    kept = {key: value for key, value in base.items() if key not in redirecting}
    return {
        **kept,
        "LC_ALL": "C.UTF-8",
        "LANGUAGE": "",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        **extra,
    }


def run_git(
    folder: Path,
    args: Sequence[str],
    *,
    stdin: str = "",
    env: Mapping[str, str] | None = None,
    timeout: float = LOCAL_TIMEOUT,
) -> GitResult:
    """Run git in a folder and return what it printed.

    Args:
        folder: The repo to run in.
        args: The arguments after "git".
        stdin: Text to feed the command.
        env: Extra environment values for this command.
        timeout: Seconds before the command and its helpers are killed.
    """
    try:
        # A new session has no terminal, so ssh can't stop and wait for typed input.
        process = subprocess.Popen(
            ["git", *args],
            cwd=folder,
            env=git_environment(os.environ, env or {}),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as error:
        return GitResult(127, "", f"Could not start git: {error}")
    try:
        out, err = process.communicate(os.fsencode(stdin), timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        return GitResult(124, "", f"Gave up after {timeout:.0f} seconds")
    return GitResult(process.returncode, os.fsdecode(out), hide_login(os.fsdecode(err)))


def failure(kind: str, result: GitResult) -> GitFail:
    """Turn a failed command into an error value with a short readable message.

    Args:
        kind: The machine-readable name of what went wrong.
        result: The failed command.
    """
    lines = [line.strip() for line in result.err.splitlines() if line.strip()]
    telling = [line for line in lines if _TELLING.match(line)]
    message = " ".join((telling or lines[-2:])[:3])
    return GitFail(kind, message[:400] or f"git stopped with code {result.code}")
