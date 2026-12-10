"""Tests for `split`: the model of a formatted text, its length and its division into parts."""

from taaada.split import Block, Run, Style, length, utf16_units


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
