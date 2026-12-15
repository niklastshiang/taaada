"""The alternative text of a picture: the last line of the caption that begins with `Alt:`
(SPEC-pictures.md, rule 5). Pure functions; nothing here raises."""

from dataclasses import dataclass

PREFIX = "alt:"


@dataclass(frozen=True)
class AltCut:
    """A caption after the cut: `text` is what is left of it and `alt` the alternative text, or
    `None` when there is none (no line, or nothing after its colon)."""

    text: str
    alt: str | None


def cut_alt(text: str) -> AltCut:
    """Cut the `Alt:` line from the end of `text`.

    The line is the last one once trailing white space is dropped; it may start with spaces, and
    the prefix is in any case. The line and the blank lines and white space just before it are
    cut. A text without such a line is returned as it is."""
    stripped = text.rstrip()
    start = stripped.rfind("\n") + 1
    line = stripped[start:].lstrip()
    if line[: len(PREFIX)].casefold() != PREFIX:
        return AltCut(text, None)
    alt = line[len(PREFIX) :].strip()
    return AltCut(stripped[:start].rstrip(), alt or None)
