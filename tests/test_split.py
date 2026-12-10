"""Tests for `split`: the model of a formatted text, its length and its division into parts."""

import pytest

from taaada.split import Block, Run, Style, length, split, utf16_units


def paragraph(text: str) -> Block:
    return Block("paragraph", (Run(text),))


def test_utf16_units_counts_one_for_a_letter() -> None:
    assert utf16_units("a") == 1


def test_utf16_units_counts_two_for_an_emoji_outside_the_basic_plane() -> None:
    assert utf16_units("😀") == 2


def test_utf16_units_counts_a_flag_as_four_units() -> None:
    assert utf16_units("🇩🇪") == 4


def test_utf16_units_of_the_empty_string_is_zero() -> None:
    assert utf16_units("") == 0


def test_styles_are_bold_italic_underline_strikethrough_and_code() -> None:
    assert {style.name for style in Style} == {
        "BOLD",
        "ITALIC",
        "UNDERLINE",
        "STRIKETHROUGH",
        "CODE",
    }


def test_a_run_has_no_styles_and_no_link_unless_given() -> None:
    run = Run("hello")
    assert run.styles == frozenset()
    assert run.link is None


def test_a_run_keeps_its_styles_and_its_link() -> None:
    run = Run("hi", frozenset({Style.BOLD, Style.ITALIC}), "https://example.org/")
    assert run.styles == {Style.BOLD, Style.ITALIC}
    assert run.link == "https://example.org/"


def test_a_block_has_no_language_unless_given() -> None:
    assert paragraph("x").language is None


def test_a_preformatted_block_keeps_its_language() -> None:
    block = Block("preformatted", (Run("print(1)"),), "python")
    assert block.kind == "preformatted"
    assert block.language == "python"


def test_the_text_of_a_block_is_its_runs_put_together() -> None:
    block = Block("quote", (Run("Hello, "), Run("world", frozenset({Style.BOLD})), Run("!")))
    assert block.text == "Hello, world!"


def test_the_text_of_a_block_without_runs_is_empty() -> None:
    assert Block("paragraph", ()).text == ""


def test_the_model_is_frozen_so_it_can_be_hashed() -> None:
    block = Block("paragraph", (Run("a", frozenset({Style.BOLD})),))
    assert hash(block) == hash(Block("paragraph", (Run("a", frozenset({Style.BOLD})),)))
    assert len({block, block}) == 1


def test_length_of_no_blocks_is_zero() -> None:
    assert length([], len) == 0


def test_length_of_one_block_is_the_length_of_its_text() -> None:
    assert length([paragraph("hello")], len) == 5


def test_length_counts_a_blank_line_between_blocks() -> None:
    assert length([paragraph("ab"), paragraph("cd")], len) == 6


def test_length_counts_one_separator_less_than_there_are_blocks() -> None:
    assert length([paragraph("a")] * 3, len) == 3 + 2 * 2


def test_length_does_not_count_formatting() -> None:
    bold = Block("paragraph", (Run("ab", frozenset({Style.BOLD, Style.CODE}), "https://x.y/"),))
    assert length([bold], len) == 2


def test_length_uses_the_measure_it_is_given() -> None:
    blocks = [paragraph("😀"), Block("quote", (Run("a"), Run("😀")))]
    assert length(blocks, len) == 1 + 2 + 2
    assert length(blocks, utf16_units) == 2 + 2 + 3


def test_a_text_that_fits_is_one_part() -> None:
    blocks = [paragraph("hello"), paragraph("world")]
    assert split(blocks, 100, len) == [blocks]


def test_a_text_of_exactly_the_limit_is_one_part() -> None:
    blocks = [paragraph("ab"), paragraph("cd")]
    assert length(blocks, len) == 6
    assert split(blocks, 6, len) == [blocks]


def test_a_text_one_unit_over_the_limit_is_two_parts() -> None:
    blocks = [paragraph("ab"), paragraph("cd")]
    assert split(blocks, 5, len) == [[blocks[0]], [blocks[1]]]


def test_the_blank_line_between_blocks_counts_toward_the_limit() -> None:
    blocks = [paragraph("abc"), paragraph("def")]
    assert len(split(blocks, 7, len)) == 2
    assert len(split(blocks, 8, len)) == 1


def test_no_blocks_give_no_parts() -> None:
    assert split([], 10, len) == []


def test_a_block_without_text_gives_no_part_of_its_own() -> None:
    blocks = [Block("paragraph", ()), paragraph("a"), paragraph("")]
    assert split(blocks, 10, len) == [[blocks[1]]]


def test_only_empty_blocks_give_no_parts() -> None:
    assert split([Block("paragraph", ()), paragraph("")], 10, len) == []


def test_parts_are_filled_in_order() -> None:
    blocks = [paragraph("aaaaa"), paragraph("bbbbbb"), paragraph("c")]
    assert split(blocks, 8, len) == [[blocks[0]], [blocks[1]], [blocks[2]]]


def test_a_block_that_still_fits_goes_into_the_current_part() -> None:
    blocks = [paragraph("aa"), paragraph("bb"), paragraph("cc"), paragraph("dd")]
    assert split(blocks, 10, len) == [blocks[:3], blocks[3:]]


def test_the_limit_is_measured_with_the_measure_it_is_given() -> None:
    blocks = [paragraph("😀"), paragraph("😀")]
    assert split(blocks, 4, len) == [blocks]
    assert split(blocks, 5, utf16_units) == [[blocks[0]], [blocks[1]]]
    assert split(blocks, 6, utf16_units) == [blocks]


def test_split_leaves_the_blocks_as_they_were() -> None:
    quote = Block("quote", (Run("q", frozenset({Style.ITALIC}), "https://x.y/"),))
    code = Block("preformatted", (Run("c"),), "python")
    assert split([quote, code], 10, len) == [[quote, code]]


def test_a_reserve_makes_the_first_part_shorter() -> None:
    blocks = [paragraph("abc"), paragraph("de")]
    assert split(blocks, 10, len, 0) == [blocks]
    assert split(blocks, 10, len, 3) == [blocks]
    assert split(blocks, 10, len, 4) == [[blocks[0]], [blocks[1]]]


def test_a_reserve_leaves_the_first_part_exactly_limit_minus_reserve() -> None:
    blocks = [paragraph("abcdef"), paragraph("g")]
    assert split(blocks, 10, len, 4) == [[blocks[0]], [blocks[1]]]
    assert split(blocks[:1], 10, len, 4) == [blocks[:1]]


def test_the_reserve_does_not_shorten_the_later_parts() -> None:
    blocks = [paragraph("ab"), paragraph("cdefghij")]
    assert split(blocks, 10, len, 8) == [[blocks[0]], [blocks[1]]]


@pytest.mark.parametrize("limit", [0, -1, -100])
def test_a_limit_below_one_is_an_error(limit: int) -> None:
    with pytest.raises(ValueError, match="the limit must be at least 1"):
        split([paragraph("a")], limit, len)


@pytest.mark.parametrize("reserve", [10, 11, 1000])
def test_a_reserve_that_leaves_no_room_is_an_error(reserve: int) -> None:
    with pytest.raises(ValueError, match="the reserve leaves no room"):
        split([paragraph("a")], 10, len, reserve)


def test_a_reserve_that_leaves_one_unit_is_allowed() -> None:
    blocks = [paragraph("a"), paragraph("b")]
    assert split(blocks, 10, len, 9) == [[blocks[0]], [blocks[1]]]


def test_a_negative_reserve_is_an_error() -> None:
    with pytest.raises(ValueError, match="the reserve must not be negative"):
        split([paragraph("a")], 10, len, -1)


def test_the_arguments_are_checked_even_when_there_is_nothing_to_split() -> None:
    with pytest.raises(ValueError, match="the limit must be at least 1"):
        split([], 0, len)


def test_a_block_longer_than_its_part_is_an_error_until_blocks_can_be_cut() -> None:
    with pytest.raises(ValueError, match="a block is longer than the limit"):
        split([paragraph("abcdef")], 5, len)
    with pytest.raises(ValueError, match="a block is longer than the limit"):
        split([paragraph("abcde")], 5, len, 1)
