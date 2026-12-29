"""`taaada announce-release prepare`: a release of GitHub as the parts of a Telegram announcement.

The parts are written as JSON, each one the finished Telegram HTML of one message, so that
`send` needs to know nothing about blocks. `send` reads them back with `parts_from_json`, which
trusts nothing.
"""

import argparse
import json
import os
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import TextIO

import httpx

from taaada.announce_release.github import GitHubClient, GitHubError, Release
from taaada.announce_release.notes import (
    BOX_CHECKED,
    BOX_EMPTY,
    BULLET,
    PICTURE,
    RULE,
    blocks_from_html,
)
from taaada.split import SEPARATOR, Block, Run, Style, split
from taaada.telegram import formatted_stretches, render

FORMAT_VERSION = 1
MAX_CHARACTERS = 4096
"""Telegram's limit for the text of a message, in code points after the tags are removed."""
MAX_STRETCHES = 100
"""The most formatted stretches Telegram keeps in a message."""
MAX_PARTS = 3
"""An announcement is at most this many messages (owner, 2026-12-10)."""
HEADER_STRETCHES = 2
"""The first line is bold and a link: two tags."""
PRERELEASE = " (pre-release)"
MIDDLE_DOT = " · "

MINOR_TAG = re.compile(r"v(?:0|[1-9][0-9]*)\.[1-9][0-9]*(?:\.0)?")
"""The tag of a minor release (ADR 0007): `v<major>.<minor>` or `v<major>.<minor>.0` with a minor
part above 0, numbers without leading zeros."""


LIST_ITEM = re.compile(
    rf"(?:{re.escape(BULLET)}|{re.escape(BOX_EMPTY)}|{re.escape(BOX_CHECKED)}|\d+\. )"
)
"""How a list, which notes.py makes one paragraph with a line per item, begins."""


class PartsError(Exception):
    """The announcement cannot be made, or a file of parts cannot be trusted."""


def is_minor_release(tag: str) -> bool:
    """Whether the tag is a minor release's, which is not announced (owner, 2026-12-29). Every
    other tag is announced, whatever its form."""
    return MINOR_TAG.fullmatch(tag) is not None


def header_block(release: Release, project: str) -> Block:
    """The first line: the project and the release's name (its tag if it has none), bold, linking
    to the release page, with " (pre-release)" for a pre-release."""
    name = (release.name or "").strip() or release.tag
    text = " ".join(f"{project}{MIDDLE_DOT}{name}".split())
    if release.prerelease:
        text += PRERELEASE
    return Block("paragraph", (Run(text, frozenset({Style.BOLD}), release.url),))


def is_first_paragraph_material(block: Block) -> bool:
    """Whether the block is a paragraph in the sense of the spec: not a quote or a code block,
    not a heading (bold throughout), not a list (it begins with an item's marker), not a rule
    and not a picture without a description."""
    if block.kind != "paragraph" or not block.runs:
        return False
    if all(Style.BOLD in run.styles for run in block.runs):
        return False
    return not (LIST_ITEM.match(block.text) or block.text in (RULE, PICTURE))


def first_paragraph(blocks: list[Block]) -> list[Block]:
    """The first paragraph of the notes (the empty list if there is none)."""
    return [block for block in blocks if is_first_paragraph_material(block)][:1]


def build_blocks(release: Release, project: str, html: str) -> list[list[Block]]:
    """The first line and the notes' first paragraph as the blocks of the parts, each within
    Telegram's two limits.

    The first line is not handed to `split` as a block of its own: a block that does not fit
    after it would start the second part and leave the line alone. It is `reserve`d instead, so
    the line always stands in the first part with the start of the notes. Its two tags are
    taken off the stretch limit of every part (a part cannot tell whether it is the first),
    so parts after the first hold at most 98 stretches, not 100.

    Raises `PartsError` if the announcement cannot be split.
    """
    header = header_block(release, project)
    reserve = len(header.text) + len(SEPARATOR)
    try:
        parts = split(
            first_paragraph(blocks_from_html(html)),
            MAX_CHARACTERS,
            len,
            reserve,
            max_stretches=MAX_STRETCHES - HEADER_STRETCHES,
            count_stretches=formatted_stretches,
        )
    except ValueError as error:
        raise PartsError(f"the announcement cannot be split: {error}") from None
    if not parts:
        return [[header]]
    parts[0].insert(0, header)
    return parts


class _Inspector(HTMLParser):
    """What Telegram sees in a message: its text, and how many tags it carries."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.characters = 0
        self.stretches = 0
        self._pre_open = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "code" and self._pre_open:
            return  # the language of a code block belongs to the block's own entity
        self.stretches += 1
        self._pre_open = tag == "pre"

    def handle_endtag(self, tag: str) -> None:
        if tag == "pre":
            self._pre_open = False

    def handle_data(self, data: str) -> None:
        self.characters += len(data)


def check_part(part: str) -> None:
    """Raises `PartsError` unless the HTML is not empty and within both limits of a message."""
    inspector = _Inspector()
    inspector.feed(part)
    inspector.close()
    if not part.strip() or inspector.characters == 0:
        raise PartsError("a part is empty")
    if inspector.characters > MAX_CHARACTERS:
        raise PartsError(
            f"a part has {inspector.characters} characters; Telegram allows {MAX_CHARACTERS}"
        )
    if inspector.stretches > MAX_STRETCHES:
        raise PartsError(
            f"a part has {inspector.stretches} formatted stretches; "
            f"Telegram keeps only {MAX_STRETCHES}"
        )


def build_announcement(release: Release, project: str, html: str) -> list[str]:
    """The Telegram HTML of every part of the announcement of `release`, checked.

    `html` is the release's notes as GitHub renders them (empty for a release without notes).
    Every part is checked as it will be sent, and as `send` will check it again, before any
    is returned; if one fails, nothing is returned.
    """
    block_parts = build_blocks(release, project, html)
    if len(block_parts) > MAX_PARTS:
        raise PartsError(
            f"the notes would need {len(block_parts)} parts; at most {MAX_PARTS} are sent"
        )
    parts = [render(blocks) for blocks in block_parts]
    for part in parts:
        check_part(part)
    return parts


def parts_to_json(parts: list[str]) -> str:
    """The document `send` reads: the format version and the parts."""
    document = {"version": FORMAT_VERSION, "parts": parts}
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def parts_from_json(text: str) -> list[str]:
    """The parts in a document of `parts_to_json`; nothing in it is trusted.

    Raises `PartsError` for anything that is not exactly that document: not JSON, another
    shape or version, no parts, a part that is not a string, is empty or is over a limit.
    """
    try:
        document = json.loads(text)
    except ValueError:
        raise PartsError("the parts are not JSON") from None
    if not isinstance(document, dict) or set(document) != {"version", "parts"}:
        raise PartsError('the parts must be an object with "version" and "parts"')
    version = document["version"]
    if isinstance(version, bool) or version != FORMAT_VERSION:
        raise PartsError(f"the format version must be {FORMAT_VERSION}")
    parts = document["parts"]
    if not isinstance(parts, list) or not parts:
        raise PartsError('"parts" must be a list with at least one part')
    if len(parts) > MAX_PARTS:
        raise PartsError(f"the document has {len(parts)} parts; at most {MAX_PARTS} are sent")
    checked: list[str] = []
    for index, part in enumerate(parts, start=1):
        if not isinstance(part, str):
            raise PartsError(f"part {index} is not a string")
        try:
            check_part(part)
        except PartsError as error:
            raise PartsError(f"part {index}: {error}") from None
        checked.append(part)
    return checked


def github_client() -> GitHubClient:
    """The client for GitHub, with the token of `GITHUB_TOKEN` if there is one. The one place
    the network objects of the command are made, so that a test can put its own in."""
    return GitHubClient(httpx.Client(), os.environ.get("GITHUB_TOKEN"))


def non_blank(text: str) -> str:
    if not text.strip():
        raise argparse.ArgumentTypeError("must not be blank")
    return text


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--repository", required=True, help="owner/name of the repository")
    parser.add_argument("--tag", required=True, type=non_blank, help="the tag of the release")
    parser.add_argument(
        "--project", required=True, type=non_blank, help="the project's name, for the first line"
    )
    parser.add_argument(
        "--output", type=Path, help="write the parts here (default: standard output)"
    )


def run(args: argparse.Namespace, out: TextIO | None = None) -> int:
    """The command: 0 when the parts were written, 1 with a message on standard error when
    GitHub, the release or the file does not allow it. For a minor release it writes nothing,
    says so on standard error and returns 0 without asking GitHub."""
    if is_minor_release(args.tag):
        print(
            f"taaada: {args.tag} is a minor release; only major releases are announced",
            file=sys.stderr,
        )
        return 0
    stdout = out if out is not None else sys.stdout
    try:
        client = github_client()
        release = client.release_by_tag(args.repository, args.tag)
        html = client.render_markdown(release.body, args.repository) if release.body.strip() else ""
        document = parts_to_json(build_announcement(release, args.project, html))
        if args.output is None:
            stdout.write(document)
        else:
            args.output.write_text(document, encoding="utf-8")
    except (GitHubError, PartsError, ValueError, OSError) as error:
        print(f"taaada: error: {error}", file=sys.stderr)
        return 1
    return 0
