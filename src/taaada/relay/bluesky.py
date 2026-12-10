"""A post's blocks as the texts and facets of a thread on Bluesky. Pure logic, no network."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from taaada.relay.thread import Part, quote_marked, thread
from taaada.split import SEPARATOR, Block, graphemes

LIMIT = 300
"""At most 300 graphemes and 3,000 UTF-8 bytes; `measure` keeps both against this number."""

LINK = "app.bsky.richtext.facet#link"
TAG = "app.bsky.richtext.facet#tag"


@dataclass(frozen=True)
class BlueskyPart:
    """One post of a thread: its text and its facets, ready for the API."""

    text: str
    facets: list[dict[str, object]]


@dataclass
class _Span:
    """A facet being collected: its bytes and the text they hold."""

    start: int
    end: int
    text: str
    uri: str = ""


def measure(text: str) -> int:
    """A grapheme counts its UTF-8 bytes over ten, rounded up, and at least 1. Against `LIMIT`
    this keeps both limits: 300 graphemes and 3,000 bytes."""
    return sum(max(1, math.ceil(len(grapheme.encode()) / 10)) for grapheme in graphemes(text))


def bluesky_blocks(blocks: Sequence[Block]) -> list[Block]:
    """The blocks with a marker on each line of a quote; the rest is as it is."""
    return [quote_marked(block) if block.kind == "quote" else block for block in blocks]


def _link_facet(span: _Span) -> dict[str, object]:
    return {
        "index": {"byteStart": span.start, "byteEnd": span.end},
        "features": [{"$type": LINK, "uri": span.uri}],
    }


def _tag_facet(span: _Span) -> dict[str, object]:
    return {
        "index": {"byteStart": span.start, "byteEnd": span.end},
        "features": [{"$type": TAG, "tag": span.text.removeprefix("#")}],
    }


def _written(part: Part) -> BlueskyPart:
    """The text of the part and its facets, with offsets in UTF-8 bytes of the whole text."""
    texts: list[str] = []
    links: list[_Span] = []
    tags: list[_Span] = []
    offset = 0
    for position, block in enumerate(part.blocks):
        if position:
            texts.append(SEPARATOR)
            offset += len(SEPARATOR)
        link: _Span | None = None
        tag: _Span | None = None
        for run in block.runs:
            end = offset + len(run.text.encode())
            if run.link is None:
                link = None
            elif link is not None and link.uri == run.link:
                link.end, link.text = end, link.text + run.text
            else:
                link = _Span(offset, end, run.text, run.link)
                links.append(link)
            if not run.tag:
                tag = None
            elif tag is not None and not run.text.startswith("#"):
                tag.end, tag.text = end, tag.text + run.text
            else:
                tag = _Span(offset, end, run.text)
                tags.append(tag)
            texts.append(run.text)
            offset = end
    found = [(span.start, _link_facet(span)) for span in links]
    found += [(span.start, _tag_facet(span)) for span in tags if span.text.removeprefix("#")]
    found.sort(key=lambda item: item[0])
    facets = [facet for _, facet in found]
    return BlueskyPart("".join(texts) + part.number, facets)


def bluesky_parts(blocks: Sequence[Block]) -> list[BlueskyPart]:
    """The posts of a thread, number lines included, each with its facets: a link facet for
    every link (one for adjacent runs of the same link) and a tag facet for every hashtag."""
    return [_written(part) for part in thread(bluesky_blocks(blocks), LIMIT, measure)]
