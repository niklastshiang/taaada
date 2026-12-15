"""Property tests for `pictures` and its use in `relay.read`: the cut loses nothing else, no
entity lies outside the text after it, and nothing raises on odd input."""

import re

from hypothesis import given, settings
from hypothesis import strategies as st

from taaada.pictures import cut_alt, find_picture
from taaada.relay.read import Post, Skip, read

FAST = settings(max_examples=300, deadline=None, derandomize=True, database=None)

TYPES = ["bold", "italic", "code", "pre", "blockquote", "text_link", "url", "hashtag", "spoiler"]
ALPHABET = st.sampled_from(
    list("ab #\n .:/é日") + ["😀", "\n\n", "Alt:", "alt: ", "ALT:", "\t", "🇩🇪", chr(0x2028)]
)
TEXTS = st.lists(ALPHABET, max_size=30).map("".join)
JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=8),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=8), children, max_size=4)
    ),
    max_leaves=12,
)


def units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


@st.composite
def valid_entities(draw: st.DrawFn, text: str) -> list[dict[str, object]]:
    cuts = [0]
    for char in text:
        cuts.append(cuts[-1] + units(char))
    entities: list[dict[str, object]] = []
    for _ in range(draw(st.integers(0, 6))):
        start = draw(st.integers(0, len(text)))
        end = draw(st.integers(start, len(text)))
        if start < end:
            entities.append(
                {
                    "type": draw(st.sampled_from(TYPES)),
                    "offset": cuts[start],
                    "length": cuts[end] - cuts[start],
                    "url": "https://a.b/",
                }
            )
    return entities


def photo_update(caption: object, entities: object = None) -> dict[str, object]:
    return {
        "update_id": 1,
        "channel_post": {
            "message_id": 1,
            "date": 2,
            "chat": {"id": 3, "type": "channel"},
            "photo": [{"file_id": "f", "width": 1, "height": 1}],
            "caption": caption,
            "caption_entities": entities,
        },
    }


@FAST
@given(text=TEXTS)
def test_the_cut_is_a_prefix_and_what_is_left_over_is_the_line(text: str) -> None:
    cut = cut_alt(text)
    assert text.startswith(cut.text)
    rest = text[len(cut.text) :]
    if rest == "":
        assert cut.alt is None
        return
    line = rest.strip()
    assert "\n" not in line
    assert line.casefold().startswith("alt:")
    assert cut.alt == (line[4:].strip() or None)
    assert cut.text == cut.text.rstrip()


@FAST
@given(body=TEXTS, alt=st.text(max_size=12).filter(lambda s: "\n" not in s))
def test_a_caption_with_a_line_gives_the_body_and_the_alt(body: str, alt: str) -> None:
    body = body.rstrip() + "x"
    cut = cut_alt(f"{body}\n\n  Alt: {alt}  \n ")
    assert cut.text == body
    assert cut.alt == (alt.strip() or None)


@FAST
@given(data=st.data())
def test_after_the_cut_no_entity_lies_outside_the_text(data: st.DataObject) -> None:
    caption = data.draw(TEXTS) + "\nAlt: " + data.draw(TEXTS)
    entities = data.draw(valid_entities(caption))
    result = read(photo_update(caption, entities), 3)
    assert isinstance(result, Post)
    cut = cut_alt(caption)
    joined = "".join(block.text for block in result.blocks)
    assert re.sub(r"\s+", "", joined) == re.sub(r"\s+", "", cut.text)
    assert result.alt == cut.alt


@FAST
@given(data=st.data())
def test_the_rest_of_the_caption_is_unchanged(data: st.DataObject) -> None:
    body = data.draw(TEXTS).rstrip() + "\nz"
    entities = data.draw(valid_entities(body))
    with_line = read(photo_update(body + "\nAlt: some words", entities), 3)
    without = read(photo_update(body, entities), 3)
    assert isinstance(with_line, Post) and isinstance(without, Post)
    assert with_line.blocks == without.blocks
    assert with_line.alt == "some words" and without.alt is None


@FAST
@given(caption=TEXTS | JSON_VALUES, entities=JSON_VALUES, photo=JSON_VALUES)
def test_read_never_raises_on_odd_pictures(
    caption: object, entities: object, photo: object
) -> None:
    for key in ("photo", "animation", "document"):
        message = {
            "message_id": 1,
            "date": 2,
            "chat": {"id": 3, "type": "channel"},
            key: photo,
            "caption": caption,
            "caption_entities": entities,
            "media_group_id": photo,
        }
        assert isinstance(read({"update_id": 1, "channel_post": message}, 3), Post | Skip)


@FAST
@given(message=JSON_VALUES)
def test_find_picture_never_raises_on_any_json(message: object) -> None:
    if isinstance(message, dict):
        find_picture(message)


@FAST
@given(text=TEXTS | st.text())
def test_cut_alt_never_raises(text: str) -> None:
    cut_alt(text)
