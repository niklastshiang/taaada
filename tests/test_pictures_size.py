"""Tests for `pictures.size`: the check of a file's size against a network's limit."""

from hypothesis import given
from hypothesis import strategies as st

from taaada.pictures import too_large


def test_a_size_over_the_limit_is_too_large() -> None:
    assert too_large(101, 100) is True


def test_a_size_equal_to_the_limit_is_allowed() -> None:
    assert too_large(100, 100) is False


def test_a_size_under_the_limit_is_allowed() -> None:
    assert too_large(99, 100) is False
    assert too_large(0, 100) is False


def test_an_unknown_size_is_not_checked() -> None:
    assert too_large(None, 100) is False
    assert too_large(None, 0) is False


def test_an_unknown_limit_is_not_checked() -> None:
    assert too_large(10**12, None) is False
    assert too_large(0, None) is False


def test_nothing_known_is_not_checked() -> None:
    assert too_large(None, None) is False


@given(st.none() | st.integers(0, 10**10), st.none() | st.integers(0, 10**10))
def test_too_large_means_both_are_known_and_the_size_is_over(
    size: int | None, limit: int | None
) -> None:
    assert too_large(size, limit) is (size is not None and limit is not None and size > limit)
