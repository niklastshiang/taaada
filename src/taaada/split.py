"""Splits a formatted text into parts that each fit a limit. Pure logic: no network, no file."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import Enum, auto
from typing import Literal

import regex

type Measure = Callable[[str], int]
"""A function from a string to its length. It must add up: the length of two strings put
together is the sum of their lengths."""

type CountStretches = Callable[[Sequence["Block"]], int]
"""A function from blocks to the number of formatted stretches they hold (for Telegram: the
number of tags). A slice of some blocks must not hold more than the blocks."""

SENTENCE_MARKS = ".!?:"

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
    """A stretch of text with one formatting and, optionally, the address it links to. `tag` marks
    the text as a hashtag; `split` only keeps it across a cut."""

    text: str
    styles: frozenset[Style] = frozenset()
    link: str | None = None
    tag: bool = False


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


def graphemes(text: str) -> list[str]:
    """The text cut into extended grapheme clusters (`\\X` of the `regex` package)."""
    return regex.findall(r"\X", text)


def _slice(block: Block, start: int, end: int) -> Block:
    """The part of the block between two offsets of its text, each run keeping its formatting."""
    kept: list[Run] = []
    offset = 0
    for run in block.runs:
        text = run.text[max(start - offset, 0) : max(end - offset, 0)]
        if text:
            kept.append(replace(run, text=text))
        offset += len(run.text)
    return Block(block.kind, tuple(kept), block.language)


def _is_line_break(clusters: list[str], k: int) -> bool:
    return clusters[k - 1].endswith("\n")


def _is_sentence_end(clusters: list[str], k: int) -> bool:
    return clusters[k - 1][-1] in SENTENCE_MARKS and clusters[k].isspace()


def _is_white_space(clusters: list[str], k: int) -> bool:
    return clusters[k - 1].isspace() or clusters[k].isspace()


CUT_PREFERENCES = (_is_line_break, _is_sentence_end, _is_white_space)
"""Where to cut, best first: after a line break, after a sentence end, at white space."""


def _cut_once(
    clusters: list[str], sizes: list[int], start: int, room: int, preformatted: bool
) -> tuple[int, int]:
    """Cut one piece, at most `room` long, off the clusters from index `start` on.

    The rest must not fit in `room`. Gives the end of the piece and the index where the rest
    begins; the piece is empty (end == start) when it would be only white space. White space at
    the cut belongs to neither side. A cut position is an index between two graphemes.

    In a preformatted block white space is content: the cut is after the last line break that
    fits, and only that line break is dropped. If none fits, the cut is between two graphemes
    and nothing is dropped.
    """
    widest = start
    used = 0
    while widest < len(clusters) and used + sizes[widest] <= room:
        used += sizes[widest]
        widest += 1
    if widest == start:
        raise ValueError(f"a grapheme is longer than the limit: {room}")
    if preformatted:
        line_break = next(
            (k for k in range(widest, start + 1, -1) if _is_line_break(clusters, k)), None
        )
        if line_break is None:
            return widest, widest
        return line_break - 1, line_break
    first = start
    while first < widest and clusters[first].isspace():
        first += 1
    cut = widest
    if first == widest:
        cut = start
    else:
        for is_cut in CUT_PREFERENCES:
            found = next((k for k in range(widest, first, -1) if is_cut(clusters, k)), None)
            if found is not None:
                cut = found
                break
    end = cut
    while end > start and clusters[end - 1].isspace():
        end -= 1
    rest = widest if first == widest else cut
    while rest < len(clusters) and clusters[rest].isspace():
        rest += 1
    return end, rest


def _cut_into(
    parts: list[list[Block]], block: Block, limit: int, reserve: int, measure: Measure
) -> None:
    """Put the block into the last part and the parts after it, cutting it where it must be."""
    clusters = graphemes(block.text)
    sizes = [measure(cluster) for cluster in clusters]
    offsets = [0]
    for cluster in clusters:
        offsets.append(offsets[-1] + len(cluster))
    start = 0
    while start < len(clusters):
        room = limit - reserve if len(parts) == 1 else limit
        if sum(sizes[start:]) <= room:
            parts[-1].append(_slice(block, offsets[start], offsets[-1]))
            return
        end, rest = _cut_once(clusters, sizes, start, room, block.kind == "preformatted")
        if end > start:
            parts[-1].append(_slice(block, offsets[start], offsets[end]))
            parts.append([])
        start = rest


def _holds(blocks: Sequence[Block], most: int | None, count: CountStretches | None) -> bool:
    """Whether the blocks hold no more stretches than `most`; always, without a second limit."""
    return most is None or count is None or count(blocks) <= most


def _cut_by_stretches(block: Block, most: int, count: CountStretches) -> list[Block]:
    """The block cut between two runs into pieces that each hold at most `most` stretches, each
    piece as long as it can be. No text is dropped; a block that holds no more is one piece."""
    pieces: list[Block] = []
    start = 0
    while start < len(block.runs):
        end = start + 1
        while end <= len(block.runs) and count([_with_runs(block, start, end)]) <= most:
            end += 1
        if end == start + 1:
            raise ValueError(f"a single run holds more stretches than the limit: {most}")
        pieces.append(_with_runs(block, start, end - 1))
        start = end - 1
    return pieces


def _with_runs(block: Block, start: int, end: int) -> Block:
    return Block(block.kind, block.runs[start:end], block.language)


def split(
    blocks: Sequence[Block],
    limit: int,
    measure: Measure,
    reserve: int = 0,
    *,
    reserve_each: int = 0,
    max_stretches: int | None = None,
    count_stretches: CountStretches | None = None,
) -> list[list[Block]]:
    """Cut the blocks into parts that each are at most `limit` long.

    The caller will add `reserve` units to the first part, so that part stays that much
    shorter. The caller will add `reserve_each` units to every part, so no part is longer than
    `limit - reserve_each`. Parts are filled in order; a block that does not fit starts a new
    part. A block longer than a part is cut, preferably after a line break, after a sentence end
    or at white space, and otherwise between two graphemes. White space at a cut is dropped,
    except in a preformatted block, where only the line break the cut is made at is dropped.
    A limit below 1, a negative reserve, reserves that leave no room or a grapheme longer than
    the room it has is a `ValueError`.

    A second limit is given by `max_stretches` and `count_stretches` together: no part holds
    more formatted stretches than that, by the count. Blocks are kept whole where they fit; a
    block with more is cut between two runs, at the last run boundary that fits, and drops no
    white space there. A single run with more than the limit is a `ValueError`.
    """
    if limit < 1:
        raise ValueError(f"the limit must be at least 1, not {limit}")
    if reserve < 0:
        raise ValueError(f"the reserve must not be negative, not {reserve}")
    if reserve_each < 0:
        raise ValueError(f"the reserve for every part must not be negative, not {reserve_each}")
    if reserve + reserve_each >= limit:
        raise ValueError(f"the reserve leaves no room: {reserve + reserve_each} of {limit}")
    if (max_stretches is None) != (count_stretches is None):
        raise ValueError("max_stretches and count_stretches are given together")
    if max_stretches is not None and max_stretches < 1:
        raise ValueError(f"the limit of stretches must be at least 1, not {max_stretches}")
    limit -= reserve_each
    parts: list[list[Block]] = [[]]
    for block in blocks:
        if not block.text:
            continue
        room = limit - reserve if len(parts) == 1 else limit
        if length([*parts[-1], block], measure) <= room and _holds(
            [*parts[-1], block], max_stretches, count_stretches
        ):
            parts[-1].append(block)
            continue
        if parts[-1]:
            parts.append([])
        pieces = [block]
        if max_stretches is not None and count_stretches is not None:
            pieces = _cut_by_stretches(block, max_stretches, count_stretches)
        for index, piece in enumerate(pieces):
            if index > 0:
                parts.append([])
            _cut_into(parts, piece, limit, reserve, measure)
    return [part for part in parts if part]
