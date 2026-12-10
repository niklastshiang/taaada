"""A small client for the Telegram Bot API, and the blocks of `split` as Telegram's HTML style."""

from collections.abc import Sequence

from taaada.split import Block, Run, Style

LINK_SCHEMES = ("http://", "https://", "tg://")
"""The addresses Telegram's HTML style gets a link for (compared in lower case)."""

STYLE_TAGS = (
    (Style.BOLD, "b"),
    (Style.ITALIC, "i"),
    (Style.UNDERLINE, "u"),
    (Style.STRIKETHROUGH, "s"),
)
"""The order in which the styles of one run are nested, outermost first. The link is outside
all of them. Telegram lets bold, italic, underline and strikethrough hold and be held by any
other entity except code and preformatted text, and never lets quotes be nested."""


def escape(text: str) -> str:
    """`&`, `<` and `>` as Telegram's HTML style wants them."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def escape_attribute(text: str) -> str:
    """Like `escape`, and `"` as `&quot;`, for the inside of an attribute."""
    return escape(text).replace('"', "&quot;")


def _render_run(run: Run) -> str:
    if not run.text:
        return ""
    text = escape(run.text)
    if Style.CODE in run.styles:
        return f"<code>{text}</code>"
    for style, tag in reversed(STYLE_TAGS):
        if style in run.styles:
            text = f"<{tag}>{text}</{tag}>"
    if run.link is not None and run.link.lower().startswith(LINK_SCHEMES):
        text = f'<a href="{escape_attribute(run.link)}">{text}</a>'
    return text


def _trimmed(runs: Sequence[Run]) -> list[Run]:
    """The runs without white space at the start of the first and the end of the last."""
    kept = list(runs)
    while kept and not kept[0].text.lstrip():
        kept.pop(0)
    while kept and not kept[-1].text.rstrip():
        kept.pop()
    if kept:
        kept[0] = Run(kept[0].text.lstrip(), kept[0].styles, kept[0].link)
        kept[-1] = Run(kept[-1].text.rstrip(), kept[-1].styles, kept[-1].link)
    return kept


def _render_block(block: Block) -> str:
    if block.kind == "preformatted":
        text = escape(block.text)
        if block.language:
            language = escape_attribute(block.language)
            return f'<pre><code class="language-{language}">{text}</code></pre>'
        return f"<pre>{text}</pre>"
    inner = "".join(_render_run(run) for run in _trimmed(block.runs))
    return f"<blockquote>{inner}</blockquote>" if block.kind == "quote" else inner


def render(blocks: Sequence[Block]) -> str:
    """The blocks as Telegram's HTML style, a blank line between two blocks.

    A run that is code loses its other styles and its link; preformatted text loses all
    formatting; a link is written only for `http`, `https` and `tg` addresses. A block without
    text is skipped, and a paragraph or quote loses the white space at its start and end, so the
    result never starts or ends with white space.
    """
    return "\n\n".join(_render_block(block) for block in blocks if block.text.strip())
