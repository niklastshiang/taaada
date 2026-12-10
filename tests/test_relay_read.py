"""Tests for `relay.read`: one Telegram update becomes blocks, or the reason it is not relayed."""

from collections.abc import Mapping

import pytest

from taaada.relay.read import Post, Skip, SkipReason, read
from taaada.split import Block, Run, Style

CHANNEL = -1001234567890
BOLD = frozenset({Style.BOLD})


def update(message: Mapping[str, object] | None = None, **extra: object) -> dict[str, object]:
    base: dict[str, object] = {
        "message_id": 42,
        "date": 1_700_000_000,
        "chat": {"id": CHANNEL, "type": "channel", "title": "A channel", "username": "AChannel"},
    }
    base.update(message or {})
    base.update(extra)
    return {"update_id": 7, "channel_post": base}


def entity(kind: str, offset: int, length: int, **more: object) -> dict[str, object]:
    return {"type": kind, "offset": offset, "length": length, **more}


def blocks_of(result: Post | Skip) -> list[Block]:
    assert isinstance(result, Post), result
    return result.blocks


def post_with(text: str, *entities: dict[str, object]) -> list[Block]:
    return blocks_of(read(update({"text": text, "entities": list(entities)}), CHANNEL))


def reason(result: Post | Skip) -> SkipReason:
    assert isinstance(result, Skip), result
    return result.reason


def test_plain_text_is_one_paragraph() -> None:
    result = read(update({"text": "Hello world"}), CHANNEL)
    assert result == Post(42, 1_700_000_000, [Block("paragraph", (Run("Hello world"),))])


def test_realistic_channel_post() -> None:
    message = {
        "message_id": 1234,
        "sender_chat": {"id": CHANNEL, "type": "channel", "title": "A channel"},
        "chat": {"id": CHANNEL, "type": "channel", "title": "A channel", "username": "AChannel"},
        "date": 1_765_000_000,
        "text": "Release 17 is out 🎉\n\nSee notes: https://example.com/notes #release",
        "entities": [
            entity("bold", 0, 10),
            entity("url", 33, 25),
            entity("hashtag", 59, 8),
        ],
    }
    result = read({"update_id": 99, "channel_post": message}, CHANNEL)
    assert result == Post(
        1234,
        1_765_000_000,
        [
            Block("paragraph", (Run("Release 17", BOLD), Run(" is out 🎉"))),
            Block(
                "paragraph",
                (
                    Run("See notes: "),
                    Run("https://example.com/notes", link="https://example.com/notes"),
                    Run(" "),
                    Run("#release", tag=True),
                ),
            ),
        ],
    )


@pytest.mark.parametrize(
    ("kind", "style"),
    [
        ("bold", Style.BOLD),
        ("italic", Style.ITALIC),
        ("underline", Style.UNDERLINE),
        ("strikethrough", Style.STRIKETHROUGH),
        ("code", Style.CODE),
    ],
)
def test_style_entities(kind: str, style: Style) -> None:
    assert post_with("a bc d", entity(kind, 2, 2)) == [
        Block("paragraph", (Run("a "), Run("bc", frozenset({style})), Run(" d")))
    ]


def test_pre_is_a_preformatted_block_with_its_language() -> None:
    blocks = post_with("Run:\n\nx = 1\ny = 2", entity("pre", 6, 11, language="python"))
    assert blocks == [
        Block("paragraph", (Run("Run:"),)),
        Block("preformatted", (Run("x = 1\ny = 2"),), "python"),
    ]


def test_pre_without_language() -> None:
    assert post_with("x = 1", entity("pre", 0, 5)) == [Block("preformatted", (Run("x = 1"),))]


def test_pre_ignores_a_language_that_is_not_text() -> None:
    assert post_with("x", entity("pre", 0, 1, language=5)) == [Block("preformatted", (Run("x"),))]


def test_pre_in_the_middle_of_a_line_splits_the_paragraph_around_it() -> None:
    assert post_with("a b c", entity("pre", 2, 1)) == [
        Block("paragraph", (Run("a"),)),
        Block("preformatted", (Run("b"),)),
        Block("paragraph", (Run("c"),)),
    ]


@pytest.mark.parametrize("kind", ["blockquote", "expandable_blockquote"])
def test_quote_entities(kind: str) -> None:
    blocks = post_with("Intro\n\nline one\nline two\n\nOutro", entity(kind, 7, 17))
    assert blocks == [
        Block("paragraph", (Run("Intro"),)),
        Block("quote", (Run("line one\nline two"),)),
        Block("paragraph", (Run("Outro"),)),
    ]


def test_quote_keeps_inline_formatting() -> None:
    blocks = post_with("quoted words", entity("blockquote", 0, 12), entity("bold", 7, 5))
    assert blocks == [Block("quote", (Run("quoted "), Run("words", BOLD)))]


def test_text_link_links_its_words() -> None:
    blocks = post_with("see docs now", entity("text_link", 4, 4, url="https://example.com/d"))
    assert blocks == [
        Block("paragraph", (Run("see "), Run("docs", link="https://example.com/d"), Run(" now")))
    ]


def test_url_links_the_address_itself() -> None:
    text = "go http://example.com/a?b=1 now"
    assert post_with(text, entity("url", 3, 24)) == [
        Block(
            "paragraph",
            (
                Run("go "),
                Run("http://example.com/a?b=1", link="http://example.com/a?b=1"),
                Run(" now"),
            ),
        )
    ]


def test_url_without_scheme_stays_plain_text() -> None:
    assert post_with("see example.com now", entity("url", 4, 11)) == [
        Block("paragraph", (Run("see example.com now"),))
    ]


@pytest.mark.parametrize("url", ["javascript:alert(1)", "ftp://x.y/z", "tg://user?id=1", "", None])
def test_text_link_with_another_scheme_stays_plain_text(url: object) -> None:
    assert post_with("click", entity("text_link", 0, 5, url=url)) == [
        Block("paragraph", (Run("click"),))
    ]


def test_scheme_check_ignores_case() -> None:
    blocks = post_with("x", entity("text_link", 0, 1, url="HTTPS://Example.com"))
    assert blocks == [Block("paragraph", (Run("x", link="HTTPS://Example.com"),))]


def test_link_with_white_space_in_it_is_not_set() -> None:
    blocks = post_with("x", entity("text_link", 0, 1, url="https://a.b/c d"))
    assert blocks == [Block("paragraph", (Run("x"),))]


def test_hashtag_is_a_tag_on_its_words() -> None:
    assert post_with("a #tag b", entity("hashtag", 2, 4)) == [
        Block("paragraph", (Run("a "), Run("#tag", tag=True), Run(" b")))
    ]


@pytest.mark.parametrize(
    "kind",
    ["mention", "spoiler", "custom_emoji", "cashtag", "email", "phone_number", "bot_command",
     "text_mention", "something_new"],
)  # fmt: skip
def test_other_entities_are_plain_text(kind: str) -> None:
    assert post_with("a bc d", entity(kind, 2, 2)) == [Block("paragraph", (Run("a bc d"),))]


def test_blank_lines_separate_paragraphs_and_single_newlines_stay() -> None:
    assert post_with("one\ntwo\n\nthree\n\n\n\nfour") == [
        Block("paragraph", (Run("one\ntwo"),)),
        Block("paragraph", (Run("three"),)),
        Block("paragraph", (Run("four"),)),
    ]


def test_text_around_paragraph_breaks_is_trimmed_and_empty_blocks_are_dropped() -> None:
    assert post_with("\n\n  hello  \n\n") == [Block("paragraph", (Run("hello"),))]


def test_style_crossing_a_paragraph_break_applies_to_both_paragraphs() -> None:
    assert post_with("ab\n\ncd", entity("bold", 0, 6)) == [
        Block("paragraph", (Run("ab", BOLD),)),
        Block("paragraph", (Run("cd", BOLD),)),
    ]


def test_offsets_count_utf16_units_after_an_emoji() -> None:
    # "😀" is two UTF-16 units, so "bold" starts at unit 3.
    assert post_with("😀 bold", entity("bold", 3, 4)) == [
        Block("paragraph", (Run("😀 "), Run("bold", BOLD)))
    ]


def test_offsets_count_utf16_units_inside_an_entity() -> None:
    # "a😀b" inside the entity is 4 units long.
    assert post_with("x a😀b y", entity("bold", 2, 4)) == [
        Block("paragraph", (Run("x "), Run("a😀b", BOLD), Run(" y")))
    ]


def test_offsets_after_several_emoji_and_non_astral_characters() -> None:
    text = "😀😀é 日本 tail"
    start = 4 + 1 + 1 + 2 + 1  # two emoji, é, space, two BMP characters, space
    assert post_with(text, entity("italic", start, 4)) == [
        Block("paragraph", (Run("😀😀é 日本 "), Run("tail", frozenset({Style.ITALIC}))))
    ]


def test_entity_that_cuts_a_surrogate_pair_is_ignored() -> None:
    assert post_with("😀x", entity("bold", 1, 2)) == [Block("paragraph", (Run("😀x"),))]
    assert post_with("😀x", entity("bold", 0, 1)) == [Block("paragraph", (Run("😀x"),))]


def test_nested_entities_combine() -> None:
    blocks = post_with(
        "a bold link z",
        entity("text_link", 2, 9, url="https://e.x/"),
        entity("bold", 2, 4),
    )
    assert blocks == [
        Block(
            "paragraph",
            (
                Run("a "),
                Run("bold", BOLD, "https://e.x/"),
                Run(" link", link="https://e.x/"),
                Run(" z"),
            ),
        )
    ]


def test_overlapping_entities_combine_on_the_overlap() -> None:
    italic = frozenset({Style.ITALIC})
    both = BOLD | italic
    assert post_with("abcd", entity("bold", 0, 3), entity("italic", 2, 2)) == [
        Block("paragraph", (Run("ab", BOLD), Run("c", both), Run("d", italic)))
    ]


def test_hashtag_inside_bold_keeps_both() -> None:
    assert post_with("#x", entity("bold", 0, 2), entity("hashtag", 0, 2)) == [
        Block("paragraph", (Run("#x", BOLD, tag=True),))
    ]


def test_inline_formatting_inside_pre_is_dropped() -> None:
    assert post_with("code here", entity("pre", 0, 9), entity("bold", 0, 4)) == [
        Block("preformatted", (Run("code here"),))
    ]


def test_overlapping_block_entities_keep_the_first() -> None:
    blocks = post_with("abcdef", entity("pre", 0, 4), entity("blockquote", 2, 4))
    assert blocks == [Block("preformatted", (Run("abcd"),)), Block("paragraph", (Run("ef"),))]


def test_caption_is_used_with_its_entities() -> None:
    message = {
        "photo": [{"file_id": "x"}],
        "caption": "Look 😀 here",
        "caption_entities": [entity("bold", 8, 4)],
    }
    assert blocks_of(read(update(message), CHANNEL)) == [
        Block("paragraph", (Run("Look 😀 "), Run("here", BOLD)))
    ]


def test_text_wins_over_caption_and_entities_are_not_mixed_up() -> None:
    message = {"text": "abc", "caption": "xyz", "caption_entities": [entity("bold", 0, 3)]}
    assert blocks_of(read(update(message), CHANNEL)) == [Block("paragraph", (Run("abc"),))]


def test_album_item_with_caption_is_relayed() -> None:
    message = {"media_group_id": "1", "caption": "The album", "photo": []}
    assert blocks_of(read(update(message), CHANNEL)) == [Block("paragraph", (Run("The album"),))]


def test_channel_by_id() -> None:
    assert isinstance(read(update({"text": "x"}), CHANNEL), Post)
    assert reason(read(update({"text": "x"}), CHANNEL + 1)) is SkipReason.OTHER_CHAT


@pytest.mark.parametrize("channel", ["@AChannel", "achannel", "@ACHANNEL", "AChannel"])
def test_channel_by_username_ignores_case_and_at(channel: str) -> None:
    assert isinstance(read(update({"text": "x"}), channel), Post)


def test_channel_by_id_as_text() -> None:
    assert isinstance(read(update({"text": "x"}), str(CHANNEL)), Post)
    assert reason(read(update({"text": "x"}), str(CHANNEL + 1))) is SkipReason.OTHER_CHAT


def test_other_username_is_another_chat() -> None:
    assert reason(read(update({"text": "x"}), "@Other")) is SkipReason.OTHER_CHAT


def test_chat_without_username_does_not_match_a_name() -> None:
    message = {"text": "x", "chat": {"id": CHANNEL, "type": "channel"}}
    assert reason(read(update(message), "@AChannel")) is SkipReason.OTHER_CHAT
    assert isinstance(read(update(message), CHANNEL), Post)


def test_empty_channel_never_matches() -> None:
    message = {"text": "x", "chat": {"id": 5, "type": "channel", "username": ""}}
    assert reason(read(update(message), "@")) is SkipReason.OTHER_CHAT


@pytest.mark.parametrize(
    "key", ["message", "edited_channel_post", "edited_message", "my_chat_member"]
)
def test_other_update_kinds_are_not_channel_posts(key: str) -> None:
    assert (
        reason(read({"update_id": 1, key: {"text": "x"}}, CHANNEL)) is SkipReason.NOT_CHANNEL_POST
    )


def test_empty_update_is_not_a_channel_post() -> None:
    assert reason(read({}, CHANNEL)) is SkipReason.NOT_CHANNEL_POST


def test_forward_origin_is_a_forward() -> None:
    message = {"text": "x", "forward_origin": {"type": "channel", "date": 1}}
    assert reason(read(update(message), CHANNEL)) is SkipReason.FORWARD


def test_automatic_forward_is_a_forward() -> None:
    message = {"text": "x", "is_automatic_forward": True}
    assert reason(read(update(message), CHANNEL)) is SkipReason.FORWARD


def test_is_automatic_forward_false_is_not_a_forward() -> None:
    message = {"text": "x", "is_automatic_forward": False}
    assert isinstance(read(update(message), CHANNEL), Post)


@pytest.mark.parametrize(
    "message",
    [{"sticker": {"file_id": "x"}}, {"photo": [{"file_id": "x"}]}, {"poll": {"id": "1"}},
     {"text": ""}, {"text": "  \n\n "}, {"caption": ""}],
)  # fmt: skip
def test_post_without_text_is_skipped(message: dict[str, object]) -> None:
    assert reason(read(update(message), CHANNEL)) is SkipReason.NO_TEXT


@pytest.mark.parametrize("message", [{"photo": []}, {"photo": [], "caption": ""}])
def test_album_follow_up_is_skipped(message: dict[str, object]) -> None:
    assert reason(read(update({**message, "media_group_id": "99"}), CHANNEL)) is (
        SkipReason.ALBUM_FOLLOW_UP
    )


def test_other_chat_is_decided_before_anything_else() -> None:
    message = {"chat": {"id": 1, "type": "channel"}, "forward_origin": {}, "text": "x"}
    assert reason(read(update(message), CHANNEL)) is SkipReason.OTHER_CHAT


@pytest.mark.parametrize(
    "bad",
    [
        {"channel_post": "text"},
        {"channel_post": None},
        {"channel_post": []},
        {"channel_post": {"text": "x"}},
        {"channel_post": {"text": "x", "chat": "c", "message_id": 1, "date": 1}},
        {"channel_post": {"text": "x", "chat": {"id": CHANNEL}, "date": 1}},
        {"channel_post": {"text": "x", "chat": {"id": CHANNEL}, "message_id": "1", "date": 1}},
        {"channel_post": {"text": "x", "chat": {"id": CHANNEL}, "message_id": True, "date": 1}},
        {"channel_post": {"text": "x", "chat": {"id": CHANNEL}, "message_id": 1}},
        {"channel_post": {"text": "x", "chat": {"id": CHANNEL}, "message_id": 1, "date": 1.5}},
        {"channel_post": {"text": 5, "chat": {"id": CHANNEL}, "message_id": 1, "date": 1}},
        {"channel_post": {"caption": [], "chat": {"id": CHANNEL}, "message_id": 1, "date": 1}},
    ],
)
def test_malformed_updates_are_skipped_not_raised(bad: dict[str, object]) -> None:
    assert reason(read(bad, CHANNEL)) in {SkipReason.MALFORMED, SkipReason.NOT_CHANNEL_POST}
    if isinstance(bad["channel_post"], dict):
        assert reason(read(bad, CHANNEL)) is SkipReason.MALFORMED


def test_chat_id_that_is_not_an_int_is_malformed() -> None:
    message = {"text": "x", "chat": {"id": "7", "type": "channel"}}
    assert reason(read(update(message), CHANNEL)) is SkipReason.MALFORMED


@pytest.mark.parametrize(
    "entities",
    [
        "bold",
        None,
        [5, "x", None, []],
        [{"type": "bold"}],
        [{"offset": 0, "length": 1}],
        [{"type": 1, "offset": 0, "length": 1}],
        [{"type": "bold", "offset": "0", "length": 1}],
        [{"type": "bold", "offset": 0, "length": True}],
        [{"type": "bold", "offset": -1, "length": 2}],
        [{"type": "bold", "offset": 0, "length": 0}],
        [{"type": "bold", "offset": 0, "length": -3}],
        [{"type": "bold", "offset": 2, "length": 5}],
        [{"type": "bold", "offset": 10**30, "length": 1}],
    ],
)
def test_odd_entities_degrade_to_plain_text(entities: object) -> None:
    result = read(update({"text": "abc", "entities": entities}), CHANNEL)
    assert blocks_of(result) == [Block("paragraph", (Run("abc"),))]


def test_valid_entities_survive_next_to_invalid_ones() -> None:
    blocks = post_with("abc", {"type": "bold"}, entity("italic", 0, 3), entity("bold", 5, 1))
    assert blocks == [Block("paragraph", (Run("abc", frozenset({Style.ITALIC})),))]


def test_a_bare_scheme_is_not_a_link() -> None:
    assert post_with("x", entity("text_link", 0, 1, url="https://")) == [
        Block("paragraph", (Run("x"),))
    ]


def test_pre_keeps_its_indentation_and_blank_lines() -> None:
    code = "  if x:\n\n    y"
    assert post_with(code, entity("pre", 0, len(code))) == [Block("preformatted", (Run(code),))]


def test_pre_of_white_space_only_is_dropped() -> None:
    assert post_with("a  ", entity("pre", 1, 2)) == [Block("paragraph", (Run("a"),))]
