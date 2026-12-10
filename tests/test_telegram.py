"""Tests for `telegram`: rendering blocks as Telegram's HTML style, and the client."""

from taaada.split import Block, Run, Style
from taaada.telegram import render


def paragraph(*runs: Run) -> Block:
    return Block("paragraph", runs)


def styled(text: str, *styles: Style, link: str | None = None) -> Run:
    return Run(text, frozenset(styles), link)


# Rendering: rule 1, escaping


def test_render_gives_plain_text_as_it_is() -> None:
    assert render([paragraph(Run("hello world"))]) == "hello world"


def test_render_escapes_less_than_greater_than_and_ampersand_in_text() -> None:
    assert render([paragraph(Run("a < b > c & d"))]) == "a &lt; b &gt; c &amp; d"


def test_render_escapes_the_ampersand_first_so_an_entity_in_the_text_stays_text() -> None:
    assert render([paragraph(Run("&lt;"))]) == "&amp;lt;"


def test_render_leaves_quotes_in_text_alone() -> None:
    assert render([paragraph(Run('say "hi"'))]) == 'say "hi"'


def test_render_escapes_a_double_quote_in_an_address() -> None:
    link = styled("x", link='https://a.example/?q="1"&r=2')
    assert render([paragraph(link)]) == '<a href="https://a.example/?q=&quot;1&quot;&amp;r=2">x</a>'


def test_render_escapes_angle_brackets_in_an_address() -> None:
    link = styled("x", link="https://a.example/<b>")
    assert render([paragraph(link)]) == '<a href="https://a.example/&lt;b&gt;">x</a>'


# Styles


def test_render_writes_each_style_as_its_tag() -> None:
    expected = {
        Style.BOLD: "<b>x</b>",
        Style.ITALIC: "<i>x</i>",
        Style.UNDERLINE: "<u>x</u>",
        Style.STRIKETHROUGH: "<s>x</s>",
        Style.CODE: "<code>x</code>",
    }
    for style, html in expected.items():
        assert render([paragraph(styled("x", style))]) == html


def test_render_nests_the_styles_of_one_run_in_a_fixed_order() -> None:
    run = styled("x", Style.STRIKETHROUGH, Style.UNDERLINE, Style.ITALIC, Style.BOLD)
    assert render([paragraph(run)]) == "<b><i><u><s>x</s></u></i></b>"


def test_render_puts_the_link_around_the_styles() -> None:
    run = styled("x", Style.BOLD, Style.ITALIC, link="https://a.example/")
    assert render([paragraph(run)]) == '<a href="https://a.example/"><b><i>x</i></b></a>'


def test_render_gives_each_adjacent_run_its_own_tags() -> None:
    blocks = [paragraph(styled("a", Style.BOLD), styled("b", Style.BOLD), Run("c"))]
    assert render(blocks) == "<b>a</b><b>b</b>c"


def test_render_drops_the_other_styles_and_the_link_of_a_code_run() -> None:
    run = styled("x", Style.CODE, Style.BOLD, Style.ITALIC, link="https://a.example/")
    assert render([paragraph(run)]) == "<code>x</code>"


def test_render_writes_nothing_for_a_run_without_text() -> None:
    assert render([paragraph(styled("", Style.BOLD), Run("a"))]) == "a"


# Links: rule 3


def test_render_links_http_https_and_tg_addresses() -> None:
    for address in ("http://a.example/", "https://a.example/", "tg://resolve?domain=x"):
        assert render([paragraph(styled("x", link=address))]) == f'<a href="{address}">x</a>'


def test_render_accepts_a_scheme_in_capitals() -> None:
    link = styled("x", link="HTTPS://a.example/")
    assert render([paragraph(link)]) == '<a href="HTTPS://a.example/">x</a>'


def test_render_leaves_the_text_without_a_link_for_any_other_address() -> None:
    for address in (
        "javascript:alert(1)",
        "ftp://a.example/",
        "mailto:a@a.example",
        "file:///etc/passwd",
        "//a.example/",
        "/relative",
        " https://a.example/",
        "https:a.example",
        "",
        "data:text/html,x",
    ):
        link = styled("x", Style.BOLD, link=address)
        assert render([paragraph(link)]) == "<b>x</b>"


# Blocks: rules 2 and 4


def test_render_writes_a_preformatted_block_in_pre() -> None:
    block = Block("preformatted", (Run("a < b\n  c"),))
    assert render([block]) == "<pre>a &lt; b\n  c</pre>"


def test_render_writes_the_language_of_a_preformatted_block_as_a_class() -> None:
    block = Block("preformatted", (Run("print(1)"),), "python")
    assert render([block]) == '<pre><code class="language-python">print(1)</code></pre>'


def test_render_escapes_the_language_of_a_preformatted_block() -> None:
    block = Block("preformatted", (Run("x"),), 'a"b<c')
    assert render([block]) == '<pre><code class="language-a&quot;b&lt;c">x</code></pre>'


def test_render_treats_an_empty_language_as_none() -> None:
    block = Block("preformatted", (Run("x"),), "")
    assert render([block]) == "<pre>x</pre>"


def test_render_drops_every_style_and_link_inside_a_preformatted_block() -> None:
    runs = (
        styled("a", Style.BOLD),
        styled("b", Style.CODE),
        styled("c", link="https://a.example/"),
    )
    assert render([Block("preformatted", runs)]) == "<pre>abc</pre>"


def test_render_keeps_the_white_space_of_a_preformatted_block() -> None:
    block = Block("preformatted", (Run("\n  indented\n\n"),))
    assert render([block]) == "<pre>\n  indented\n\n</pre>"


def test_render_writes_a_quote_in_blockquote() -> None:
    block = Block("quote", (Run("said "), styled("who", Style.BOLD)))
    assert render([block]) == "<blockquote>said <b>who</b></blockquote>"


def test_render_keeps_a_code_run_inside_a_quote_and_never_nests_a_quote() -> None:
    blocks = [Block("quote", (styled("x", Style.CODE),)), Block("quote", (Run("y"),))]
    assert render(blocks) == "<blockquote><code>x</code></blockquote>\n\n<blockquote>y</blockquote>"


def test_render_separates_blocks_with_one_blank_line() -> None:
    blocks = [paragraph(Run("a")), Block("preformatted", (Run("b"),)), paragraph(Run("c"))]
    assert render(blocks) == "a\n\n<pre>b</pre>\n\nc"


def test_render_skips_blocks_without_text() -> None:
    blocks = [
        paragraph(),
        paragraph(Run("a")),
        paragraph(Run("")),
        paragraph(Run("  \n")),
        paragraph(Run("b")),
    ]
    assert render(blocks) == "a\n\nb"


def test_render_skips_a_preformatted_block_that_is_only_white_space() -> None:
    blocks = [Block("preformatted", (Run(" \n"),)), paragraph(Run("a"))]
    assert render(blocks) == "a"


def test_render_gives_the_empty_string_for_no_blocks() -> None:
    assert render([]) == ""


def test_render_drops_the_white_space_at_the_start_and_end_of_a_paragraph() -> None:
    assert render([paragraph(Run(" \n a b \t"))]) == "a b"


def test_render_drops_white_space_across_runs_at_the_start_and_end() -> None:
    block = paragraph(Run(" "), styled("  ", Style.BOLD), styled(" a ", Style.ITALIC), Run(" "))
    assert render([block]) == "<i>a</i>"


def test_render_keeps_the_white_space_inside_a_paragraph() -> None:
    assert render([paragraph(Run("a  \n\n b"))]) == "a  \n\n b"


def test_render_drops_the_white_space_at_the_start_and_end_of_a_quote() -> None:
    assert render([Block("quote", (Run("  q  "),))]) == "<blockquote>q</blockquote>"


def test_render_never_starts_or_ends_with_white_space() -> None:
    blocks = [paragraph(Run("  a")), paragraph(Run("b  "))]
    result = render(blocks)
    assert result == result.strip()
