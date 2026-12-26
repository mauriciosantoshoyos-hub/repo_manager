"""Which repos the list shows, and in what order. All pure."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .model import Light, Winner


class Column(Enum):
    """A column the list can be sorted by; the value is its title."""

    REMOTES = "Remotes"
    NAME = "Name"
    CONFLICTS = "Conflicts"
    STATUS = "Status"


@dataclass(frozen=True, slots=True)
class Order:
    """How the list is sorted."""

    column: Column = Column.NAME
    backwards: bool = False


@dataclass(frozen=True, slots=True)
class Row:
    """What the list knows about one repo.

    place is where it is below the scanned folder. remotes holds the remotes' names in the
    order shown. about holds everything else worth searching, such as addresses.
    """

    path: Path
    name: str
    place: str
    remotes: tuple[str, ...]
    winner: Winner
    light: Light
    status: str
    about: tuple[str, ...]


_URGENCY = (Light.RED, Light.AMBER, Light.GREY, Light.GREEN)


def _by_name(row: Row) -> tuple[str, str]:
    return row.name.casefold(), row.place


def _by_remotes(row: Row) -> tuple[object, ...]:
    return tuple(name.casefold() for name in row.remotes)


def _by_winner(row: Row) -> tuple[object, ...]:
    return (row.winner.value,)


def _by_status(row: Row) -> tuple[object, ...]:
    return (_URGENCY.index(row.light), row.status.casefold())


_KEYS: dict[Column, Callable[[Row], tuple[object, ...]]] = {
    Column.NAME: _by_name,
    Column.REMOTES: _by_remotes,
    Column.CONFLICTS: _by_winner,
    Column.STATUS: _by_status,
}


def next_order(now: Order, clicked: Column) -> Order:
    """Return the order after a column title is clicked: the same column again turns it around."""
    return Order(clicked, clicked is now.column and not now.backwards)


def in_order(rows: Sequence[Row], order: Order) -> tuple[Row, ...]:
    """Return the rows sorted; equal ones stay in order of name, whichever way it goes.

    Args:
        rows: The rows in any order.
        order: The column to sort by, and which way. Status starts with what needs attention.
    """
    named = sorted(rows, key=_by_name)
    return tuple(sorted(named, key=_KEYS[order.column], reverse=order.backwards))


def matches(row: Row, wanted: str) -> bool:
    """Return whether a row has every word of a search somewhere in it.

    Args:
        row: The row to search.
        wanted: What the user typed; upper and lower case are the same.
    """
    texts = (row.name, row.place, row.status, *row.remotes, *row.about)
    everything = "\n".join(texts).casefold()
    return all(word in everything for word in wanted.casefold().split())
