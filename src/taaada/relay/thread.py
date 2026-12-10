"""The parts of a post for one network: split into parts that fit, each with its number line.

Pure logic. A network module rewrites the blocks into what the network shows and gives its
limit and measure; this module cuts them and numbers the parts."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from taaada.split import SEPARATOR, Block, Measure, Run, length, split


@dataclass(frozen=True)
class Part:
    """One part of a thread: its blocks and its number line (`""` for a post of one part)."""

    blocks: list[Block]
    number: str

    @property
    def text(self) -> str:
        """The blocks put together, a blank line between them, then the number line."""
        return SEPARATOR.join(block.text for block in self.blocks) + self.number


def number_line(index: int, count: int) -> str:
    """The line that ends part `index` of `count`: a blank line, then `(index/count)`."""
    return f"{SEPARATOR}({index}/{count})"


def quote_marked(block: Block) -> Block:
    """The block with `> ` at the start of each of its lines. The marker is a run of its own,
    so a link or a tag does not take it in, nor the line break before it."""
    runs: list[Run] = [Run("> ")]
    for run in block.runs:
        for index, line in enumerate(run.text.split("\n")):
            if index:
                runs.append(Run("\n> "))
            if line:
                runs.append(replace(run, text=line))
    return Block(block.kind, tuple(runs), block.language)


def thread(
    blocks: Sequence[Block], limit: int, measure: Measure, reserve_each: int = 0
) -> list[Part]:
    """The blocks as the parts of a thread, none longer than `limit` by `measure` with its
    number line and `reserve_each` (which the caller adds to every part) counted in.

    Everything that fits, with `reserve_each`, is one part with no number line. Otherwise
    the number line `\\n\\n({i}/{n})` is kept free in every part, sized for the widest number
    of as many digits as `n` has. No text: no parts. Room that is too small is a `ValueError`
    from `split`."""
    if not any(block.text for block in blocks):
        return []
    if length(blocks, measure) + reserve_each <= limit:
        return [Part(list(blocks), "")]
    digits = 1
    while True:
        widest = 10**digits - 1
        reserve = reserve_each + measure(number_line(widest, widest))
        parts = split(blocks, limit, measure, reserve_each=reserve)
        if len(parts) <= widest:
            break
        digits += 1
    return [Part(part, number_line(index, len(parts))) for index, part in enumerate(parts, 1)]
