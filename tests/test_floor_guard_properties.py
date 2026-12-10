"""Property tests for scripts/floor_guard.py: invariants that hold for any input."""

import re

from hypothesis import given, settings
from hypothesis import strategies as st

from scripts import floor_guard

FAST = settings(max_examples=50, deadline=None)
PLAIN = st.text(alphabet="abcxyz =()_,", max_size=40)
NUMBER = re.compile(r"\d+(?:\.\d+)?")
FILLER = st.sampled_from(["", " ", "at least ", "under ", " or more", " or less", "foo ", "|", "-"])


def make_diff(files: list[tuple[str, list[str], list[str]]]) -> str:
    lines: list[str] = []
    for path, added, removed in files:
        lines += [f"diff --git a/{path} b/{path}", f"--- a/{path}", f"+++ b/{path}", "@@ -1 +1 @@"]
        lines += [f"-{t}" for t in removed] + [f"+{t}" for t in added]
    return "\n".join(lines)


@FAST
@given(parts=st.lists(st.tuples(FILLER, st.integers(0, 10**6), FILLER), max_size=6))
def test_thresholds_returns_every_number_in_order_with_a_known_direction(
    parts: list[tuple[str, int, str]],
) -> None:
    text = " ".join(f"{a}{n}{b}" for a, n, b in parts)
    result = floor_guard.thresholds(text)
    assert [n for n, _ in result] == [float(x) for x in NUMBER.findall(text)]
    assert all(d in ("min", "max", None) for _, d in result)


@FAST
@given(
    files=st.lists(
        st.tuples(
            st.sampled_from(["a.txt", "docs/b.md", "src/c.py", "d/e/f.yml"]),
            st.lists(PLAIN, max_size=4),
            st.lists(PLAIN, max_size=4),
        ),
        max_size=4,
        unique_by=lambda f: f[0],
    )
)
def test_parse_diff_returns_every_added_and_removed_line_with_its_file(
    files: list[tuple[str, list[str], list[str]]],
) -> None:
    added, removed, deleted, created = floor_guard.parse_diff(make_diff(files))
    assert [(a.file, a.text) for a in added] == [(p, t) for p, ad, _ in files for t in ad]
    assert [(r.file, r.text) for r in removed] == [(p, t) for p, _, rm in files for t in rm]
    assert deleted == []
    assert created == []


@FAST
@given(added=st.lists(PLAIN, max_size=8))
def test_a_diff_adding_only_plain_code_has_no_findings(added: list[str]) -> None:
    assert floor_guard.check(make_diff([("scripts/x.py", added, [])])) == []


@FAST
@given(
    old=st.integers(0, 1000),
    new=st.integers(0, 1000),
    word=st.sampled_from([">=", "at least", "minimum"]),
)
def test_a_minimum_is_flagged_exactly_when_it_is_lowered(old: int, new: int, word: str) -> None:
    row = "| Cov | {} {} | x |"
    diff = make_diff([("CONSTRAINTS.md", [row.format(word, new)], [row.format(word, old)])])
    rules = {rule for rule, _, _ in floor_guard.check(diff)}
    assert rules == ({"threshold-loosened"} if new < old else set())


@FAST
@given(
    old=st.integers(0, 1000),
    new=st.integers(0, 1000),
    word=st.sampled_from(["<=", "at most", "under"]),
)
def test_a_maximum_is_flagged_exactly_when_it_is_raised(old: int, new: int, word: str) -> None:
    row = "| Time | {} {} | x |"
    diff = make_diff([("CONSTRAINTS.md", [row.format(word, new)], [row.format(word, old)])])
    rules = {rule for rule, _, _ in floor_guard.check(diff)}
    assert rules == ({"threshold-loosened"} if new > old else set())
