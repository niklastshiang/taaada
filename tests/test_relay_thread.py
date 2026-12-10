"""Tests for `thread`: the parts of a post with their number lines."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from taaada.relay.thread import Part, number_line, thread
from taaada.split import SEPARATOR, Block, Run, length, utf16_units

FAST = settings(max_examples=60, deadline=None, derandomize=True, database=None)

WORDS = st.sampled_from(["a", "bb", "word", "longerword", "é", "😀", "🇩🇪", "x" * 30])
PARAGRAPHS = st.lists(WORDS, min_size=1, max_size=40).map(
    lambda words: Block("paragraph", (Run(" ".join(words)),))
)
POSTS = st.lists(PARAGRAPHS, min_size=1, max_size=6)


def paragraph(text: str) -> Block:
    return Block("paragraph", (Run(text),))


def test_number_line() -> None:
    assert number_line(2, 13) == "\n\n2/13"


def test_part_text_is_blocks_then_number_line() -> None:
    part = Part([paragraph("ab"), paragraph("cd")], "\n\n1/2")
    assert part.text == "ab\n\ncd\n\n1/2"
    assert Part([paragraph("ab")], "").text == "ab"


def test_no_blocks_give_no_parts() -> None:
    assert thread([], 10, len) == []
    assert thread([paragraph("")], 10, len) == []


def test_text_that_fits_is_one_part_without_number() -> None:
    parts = thread([paragraph("a" * 10)], 10, len)
    assert [part.text for part in parts] == ["a" * 10]
    assert parts[0].number == ""


def test_one_unit_more_makes_a_thread() -> None:
    parts = thread([paragraph("a" * 10)], 9, len)
    assert len(parts) > 1
    assert all(part.number for part in parts)


def test_extra_reserve_counts_for_fitting() -> None:
    assert len(thread([paragraph("a" * 10)], 10, len, 0)) == 1
    assert len(thread([paragraph("a" * 10)], 10, len, 1)) > 1


def test_exact_thread() -> None:
    parts = thread([paragraph("aaaa bbbb cccc")], 12, len)
    assert [part.text for part in parts] == ["aaaa\n\n1/3", "bbbb\n\n2/3", "cccc\n\n3/3"]


def test_extra_reserve_is_kept_in_every_part() -> None:
    parts = thread([paragraph("aaaa bbbb cccc")], 14, len, 2)
    assert [len(part.text) for part in parts] == [9, 9, 9]
    assert all(len(part.text) + 2 <= 14 for part in parts)


def test_ten_parts_need_two_digits() -> None:
    parts = thread([paragraph(" ".join(["abcd"] * 12))], 12, len)
    assert len(parts) == 12
    assert parts[0].text == "abcd\n\n1/12"
    assert parts[-1].text == "abcd\n\n12/12"


def test_nine_parts_keep_one_digit() -> None:
    parts = thread([paragraph(" ".join(["abcdef"] * 9))], 12, len)
    assert len(parts) == 9
    assert parts[0].text == "abcdef\n\n1/9"


def test_a_hundred_parts_need_three_digits() -> None:
    parts = thread([paragraph(" ".join(["abcdef"] * 100))], 15, len)
    assert len(parts) == 100
    assert parts[99].text == "abcdef\n\n100/100"
    assert all(len(part.text) <= 15 for part in parts)


def test_ninety_nine_parts_keep_two_digits() -> None:
    parts = thread([paragraph(" ".join(["abcdef"] * 99))], 15, len)
    assert len(parts) == 99
    assert parts[98].text == "abcdef\n\n99/99"


def test_no_room_for_the_number_line_is_an_error() -> None:
    with pytest.raises(ValueError, match="room"):
        thread([paragraph("a" * 20)], 5, len)


def test_measure_is_used_for_the_number_line() -> None:
    # Every character counts 2: the widest number line is 10 units, not 5.
    parts = thread([paragraph("aa bb cc dd")], 18, lambda text: 2 * len(text))
    assert [part.text for part in parts] == ["aa\n\n1/4", "bb\n\n2/4", "cc\n\n3/4", "dd\n\n4/4"]


@pytest.mark.parametrize("measure", [len, utf16_units])
@given(post=POSTS, limit=st.integers(40, 120), extra=st.integers(0, 10))
@FAST
def test_every_part_fits_and_the_numbers_add_up(
    post: list[Block], limit: int, extra: int, measure: object
) -> None:
    assert callable(measure)
    parts = thread(post, limit, measure, extra)
    for part in parts:
        assert length(part.blocks, measure) + measure(part.number) + extra <= limit
    if len(parts) == 1:
        assert parts[0].number == ""
    else:
        assert [part.number for part in parts] == [
            number_line(i, len(parts)) for i in range(1, len(parts) + 1)
        ]


@given(post=POSTS, limit=st.integers(40, 120))
@FAST
def test_joined_parts_give_the_text_back_except_white_space_at_cuts(
    post: list[Block], limit: int
) -> None:
    parts = thread(post, limit, len)
    joined = "".join(block.text for part in parts for block in part.blocks)
    original = "".join(block.text for block in post)
    assert "".join(joined.split()) == "".join(original.split())


@given(post=POSTS, limit=st.integers(40, 120))
@FAST
def test_a_post_that_fits_is_one_part_and_nothing_else_is(post: list[Block], limit: int) -> None:
    fits = length(post, len) <= limit
    assert (len(thread(post, limit, len)) == 1) == fits


def test_separator_between_blocks_is_counted() -> None:
    blocks = [paragraph("aaaa"), paragraph("bbbb")]
    assert length(blocks, len) == 4 + len(SEPARATOR) + 4
    assert len(thread(blocks, 10, len)) == 1
    assert len(thread(blocks, 9, len)) == 2
