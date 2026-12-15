"""Tests for `pictures`: the picture and the alternative text of a channel post, and `relay.read`
using them (SPEC-pictures.md, rules 1 to 8)."""

from collections.abc import Mapping

import pytest

from taaada.pictures import AltCut, Picture, PictureKind, cut_alt, find_picture
from taaada.relay.read import Post, Skip, SkipReason, read
from taaada.split import Block, Run, Style

CHANNEL = -1001234567890
BOLD = frozenset({Style.BOLD})
ITALIC = frozenset({Style.ITALIC})

# The owner's two posts of 2026-12-15, in shape, with made-up ids, names and alternative texts.
THUMB = {"file_id": "thumb-a", "file_unique_id": "tu-a", "width": 320, "height": 138}
GIF_MESSAGE: dict[str, object] = {
    "message_id": 77,
    "date": 1_765_800_000,
    "chat": {"id": CHANNEL, "type": "channel", "title": "A channel", "username": "AChannel"},
    "sender_chat": {"id": CHANNEL, "type": "channel", "title": "A channel"},
    "animation": {
        "file_name": "made-up.gif.mp4",
        "mime_type": "video/mp4",
        "duration": 3,
        "width": 320,
        "height": 138,
        "thumbnail": THUMB,
        "thumb": THUMB,
        "file_id": "gif-file-id",
        "file_unique_id": "gif-unique",
        "file_size": 30075,
    },
    "document": {
        "file_name": "made-up.gif.mp4",
        "mime_type": "video/mp4",
        "thumbnail": THUMB,
        "thumb": THUMB,
        "file_id": "gif-file-id",
        "file_unique_id": "gif-unique",
        "file_size": 30075,
    },
    "caption": "Alt: A made-up cat falls off a made-up shelf",
}
PHOTO_MESSAGE: dict[str, object] = {
    "message_id": 78,
    "date": 1_765_800_100,
    "chat": {"id": CHANNEL, "type": "channel", "title": "A channel", "username": "AChannel"},
    "photo": [
        {"file_id": "p-90", "file_unique_id": "u1", "file_size": 1421, "width": 90, "height": 67},
        {
            "file_id": "p-320",
            "file_unique_id": "u2",
            "file_size": 20556,
            "width": 320,
            "height": 237,
        },
        {
            "file_id": "p-800",
            "file_unique_id": "u3",
            "file_size": 103850,
            "width": 800,
            "height": 593,
        },
        {
            "file_id": "p-1052",
            "file_unique_id": "u4",
            "file_size": 124791,
            "width": 1052,
            "height": 780,
        },
    ],
    "caption": "Alt: A made-up window with a made-up drum score",
}


def update(message: Mapping[str, object], **extra: object) -> dict[str, object]:
    base: dict[str, object] = {
        "message_id": 42,
        "date": 1_700_000_000,
        "chat": {"id": CHANNEL, "type": "channel", "username": "AChannel"},
    }
    base.update(message)
    base.update(extra)
    return {"update_id": 7, "channel_post": base}


def entity(kind: str, offset: int, length: int, **more: object) -> dict[str, object]:
    return {"type": kind, "offset": offset, "length": length, **more}


def post_of(result: Post | Skip) -> Post:
    assert isinstance(result, Post), result
    return result


def sized(
    file_id: str = "f", width: object = 10, height: object = 20, **more: object
) -> dict[str, object]:
    return {"file_id": file_id, "width": width, "height": height, **more}


# --- find_picture


def test_a_photo_is_its_last_size() -> None:
    message = {"photo": [sized("small", 90, 67, file_size=1), sized("big", 1052, 780, file_size=9)]}
    assert find_picture(message) == Picture(PictureKind.PHOTO, "big", 1052, 780, 9)


def test_a_photo_without_size_in_bytes_has_none() -> None:
    assert find_picture({"photo": [sized("a", 3, 4)]}) == Picture(
        PictureKind.PHOTO, "a", 3, 4, None
    )


def test_a_gif_is_its_animation() -> None:
    message = {"animation": sized("g", 320, 138, file_size=30075, mime_type="video/mp4")}
    assert find_picture(message) == Picture(PictureKind.GIF, "g", 320, 138, 30075)


def test_animation_wins_over_the_document_beside_it() -> None:
    message = {
        "animation": sized("the-animation", 320, 138, file_size=5),
        "document": sized("the-document", 1, 2, file_size=6),
    }
    assert find_picture(message) == Picture(PictureKind.GIF, "the-animation", 320, 138, 5)


def test_a_malformed_animation_is_not_rescued_by_the_document() -> None:
    assert find_picture({"animation": {"file_id": "g"}, "document": sized("d")}) is None


@pytest.mark.parametrize("key", ["document", "video", "sticker", "video_note", "audio", "voice"])
def test_these_alone_are_no_picture(key: str) -> None:
    assert find_picture({key: sized("x", 5, 5, file_size=3, mime_type="image/gif")}) is None


def test_a_message_without_media_has_no_picture() -> None:
    assert find_picture({}) is None
    assert find_picture({"text": "x"}) is None


@pytest.mark.parametrize("size", [-1, "7", 7.5, True, None, [], {}])
def test_an_unusable_size_in_bytes_is_unknown_and_the_picture_stays(size: object) -> None:
    found = find_picture({"photo": [sized("a", 3, 4, file_size=size)]})
    assert found == Picture(PictureKind.PHOTO, "a", 3, 4, None)


def test_a_size_in_bytes_of_zero_is_kept() -> None:
    assert find_picture({"photo": [sized("a", 3, 4, file_size=0)]}) == Picture(
        PictureKind.PHOTO, "a", 3, 4, 0
    )


BAD_ENTRIES = [
    {},
    {"width": 1, "height": 1},
    {"file_id": "", "width": 1, "height": 1},
    {"file_id": 5, "width": 1, "height": 1},
    {"file_id": None, "width": 1, "height": 1},
    {"file_id": "a", "height": 1},
    {"file_id": "a", "width": 1},
    {"file_id": "a", "width": 0, "height": 1},
    {"file_id": "a", "width": 1, "height": 0},
    {"file_id": "a", "width": -1, "height": 1},
    {"file_id": "a", "width": 1, "height": -1},
    {"file_id": "a", "width": "1", "height": 1},
    {"file_id": "a", "width": 1, "height": "1"},
    {"file_id": "a", "width": 1.0, "height": 1},
    {"file_id": "a", "width": 1, "height": 1.0},
    {"file_id": "a", "width": True, "height": 1},
    {"file_id": "a", "width": 1, "height": True},
    "text",
    5,
    None,
    [],
    [{"file_id": "a", "width": 1, "height": 1}],
]


@pytest.mark.parametrize("entry", BAD_ENTRIES)
def test_an_unusable_photo_size_is_no_picture(entry: object) -> None:
    assert find_picture({"photo": [entry]}) is None


@pytest.mark.parametrize("entry", BAD_ENTRIES)
def test_an_unusable_animation_is_no_picture(entry: object) -> None:
    assert find_picture({"animation": entry}) is None


def test_a_malformed_last_size_means_no_picture_even_when_an_earlier_one_is_fine() -> None:
    assert find_picture({"photo": [sized("good", 5, 5), {"file_id": "bad"}]}) is None


@pytest.mark.parametrize("photo", [[], "photo", 5, None, {}, {"file_id": "a", "width": 1}])
def test_a_photo_that_is_no_list_of_sizes_is_no_picture(photo: object) -> None:
    assert find_picture({"photo": photo}) is None


# --- cut_alt


def test_the_last_line_is_the_alternative_text() -> None:
    assert cut_alt("Hello\nAlt: A drum score") == AltCut("Hello", "A drum score")


@pytest.mark.parametrize("prefix", ["Alt:", "alt:", "ALT:", "aLt:"])
def test_the_prefix_is_in_any_case(prefix: str) -> None:
    assert cut_alt(f"Hello\n{prefix} x") == AltCut("Hello", "x")


def test_leading_spaces_are_allowed() -> None:
    assert cut_alt("Hello\n   Alt: x") == AltCut("Hello", "x")


def test_the_text_after_the_colon_is_trimmed_and_needs_no_space() -> None:
    assert cut_alt("Hello\nAlt:x") == AltCut("Hello", "x")
    assert cut_alt("Hello\nAlt:   two  words \t") == AltCut("Hello", "two  words")


def test_trailing_white_space_after_the_line_is_dropped() -> None:
    assert cut_alt("Hello\nAlt: x\n\n \n") == AltCut("Hello", "x")


def test_nothing_after_the_colon_is_no_alternative_text_and_the_line_is_cut() -> None:
    assert cut_alt("Hello\nAlt:") == AltCut("Hello", None)
    assert cut_alt("Hello\nAlt:  \n ") == AltCut("Hello", None)


def test_blank_lines_and_white_space_before_the_line_are_cut_too() -> None:
    assert cut_alt("Hello  \n\n \t\n\nAlt: x") == AltCut("Hello", "x")


def test_the_white_space_at_the_start_of_the_caption_stays() -> None:
    assert cut_alt("  Hello\nAlt: x") == AltCut("  Hello", "x")


def test_a_caption_of_only_the_line_leaves_no_text() -> None:
    assert cut_alt("Alt: x") == AltCut("", "x")
    assert cut_alt("\n  Alt: x") == AltCut("", "x")
    assert cut_alt("Alt:") == AltCut("", None)


def test_several_lines_before_it_stay() -> None:
    assert cut_alt("One\n\nTwo\nThree\nAlt: x") == AltCut("One\n\nTwo\nThree", "x")


def test_a_second_prefix_inside_the_text_is_part_of_it() -> None:
    assert cut_alt("Hello\nAlt: Alt: x") == AltCut("Hello", "Alt: x")


def test_emoji_and_other_text_are_kept_in_the_alternative_text() -> None:
    assert cut_alt("Hi 😀\nAlt: 日本 😀") == AltCut("Hi 😀", "日本 😀")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Hello",
        "Alt: x\nHello",
        "Hello\nAlt: x\nmore",
        "Hello Alt: x",
        "Hello\nAltitude: 3",
        "Hello\nAl: x",
        "Hello\nAlt x",
        "Hello\nA lt: x",
        "Hello\nNot Alt: x",
        "Hello  \n",
        "  \n",
    ],
)
def test_without_the_line_nothing_is_cut(text: str) -> None:
    assert cut_alt(text) == AltCut(text, None)


# --- read: the owner's two posts of 2026-12-15


def test_the_owners_gif_is_a_picture_post_without_text() -> None:
    result = post_of(read({"update_id": 1, "channel_post": GIF_MESSAGE}, CHANNEL))
    assert result == Post(
        77,
        1_765_800_000,
        [],
        Picture(PictureKind.GIF, "gif-file-id", 320, 138, 30075),
        "A made-up cat falls off a made-up shelf",
        False,
    )


def test_the_owners_photo_is_a_picture_post_without_text() -> None:
    result = post_of(read({"update_id": 2, "channel_post": PHOTO_MESSAGE}, CHANNEL))
    assert result == Post(
        78,
        1_765_800_100,
        [],
        Picture(PictureKind.PHOTO, "p-1052", 1052, 780, 124791),
        "A made-up window with a made-up drum score",
        False,
    )


# --- read: the picture, the text and the line


def test_a_photo_with_text_and_the_line_gives_blocks_without_the_line() -> None:
    message = {
        "photo": [sized("p", 4, 3, file_size=10)],
        "caption": "My app #Stickler is out\nhttps://x.y/\nAlt: A window",
        "caption_entities": [entity("hashtag", 7, 9), entity("url", 24, 10)],
    }
    result = post_of(read(update(message), CHANNEL))
    assert result.picture == Picture(PictureKind.PHOTO, "p", 4, 3, 10)
    assert result.alt == "A window"
    assert [block.text for block in result.blocks] == ["My app #Stickler is out\nhttps://x.y/"]


def test_a_picture_without_the_line_has_no_alternative_text() -> None:
    message = {"photo": [sized("p")], "caption": "Just text"}
    result = post_of(read(update(message), CHANNEL))
    assert result.alt is None
    assert result.blocks == [Block("paragraph", (Run("Just text"),))]


def test_an_empty_line_is_cut_and_gives_no_alternative_text() -> None:
    result = post_of(read(update({"photo": [sized("p")], "caption": "Text\nAlt:  "}), CHANNEL))
    assert result.alt is None
    assert result.blocks == [Block("paragraph", (Run("Text"),))]


def test_a_picture_without_any_caption_is_a_post_with_no_blocks() -> None:
    for message in ({"photo": [sized("p")]}, {"photo": [sized("p")], "caption": ""}):
        result = post_of(read(update(message), CHANNEL))
        assert result.blocks == []
        assert result.picture is not None
        assert result.alt is None


def test_a_picture_with_only_white_space_is_a_post_with_no_blocks() -> None:
    result = post_of(read(update({"animation": sized("g"), "caption": " \n "}), CHANNEL))
    assert result.blocks == []
    assert result.picture == Picture(PictureKind.GIF, "g", 10, 20, None)


def test_the_line_stays_in_a_text_post() -> None:
    result = post_of(read(update({"text": "Hello\nAlt: x"}), CHANNEL))
    assert result.alt is None and result.picture is None
    assert [block.text for block in result.blocks] == ["Hello\nAlt: x"]


def test_a_text_message_with_a_photo_key_is_a_text_post() -> None:
    result = post_of(read(update({"text": "Hello\nAlt: x", "photo": [sized("p")]}), CHANNEL))
    assert result.picture is None and result.alt is None
    assert [block.text for block in result.blocks] == ["Hello\nAlt: x"]


@pytest.mark.parametrize(
    "message",
    [
        {"caption": "Hello\nAlt: x"},
        {"document": sized("d"), "caption": "Hello\nAlt: x"},
        {"video": sized("v"), "caption": "Hello\nAlt: x"},
        {"photo": [{"file_id": "bad"}], "caption": "Hello\nAlt: x"},
    ],
)
def test_the_line_stays_in_a_caption_without_a_picture(message: dict[str, object]) -> None:
    result = post_of(read(update(message), CHANNEL))
    assert result.picture is None and result.alt is None
    assert [block.text for block in result.blocks] == ["Hello\nAlt: x"]


@pytest.mark.parametrize(
    "message",
    [
        {"document": sized("d")},
        {"video": sized("v"), "caption": " "},
        {"sticker": sized("s")},
        {"video_note": sized("n")},
        {"poll": {"id": "1"}},
        {"photo": [{"file_id": "x"}]},
    ],
)
def test_no_picture_and_no_text_is_skipped_as_no_text(message: dict[str, object]) -> None:
    assert read(update(message), CHANNEL) == Skip(SkipReason.NO_TEXT)


# --- read: the cut and the entities


def test_an_entity_in_the_cut_is_dropped() -> None:
    message = {
        "photo": [sized("p")],
        "caption": "Hello\nAlt: some words",
        "caption_entities": [entity("bold", 0, 5), entity("bold", 11, 5)],
    }
    result = post_of(read(update(message), CHANNEL))
    assert result.blocks == [Block("paragraph", (Run("Hello", BOLD),))]


def test_an_entity_reaching_into_the_cut_ends_before_it() -> None:
    message = {
        "photo": [sized("p")],
        "caption": "Hello world\nAlt: x",
        "caption_entities": [entity("bold", 6, 12)],
    }
    result = post_of(read(update(message), CHANNEL))
    assert result.blocks == [Block("paragraph", (Run("Hello "), Run("world", BOLD)))]


def test_an_entity_over_the_whole_caption_is_shortened_to_the_kept_text() -> None:
    message = {
        "animation": sized("g"),
        "caption": "One\n\nTwo\nAlt: x",
        "caption_entities": [entity("bold", 0, 15)],
    }
    result = post_of(read(update(message), CHANNEL))
    assert result.blocks == [
        Block("paragraph", (Run("One", BOLD),)),
        Block("paragraph", (Run("Two", BOLD),)),
    ]


def test_an_entity_that_ends_exactly_where_the_text_does_is_kept_whole() -> None:
    message = {
        "photo": [sized("p")],
        "caption": "Hello\nAlt: x",
        "caption_entities": [entity("bold", 0, 5)],
    }
    assert post_of(read(update(message), CHANNEL)).blocks == [
        Block("paragraph", (Run("Hello", BOLD),))
    ]


def test_an_entity_starting_exactly_where_the_cut_starts_is_dropped() -> None:
    message = {
        "photo": [sized("p")],
        "caption": "Hi\nAlt: x",
        "caption_entities": [entity("bold", 2, 1), entity("italic", 0, 2)],
    }
    assert post_of(read(update(message), CHANNEL)).blocks == [
        Block("paragraph", (Run("Hi", ITALIC),))
    ]


def test_an_entity_in_the_white_space_before_the_line_is_dropped_or_shortened() -> None:
    message = {
        "photo": [sized("p")],
        "caption": "Hi\n\nAlt: x",
        "caption_entities": [entity("bold", 2, 2), entity("italic", 0, 3)],
    }
    result = post_of(read(update(message), CHANNEL))
    assert result.blocks == [Block("paragraph", (Run("Hi", ITALIC),))]


def test_utf16_offsets_with_emoji_are_turned_into_the_kept_text() -> None:
    message = {
        "photo": [sized("p")],
        "caption": "😀 ok 😀\nAlt: 😀 x",
        # UTF-16: an emoji is 2 units, so "ok" is at 3, the last emoji at 6; the line starts at 9.
        "caption_entities": [entity("bold", 3, 2), entity("italic", 6, 8), entity("bold", 14, 2)],
    }
    result = post_of(read(update(message), CHANNEL))
    assert result.alt == "😀 x"
    assert result.blocks == [
        Block("paragraph", (Run("😀 "), Run("ok", BOLD), Run(" "), Run("😀", ITALIC)))
    ]


def test_an_entity_that_splits_an_emoji_is_still_refused() -> None:
    message = {
        "photo": [sized("p")],
        "caption": "😀 a\nAlt: x",
        "caption_entities": [entity("bold", 1, 3)],
    }
    assert post_of(read(update(message), CHANNEL)).blocks == [Block("paragraph", (Run("😀 a"),))]


# --- read: albums


def test_an_album_message_is_marked_and_keeps_its_picture() -> None:
    message = {"media_group_id": "9", "photo": [sized("p")], "caption": "Album\nAlt: x"}
    result = post_of(read(update(message), CHANNEL))
    assert result.album is True
    assert result.picture == Picture(PictureKind.PHOTO, "p", 10, 20, None)
    assert result.alt == "x"
    assert [block.text for block in result.blocks] == ["Album"]


def test_a_single_message_is_no_album() -> None:
    assert post_of(read(update({"photo": [sized("p")], "caption": "x"}), CHANNEL)).album is False


def test_an_album_message_without_a_caption_is_skipped() -> None:
    for caption in ({}, {"caption": ""}):
        message = {"media_group_id": "9", "photo": [sized("p")], **caption}
        assert read(update(message), CHANNEL) == Skip(SkipReason.ALBUM_FOLLOW_UP)


def test_an_album_message_whose_caption_is_only_the_line_is_a_post() -> None:
    message = {"media_group_id": "9", "photo": [sized("p")], "caption": "Alt: x"}
    result = post_of(read(update(message), CHANNEL))
    assert result.blocks == [] and result.alt == "x" and result.album is True
