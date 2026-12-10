"""Tests for the texts of a thread on Mastodon."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from taaada.relay.mastodon import ADDRESS, URL_LENGTH, mastodon_blocks, mastodon_parts
from taaada.relay.thread import number_line
from taaada.split import Block, BlockKind, Run, Style

FAST = settings(max_examples=80, deadline=None, derandomize=True, database=None)

NUMBER = re.compile(r"\n\n\((\d+)/(\d+)\)\Z")


def paragraph(*runs: Run) -> Block:
    return Block("paragraph", runs)


def mastodon_count(text: str) -> int:
    """How Mastodon counts: every http(s) address as 23, the rest in code points."""
    return len(ADDRESS.sub("", text)) + URL_LENGTH * len(ADDRESS.findall(text))


def text_of(blocks: list[Block]) -> str:
    return "\n\n".join(block.text for block in blocks)


# --- the rewrite ---------------------------------------------------------------------------


def test_styles_are_dropped() -> None:
    block = paragraph(Run("a ", frozenset({Style.BOLD})), Run("b", frozenset({Style.CODE})))
    [shown] = mastodon_blocks([block])
    assert shown.kind == "paragraph"
    assert shown.text == "a b"
    assert all(not run.styles and run.link is None for run in shown.runs)


def test_a_hidden_link_is_written_out() -> None:
    block = paragraph(Run("see "), Run("here", link="https://example.com/x"), Run(" now"))
    assert mastodon_blocks([block])[0].text == "see here (https://example.com/x) now"


def test_adjacent_runs_of_one_link_are_one_hidden_link() -> None:
    link = "https://example.com/x"
    block = paragraph(Run("so", frozenset({Style.BOLD}), link), Run("me", link=link), Run(" end"))
    assert mastodon_blocks([block])[0].text == "some (https://example.com/x) end"


def test_runs_of_different_links_are_two_links() -> None:
    block = paragraph(Run("a", link="https://x.example/1"), Run("b", link="https://x.example/2"))
    assert mastodon_blocks([block])[0].text == "a (https://x.example/1)b (https://x.example/2)"


def test_the_address_itself_stays() -> None:
    link = "https://example.com/x"
    assert mastodon_blocks([paragraph(Run(link, link=link))])[0].text == link
    assert (
        mastodon_blocks([paragraph(Run("https://e", link=link), Run(".com/x", link=link))])[0].text
        == "https://e.com/x (https://example.com/x)"
    )


def test_a_quote_gets_a_marker_on_each_line() -> None:
    block = Block("quote", (Run("one\ntwo "), Run("three", link="https://a.example/"), Run("\n4")))
    assert mastodon_blocks([block])[0].text == ("> one\n> two three (https://a.example/)\n> 4")
    assert mastodon_blocks([block])[0].kind == "quote"


def test_preformatted_keeps_its_text_exactly() -> None:
    code = "  def f():\n\n    return 1  \n"
    block = Block("preformatted", (Run(code, frozenset({Style.CODE})),), "python")
    [shown] = mastodon_blocks([block])
    assert shown.kind == "preformatted"
    assert shown.text == code
    assert shown.language == "python"


def test_tags_stay_text() -> None:
    assert mastodon_blocks([paragraph(Run("#tag", tag=True))])[0].text == "#tag"


# --- the parts -----------------------------------------------------------------------------


def test_a_short_post_is_one_part() -> None:
    assert mastodon_parts([paragraph(Run("hello"))], 500) == ["hello"]


def test_a_hidden_link_becomes_word_and_address() -> None:
    parts = mastodon_parts([paragraph(Run("here", link="https://example.com/a"))], 500)
    assert parts == ["here (https://example.com/a)"]


def test_a_post_of_1000_characters_is_a_thread() -> None:
    words = " ".join(["word"] * 200)  # 999 characters
    parts = mastodon_parts([paragraph(Run(words))], 500)
    assert len(parts) == 3
    assert parts[0].endswith("\n\n(1/3)")
    assert parts[2].endswith("\n\n(3/3)")
    assert all(mastodon_count(part) <= 500 for part in parts)


def test_a_short_address_does_not_break_the_limit() -> None:
    url = "https://t.co/x"  # 14 characters, counted 23 by Mastodon
    # 485 characters of text in two paragraphs: 14 + 485 + 1 fits 500 by `len`, not by Mastodon.
    text = "a" * 485
    post = [paragraph(Run(text + " " + url))]
    assert len(text + " " + url) == 500
    parts = mastodon_parts(post, 500)
    assert len(parts) == 2
    assert all(mastodon_count(part) <= 500 for part in parts)
    assert mastodon_count("x " + url) == 25


def test_the_deficit_of_every_address_is_kept_free() -> None:
    # Two addresses of 14 characters: 18 units are kept free, 130 characters of text.
    url = "https://t.co/x"
    text = f"{url} {url} " + "a" * 100
    assert len(text) == 130
    assert mastodon_parts([paragraph(Run(text))], 148) == [text]
    parts = mastodon_parts([paragraph(Run(text))], 147)
    assert len(parts) == 2
    assert all(mastodon_count(part) <= 147 for part in parts)


def test_an_address_of_23_or_more_has_no_deficit() -> None:
    url = "https://example.com/" + "a" * 3  # 23 characters
    assert len(url) == 23
    post = [paragraph(Run(url + " " + "b" * 100))]
    assert len(mastodon_parts(post, len(url) + 101)) == 1
    assert len(mastodon_parts(post, len(url) + 100)) == 2


def test_an_address_of_22_has_a_deficit_of_one() -> None:
    url = "https://example.com/" + "a" * 2
    assert len(url) == 22
    post = [paragraph(Run(url + " " + "b" * 100))]
    assert len(mastodon_parts(post, 124)) == 1
    assert len(mastodon_parts(post, 123)) == 2


def test_the_deficit_includes_the_address_of_a_hidden_link() -> None:
    post = [paragraph(Run("w", link="https://t.co/x"), Run(" " + "b" * 100))]
    shown = "w (https://t.co/x) " + "b" * 100  # 119 long, 9 short
    assert len(shown) == 119
    assert len(mastodon_parts(post, 128)) == 1
    assert len(mastodon_parts(post, 127)) == 2


def test_punctuation_after_an_address_is_not_part_of_it() -> None:
    assert ADDRESS.findall("see (https://t.co/x). Or https://t.co/y, ok") == [
        "https://t.co/x",
        "https://t.co/y",
    ]
    assert ADDRESS.findall("HTTP://T.CO/X") == ["HTTP://T.CO/X"]
    assert ADDRESS.findall("https://") == []


def test_a_quote_keeps_its_lines_in_a_thread() -> None:
    quote = Block("quote", (Run("line one\nline two"),))
    assert mastodon_parts([quote], 500) == ["> line one\n> line two"]


def test_code_keeps_its_indentation_in_a_thread() -> None:
    code = "a\n    b\n\n  c"
    block = Block("preformatted", (Run(code),))
    assert mastodon_parts([block], 500) == [code]


def test_too_many_short_addresses_for_the_limit_are_an_error() -> None:
    post = [paragraph(Run(" ".join(["https://t.co/x"] * 40)))]
    with pytest.raises(ValueError, match="room"):
        mastodon_parts(post, 100)


# --- properties ----------------------------------------------------------------------------

PLAIN = st.sampled_from(["a", "bb", "word", "longerword", "é", "😀", "🇩🇪", "#tag", "ü" * 20])
URLS = st.sampled_from(
    [
        "https://t.co/x",
        "https://a.bc/",
        "http://example.com/some/path",
        "https://example.com/" + "p" * 40,
    ]
)
TOKENS = st.one_of(
    PLAIN.map(lambda text: Run(text)),
    URLS.map(lambda url: Run(url)),
    URLS.map(lambda url: Run("w", link=url)),
)


@st.composite
def paragraphs(draw: st.DrawFn) -> Block:
    kinds: list[BlockKind] = ["paragraph", "paragraph", "quote", "preformatted"]
    kind = draw(st.sampled_from(kinds))
    tokens = draw(st.lists(TOKENS, min_size=1, max_size=25))
    runs: list[Run] = []
    for index, token in enumerate(tokens):
        if index:
            runs.append(Run(draw(st.sampled_from([" ", " ", " ", "\n"]))))
        runs.append(token)
    if kind == "preformatted":
        return Block(kind, (Run("".join(run.text for run in runs)),))
    return Block(kind, tuple(runs))


POSTS = st.lists(paragraphs(), min_size=1, max_size=5)


@given(post=POSTS, limit=st.integers(200, 700))
@FAST
def test_every_part_is_within_the_limit_as_mastodon_counts(post: list[Block], limit: int) -> None:
    for part in mastodon_parts(post, limit):
        assert mastodon_count(part) <= limit


@given(post=POSTS, limit=st.integers(200, 700))
@FAST
def test_numbers_run_from_one_to_the_number_of_parts(post: list[Block], limit: int) -> None:
    parts = mastodon_parts(post, limit)
    if len(parts) == 1:
        assert NUMBER.search(parts[0]) is None
        return
    for index, part in enumerate(parts, 1):
        assert part.endswith(number_line(index, len(parts)))


@given(post=POSTS, limit=st.integers(200, 700))
@FAST
def test_joined_parts_give_the_rewritten_text_back_except_white_space_at_cuts(
    post: list[Block], limit: int
) -> None:
    parts = mastodon_parts(post, limit)
    bodies = [NUMBER.sub("", part) if len(parts) > 1 else part for part in parts]
    expected = text_of(mastodon_blocks(post))
    assert "".join("".join(bodies).split()) == "".join(expected.split())
