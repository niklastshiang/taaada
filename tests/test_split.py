"""Tests for `split`: the model of a formatted text, its length and its division into parts."""

from collections.abc import Sequence

import pytest

from taaada.split import Block, Run, Style, graphemes, length, split, utf16_units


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


def texts(parts: list[list[Block]]) -> list[list[str]]:
    return [[block.text for block in part] for part in parts]


def test_a_word_longer_than_the_limit_is_cut_between_graphemes() -> None:
    assert texts(split([paragraph("abcdefghij")], 4, len)) == [["abcd"], ["efgh"], ["ij"]]


def test_a_cut_prefers_a_line_break_to_a_sentence_end() -> None:
    parts = split([paragraph("ab cd. ef\ngh ij kl")], 12, len)
    assert texts(parts) == [["ab cd. ef"], ["gh ij kl"]]


def test_a_cut_prefers_the_last_line_break_that_fits() -> None:
    parts = split([paragraph("a\nb\ncdef\nghi")], 10, len)
    assert texts(parts) == [["a\nb\ncdef"], ["ghi"]]


@pytest.mark.parametrize("mark", [".", "!", "?", ":"])
def test_a_cut_prefers_a_sentence_end_to_white_space(mark: str) -> None:
    parts = split([paragraph(f"ab cd{mark} ef gh ij")], 12, len)
    assert texts(parts) == [[f"ab cd{mark}"], ["ef gh ij"]]


def test_a_mark_not_followed_by_white_space_is_no_sentence_end() -> None:
    parts = split([paragraph("ab.cd:ef ghijk")], 10, len)
    assert texts(parts) == [["ab.cd:ef"], ["ghijk"]]


def test_a_sentence_end_must_be_one_of_the_four_marks() -> None:
    parts = split([paragraph("ab,cd; ef gh ij")], 12, len)
    assert texts(parts) == [["ab,cd; ef gh"], ["ij"]]


def test_a_cut_at_white_space_takes_the_last_white_space_that_fits() -> None:
    assert texts(split([paragraph("abc def ghi")], 9, len)) == [["abc def"], ["ghi"]]


def test_a_cut_at_white_space_works_when_the_limit_ends_at_a_space() -> None:
    assert texts(split([paragraph("abc def ghi")], 8, len)) == [["abc def"], ["ghi"]]


def test_a_cut_at_white_space_works_when_the_limit_ends_just_before_a_space() -> None:
    assert texts(split([paragraph("abc def ghi")], 7, len)) == [["abc def"], ["ghi"]]


def test_white_space_at_a_cut_is_dropped_on_both_sides() -> None:
    assert texts(split([paragraph("aaa   bbb")], 4, len)) == [["aaa"], ["bbb"]]
    assert texts(split([paragraph("aaa \n \t bbb")], 4, len)) == [["aaa"], ["bbb"]]


def test_a_block_that_fits_keeps_its_own_white_space() -> None:
    assert texts(split([paragraph("  a  ")], 10, len)) == [["  a  "]]


def test_a_cut_does_not_leave_a_part_that_is_only_white_space() -> None:
    assert texts(split([paragraph("    abcdefgh")], 4, len)) == [["abcd"], ["efgh"]]


def test_a_cut_after_a_leading_line_break_would_leave_nothing_so_it_is_not_taken() -> None:
    assert texts(split([paragraph("\nabcdefgh")], 4, len)) == [["\nabc"], ["defg"], ["h"]]


def test_a_cut_at_white_space_would_leave_nothing_so_the_cut_falls_between_graphemes() -> None:
    assert texts(split([paragraph(" abcdefg")], 4, len)) == [[" abc"], ["defg"]]


def test_a_block_of_only_white_space_that_is_too_long_vanishes() -> None:
    blocks = [paragraph("a"), paragraph(" " * 10), paragraph("b")]
    assert texts(split(blocks, 4, len)) == [["a"], ["b"]]
    assert split([paragraph(" " * 10)], 4, len) == []


def test_a_flag_is_not_cut_in_two() -> None:
    assert texts(split([paragraph("🇩🇪🇫🇷🇮🇹")], 3, len)) == [["🇩🇪"], ["🇫🇷"], ["🇮🇹"]]


def test_a_family_emoji_is_not_cut_in_two() -> None:
    family = "👨‍👩‍👧"
    assert texts(split([paragraph(f"x{family}y")], 5, len)) == [["x"], [family], ["y"]]


def test_a_letter_with_a_combining_mark_is_not_cut_in_two() -> None:
    assert texts(split([paragraph("ééé")], 3, len)) == [
        ["é"],
        ["é"],
        ["é"],
    ]


def test_a_carriage_return_and_line_feed_are_not_cut_in_two() -> None:
    assert texts(split([paragraph("a\r\nbcd")], 3, len)) == [["a"], ["bcd"]]
    assert texts(split([paragraph("abcd\r\nef")], 5, len)) == [["abcd"], ["ef"]]


def test_a_grapheme_that_is_longer_than_the_limit_is_an_error() -> None:
    with pytest.raises(ValueError, match="a grapheme is longer than the limit"):
        split([paragraph("a🇩🇪")], 1, len)
    with pytest.raises(ValueError, match="a grapheme is longer than the limit"):
        split([paragraph("😀😀")], 1, utf16_units)


def test_a_grapheme_that_does_not_fit_the_first_part_after_the_reserve_is_an_error() -> None:
    with pytest.raises(ValueError, match="a grapheme is longer than the limit"):
        split([paragraph("🇩🇪🇩🇪🇩🇪")], 5, len, 4)


def test_the_utf16_measure_cuts_where_the_units_run_out() -> None:
    assert texts(split([paragraph("😀😀😀😀")], 4, utf16_units)) == [["😀😀"], ["😀😀"]]
    assert texts(split([paragraph("😀😀😀😀")], 5, utf16_units)) == [["😀😀"], ["😀😀"]]
    assert texts(split([paragraph("😀😀😀")], 3, utf16_units)) == [["😀"], ["😀"], ["😀"]]


def test_a_link_across_a_cut_stays_on_both_sides() -> None:
    link = "https://example.org/"
    bold_link = Run("abcdefgh", frozenset({Style.BOLD}), link)
    parts = split([Block("paragraph", (bold_link,))], 5, len)
    assert parts == [
        [Block("paragraph", (Run("abcde", frozenset({Style.BOLD}), link),))],
        [Block("paragraph", (Run("fgh", frozenset({Style.BOLD}), link),))],
    ]


def test_a_cut_between_runs_keeps_each_runs_styles() -> None:
    bold = Run("hello ", frozenset({Style.BOLD}), "https://x.y/")
    italic = Run("world", frozenset({Style.ITALIC}))
    parts = split([Block("paragraph", (bold, italic))], 8, len)
    assert parts == [
        [Block("paragraph", (Run("hello", frozenset({Style.BOLD}), "https://x.y/"),))],
        [Block("paragraph", (italic,))],
    ]


def test_a_cut_through_several_runs_splits_only_the_run_it_goes_through() -> None:
    runs = (Run("ab"), Run("cd", frozenset({Style.CODE})), Run("ef"), Run("gh"))
    parts = split([Block("paragraph", runs)], 5, len)
    assert parts == [
        [Block("paragraph", (Run("ab"), Run("cd", frozenset({Style.CODE})), Run("e")))],
        [Block("paragraph", (Run("f"), Run("gh")))],
    ]


def test_a_cut_preformatted_block_gives_preformatted_blocks_with_the_same_language() -> None:
    code = Block("preformatted", (Run("line one\nline two\nline three"),), "python")
    parts = split([code], 18, len)
    assert parts == [
        [Block("preformatted", (Run("line one\nline two"),), "python")],
        [Block("preformatted", (Run("line three"),), "python")],
    ]


def test_a_cut_preformatted_block_without_a_language_stays_without() -> None:
    code = Block("preformatted", (Run("aaaaaaaa"),))
    assert split([code], 5, len) == [
        [Block("preformatted", (Run("aaaaa"),))],
        [Block("preformatted", (Run("aaa"),))],
    ]


def code_block(text: str) -> Block:
    return Block("preformatted", (Run(text),))


def test_a_cut_preformatted_block_keeps_the_indentation_of_the_next_line() -> None:
    parts = split([code_block("def f():\n    return 1\n    pass")], 22, len)
    assert parts == [
        [code_block("def f():\n    return 1")],
        [code_block("    pass")],
    ]


def test_a_cut_preformatted_block_drops_only_one_line_break_and_keeps_blank_lines() -> None:
    parts = split([code_block("one\n\n\ntwo\n\nthree")], 8, len)
    assert parts == [
        [code_block("one\n\n")],
        [code_block("two\n")],
        [code_block("three")],
    ]


def test_a_cut_preformatted_block_drops_a_crlf_line_break_whole() -> None:
    assert split([code_block("one\r\ntwo\r\nthree")], 8, len) == [
        [code_block("one")],
        [code_block("two")],
        [code_block("three")],
    ]


def test_a_cut_preformatted_block_without_a_line_break_that_fits_cuts_between_graphemes() -> None:
    parts = split([code_block("  ab cd  ef")], 4, len)
    assert parts == [[code_block("  ab")], [code_block(" cd ")], [code_block(" ef")]]


def test_a_cut_preformatted_block_does_not_cut_at_a_sentence_end_or_at_white_space() -> None:
    parts = split([code_block("end. next word")], 9, len)
    assert parts == [[code_block("end. next")], [code_block(" word")]]


def test_a_cut_preformatted_block_does_not_cut_at_a_line_break_that_leaves_an_empty_piece() -> None:
    parts = split([code_block("\nabcdef")], 4, len)
    assert parts == [[code_block("\nabc")], [code_block("def")]]


def test_a_cut_preformatted_block_keeps_trailing_white_space_in_the_last_piece() -> None:
    parts = split([code_block("abcdef\n  ")], 6, len)
    assert parts == [[code_block("abcdef")], [code_block("\n  ")]]


def test_a_cut_quote_gives_quotes() -> None:
    quote = Block("quote", (Run("abcdef"),))
    assert split([quote], 4, len) == [
        [Block("quote", (Run("abcd"),))],
        [Block("quote", (Run("ef"),))],
    ]


def test_a_block_that_is_too_long_starts_a_new_part() -> None:
    blocks = [paragraph("a"), paragraph("bbbbbbbb")]
    assert texts(split(blocks, 5, len)) == [["a"], ["bbbbb"], ["bbb"]]


def test_the_last_piece_of_a_cut_block_can_share_its_part_with_the_next_block() -> None:
    blocks = [paragraph("abcdefghij"), paragraph("kl")]
    assert texts(split(blocks, 8, len)) == [["abcdefgh"], ["ij", "kl"]]


def test_the_pieces_before_the_last_do_not_share_their_part() -> None:
    blocks = [paragraph("abc def ghi"), paragraph("z")]
    assert texts(split(blocks, 7, len)) == [["abc def"], ["ghi", "z"]]


def test_the_reserve_shortens_the_first_piece_of_a_cut_block_only() -> None:
    assert texts(split([paragraph("abcdefghij")], 6, len, 2)) == [["abcd"], ["efghij"]]


def test_a_block_that_fits_a_part_but_not_the_first_part_after_the_reserve_is_cut() -> None:
    assert texts(split([paragraph("abcde")], 6, len, 2)) == [["abcd"], ["e"]]


def test_a_long_block_after_a_full_first_part_is_not_shortened_by_the_reserve() -> None:
    blocks = [paragraph("abcd"), paragraph("efghijkl")]
    assert texts(split(blocks, 6, len, 2)) == [["abcd"], ["efghij"], ["kl"]]


def test_graphemes_keeps_flags_families_marks_and_crlf_whole() -> None:
    family = "👨\u200d👩\u200d👧"
    assert graphemes(f"🇩🇪🇫🇷{family}e\u0301\r\nx") == ["🇩🇪", "🇫🇷", family, "e\u0301", "\r\n", "x"]
    assert graphemes("") == []


# The second limit: formatted stretches (rule 10)


def formatted(text: str) -> Run:
    return Run(text, frozenset({Style.BOLD}))


def count_formatted_runs(blocks: Sequence[Block]) -> int:
    """A stand-in counter: the maximal groups of neighbouring formatted runs with one format."""
    groups = 0
    for block in blocks:
        previous: tuple[frozenset[Style], str | None] | None = None
        for run in block.runs:
            key = (run.styles, run.link) if run.styles or run.link else None
            if key is not None and key != previous:
                groups += 1
            previous = key
    return groups


def split_by_stretches(blocks: Sequence[Block], limit: int, most: int) -> list[list[Block]]:
    return split(blocks, limit, len, max_stretches=most, count_stretches=count_formatted_runs)


def test_without_a_second_limit_a_part_can_hold_any_number_of_stretches() -> None:
    block = Block("paragraph", tuple(formatted(str(i)) if i % 2 else Run(".") for i in range(300)))
    assert split([block], 10_000, len) == [[block]]


def test_blocks_are_kept_whole_where_they_fit_the_second_limit() -> None:
    blocks = [Block("paragraph", (formatted(c),)) for c in "abc"]
    assert split_by_stretches(blocks, 100, 2) == [blocks[:2], blocks[2:]]


def test_a_part_may_hold_exactly_as_many_stretches_as_the_second_limit() -> None:
    blocks = [Block("paragraph", (formatted(c),)) for c in "ab"]
    assert split_by_stretches(blocks, 100, 2) == [blocks]


def test_a_block_with_too_many_stretches_is_cut_between_two_runs() -> None:
    runs = (formatted("a"), Run(" x "), formatted("b"), Run(" y "), formatted("c"))
    block = Block("paragraph", runs)
    assert split_by_stretches([block], 100, 2) == [
        [Block("paragraph", runs[:4])],
        [Block("paragraph", runs[4:])],
    ]


def test_a_cut_between_runs_drops_no_white_space() -> None:
    runs = (formatted("a"), Run(" "), formatted("b"), Run(" "), formatted("c"))
    parts = split_by_stretches([Block("paragraph", runs)], 100, 1)
    assert [[b.text for b in part] for part in parts] == [["a "], ["b "], ["c"]]


def test_a_cut_by_stretches_keeps_the_kind_and_the_language_of_the_block() -> None:
    runs = (formatted("a"), Run("-"), formatted("b"))
    code = Block("preformatted", runs, "python")
    quote = Block("quote", runs)
    assert split_by_stretches([code], 100, 1) == [
        [Block("preformatted", runs[:2], "python")],
        [Block("preformatted", runs[2:], "python")],
    ]
    assert split_by_stretches([quote], 100, 1) == [
        [Block("quote", runs[:2])],
        [Block("quote", runs[2:])],
    ]


def test_the_pieces_of_a_block_cut_by_stretches_do_not_share_a_part() -> None:
    runs = (formatted("a"), Run("-"), formatted("b"))
    after = paragraph("z")
    parts = split_by_stretches([Block("paragraph", runs), after], 100, 1)
    assert parts == [[Block("paragraph", runs[:2])], [Block("paragraph", runs[2:]), after]]


def test_a_block_that_has_too_many_stretches_for_the_part_starts_a_new_one() -> None:
    first = Block("paragraph", (formatted("a"),))
    big = Block("paragraph", (formatted("b"), Run("-"), formatted("c")))
    parts = split_by_stretches([first, big], 100, 2)
    assert parts == [[first], [big]]


def test_a_block_cut_by_stretches_is_cut_by_length_as_well() -> None:
    runs = (formatted("aaaa bbbb"), Run("-"), formatted("cccc dddd"))
    parts = split_by_stretches([Block("paragraph", runs)], 5, 1)
    assert [[b.text for b in part] for part in parts] == [
        ["aaaa"],
        ["bbbb-"],
        ["cccc"],
        ["dddd"],
    ]
    assert all(count_formatted_runs(part) <= 1 for part in parts)


def test_the_reserve_shortens_the_first_piece_of_a_block_cut_by_stretches() -> None:
    runs = (formatted("abcd"), Run("-"), formatted("efgh"))
    parts = split(
        [Block("paragraph", runs)], 5, len, 2, max_stretches=1, count_stretches=count_formatted_runs
    )
    assert [[b.text for b in part] for part in parts] == [["abc"], ["d-"], ["efgh"]]


def test_a_second_limit_needs_its_counter_and_a_counter_needs_its_limit() -> None:
    said = "max_stretches and count_stretches are given together"
    with pytest.raises(ValueError, match=said):
        split([paragraph("a")], 10, len, max_stretches=1)
    with pytest.raises(ValueError, match=said):
        split([paragraph("a")], 10, len, count_stretches=count_formatted_runs)


def test_a_second_limit_below_one_is_an_error() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        split_by_stretches([paragraph("a")], 10, 0)


def test_a_single_run_with_more_stretches_than_the_second_limit_is_an_error() -> None:
    def two_each(blocks: Sequence[Block]) -> int:
        return 2 * sum(len(block.runs) for block in blocks)

    with pytest.raises(ValueError, match="run"):
        split([paragraph("a")], 10, len, max_stretches=1, count_stretches=two_each)


def test_a_cut_by_stretches_takes_every_run_that_fits_not_every_other_one() -> None:
    runs = (formatted("a"), Run(" "), Run(" "), formatted("b"))
    assert split_by_stretches([Block("paragraph", runs)], 100, 1) == [
        [Block("paragraph", runs[:3])],
        [Block("paragraph", runs[3:])],
    ]


def test_a_later_part_has_the_whole_limit_for_the_blocks_that_follow_the_first_in_it() -> None:
    blocks = [paragraph("a" * 8), paragraph("b" * 5), paragraph("c" * 3)]
    assert split(blocks, 10, len, 2) == [[blocks[0]], [blocks[1], blocks[2]]]


def test_a_reserve_for_every_part_makes_each_part_shorter() -> None:
    blocks = [paragraph("abcdef"), paragraph("ghijkl")]
    assert split(blocks, 10, len, reserve_each=0) == [[blocks[0]], [blocks[1]]]
    assert split(blocks, 13, len, reserve_each=3) == [[blocks[0]], [blocks[1]]]
    assert split(blocks[:1], 9, len, reserve_each=3) == [blocks[:1]]
    assert split(blocks[:1], 8, len, reserve_each=3) != [blocks[:1]]


def test_a_reserve_for_every_part_cuts_a_long_block_into_shorter_pieces() -> None:
    parts = split([paragraph("abcdefghij")], 6, len, reserve_each=2)
    assert [[b.text for b in part] for part in parts] == [["abcd"], ["efgh"], ["ij"]]


def test_both_reserves_shorten_the_first_part_and_only_reserve_each_the_later_ones() -> None:
    parts = split([paragraph("abcdefghij")], 8, len, 2, reserve_each=2)
    assert [[b.text for b in part] for part in parts] == [["abcd"], ["efghij"]]


@pytest.mark.parametrize(("reserve", "each"), [(0, 10), (0, 11), (5, 5), (1, 9), (9, 1)])
def test_reserves_that_leave_no_room_are_an_error(reserve: int, each: int) -> None:
    with pytest.raises(ValueError, match="the reserve leaves no room"):
        split([paragraph("a")], 10, len, reserve, reserve_each=each)


def test_reserves_that_leave_one_unit_are_allowed() -> None:
    blocks = [paragraph("a"), paragraph("b")]
    assert split(blocks, 10, len, 4, reserve_each=5) == [[blocks[0]], [blocks[1]]]


def test_a_negative_reserve_for_every_part_is_an_error() -> None:
    with pytest.raises(ValueError, match="the reserve for every part must not be negative"):
        split([paragraph("a")], 10, len, reserve_each=-1)


def test_a_run_is_not_a_tag_by_default() -> None:
    assert Run("a").tag is False


def test_a_cut_inside_a_tag_run_keeps_the_tag_flag_on_both_pieces() -> None:
    block = Block("paragraph", (Run("#abcdefghij", tag=True),))
    pieces = [b for part in split([block], 6, len) for b in part]
    assert len(pieces) > 1
    assert all(run.tag for b in pieces for run in b.runs)


def test_a_cut_keeps_the_tag_flag_apart_from_link_and_styles() -> None:
    run = Run("abcdefgh ijklmnop", frozenset({Style.BOLD}), "https://x.y/", True)
    pieces = [
        r for part in split([Block("paragraph", (run,))], 10, len) for b in part for r in b.runs
    ]
    assert [r.text for r in pieces] == ["abcdefgh", "ijklmnop"]
    assert all((r.styles, r.link, r.tag) == (run.styles, run.link, True) for r in pieces)
