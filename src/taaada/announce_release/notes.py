"""GitHub's rendered release notes (HTML) as the blocks of `split`, with Python's `html.parser`.

The notes are data: nothing in them is run, and a tag that is not known keeps its text."""

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from html.parser import HTMLParser

from taaada.split import Block, BlockKind, Run, Style

MAX_DEPTH = 100
"""How deep elements nest in the tree; further start tags are not opened, so that nothing
recurses without an end."""

VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param"}
    | {"source", "track", "wbr"}
)
"""Tags that have no end tag."""

TAG_STYLES = {
    "b": Style.BOLD,
    "strong": Style.BOLD,
    "i": Style.ITALIC,
    "em": Style.ITALIC,
    "del": Style.STRIKETHROUGH,
    "s": Style.STRIKETHROUGH,
    "strike": Style.STRIKETHROUGH,
    "code": Style.CODE,
}
"""The tags that format the text inside them."""

INLINE_TAGS = frozenset({*TAG_STYLES, "a", "br", "input", "img"})
"""The tags that stay inside the paragraph they are in."""

HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
CONTAINERS = frozenset(
    {"p", "section", "article", "aside", "header", "footer", "main", "nav", "figure"}
    | {"figcaption", "li", "details", "dl", "dt", "dd", "center", "address"}
)
"""Tags that hold blocks of their own, or text that is a paragraph."""

BULLET = "• "
INDENT = "    "
BOX_EMPTY = "☐ "
BOX_CHECKED = "☑ "
LINK_SCHEMES = ("http://", "https://")
DROPPED_TAGS = frozenset({"script", "style"})
"""Tags whose content is not text a reader sees; it is dropped entirely."""
RULE = "———"
PICTURE = "picture"
CELL_SEPARATOR = " | "
BLOCK_SEPARATOR = "\n\n"
FIRST_NUMBER_LIMIT = 1_000_000_000
"""A list starts below this number, or at 1."""


@dataclass
class Node:
    """An element of the document: its tag, its attributes and its children (nodes and text)."""

    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[Node | str] = field(default_factory=list)


class _TreeBuilder(HTMLParser):
    """Builds the tree. It is lenient: an end tag closes the nearest open element of its name
    and is ignored if there is none; what is still open at the end is closed."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("")
        self._open = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {name: value or "" for name, value in attrs})
        self._open[-1].children.append(node)
        if tag not in VOID_TAGS and len(self._open) < MAX_DEPTH:
            self._open.append(node)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self._open) - 1, 0, -1):
            if self._open[index].tag == tag:
                del self._open[index:]
                return

    def handle_data(self, data: str) -> None:
        self._open[-1].children.append(data)


def parse(html: str) -> Node:
    """The document as a tree."""
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


# Text and runs


def collapse(text: str) -> str:
    """White space in HTML text counts as one space."""
    return re.sub(r"[ \t\n\r\f]+", " ", text)


def safe_link(address: str | None) -> str | None:
    """The address if it is an `http` or `https` one, otherwise nothing."""
    if address is None:
        return None
    address = address.strip()
    return address if address.lower().startswith(LINK_SCHEMES) else None


def merge(runs: Iterable[Run]) -> list[Run]:
    """The runs, neighbours with the same styles and link made one."""
    merged: list[Run] = []
    for run in runs:
        if merged and merged[-1].styles == run.styles and merged[-1].link == run.link:
            merged[-1] = Run(merged[-1].text + run.text, run.styles, run.link)
        else:
            merged.append(run)
    return merged


def tidy(runs: Iterable[Run]) -> list[Run]:
    """The runs of one paragraph: no space at the start, at the end, after a line break, before
    one or next to another space; no line break at the start or the end."""
    chars: list[tuple[str, Run]] = []
    for run in runs:
        for char in run.text:
            if not chars and char in " \n":
                continue
            if char == " " and chars[-1][0] in " \n":
                continue
            if char == "\n" and chars[-1][0] == " ":
                chars.pop()
            chars.append((char, run))
    while chars and chars[-1][0] in " \n":
        chars.pop()
    return merge(Run(char, run.styles, run.link) for char, run in chars)


def inline_runs(
    nodes: Sequence[Node | str], styles: frozenset[Style], link: str | None
) -> list[Run]:
    """The text of the nodes, whatever they hold, with the formatting of the inline tags."""
    runs: list[Run] = []
    for node in nodes:
        if isinstance(node, str):
            runs.append(Run(collapse(node), styles, link))
        else:
            runs.extend(_inline_node(node, styles, link))
    return runs


def _inline_node(node: Node, styles: frozenset[Style], link: str | None) -> list[Run]:
    if node.tag in DROPPED_TAGS:
        return []
    if node.tag == "br":
        return [Run("\n", styles, link)]
    if node.tag == "img":
        alt = collapse(node.attrs.get("alt", "")).strip()
        return [Run(alt or PICTURE, styles, safe_link(node.attrs.get("src")))]
    if node.tag in TAG_STYLES:
        styles = styles | {TAG_STYLES[node.tag]}
    if node.tag == "a":
        link = safe_link(node.attrs.get("href"))
    return inline_runs(node.children, styles, link)


# Blocks


def _text_block(kind: BlockKind, runs: Sequence[Run]) -> list[Block]:
    """The block of these runs, or none if there is no text in them but white space."""
    if not any(run.text.strip() for run in runs):
        return []
    return [Block(kind, tuple(runs))]


@dataclass
class _Flow:
    """Blocks being collected from the children of one element, and the text not yet closed
    into a paragraph."""

    depth: int
    blocks: list[Block] = field(default_factory=list)
    pending: list[Run] = field(default_factory=list)

    def close(self) -> None:
        self.blocks.extend(_text_block("paragraph", tidy(self.pending)))
        self.pending.clear()


def blocks_of(nodes: Sequence[Node | str], depth: int) -> list[Block]:
    """The blocks of the nodes; `depth` is how deep the lists around them nest."""
    flow = _Flow(depth)
    for node in nodes:
        _add(flow, node)
    flow.close()
    return flow.blocks


def _add(flow: _Flow, node: Node | str) -> None:
    if isinstance(node, str):
        flow.pending.append(Run(collapse(node)))
    elif node.tag in DROPPED_TAGS:
        return
    elif node.tag in INLINE_TAGS:
        flow.pending.extend(_inline_node(node, frozenset(), None))
    elif node.tag in BLOCK_HANDLERS:
        flow.close()
        flow.blocks.extend(BLOCK_HANDLERS[node.tag](node, flow.depth))
    else:
        for child in node.children:
            _add(flow, child)


def _container(node: Node, depth: int) -> list[Block]:
    return blocks_of(node.children, depth)


def _heading(node: Node, depth: int) -> list[Block]:
    return _text_block("paragraph", tidy(inline_runs(node.children, frozenset({Style.BOLD}), None)))


def _start(node: Node) -> int:
    """The number an ordered list starts at: its `start`, or 1 if that is not a number
    between 0 and a billion."""
    try:
        number = int(node.attrs.get("start", "1"))
    except ValueError:
        return 1
    return number if 0 <= number < FIRST_NUMBER_LIMIT else 1


def _checkbox(nodes: Sequence[Node | str]) -> str | None:
    """The box of a task item: the first checkbox in it, not counting those of nested lists."""
    for node in nodes:
        if isinstance(node, str) or node.tag in ("ul", "ol"):
            continue
        if node.tag == "input" and node.attrs.get("type", "").lower() == "checkbox":
            return BOX_CHECKED if "checked" in node.attrs else BOX_EMPTY
        found = _checkbox(node.children)
        if found is not None:
            return found
    return None


def _item_line(item: Node, marker: str, depth: int) -> list[Run]:
    """One item: its indentation, its marker and its blocks, one line each."""
    content: list[Run] = []
    for block in blocks_of(item.children, depth + 1):
        if content:
            content.append(Run("\n"))
        content.extend(block.runs)
    return [Run(INDENT * depth + marker.rstrip() + (" " if content else "")), *content]


def _list(node: Node, depth: int) -> list[Block]:
    """A list as one paragraph with a line for each item."""
    lines: list[list[Run]] = []
    number = _start(node)
    for child in node.children:
        if isinstance(child, Node) and child.tag == "li":
            marker = _checkbox(child.children) or (f"{number}. " if node.tag == "ol" else BULLET)
            lines.append(_item_line(child, marker, depth))
            number += 1
        else:
            lines.append(tidy(inline_runs([child], frozenset(), None)))
    runs: list[Run] = []
    for line in lines:
        if line:
            runs.extend([Run("\n")] if runs else [])
            runs.extend(line)
    return _text_block("paragraph", merge(runs))


def _rule(node: Node, depth: int) -> list[Block]:
    return [Block("paragraph", (Run(RULE),))]


def raw_text(nodes: Sequence[Node | str]) -> str:
    """The text of the nodes as it is, a `br` as a line break; what is dropped is not in it."""
    parts: list[str] = []
    for node in nodes:
        if isinstance(node, str):
            parts.append(node)
        elif node.tag == "br":
            parts.append("\n")
        elif node.tag not in DROPPED_TAGS:
            parts.append(raw_text(node.children))
    return "".join(parts)


def _class_value(node: Node, prefix: str) -> str | None:
    """What follows `prefix` in the first class of the node that starts with it."""
    for name in node.attrs.get("class", "").split():
        if name.startswith(prefix) and len(name) > len(prefix):
            return name[len(prefix) :]
    return None


def _code_block(pre: Node, inherited: str | None) -> list[Block]:
    """A `pre` as a code block. Its language is its `lang`, else the `language-` class of the
    `code` in it, else the one the `div` around it names. Its text keeps all white space except
    the last line break; syntax-highlighting spans only add formatting and are dropped."""
    language = pre.attrs.get("lang", "").strip() or None
    for child in pre.children:
        if language is None and isinstance(child, Node) and child.tag == "code":
            language = _class_value(child, "language-")
    text = raw_text(pre.children).removesuffix("\n")
    if not text.strip():
        return []
    return [Block("preformatted", (Run(text),), language or inherited)]


def _pre(node: Node, depth: int) -> list[Block]:
    return _code_block(node, None)


def _div(node: Node, depth: int) -> list[Block]:
    """GitHub's `div.highlight` around a `pre` is a code block, its language in the class."""
    pre = next((c for c in node.children if isinstance(c, Node) and c.tag == "pre"), None)
    if "highlight" in node.attrs.get("class", "").split() and pre is not None:
        return _code_block(pre, _class_value(node, "highlight-source-"))
    return _container(node, depth)


def _quote(node: Node, depth: int) -> list[Block]:
    """A quote. Telegram cannot nest quotes, so what is inside, a quote too, is flattened into
    paragraphs of this one, a blank line apart; code becomes inline code."""
    runs: list[Run] = []
    for block in blocks_of(node.children, depth):
        if runs:
            runs.append(Run(BLOCK_SEPARATOR))
        if block.kind == "preformatted":
            runs.extend(Run(run.text, frozenset({Style.CODE})) for run in block.runs)
        else:
            runs.extend(block.runs)
    return _text_block("quote", merge(runs))


def _rows(node: Node) -> Iterable[Node]:
    """The rows of a table, in order; the rows of a table inside a cell are not among them."""
    for child in node.children:
        if isinstance(child, Node) and child.tag == "tr":
            yield child
        elif isinstance(child, Node):
            yield from _rows(child)


def _table(node: Node, depth: int) -> list[Block]:
    """A table as a code block: a line for each row, the cells' plain text joined by a bar. A
    table without rows is only a container, so that its text is kept."""
    rows = list(_rows(node))
    if not rows:
        return _container(node, depth)
    lines = [
        CELL_SEPARATOR.join(
            collapse(raw_text(cell.children)).strip()
            for cell in row.children
            if isinstance(cell, Node) and cell.tag in ("td", "th")
        )
        for row in rows
    ]
    text = "\n".join(lines)
    return [Block("preformatted", (Run(text),))] if text.strip() else []


BLOCK_HANDLERS: dict[str, Callable[[Node, int], list[Block]]] = {
    **dict.fromkeys(CONTAINERS, _container),
    **dict.fromkeys(HEADINGS, _heading),
    "summary": _heading,
    "ul": _list,
    "ol": _list,
    "hr": _rule,
    "pre": _pre,
    "div": _div,
    "blockquote": _quote,
    "table": _table,
}


def blocks_from_html(html: str) -> list[Block]:
    """The release notes, as GitHub renders them, as blocks.

    Paragraphs, headings (bold paragraphs), bold, italic, strikethrough, inline code, links
    (only `http` and `https` ones), lists (one paragraph a list, a line an item), task lists and
    line breaks. A tag that is not known loses its formatting and keeps its text.
    """
    return blocks_of(parse(html).children, 0)
