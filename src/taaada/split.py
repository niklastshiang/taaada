"""Splits a formatted text into parts that each fit a limit. Pure logic: no network, no file."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from typing import Literal

type Measure = Callable[[str], int]
"""A function from a string to its length. It must add up: the length of two strings put
together is the sum of their lengths."""

SEPARATOR = "\n\n"
"""What goes between two blocks when they are put together: a blank line."""


class Style(Enum):
    BOLD = auto()
    ITALIC = auto()
    UNDERLINE = auto()
    STRIKETHROUGH = auto()
    CODE = auto()


@dataclass(frozen=True)
class Run:
    """A stretch of text with one formatting and, optionally, the address it links to."""

    text: str
    styles: frozenset[Style] = frozenset()
    link: str | None = None


type BlockKind = Literal["paragraph", "preformatted", "quote"]


@dataclass(frozen=True)
class Block:
    """A paragraph, a preformatted block (with an optional language) or a quote."""

    kind: BlockKind
    runs: tuple[Run, ...]
    language: str | None = None

    @property
    def text(self) -> str:
        return "".join(run.text for run in self.runs)


def utf16_units(text: str) -> int:
    """The length of `text` in UTF-16 code units: 1 for "a", 2 for "😀"."""
    return len(text.encode("utf-16-le", errors="surrogatepass")) // 2


def length(blocks: Sequence[Block], measure: Measure) -> int:
    """The length of the blocks put together; formatting is not counted, separators are."""
    return measure(SEPARATOR.join(block.text for block in blocks))


def split(
    blocks: Sequence[Block], limit: int, measure: Measure, reserve: int = 0
) -> list[list[Block]]:
    """Cut the blocks into parts that each are at most `limit` long.

    The caller will add `reserve` units to the first part, so that part stays that much
    shorter. Parts are filled in order; a block that does not fit starts a new part.
    A limit below 1, a negative reserve or a reserve that leaves no room is a `ValueError`.
    """
    if limit < 1:
        raise ValueError(f"the limit must be at least 1, not {limit}")
    if reserve < 0:
        raise ValueError(f"the reserve must not be negative, not {reserve}")
    if reserve >= limit:
        raise ValueError(f"the reserve leaves no room: {reserve} of {limit}")
    parts: list[list[Block]] = [[]]
    for block in blocks:
        if not block.text:
            continue
        room = limit - reserve if len(parts) == 1 else limit
        if length([*parts[-1], block], measure) > room:
            if parts[-1]:
                parts.append([])
                room = limit
            if length([block], measure) > room:
                raise ValueError(f"a block is longer than the limit: {room}")
        parts[-1].append(block)
    return [part for part in parts if part]
