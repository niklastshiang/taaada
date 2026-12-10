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
