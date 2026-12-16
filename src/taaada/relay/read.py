"""A Telegram channel post (the `Update` of `getUpdates`) as the blocks of `split`.

The update is data: it is a parsed JSON value of any shape, nothing in it is run, and nothing
in it raises. An entity that makes no sense is left out and its text stays plain; an update that
is not a usable channel post is skipped, with the reason."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum

from taaada.pictures import Picture, cut_alt, find_picture
from taaada.split import Block, Run, Style

STYLES = {
    "bold": Style.BOLD,
    "italic": Style.ITALIC,
    "underline": Style.UNDERLINE,
    "strikethrough": Style.STRIKETHROUGH,
    "code": Style.CODE,
}
"""The entity types that are styles."""

QUOTES = frozenset({"blockquote", "expandable_blockquote"})
LINK_SCHEMES = ("http://", "https://")
PARAGRAPH_BREAK = re.compile(r"\n{2,}")


class SkipReason(Enum):
    """Why an update is not relayed."""

    OTHER_CHAT = "other chat"
    NOT_CHANNEL_POST = "not a channel post"
    FORWARD = "forward"
    NO_TEXT = "no text"
    ALBUM_FOLLOW_UP = "album follow-up"
    MALFORMED = "malformed"


@dataclass(frozen=True)
class Skip:
    """An update that is not relayed, and why."""

    reason: SkipReason


@dataclass(frozen=True)
class Post:
    """A channel post to relay: its id, its time (Unix) and its text as blocks; its picture and
    alternative text, if it has them (the blocks are then those of the caption without the `Alt:`
    line, and may be none); and whether the message belongs to an album."""

    message_id: int
    date: int
    blocks: list[Block]
    picture: Picture | None = None
    alt: str | None = None
    album: bool = False


@dataclass(frozen=True)
class _Entity:
    """A valid entity, with its range in code points (not UTF-16 units)."""

    kind: str
    start: int
    end: int
    data: Mapping[str, object]


@dataclass(frozen=True)
class _Mark:
    """What is known about one character besides its text."""

    styles: frozenset[Style] = frozenset()
    link: str | None = None
    tag: bool = False


def _as_int(value: object) -> int | None:
    """`value` if it is an integer (a JSON `true` is not one), else `None`."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _matches(chat: Mapping[str, object], channel: int | str) -> bool | None:
    """Whether `chat` is `channel`; `None` if the chat has no usable id."""
    chat_id = _as_int(chat.get("id"))
    if chat_id is None:
        return None
    if isinstance(channel, int):
        return chat_id == channel
    name = channel.removeprefix("@")
    if re.fullmatch(r"-?\d+", name):
        return chat_id == int(name)
    username = chat.get("username")
    return bool(name) and isinstance(username, str) and username.casefold() == name.casefold()


def _safe_link(url: object) -> str | None:
    """The address if it is a plain http(s) address, else `None`."""
    if not isinstance(url, str) or not url.lower().startswith(LINK_SCHEMES):
        return None
    if any(char.isspace() or not char.isprintable() for char in url):
        return None
    return url if url.lower() not in LINK_SCHEMES else None


def _entities(raw: object, text: str) -> list[_Entity]:
    """The entities that are well formed and point at whole characters of `text`."""
    if not isinstance(raw, Sequence) or isinstance(raw, str):
        return []
    # starts[u] is the code point index whose first UTF-16 unit is u; units inside a pair
    # have no entry, so an offset there is refused.
    starts: dict[int, int] = {}
    unit = 0
    for index, char in enumerate(text):
        starts[unit] = index
        unit += 2 if ord(char) > 0xFFFF else 1
    starts[unit] = len(text)
    found: list[_Entity] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        kind = item.get("type")
        offset, length = _as_int(item.get("offset")), _as_int(item.get("length"))
        if not isinstance(kind, str) or offset is None or length is None:
            continue
        if length < 1 or offset not in starts or offset + length not in starts:
            continue
        found.append(_Entity(kind, starts[offset], starts[offset + length], item))
    return found


def _clipped(entities: Sequence[_Entity], length: int) -> list[_Entity]:
    """The entities cut to the first `length` characters: one that starts later is dropped, one
    that reaches past is shortened."""
    return [replace(e, end=min(e.end, length)) for e in entities if e.start < length]


def _marks(text: str, entities: Sequence[_Entity]) -> list[_Mark]:
    """The mark of every character: styles add up, the first link and any tag are kept."""
    styles: list[set[Style]] = [set() for _ in text]
    links: list[str | None] = [None] * len(text)
    tags = [False] * len(text)
    for entity in entities:
        span = range(entity.start, entity.end)
        link: str | None = None
        if entity.kind in STYLES:
            for index in span:
                styles[index].add(STYLES[entity.kind])
        elif entity.kind == "hashtag":
            for index in span:
                tags[index] = True
        elif entity.kind == "text_link":
            link = _safe_link(entity.data.get("url"))
        elif entity.kind == "url":
            link = _safe_link(text[entity.start : entity.end])
        if link is not None:
            for index in span:
                links[index] = links[index] or link
    return [_Mark(frozenset(s), k, t) for s, k, t in zip(styles, links, tags, strict=True)]


def _runs(text: str, marks: Sequence[_Mark], start: int, end: int) -> tuple[Run, ...]:
    """The characters from `start` to `end` as runs: neighbours with the same mark are one."""
    runs: list[Run] = []
    for index in range(start, end):
        mark = marks[index]
        if runs and (runs[-1].styles, runs[-1].link, runs[-1].tag) == (
            mark.styles,
            mark.link,
            mark.tag,
        ):
            runs[-1] = Run(runs[-1].text + text[index], mark.styles, mark.link, mark.tag)
        else:
            runs.append(Run(text[index], mark.styles, mark.link, mark.tag))
    return tuple(runs)


def _trimmed(text: str, start: int, end: int) -> tuple[int, int]:
    """`start` and `end` moved in past white space."""
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _block_ranges(entities: Sequence[_Entity]) -> list[_Entity]:
    """The `pre` and quote entities that do not overlap: of two that do, the first one counts
    (the one that starts earlier; of the same start, the longer)."""
    wanted = sorted(
        (e for e in entities if e.kind == "pre" or e.kind in QUOTES),
        key=lambda e: (e.start, -e.end),
    )
    kept: list[_Entity] = []
    for entity in wanted:
        if not kept or entity.start >= kept[-1].end:
            kept.append(entity)
    return kept


def _blocks(text: str, entities: Sequence[_Entity]) -> list[Block]:
    marks = _marks(text, entities)
    blocks: list[Block] = []

    def paragraphs(start: int, end: int) -> None:
        position = start
        for gap in [*PARAGRAPH_BREAK.finditer(text, start, end), None]:
            stop = gap.start() if gap else end
            first, last = _trimmed(text, position, stop)
            if first < last:
                blocks.append(Block("paragraph", _runs(text, marks, first, last)))
            position = gap.end() if gap else end

    position = 0
    for entity in _block_ranges(entities):
        paragraphs(position, entity.start)
        first, last = _trimmed(text, entity.start, entity.end)
        if first < last and entity.kind == "pre":
            # White space is content in code: the block is the entity's text as it is.
            language = entity.data.get("language")
            body = (Run(text[entity.start : entity.end]),)
            blocks.append(
                Block("preformatted", body, language if isinstance(language, str) else None)
            )
        elif first < last:
            blocks.append(Block("quote", _runs(text, marks, first, last)))
        position = entity.end
    paragraphs(position, len(text))
    return blocks


def read(update: Mapping[str, object], channel: int | str) -> Post | Skip:
    """The post in `update` as blocks, or the reason it is not relayed.

    `channel` is the id of the channel or its `@username`."""
    message = update.get("channel_post")
    if message is None:
        return Skip(SkipReason.NOT_CHANNEL_POST)
    if not isinstance(message, Mapping):
        return Skip(SkipReason.MALFORMED)
    chat = message.get("chat")
    message_id, date = _as_int(message.get("message_id")), _as_int(message.get("date"))
    if not isinstance(chat, Mapping) or message_id is None or date is None:
        return Skip(SkipReason.MALFORMED)
    same = _matches(chat, channel)
    if same is None:
        return Skip(SkipReason.MALFORMED)
    if not same:
        return Skip(SkipReason.OTHER_CHAT)
    if message.get("forward_origin") is not None or message.get("is_automatic_forward"):
        return Skip(SkipReason.FORWARD)
    if "text" in message:
        text, raw_entities = message["text"], message.get("entities")
    else:
        text, raw_entities = message.get("caption", ""), message.get("caption_entities")
    if not isinstance(text, str):
        return Skip(SkipReason.MALFORMED)
    if message.get("media_group_id") is not None and not text:
        return Skip(SkipReason.ALBUM_FOLLOW_UP)
    entities = _entities(raw_entities, text)
    picture = None if "text" in message else find_picture(message)
    alt = None
    if picture is not None:
        cut = cut_alt(text)
        text, alt = cut.text, cut.alt
        entities = _clipped(entities, len(text))
    blocks = _blocks(text, entities)
    if not blocks and picture is None:
        return Skip(SkipReason.NO_TEXT)
    return Post(message_id, date, blocks, picture, alt, message.get("media_group_id") is not None)


def without_picture_support(result: Post | Skip) -> Post | Skip:
    """`result`, but a post with no blocks (a picture without text) is skipped as *no text*.

    The loop no longer uses it (it relays a picture alone, SPEC-pictures.md, rules 14 to 17). The
    dry run still does, until it learns about pictures (pictures-8, rule 19); then it goes."""
    if isinstance(result, Post) and not result.blocks:
        return Skip(SkipReason.NO_TEXT)
    return result
