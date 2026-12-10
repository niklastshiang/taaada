"""Property tests for `relay.read`: no update makes it raise, and valid entities lose no text."""

import re

from hypothesis import given, settings
from hypothesis import strategies as st

from taaada.relay.read import Post, Skip, read
from taaada.split import Run

FAST = settings(max_examples=300, deadline=None, derandomize=True, database=None)

TYPES = [
    "bold", "italic", "underline", "strikethrough", "code", "pre", "blockquote",
    "expandable_blockquote", "text_link", "url", "hashtag", "mention", "spoiler", "custom_emoji",
    "nonsense",
]  # fmt: skip
ALPHABET = st.sampled_from(list("ab #\n .:/é日") + ["😀", "\n\n", "https://x.y/z", "🇩🇪", "é"])
TEXTS = st.lists(ALPHABET, max_size=30).map("".join)
JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=8),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=8), children, max_size=4)
    ),
    max_leaves=12,
)
ODD_ENTITY = st.fixed_dictionaries(
    {},
    optional={
        "type": st.sampled_from(TYPES) | JSON_VALUES,
        "offset": st.integers(-5, 80) | JSON_VALUES,
        "length": st.integers(-5, 80) | JSON_VALUES,
        "url": st.sampled_from(["https://a.b/", "javascript:x", "http://"]) | JSON_VALUES,
        "language": st.sampled_from(["python", ""]) | JSON_VALUES,
    },
)


def units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


@st.composite
def valid_entities(draw: st.DrawFn, text: str) -> list[dict[str, object]]:
    """Entities that start and end between whole characters of `text`, in UTF-16 units."""
    cuts = [0]
    for char in text:
        cuts.append(cuts[-1] + units(char))
    entities = []
    for _ in range(draw(st.integers(0, 6))):
        start = draw(st.integers(0, len(text)))
        end = draw(st.integers(start, len(text)))
        if start < end:
            kind = draw(st.sampled_from(TYPES))
            entities.append(
                {"type": kind, "offset": cuts[start], "length": cuts[end] - cuts[start],
                 "url": "https://a.b/"}
            )  # fmt: skip
    return entities


def update_of(message: object) -> dict[str, object]:
    return {"update_id": 1, "channel_post": message}


def message_of(text: object, entities: object, key: str = "text") -> dict[str, object]:
    entities_key = "entities" if key == "text" else "caption_entities"
    return {
        "message_id": 1,
        "date": 2,
        "chat": {"id": 3, "type": "channel", "username": "c"},
        key: text,
        entities_key: entities,
    }


@FAST
@given(text=TEXTS | JSON_VALUES, entities=st.lists(ODD_ENTITY, max_size=6) | JSON_VALUES)
def test_read_never_raises_on_odd_text_and_entities(text: object, entities: object) -> None:
    for key in ("text", "caption"):
        for channel in (3, "@C", "-3", "@"):
            assert isinstance(
                read(update_of(message_of(text, entities, key)), channel), Post | Skip
            )


@FAST
@given(update=JSON_VALUES)
def test_read_never_raises_on_any_json(update: object) -> None:
    if isinstance(update, dict):
        assert isinstance(read(update, 3), Post | Skip)
        assert isinstance(read(update_of(update), 3), Post | Skip)


@FAST
@given(data=st.data())
def test_valid_entities_lose_no_text(data: st.DataObject) -> None:
    """The blocks' text, each block's runs joined, equals the input's non-blank-line text: the
    input with every blank-line break (two or more newlines) and the white space at the edge of
    each paragraph removed, in order. A quote or preformatted block is a stretch of the input
    as well, so the characters of all blocks, white space ignored, are the input's characters
    in order. A preformatted block keeps its own white space; the others have none at the edge."""
    text = data.draw(TEXTS)
    entities = data.draw(valid_entities(text))
    result = read(update_of(message_of(text, entities)), 3)
    stripped = re.sub(r"\s+", "", text)
    if isinstance(result, Skip):
        assert stripped == ""
        return
    assert all(block.runs and all(run.text for run in block.runs) for block in result.blocks)
    joined = "".join(block.text for block in result.blocks)
    assert re.sub(r"\s+", "", joined) == stripped
    for block in result.blocks:
        if block.kind != "preformatted":
            assert block.text == block.text.strip()
        assert not re.search(r"\n\n", block.text) or block.kind != "paragraph"
        assert all(isinstance(run, Run) for run in block.runs)
