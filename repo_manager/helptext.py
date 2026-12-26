"""The help's text: reading it, and finding the topic for a problem. All pure."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from html import escape


@dataclass(frozen=True, slots=True)
class Paragraph:
    """Plain text, still holding its **bold**, `code` and [link](#topic) marks."""

    text: str


@dataclass(frozen=True, slots=True)
class Item:
    """One line of a list. mark is its number, or a dot."""

    mark: str
    text: str


@dataclass(frozen=True, slots=True)
class Snippet:
    """Commands to copy, exactly as written."""

    text: str


@dataclass(frozen=True, slots=True)
class Picture:
    """A place for something drawn by the app, such as the tour."""

    name: str


Block = Paragraph | Item | Snippet | Picture


@dataclass(frozen=True, slots=True)
class Topic:
    """One heading with everything under it. level is 1 for a part and 2 for a topic in it."""

    key: str
    title: str
    level: int
    blocks: tuple[Block, ...] = ()


_HEADING = re.compile(r"(#{1,2}) (.+?) \{#([a-z0-9-]+)\}$")
_ITEM = re.compile(r"(\d+\.|-) (.+)$")
_PICTURE = re.compile(r"\[\[([a-z]+)\]\]$")


def _with(topics: tuple[Topic, ...], block: Block) -> tuple[Topic, ...]:
    """Return the topics with a block added to the last one."""
    last = topics[-1]
    return (*topics[:-1], replace(last, blocks=(*last.blocks, block)))


def _joined(topics: tuple[Topic, ...], line: str, fresh: bool) -> tuple[Topic, ...]:
    """Return the topics with a line of text added, continuing the last block unless fresh."""
    last = topics[-1].blocks[-1] if topics[-1].blocks else None
    if fresh or not isinstance(last, Paragraph | Item):
        return _with(topics, Paragraph(line))
    trimmed = replace(topics[-1], blocks=topics[-1].blocks[:-1])
    return _with((*topics[:-1], trimmed), replace(last, text=f"{last.text} {line}"))


def parse_help(text: str) -> tuple[Topic, ...]:
    """Return the topics in a help file.

    Args:
        text: A small part of Markdown: "# Title {#key}" and "## Title {#key}" headings,
            paragraphs, "1." and "-" lists, fenced snippets, and "[[name]]" for a picture.
            It must start with a heading.
    """
    topics: tuple[Topic, ...] = ()
    snippet: tuple[str, ...] | None = None
    fresh = True
    for line in text.splitlines():
        if line.startswith("```"):
            if snippet is not None:
                topics = _with(topics, Snippet("\n".join(snippet)))
            snippet = () if snippet is None else None
        elif snippet is not None:
            snippet = (*snippet, line)
        elif (heading := _HEADING.match(line)) is not None:
            topics = (*topics, Topic(heading[3], heading[2], len(heading[1])))
        elif (picture := _PICTURE.match(line)) is not None:
            topics = _with(topics, Picture(picture[1]))
        elif (item := _ITEM.match(line)) is not None:
            topics = _with(topics, Item("•" if item[1] == "-" else item[1], item[2]))
        elif line.strip():
            topics = _joined(topics, line.strip(), fresh)
        fresh = not line.strip() or line.startswith(("```", "#"))
    return topics


def to_html(text: str, code_color: str) -> str:
    """Return marked-up text as HTML that is safe to show.

    Args:
        text: Text with **bold**, `code` and [link](#topic) marks.
        code_color: The background behind code.
    """
    safe = escape(text, quote=False)
    style = f"font-family: monospace; background-color: {code_color};"
    # Code comes out first and goes back last, so marks inside it stay as they are.
    codes = re.findall(r"`([^`]+)`", safe)
    bare = re.sub(r"`[^`]+`", "\0", safe)
    linked = re.sub(r"\[([^\]]+)\]\((#[a-z0-9-]+)\)", r'<a href="\2">\1</a>', bare)
    pieces = re.sub(r"\*\*([^*]+)\*\*", _BOLD, linked).split("\0")
    spans = (f'<span style="{style}">&nbsp;{code}&nbsp;</span>' for code in codes)
    return pieces[0] + "".join(a + b for a, b in zip(spans, pieces[1:], strict=True))


# The bundled font has this weight; asking for plain bold would make Qt smear a lighter one.
_BOLD = r'<span style="font-weight: 600">\1</span>'

# Tried in order, so the more telling words come before the vaguer ones git adds after them.
_PROBLEMS = (
    ("unrelated histories", "unrelated"),
    ("history on .* was rewritten", "rewritten"),
    ("file and a folder clash", "clash"),
    ("looks private|is over 100 mb|a repo inside this one", "held-back"),
    ("unsaved or untracked", "unsaved"),
    ("unsettled conflict", "unfinished"),
    ("unfinished ", "unfinished"),
    ("no commits yet", "no-commits"),
    ("no remote is ticked", "remotes"),
    (r"the branch .* is gone", "branches"),
    ("gh013|push protection|secret scanning", "push-protection"),
    ("gh001|file size limit|large files", "too-big"),
    ("gh006|protected branch|not allowed to push|pre-receive hook declined", "protected"),
    ("tell me who you are|empty ident|auto-detect email", "identity"),
    ("would be overwritten", "overwritten"),
    ("dubious ownership", "ownership"),
    (r"\.lock|another git process", "lock"),
    ("shallow", "shallow"),
    ("host key verification|host identification has changed", "host-key"),
    ("permission to .* denied|write access", "no-rights"),
    (
        r"permission denied \(|could not read username|authentication failed|prompts disabled",
        "login",
    ),
    ("not found|does not appear to be a git repo|does not exist|no such file", "not-found"),
    (
        "could not resolve|connection refused|timed out|unreachable|no route|gave up after",
        "offline",
    ),
    (r"\[remote rejected\]", "protected"),
    ("fetch first|non-fast-forward|rejected|changed while syncing", "rejected"),
    ("could not read from remote|unable to access|can't reach", "offline"),
)


def topic_for(message: str) -> str:
    """Return the key of the help topic that explains a problem, or an empty string.

    Args:
        message: What the app or git said went wrong.
    """
    low = message.lower()
    return next((topic for words, topic in _PROBLEMS if re.search(words, low)), "")
