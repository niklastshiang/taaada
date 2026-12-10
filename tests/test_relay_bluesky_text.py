"""Tests for the texts and facets of a thread on Bluesky."""

import re

from hypothesis import given, settings
from hypothesis import strategies as st

from taaada.relay.bluesky import LIMIT, BlueskyPart, bluesky_blocks, bluesky_parts, measure
from taaada.relay.thread import number_line
from taaada.split import Block, BlockKind, Run, Style, graphemes

FAST = settings(max_examples=80, deadline=None, derandomize=True, database=None)

NUMBER = re.compile(r"\n\n\((\d+)/(\d+)\)\Z")
LINK = "app.bsky.richtext.facet#link"
TAG = "app.bsky.richtext.facet#tag"


def paragraph(*runs: Run) -> Block:
    return Block("paragraph", runs)


def link_facet(start: int, end: int, uri: str) -> dict[str, object]:
    return {
        "index": {"byteStart": start, "byteEnd": end},
        "features": [{"$type": LINK, "uri": uri}],
    }


def tag_facet(start: int, end: int, tag: str) -> dict[str, object]:
    return {
        "index": {"byteStart": start, "byteEnd": end},
        "features": [{"$type": TAG, "tag": tag}],
    }


def byte_range(facet: dict[str, object]) -> tuple[int, int]:
    index = facet["index"]
    assert isinstance(index, dict)
    return index["byteStart"], index["byteEnd"]


def feature(facet: dict[str, object]) -> dict[str, str]:
    features = facet["features"]
    assert isinstance(features, list)
    [only] = features
    assert isinstance(only, dict)
    return only


def decoded(part: BlueskyPart, facet: dict[str, object]) -> str:
    start, end = byte_range(facet)
    return part.text.encode()[start:end].decode()


def within_limits(text: str) -> bool:
    return len(graphemes(text)) <= LIMIT and len(text.encode()) <= 3000


# --- the measure ---------------------------------------------------------------------------


def test_the_measure_counts_a_grapheme_by_its_bytes_over_ten_rounded_up_at_least_one() -> None:
    assert measure("") == 0
    assert measure("a") == 1
    assert measure("a" * 10) == 10
    assert measure("é") == 1  # 2 bytes
    assert measure("€") == 1  # 3 bytes
    assert measure("😀") == 1  # 4 bytes
    assert measure("🇩🇪") == 1  # 8 bytes
    assert measure("👨‍👩‍👧") == 2  # 18 bytes
    assert measure("👨‍👩‍👧‍👦") == 3  # 25 bytes
    assert measure("👨‍👩‍👧‍👦‍👦") == 4  # 32 bytes
    assert measure("é" * 6) == 6  # 3 bytes each


def test_the_limit_is_300() -> None:
    assert LIMIT == 300


# --- the text ------------------------------------------------------------------------------


def test_a_short_post_is_one_part_without_number() -> None:
    [part] = bluesky_parts([paragraph(Run("hello"))])
    assert part == BlueskyPart("hello", [])


def test_styles_are_dropped_and_blocks_are_separated_by_a_blank_line() -> None:
    parts = bluesky_parts(
        [paragraph(Run("a", frozenset({Style.BOLD}))), paragraph(Run("b", frozenset({Style.CODE})))]
    )
    assert [part.text for part in parts] == ["a\n\nb"]


def test_a_quote_gets_a_marker_on_each_line() -> None:
    [part] = bluesky_parts([Block("quote", (Run("one\ntwo"),))])
    assert part.text == "> one\n> two"


def test_preformatted_stays_as_it_is() -> None:
    code = "  a\n\n    b  "
    [part] = bluesky_parts([Block("preformatted", (Run(code),))])
    assert part.text == code


def test_a_hidden_link_stays_hidden() -> None:
    [part] = bluesky_parts([paragraph(Run("see "), Run("here", link="https://example.com/x"))])
    assert part.text == "see here"
    assert part.facets == [link_facet(4, 8, "https://example.com/x")]


def test_blocks_for_bluesky_keep_kind_and_language() -> None:
    [shown] = bluesky_blocks([Block("preformatted", (Run("x"),), "python")])
    assert (shown.kind, shown.language, shown.text) == ("preformatted", "python", "x")
    assert bluesky_blocks([Block("quote", (Run("a"),))])[0].kind == "quote"


# --- facets --------------------------------------------------------------------------------


def test_offsets_are_utf8_bytes_after_umlauts_and_emoji() -> None:
    uri = "https://example.com/ü"
    [part] = bluesky_parts([paragraph(Run("äö😀 "), Run("wörd", link=uri), Run(" 🇩🇪 end"))])
    [facet] = part.facets
    assert facet == link_facet(len("äö😀 ".encode()), len("äö😀 wörd".encode()), uri)
    assert decoded(part, facet) == "wörd"


def test_a_tag_facet_has_the_tag_without_the_hash() -> None:
    [part] = bluesky_parts([paragraph(Run("é "), Run("#tägg", tag=True), Run(" x"))])
    assert part.facets == [tag_facet(3, 9, "tägg")]
    assert decoded(part, part.facets[0]) == "#tägg"


def test_adjacent_runs_with_one_link_make_one_facet() -> None:
    link = "https://example.com/"
    [part] = bluesky_parts(
        [paragraph(Run("so", frozenset({Style.BOLD}), link), Run("me", link=link), Run(" x"))]
    )
    assert part.facets == [link_facet(0, 4, link)]


def test_different_links_make_two_facets() -> None:
    [part] = bluesky_parts(
        [paragraph(Run("a", link="https://x.example/1"), Run("b", link="https://x.example/2"))]
    )
    assert part.facets == [
        link_facet(0, 1, "https://x.example/1"),
        link_facet(1, 2, "https://x.example/2"),
    ]


def test_the_same_link_twice_with_text_between_is_two_facets() -> None:
    link = "https://x.example/"
    [part] = bluesky_parts([paragraph(Run("a", link=link), Run(" "), Run("b", link=link))])
    assert part.facets == [link_facet(0, 1, link), link_facet(2, 3, link)]


def test_a_link_in_the_second_block_is_offset_by_the_first() -> None:
    [part] = bluesky_parts(
        [paragraph(Run("héllo")), paragraph(Run("a", link="https://x.example/"))]
    )
    assert part.text == "héllo\n\na"
    assert part.facets == [link_facet(8, 9, "https://x.example/")]


def test_a_link_in_a_quote_does_not_include_the_marker() -> None:
    [part] = bluesky_parts([Block("quote", (Run("a\n"), Run("b", link="https://x.example/")))])
    assert part.text == "> a\n> b"
    assert part.facets == [link_facet(6, 7, "https://x.example/")]


def test_a_link_across_a_line_of_a_quote_has_a_facet_on_each_word() -> None:
    [part] = bluesky_parts([Block("quote", (Run("a\nb", link="https://x.example/"),))])
    assert part.text == "> a\n> b"
    assert [decoded(part, f) for f in part.facets] == ["a", "b"]


def test_a_link_and_a_tag_on_the_same_words_give_both_facets() -> None:
    [part] = bluesky_parts([paragraph(Run("#t", link="https://x.example/", tag=True))])
    assert part.facets == [link_facet(0, 2, "https://x.example/"), tag_facet(0, 2, "t")]


def test_adjacent_tag_runs_that_are_one_tag_make_one_facet() -> None:
    [part] = bluesky_parts(
        [paragraph(Run("#fo", tag=True), Run("o", frozenset({Style.BOLD}), tag=True))]
    )
    assert part.facets == [tag_facet(0, 4, "foo")]


def test_two_hashtags_next_to_each_other_are_two_facets() -> None:
    [part] = bluesky_parts(
        [paragraph(Run("#a", tag=True), Run("#b", frozenset({Style.BOLD}), tag=True))]
    )
    assert part.facets == [tag_facet(0, 2, "a"), tag_facet(2, 4, "b")]


def test_a_lone_hash_is_no_tag() -> None:
    [part] = bluesky_parts([paragraph(Run("#", tag=True), Run(" x"))])
    assert part.facets == []


def test_facets_are_in_order_of_their_start() -> None:
    [part] = bluesky_parts(
        [paragraph(Run("#a", tag=True), Run(" "), Run("b", link="https://x.example/"))]
    )
    assert [byte_range(f)[0] for f in part.facets] == [0, 3]


def test_a_link_cut_across_two_parts_has_a_facet_in_each() -> None:
    link = "https://x.example/"
    word = "ab" * 200  # one word, 400 characters: cut between two graphemes
    parts = bluesky_parts([paragraph(Run(word, link=link))])
    assert len(parts) == 2
    for part in parts:
        [facet] = part.facets
        assert feature(facet) == {"$type": LINK, "uri": link}
        assert set(decoded(part, facet)) <= {"a", "b"}
    assert "".join(decoded(p, p.facets[0]) for p in parts) == word


# --- threads -------------------------------------------------------------------------------


def test_a_post_of_1000_characters_is_a_thread() -> None:
    words = " ".join(["word"] * 200)  # 999 characters
    parts = bluesky_parts([paragraph(Run(words))])
    assert len(parts) == 4
    assert [NUMBER.search(part.text) is not None for part in parts] == [True] * 4
    assert parts[0].text.endswith("\n\n(1/4)")
    assert parts[3].text.endswith("\n\n(4/4)")
    assert all(within_limits(part.text) for part in parts)


def test_facets_do_not_cover_the_number_line() -> None:
    link = "https://x.example/"
    parts = bluesky_parts([paragraph(Run(("x " * 200)[:-1], link=link))])
    assert len(parts) > 1
    for part in parts:
        number = NUMBER.search(part.text)
        assert number is not None
        for facet in part.facets:
            assert byte_range(facet)[1] <= len(part.text[: number.start()].encode())


def test_a_part_never_exceeds_3000_bytes() -> None:
    # 99 family emoji: 18 bytes each, counted 2 each -> 3 bytes of limit per 10 -> fits by bytes.
    text = "👨‍👩‍👧 " * 120
    parts = bluesky_parts([paragraph(Run(text.strip()))])
    assert all(within_limits(part.text) for part in parts)
    assert len(parts) > 1


# --- properties ----------------------------------------------------------------------------

WORD_CHARS = st.sampled_from(list("abcxyzäöüß") + ["😀", "🇩🇪", "👨‍👩‍👧", "é", "€"])
WORDS = st.lists(WORD_CHARS, min_size=1, max_size=12).map("".join)


@st.composite
def words_and_posts(draw: st.DrawFn) -> tuple[list[Block], dict[str, str]]:
    """A post whose linked words are single words; the dict maps each link to its word."""
    links: dict[str, str] = {}
    blocks: list[Block] = []
    kinds: list[BlockKind] = ["paragraph", "paragraph", "quote", "preformatted"]
    for _ in range(draw(st.integers(1, 4))):
        kind = draw(st.sampled_from(kinds))
        runs: list[Run] = []
        for index in range(draw(st.integers(1, 40))):
            if index:
                runs.append(Run(draw(st.sampled_from([" ", " ", " ", "\n"]))))
            word = draw(WORDS)
            what = (
                "plain"
                if kind == "preformatted"
                else draw(st.sampled_from(["plain", "link", "tag"]))
            )
            if what == "link":
                uri = f"https://example.com/{len(links)}"
                links[uri] = word
                runs.append(Run(word, link=uri))
            elif what == "tag":
                runs.append(Run("#" + word, tag=True))
            else:
                runs.append(Run(word))
        if kind == "preformatted":
            blocks.append(Block("preformatted", (Run("".join(run.text for run in runs)),)))
        else:
            blocks.append(Block(kind, tuple(runs)))
    return blocks, links


@given(case=words_and_posts())
@FAST
def test_every_part_is_within_both_limits(case: tuple[list[Block], dict[str, str]]) -> None:
    for part in bluesky_parts(case[0]):
        assert within_limits(part.text)


@given(case=words_and_posts())
@FAST
def test_numbers_run_from_one_to_the_number_of_parts(
    case: tuple[list[Block], dict[str, str]],
) -> None:
    parts = bluesky_parts(case[0])
    if len(parts) == 1:
        assert NUMBER.search(parts[0].text) is None
        return
    for index, part in enumerate(parts, 1):
        assert part.text.endswith(number_line(index, len(parts)))


@given(case=words_and_posts())
@FAST
def test_joined_parts_give_the_text_back_except_white_space_at_cuts(
    case: tuple[list[Block], dict[str, str]],
) -> None:
    blocks = case[0]
    parts = bluesky_parts(blocks)
    bodies = [NUMBER.sub("", part.text) if len(parts) > 1 else part.text for part in parts]
    expected = "\n\n".join(block.text for block in bluesky_blocks(blocks))
    assert "".join("".join(bodies).split()) == "".join(expected.split())


@given(case=words_and_posts())
@FAST
def test_link_facets_decode_to_exactly_their_words(
    case: tuple[list[Block], dict[str, str]],
) -> None:
    blocks, links = case
    parts = bluesky_parts(blocks)
    pieces: dict[str, str] = {}
    for part in parts:
        for facet in part.facets:
            found = feature(facet)
            if found["$type"] == LINK:
                pieces[found["uri"]] = pieces.get(found["uri"], "") + decoded(part, facet)
    # A word cut between two graphemes has a facet in each part; the pieces make the word.
    assert pieces == links


@given(case=words_and_posts())
@FAST
def test_tag_facets_decode_to_a_hash_and_their_tag(
    case: tuple[list[Block], dict[str, str]],
) -> None:
    blocks, _ = case
    expected = [
        run.text
        for block in blocks
        if block.kind != "preformatted"
        for run in block.runs
        if run.tag
    ]
    texts: list[str] = []
    for part in bluesky_parts(blocks):
        for facet in part.facets:
            one = feature(facet)
            if one["$type"] == TAG:
                texts.append(decoded(part, facet))
                assert decoded(part, facet) in {"#" + one["tag"], one["tag"]}
    assert "".join(texts) == "".join(expected)
