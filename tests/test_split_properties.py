"""Property tests for `split`: the properties of SPEC-split.md, for any blocks, with and without
the second limit (formatted stretches)."""

from collections.abc import Sequence

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from taaada.split import Block, BlockKind, Measure, Run, Style, graphemes, split, utf16_units

FAST = settings(max_examples=60, deadline=None, derandomize=True, database=None)

TOKENS = [
    "a", "b", "c", "word", "longerword", "é", "é", "🇩🇪", "🇫🇷", "😀",
    "👨‍👩‍👧", " ", "  ", "\t", "\n", "\r\n", ".", "!", "?", ":",
]  # fmt: skip
MEASURES = [pytest.param(len, id="characters"), pytest.param(utf16_units, id="utf16")]

type Flat = list[tuple[str, frozenset[Style], str | None, bool, BlockKind, str | None]]


TEXTS = st.lists(st.sampled_from(TOKENS), max_size=6).map("".join)
RUNS = st.builds(
    Run,
    TEXTS,
    st.frozensets(st.sampled_from(list(Style)), max_size=3),
    st.sampled_from([None, "https://a.example/", "https://b.example/"]),
    st.booleans(),
)
RUN_LISTS = st.lists(RUNS, max_size=3).map(tuple)
BLOCKS = st.one_of(
    st.builds(Block, st.sampled_from(["paragraph", "quote"]), RUN_LISTS),
    st.builds(Block, st.just("preformatted"), RUN_LISTS, st.sampled_from([None, "python"])),
)


def count_stretches(blocks: Sequence[Block]) -> int:
    """The maximal groups of neighbouring formatted runs with the same format, as a tag count."""
    groups = 0
    for block in blocks:
        previous: tuple[frozenset[Style], str | None] | None = None
        for run in block.runs:
            key = (run.styles, run.link) if run.styles or run.link else None
            if key is not None and key != previous:
                groups += 1
            previous = key
    return groups


type Case = tuple[list[Block], int, int, int | None, int]
"""Blocks, a limit, a reserve for the first part, the second limit (None: no second limit) and a
reserve for every part."""


def run_split(case: Case, measure: Measure) -> list[list[Block]]:
    some, limit, reserve, most, each = case
    if most is None:
        return split(some, limit, measure, reserve, reserve_each=each)
    return split(
        some,
        limit,
        measure,
        reserve,
        reserve_each=each,
        max_stretches=most,
        count_stretches=count_stretches,
    )


@st.composite
def cases(draw: st.DrawFn, measure: Measure) -> Case:
    """Blocks, a limit, a reserve and maybe a second limit, with room for the largest grapheme in
    the first part."""
    some = draw(st.lists(BLOCKS, max_size=4))
    widest = max(
        (measure(g) for b in some for g in graphemes(b.text)),
        default=1,
    )
    each = draw(st.one_of(st.just(0), st.integers(0, 8)))
    limit = draw(st.integers(widest + each, widest + each + 30))
    reserve = draw(st.integers(0, limit - each - widest))
    most = draw(st.one_of(st.none(), st.integers(1, 4)))
    return some, limit, reserve, most, each


def flat(parts_or_blocks: Sequence[Block]) -> Flat:
    """Every character that is not white space, with its styles, link, tag flag, kind and
    language."""
    return [
        (char, run.styles, run.link, run.tag, block.kind, block.language)
        for block in parts_or_blocks
        for run in block.runs
        for char in run.text
        if not char.isspace()
    ]


def grapheme_list(blocks_: Sequence[Block]) -> list[str]:
    return [g for block in blocks_ for g in graphemes(block.text) if not g.isspace()]


@pytest.mark.parametrize("measure", MEASURES)
def test_every_part_is_at_most_the_limit_long(measure: Measure) -> None:
    @FAST
    @given(data=cases(measure))
    def check(data: Case) -> None:
        limit, reserve, each = data[1], data[2], data[4]
        parts = run_split(data, measure)
        for index, part in enumerate(parts):
            room = limit - each - reserve if index == 0 else limit - each
            assert measure("\n\n".join(block.text for block in part)) <= room

    check()


@pytest.mark.parametrize("measure", MEASURES)
def test_no_part_holds_more_formatted_stretches_than_the_second_limit(measure: Measure) -> None:
    @FAST
    @given(data=cases(measure).filter(lambda case: case[3] is not None))
    def check(data: Case) -> None:
        most = data[3]
        assert most is not None
        for part in run_split(data, measure):
            assert count_stretches(part) <= most

    check()


@pytest.mark.parametrize("measure", MEASURES)
def test_the_parts_text_is_the_inputs_text_except_for_white_space_at_the_cuts(
    measure: Measure,
) -> None:
    @FAST
    @given(data=cases(measure))
    def check(data: Case) -> None:
        some = data[0]
        parts = run_split(data, measure)
        text = "".join(char for part in parts for block in part for char in block.text)
        assert "".join(text.split()) == "".join("".join(b.text for b in some).split())

    check()


@pytest.mark.parametrize("measure", MEASURES)
def test_every_character_keeps_its_styles_its_link_and_its_tag_flag(measure: Measure) -> None:
    @FAST
    @given(data=cases(measure))
    def check(data: Case) -> None:
        some = data[0]
        parts = run_split(data, measure)
        assert flat([block for part in parts for block in part]) == flat(some)

    check()


@pytest.mark.parametrize("measure", MEASURES)
def test_no_grapheme_is_cut_in_two(measure: Measure) -> None:
    @FAST
    @given(data=cases(measure))
    def check(data: Case) -> None:
        some = data[0]
        parts = run_split(data, measure)
        assert grapheme_list([block for part in parts for block in part]) == grapheme_list(some)

    check()


@pytest.mark.parametrize("measure", MEASURES)
def test_no_part_is_empty(measure: Measure) -> None:
    @FAST
    @given(data=cases(measure))
    def check(data: Case) -> None:
        parts = run_split(data, measure)
        assert all(part and all(block.text for block in part) for part in parts)

    check()


@pytest.mark.parametrize("measure", MEASURES)
def test_a_cut_leaves_no_white_space_at_the_start_or_end_of_a_piece(measure: Measure) -> None:
    @FAST
    @given(data=cases(measure))
    def check(data: Case) -> None:
        some, limit, reserve, most, each = data
        trimmed = [
            Block(
                b.kind,
                (Run(b.text.strip(), b.runs[0].styles, b.runs[0].link, b.runs[0].tag),),
                b.language,
            )
            for b in some
            if b.kind != "preformatted" and b.runs and b.text.strip()
        ]
        parts = run_split((trimmed, limit, reserve, most, each), measure)
        for block in (block for part in parts for block in part):
            assert block.text == block.text.strip()

    check()


PREFORMATTED = st.builds(
    Block,
    st.just("preformatted"),
    st.lists(RUNS, min_size=1, max_size=3).map(tuple),
    st.sampled_from([None, "python"]),
)


def _reachable(text: str, pieces: list[str]) -> bool:
    """Can `text` be written as the pieces in order, with at most one line break between two?"""
    positions = {0}
    for index, piece in enumerate(pieces):
        starts = (
            positions
            if index == 0
            else {
                p + len(gap)
                for p in positions
                for gap in ("", "\n", "\r\n")
                if text.startswith(gap, p)
            }
        )
        positions = {p + len(piece) for p in starts if text.startswith(piece, p)}
    return len(text) in positions


@pytest.mark.parametrize("measure", MEASURES)
def test_a_cut_preformatted_block_joins_to_the_input_up_to_one_line_break_per_cut(
    measure: Measure,
) -> None:
    @FAST
    @given(block=PREFORMATTED, data=st.data())
    def check(block: Block, data: st.DataObject) -> None:
        widest = max((measure(g) for g in graphemes(block.text)), default=1)
        limit = data.draw(st.integers(widest, widest + 30))
        parts = split([block], limit, measure)
        pieces = [b.text for part in parts for b in part]
        assert all(b.kind == "preformatted" for part in parts for b in part)
        assert _reachable(block.text, pieces)

    check()
