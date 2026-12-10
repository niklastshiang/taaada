"""A post's blocks as the status texts of a thread on Mastodon. Pure logic, no network."""

import itertools
import re
from collections.abc import Sequence

from taaada.relay.thread import quote_marked, thread
from taaada.split import SEPARATOR, Block, Run

URL_LENGTH = 23
"""Mastodon counts every http(s) address as this many characters."""

ADDRESS = re.compile(r"https?://[^\s]*[^\s.,;:!?'\")\]}>]", re.IGNORECASE)
"""An http(s) address in a text. Punctuation at its end is not part of it, so an address in
brackets or at the end of a sentence is found as Mastodon finds it (or longer than it)."""


def _shown(block: Block) -> Block:
    """The block as Mastodon shows it: plain text, a hidden link written out after its words,
    a marker on each line of a quote. Preformatted text is kept exactly."""
    if block.kind == "preformatted":
        return Block(block.kind, (Run(block.text),), block.language)
    pieces: list[str] = []
    for link, group in itertools.groupby(block.runs, key=lambda run: run.link):
        text = "".join(run.text for run in group)
        pieces.append(text if link is None or text == link else f"{text} ({link})")
    plain = Block(block.kind, (Run("".join(pieces)),))
    return quote_marked(plain) if block.kind == "quote" else plain


def mastodon_blocks(blocks: Sequence[Block]) -> list[Block]:
    """The blocks rewritten into what Mastodon shows, so that a measure sees all of it."""
    return [_shown(block) for block in blocks]


def mastodon_parts(blocks: Sequence[Block], limit: int) -> list[str]:
    """The status texts of a thread for `limit` characters, number lines included.

    The measure is `len`; an address shorter than 23 characters costs 23 on Mastodon, so the
    difference of every address in the post is kept free in every part. A post that needs more
    of that than `limit` leaves is a `ValueError`."""
    shown = mastodon_blocks(blocks)
    text = SEPARATOR.join(block.text for block in shown)
    deficit = sum(max(0, URL_LENGTH - len(address)) for address in ADDRESS.findall(text))
    return [part.text for part in thread(shown, limit, len, deficit)]
