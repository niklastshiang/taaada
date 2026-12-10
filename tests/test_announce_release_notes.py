"""Tests for `announce_release.notes`: GitHub's rendered release notes (HTML) as blocks."""

from pathlib import Path

import pytest

from taaada.announce_release.notes import MAX_DEPTH, blocks_from_html
from taaada.split import Block, Run, Style

BOLD = frozenset({Style.BOLD})
ITALIC = frozenset({Style.ITALIC})


def paragraph(*runs: Run) -> Block:
    return Block("paragraph", runs)


def texts(html: str) -> list[str]:
    return [block.text for block in blocks_from_html(html)]


# Paragraphs


def test_a_paragraph_is_a_paragraph_block() -> None:
    assert blocks_from_html("<p>Hello</p>") == [paragraph(Run("Hello"))]


def test_each_paragraph_is_its_own_block_and_the_white_space_between_them_is_ignored() -> None:
    assert texts('<p dir="auto">One</p>\n<p>Two</p>\n') == ["One", "Two"]


def test_white_space_inside_a_paragraph_collapses_to_one_space() -> None:
    assert texts("<p>  a \n\t b  </p>") == ["a b"]


def test_html_entities_become_their_characters() -> None:
    assert texts("<p>a &amp; b &lt; c &#8230;</p>") == ["a & b < c …"]


def test_text_outside_any_tag_is_a_paragraph() -> None:
    assert blocks_from_html("loose words") == [paragraph(Run("loose words"))]


def test_no_html_and_only_white_space_give_no_blocks() -> None:
    assert blocks_from_html("") == []
    assert blocks_from_html(" \n <p> </p>\n<ul></ul>") == []


# Headings


@pytest.mark.parametrize("level", range(1, 7))
def test_a_heading_of_any_level_is_a_bold_paragraph(level: int) -> None:
    html = f'<h{level} dir="auto">Changed</h{level}>'
    assert blocks_from_html(html) == [paragraph(Run("Changed", BOLD))]


def test_a_heading_keeps_its_other_formatting_and_its_link() -> None:
    html = '<h2>A <em>big</em> <a href="https://a.example/">thing</a></h2>'
    assert blocks_from_html(html) == [
        paragraph(
            Run("A ", BOLD),
            Run("big", BOLD | ITALIC),
            Run(" ", BOLD),
            Run("thing", BOLD, "https://a.example/"),
        )
    ]


def test_a_heading_without_text_gives_no_block() -> None:
    assert blocks_from_html('<h3 dir="auto"></h3>') == []


# Inline formatting


@pytest.mark.parametrize(
    ("tag", "style"),
    [
        ("b", Style.BOLD),
        ("strong", Style.BOLD),
        ("i", Style.ITALIC),
        ("em", Style.ITALIC),
        ("del", Style.STRIKETHROUGH),
        ("s", Style.STRIKETHROUGH),
        ("strike", Style.STRIKETHROUGH),
        ("code", Style.CODE),
    ],
)
def test_each_inline_tag_gives_its_style(tag: str, style: Style) -> None:
    html = f"<p>a <{tag}>b</{tag}> c</p>"
    assert blocks_from_html(html) == [paragraph(Run("a "), Run("b", frozenset({style})), Run(" c"))]


def test_inline_tags_nest_and_their_styles_add_up() -> None:
    html = "<p><strong>a <em>b</em></strong></p>"
    assert blocks_from_html(html) == [paragraph(Run("a ", BOLD), Run("b", BOLD | ITALIC))]


def test_neighbouring_text_with_the_same_formatting_is_one_run() -> None:
    html = "<p><b>a</b><b>b</b>c<span>d</span></p>"
    assert blocks_from_html(html) == [paragraph(Run("ab", BOLD), Run("cd"))]


def test_a_tag_that_is_not_closed_formats_up_to_the_end_of_its_parent() -> None:
    assert blocks_from_html("<p>a <b>b</p><p>c</p>") == [
        paragraph(Run("a "), Run("b", BOLD)),
        paragraph(Run("c")),
    ]


def test_an_end_tag_that_was_never_opened_is_ignored() -> None:
    assert texts("<p>a</b></i> b</p>") == ["a b"]


# Links


def test_a_link_is_the_runs_inside_it_with_its_address() -> None:
    html = '<p>see <a href="https://github.com/o/r/pull/12">#12</a>!</p>'
    assert blocks_from_html(html) == [
        paragraph(Run("see "), Run("#12", frozenset(), "https://github.com/o/r/pull/12"), Run("!"))
    ]


def test_a_link_keeps_the_formatting_inside_it() -> None:
    html = '<p><a href="http://a.example/"><tt>x</tt> <b>y</b></a></p>'
    assert blocks_from_html(html) == [
        paragraph(Run("x ", frozenset(), "http://a.example/"), Run("y", BOLD, "http://a.example/"))
    ]


def test_the_scheme_of_a_link_is_read_in_any_case_and_after_white_space() -> None:
    html = '<p><a href="  HTTPS://a.example/ ">x</a></p>'
    assert blocks_from_html(html) == [paragraph(Run("x", frozenset(), "HTTPS://a.example/"))]


def test_a_link_to_an_anchor_in_the_page_keeps_its_text_and_gets_no_link() -> None:
    assert blocks_from_html('<p><a href="#install">install</a></p>') == [paragraph(Run("install"))]


def test_an_anchor_without_an_address_keeps_its_text_and_gets_no_link() -> None:
    assert blocks_from_html('<p><a name="x">x</a></p>') == [paragraph(Run("x"))]


def test_an_inner_link_replaces_the_outer_one() -> None:
    html = '<p><a href="https://a.x/">a<a href="https://b.x/">b</a></a></p>'
    assert blocks_from_html(html) == [
        paragraph(Run("a", frozenset(), "https://a.x/"), Run("b", frozenset(), "https://b.x/"))
    ]


# Line breaks


def test_br_is_a_line_break_inside_the_paragraph() -> None:
    assert blocks_from_html("<p>a<br>b<br/>c</p>") == [paragraph(Run("a\nb\nc"))]


def test_white_space_next_to_a_line_break_is_dropped() -> None:
    assert texts("<p>a <br> b</p>") == ["a\nb"]


def test_a_line_break_at_the_start_or_end_of_a_paragraph_is_dropped() -> None:
    assert texts("<p><br>a<br></p>") == ["a"]


def test_two_line_breaks_in_a_row_stay() -> None:
    assert texts("<p>a<br><br>b</p>") == ["a\n\nb"]


# Lists: one block per list, one line per item


def test_a_bulleted_list_is_one_paragraph_with_a_line_per_item() -> None:
    blocks = blocks_from_html("<ul>\n<li>one</li>\n<li>two</li>\n</ul>")
    assert blocks == [paragraph(Run("• one\n• two"))]


def test_a_list_is_not_separated_by_blank_lines_and_a_paragraph_after_it_is_another_block() -> None:
    html = "<ul><li>a</li><li>b</li><li>c</li></ul><p>after</p>"
    assert texts(html) == ["• a\n• b\n• c", "after"]


def test_an_item_keeps_its_formatting() -> None:
    html = '<ul><li><strong>Bold</strong> and <a href="https://a.x/">link</a></li></ul>'
    assert blocks_from_html(html) == [
        paragraph(
            Run("• "),
            Run("Bold", BOLD),
            Run(" and "),
            Run("link", frozenset(), "https://a.x/"),
        )
    ]


def test_a_numbered_list_counts_from_one() -> None:
    assert texts("<ol><li>a</li><li>b</li><li>c</li></ol>") == ["1. a\n2. b\n3. c"]


def test_a_numbered_list_starts_where_start_says() -> None:
    assert texts('<ol start="5"><li>a</li><li>b</li></ol>') == ["5. a\n6. b"]


@pytest.mark.parametrize("start", ["", "x", "1.5", "99999999999999999999999" * 300])
def test_a_start_that_is_not_a_number_counts_from_one(start: str) -> None:
    assert texts(f'<ol start="{start}"><li>a</li></ol>') == ["1. a"]


def test_a_task_list_has_a_box_in_place_of_the_bullet() -> None:
    html = (
        '<ul class="contains-task-list">\n'
        '<li class="task-list-item"><input type="checkbox" id="" disabled="" '
        'class="task-list-item-checkbox"> todo</li>\n'
        '<li class="task-list-item"><input type="checkbox" id="" disabled="" '
        'class="task-list-item-checkbox" checked=""> done</li>\n'
        "<li>plain</li>\n</ul>"
    )
    assert texts(html) == ["☐ todo\n☑ done\n• plain"]


def test_a_checkbox_in_a_numbered_list_replaces_the_number_and_the_count_goes_on() -> None:
    html = '<ol><li><input type="checkbox" checked> a</li><li>b</li></ol>'
    assert texts(html) == ["☑ a\n2. b"]


def test_a_checkbox_inside_a_paragraph_of_a_loose_task_item_is_found() -> None:
    html = '<ul><li class="task-list-item"><p><input type="checkbox" checked> a</p></li></ul>'
    assert texts(html) == ["☑ a"]


def test_an_input_that_is_not_a_checkbox_is_not_a_box() -> None:
    assert texts('<ul><li><input type="text" value="v"> a</li></ul>') == ["• a"]


def test_a_nested_list_is_indented_by_four_spaces_a_level() -> None:
    html = "<ul><li>a<ul><li>b<ul><li>c</li></ul></li></ul></li><li>d</li></ul>"
    assert texts(html) == ["• a\n    • b\n        • c\n• d"]


def test_a_numbered_list_inside_a_bulleted_one_counts_by_itself() -> None:
    html = "<ul><li>a<ol><li>x</li><li>y</li></ol></li><li>b</li></ul>"
    assert texts(html) == ["• a\n    1. x\n    2. y\n• b"]


def test_a_checkbox_of_a_nested_item_belongs_to_the_nested_item() -> None:
    html = '<ul><li>a<ul><li><input type="checkbox" checked> b</li></ul></li></ul>'
    assert texts(html) == ["• a\n    ☑ b"]


def test_text_after_a_nested_list_goes_on_a_new_line() -> None:
    assert texts("<ul><li>a<ul><li>b</li></ul>c</li></ul>") == ["• a\n    • b\nc"]


def test_an_item_with_paragraphs_has_one_line_each() -> None:
    assert texts("<ul><li><p>a</p><p>b</p></li><li>c</li></ul>") == ["• a\nb\n• c"]


def test_a_line_break_inside_an_item_stays() -> None:
    assert texts("<ul><li>a<br>b</li></ul>") == ["• a\nb"]


def test_an_empty_item_is_a_bullet_alone() -> None:
    assert texts("<ul><li></li><li>a</li></ul>") == ["•\n• a"]


def test_text_inside_a_list_but_outside_an_item_is_kept_as_a_line_without_a_bullet() -> None:
    assert texts("<ul>stray<li>a</li><b>bold</b></ul>") == ["stray\n• a\nbold"]


def test_a_list_after_text_in_the_same_parent_is_a_block_of_its_own() -> None:
    assert texts("intro<ul><li>a</li></ul>outro") == ["intro", "• a", "outro"]


def test_nesting_that_is_deeper_than_any_real_document_does_not_raise() -> None:
    html = "<ul><li>" * 5000 + "deep" + "</li></ul>" * 5000
    assert "deep" in "".join(texts(html))


# A list that starts at a number no list starts at


def test_a_start_above_a_billion_or_below_zero_counts_from_one() -> None:
    assert texts('<ol start="1000000000"><li>a</li></ol>') == ["1. a"]
    assert texts('<ol start="-1"><li>a</li></ol>') == ["1. a"]


def test_a_start_of_zero_or_just_below_a_billion_is_kept() -> None:
    assert texts('<ol start="0"><li>a</li><li>b</li></ol>') == ["0. a\n1. b"]
    assert texts('<ol start="999999999"><li>a</li></ol>') == ["999999999. a"]


def test_a_start_with_four_thousand_digits_does_not_raise() -> None:
    assert texts(f'<ol start="{"9" * 4300}"><li>a</li><li>b</li></ol>') == ["1. a\n2. b"]


# Code blocks, in the three shapes GitHub gives them


def test_a_highlighted_block_is_a_code_block_with_its_language_and_without_its_spans() -> None:
    html = (
        '<div class="highlight highlight-source-python" dir="auto"><pre class="notranslate">'
        '<span class="pl-k">def</span> <span class="pl-en">f</span>'
        '(<span class="pl-s1">x</span>):\n'
        '    <span class="pl-k">return</span> x</pre></div>'
    )
    assert blocks_from_html(html) == [
        Block("preformatted", (Run("def f(x):\n    return x"),), "python")
    ]


def test_a_highlighted_block_without_a_language_class_has_no_language() -> None:
    html = '<div class="highlight"><pre>a\n  b</pre></div>'
    assert blocks_from_html(html) == [Block("preformatted", (Run("a\n  b"),))]


def test_a_pre_with_a_lang_attribute_is_a_code_block_with_that_language() -> None:
    html = '<pre lang="python" class="notranslate"><code>print(1)\n</code></pre>'
    assert blocks_from_html(html) == [Block("preformatted", (Run("print(1)"),), "python")]


def test_a_code_with_a_language_class_inside_a_pre_gives_the_language() -> None:
    html = '<pre><code class="notranslate language-rust">fn main() {}</code></pre>'
    assert blocks_from_html(html) == [Block("preformatted", (Run("fn main() {}"),), "rust")]


def test_a_code_block_without_a_language_has_none() -> None:
    html = '<pre class="notranslate"><code class="notranslate">plain code\n</code></pre>'
    assert blocks_from_html(html) == [Block("preformatted", (Run("plain code"),))]


def test_the_language_of_the_pre_wins_over_the_one_of_its_code_and_its_div() -> None:
    html = (
        '<div class="highlight highlight-source-go"><pre lang="c">'
        '<code class="language-rust">x</code></pre></div>'
    )
    assert blocks_from_html(html)[0].language == "c"
    html = '<div class="highlight highlight-source-go"><pre><code class="language-rust">x</code>'
    assert blocks_from_html(html + "</pre></div>")[0].language == "rust"


def test_a_code_block_keeps_its_white_space_and_loses_only_its_last_line_break() -> None:
    html = "<pre><code>  a\n\n    b  \n\n</code></pre>"
    assert blocks_from_html(html) == [Block("preformatted", (Run("  a\n\n    b  \n"),))]


def test_a_line_break_tag_in_a_code_block_is_a_line_break() -> None:
    assert blocks_from_html("<pre>a<br>b</pre>")[0].text == "a\nb"


def test_a_code_block_without_text_gives_no_block() -> None:
    assert blocks_from_html('<pre><code class="language-c">  \n</code></pre>') == []
    assert blocks_from_html('<div class="highlight"><pre></pre></div>') == []


def test_a_highlight_div_without_a_pre_is_an_ordinary_container() -> None:
    assert blocks_from_html('<div class="highlight">text</div>') == [paragraph(Run("text"))]


def test_a_code_block_ends_the_paragraph_before_it_and_starts_a_new_one_after_it() -> None:
    kinds = [b.kind for b in blocks_from_html("a<pre>x</pre>b")]
    assert kinds == ["paragraph", "preformatted", "paragraph"]


# Quotes


def test_a_quote_is_a_quote_block() -> None:
    assert blocks_from_html("<blockquote>\n<p>quoted <b>text</b></p>\n</blockquote>") == [
        Block("quote", (Run("quoted "), Run("text", BOLD)))
    ]


def test_the_paragraphs_of_a_quote_are_separated_by_a_blank_line() -> None:
    blocks = blocks_from_html("<blockquote><p>a</p><p>b</p></blockquote>")
    assert [(b.kind, b.text) for b in blocks] == [("quote", "a\n\nb")]


def test_a_nested_quote_is_flattened_into_the_outer_one() -> None:
    html = "<blockquote><p>a</p><blockquote><p>b</p><blockquote>c</blockquote></blockquote>"
    html += "</blockquote>"
    blocks = blocks_from_html(html)
    assert [(b.kind, b.text) for b in blocks] == [("quote", "a\n\nb\n\nc")]


def test_a_list_in_a_quote_keeps_its_lines_and_a_code_block_in_it_becomes_code() -> None:
    html = "<blockquote><ul><li>a</li></ul><pre>x = 1</pre></blockquote>"
    assert blocks_from_html(html) == [
        Block("quote", (Run("• a\n\n"), Run("x = 1", frozenset({Style.CODE}))))
    ]


def test_a_quote_without_text_gives_no_block() -> None:
    assert blocks_from_html("<blockquote>\n<p> </p></blockquote>") == []


# Pictures


def test_a_picture_is_its_alternative_text_as_a_link_to_the_picture() -> None:
    html = '<p><img src="https://camo.githubusercontent.com/x" alt="alt text" style="a"></p>'
    assert blocks_from_html(html) == [
        paragraph(Run("alt text", frozenset(), "https://camo.githubusercontent.com/x"))
    ]


def test_a_picture_without_alternative_text_is_the_word_picture() -> None:
    assert blocks_from_html('<p><img src="https://a.x/b.png" alt=""></p>') == [
        paragraph(Run("picture", frozenset(), "https://a.x/b.png"))
    ]
    assert texts('<p><img src="https://a.x/b.png"></p>') == ["picture"]
    assert texts('<p><img src="https://a.x/b.png" alt="  \n "></p>') == ["picture"]


def test_the_picture_not_the_link_around_it_is_what_the_text_links_to() -> None:
    html = '<p><a href="https://camo.x/y"><img src="https://camo.x/y" alt="shot"></a></p>'
    assert blocks_from_html(html) == [paragraph(Run("shot", frozenset(), "https://camo.x/y"))]
    html = '<p><a href="https://page.x/"><img src="https://img.x/p.png" alt="shot"></a></p>'
    assert blocks_from_html(html) == [paragraph(Run("shot", frozenset(), "https://img.x/p.png"))]


def test_a_picture_with_an_address_that_is_not_http_gets_no_link() -> None:
    html = '<p><a href="https://page.x/"><img src="data:image/png;base64,AAAA" alt="x"></a></p>'
    assert blocks_from_html(html) == [paragraph(Run("x"))]
    assert blocks_from_html('<img alt="x">') == [paragraph(Run("x"))]


def test_a_picture_between_words_stays_in_the_paragraph() -> None:
    assert texts('<p>see <img src="https://a.x/b" alt="this"> now</p>') == ["see this now"]


# Tables


def test_a_table_is_a_code_block_with_a_row_a_line_and_cells_joined_by_a_bar() -> None:
    html = (
        '<markdown-accessiblity-table><table role="table">\n<thead>\n<tr>\n<th>a</th>\n'
        '<th align="center">b</th>\n</tr>\n</thead>\n<tbody>\n<tr>\n<td>1</td>\n'
        '<td align="center"><strong>2</strong> x</td>\n</tr>\n<tr><td>3</td><td></td></tr>\n'
        "</tbody>\n</table></markdown-accessiblity-table>"
    )
    assert blocks_from_html(html) == [Block("preformatted", (Run("a | b\n1 | 2 x\n3 | "),))]


def test_the_text_of_a_cell_is_plain_and_on_one_line() -> None:
    html = (
        '<table><tr><td>a<br>b\n  c <a href="https://x.y/">d</a> <code>e</code></td></tr></table>'
    )
    assert blocks_from_html(html) == [Block("preformatted", (Run("a b c d e"),))]


def test_a_table_without_cells_gives_no_block() -> None:
    assert blocks_from_html("<table><thead></thead><tbody><tr></tr></tbody></table>") == []


def test_a_table_inside_a_table_cell_is_not_a_row_of_the_outer_table() -> None:
    html = "<table><tr><td>a<table><tr><td>inner</td></tr></table></td></tr></table>"
    assert blocks_from_html(html) == [Block("preformatted", (Run("ainner"),))]


def test_a_table_ends_the_paragraph_before_it() -> None:
    kinds = [b.kind for b in blocks_from_html("a<table><tr><td>x</td></tr></table>b")]
    assert kinds == ["paragraph", "preformatted", "paragraph"]


# Horizontal rule


def test_a_horizontal_rule_is_a_paragraph_of_three_dashes() -> None:
    assert blocks_from_html("<p>a</p><hr><p>b</p>") == [
        paragraph(Run("a")),
        paragraph(Run("———")),
        paragraph(Run("b")),
    ]


def test_a_self_closing_rule_is_a_rule_too() -> None:
    assert texts("<hr/>") == ["———"]


# Folded sections


def test_a_folded_section_is_its_summary_in_bold_and_then_its_content() -> None:
    html = (
        '<details><summary>Sum</summary>\n<p dir="auto">Inner <strong>text</strong></p>\n</details>'
    )
    assert blocks_from_html(html) == [
        paragraph(Run("Sum", BOLD)),
        paragraph(Run("Inner "), Run("text", BOLD)),
    ]


def test_a_folded_section_without_a_summary_is_just_its_content() -> None:
    assert texts("<details><p>a</p></details>") == ["a"]


def test_a_summary_holding_formatting_stays_bold_and_keeps_it() -> None:
    html = "<details><summary>a <i>b</i></summary>c</details>"
    assert blocks_from_html(html) == [
        paragraph(Run("a ", BOLD), Run("b", BOLD | ITALIC)),
        paragraph(Run("c")),
    ]


# Any other tag keeps its text


@pytest.mark.parametrize(
    "tag", ["span", "kbd", "sub", "sup", "u", "ins", "tt", "font", "x-y", "foo"]
)
def test_a_tag_that_is_not_known_keeps_its_text_without_formatting(tag: str) -> None:
    assert blocks_from_html(f"<p>a <{tag} class=x>b</{tag}> c</p>") == [paragraph(Run("a b c"))]


def test_an_unknown_tag_around_blocks_keeps_each_of_them() -> None:
    assert texts("<custom><p>a</p><ul><li>b</li></ul></custom>") == ["a", "• b"]


def test_a_definition_list_gives_a_paragraph_for_each_term_and_definition() -> None:
    assert texts("<dl><dt>t</dt><dd>d</dd></dl>") == ["t", "d"]


def test_a_div_is_a_paragraph_of_its_own() -> None:
    assert texts("<div>a</div><div>b</div>") == ["a", "b"]


# Safety


@pytest.mark.parametrize("tag", ["script", "style"])
def test_the_content_of_script_and_style_is_dropped_entirely(tag: str) -> None:
    html = f"<p>before</p><{tag}>alert('x'); a &lt; b</{tag}><p>after<{tag}>y</{tag}></p>"
    assert texts(html) == ["before", "after"]


def test_script_inside_inline_tags_a_list_a_heading_a_table_and_a_code_block_is_dropped() -> None:
    html = (
        "<p><b>a<script>x1</script></b></p><ul><li>b<script>x2</script></li></ul>"
        "<h2>c<style>x3</style></h2><table><tr><td>d<script>x4</script></td></tr></table>"
        "<pre>e<script>x5</script></pre><a href='https://a.x/'>f<script>x6</script></a>"
    )
    assert texts(html) == ["a", "• b", "c", "d", "e", "f"]


@pytest.mark.parametrize(
    "address",
    [
        "javascript:alert(1)",
        "JavaScript:alert(1)",
        " javascript:alert(1)",
        "data:text/html;base64,AAAA",
        "tg://resolve?domain=x",
        "ftp://a.example/",
        "mailto:a@b.example",
        "/relative/path",
        "relative.html",
        "//a.example/x",
        "httpx://a.example/",
        "http",
        "",
    ],
)
def test_a_link_whose_address_is_not_http_or_https_keeps_its_text_and_gets_no_link(
    address: str,
) -> None:
    html = f'<p>see <a href="{address}">the <b>page</b></a></p>'
    assert blocks_from_html(html) == [paragraph(Run("see the "), Run("page", BOLD))]


def test_text_that_looks_like_telegram_tags_stays_text() -> None:
    blocks = blocks_from_html("<p>&lt;b&gt;bold?&lt;/b&gt; &lt;a href=&quot;x&quot;&gt;</p>")
    assert blocks == [paragraph(Run('<b>bold?</b> <a href="x">'))]


def test_telegram_tags_as_text_are_escaped_by_render() -> None:
    from taaada.telegram import render

    blocks = blocks_from_html("<p>&lt;b&gt;x&lt;/b&gt; &lt;script&gt;</p>")
    assert render(blocks) == "&lt;b&gt;x&lt;/b&gt; &lt;script&gt;"


def test_a_comment_a_doctype_and_a_cdata_section_are_no_text() -> None:
    assert texts("<!doctype html><!-- hidden --><p>a</p><![CDATA[ b ]]>") == ["a"]


def test_html_that_is_broken_in_every_way_still_gives_the_text() -> None:
    assert texts("<p><b>a<i>b</p></i></b>c<<p>d</ ><") == ["ab", "c<", "d<"]


def test_nesting_of_every_kind_that_is_deeper_than_any_real_document_does_not_raise() -> None:
    for tag in ("b", "blockquote", "div", "details", "table", "ul", "a", "h1"):
        html = f"<{tag}>" * 3000 + "deep" + f"</{tag}>" * 3000
        assert "deep" in "".join(texts(html))


def test_a_table_without_rows_keeps_its_text() -> None:
    assert texts("<table>a<tbody>b</tbody></table>") == ["ab"]


def test_text_that_is_only_white_space_of_any_kind_is_no_block() -> None:
    assert blocks_from_html("<p>\x1f\u00a0</p><h2>\x1f</h2><blockquote>\x1f</blockquote>") == []


# The notes of release 17 of Stickler, as GitHub rendered them (recorded in tests/data)


def test_the_recorded_notes_of_stickler_release_17_become_these_blocks() -> None:
    html = (Path(__file__).parent / "data" / "stickler-v17-notes.html").read_text(encoding="utf-8")
    code = frozenset({Style.CODE})
    bold_code = BOLD | code
    compare = "https://github.com/niklastshiang/stickler/compare/v16...v17"
    assert blocks_from_html(html) == [
        paragraph(
            Run("Stickler is ready for FlatPark, a Flatpak remote that installs the official "),
            Run(".deb", code),
            Run(" and keeps it up to date ("),
            Run(
                "how to install",
                frozenset(),
                "https://github.com/niklastshiang/stickler#-install-the-app",
            ),
            Run("). Nothing changes for an installed Stickler."),
        ),
        paragraph(Run("Changed", BOLD)),
        paragraph(
            Run("• "),
            Run('"Check for Updates…" in a Flatpak from a remote', BOLD),
            Run(" says that your Software app or "),
            Run("flatpak update", code),
            Run(
                ' brings the new release, and offers "Close" only, instead of naming a file to'
                " download. The "
            ),
            Run(".flatpak", code),
            Run(" file from this page behaves as before."),
        ),
        paragraph(Run("Fixed", BOLD)),
        paragraph(
            Run("• "),
            Run("The ", BOLD),
            Run(".deb", bold_code),
            Run(" unpacked somewhere else than ", BOLD),
            Run("/usr", bold_code),
            Run(" finds its translations and icons."),
        ),
        paragraph(Run("Full changelog:", BOLD), Run(" "), Run("v16...v17", frozenset(), compare)),
    ]


# What the mutation run showed was not pinned yet


def test_the_letter_x_is_not_white_space() -> None:
    assert texts("<p>X X</p>") == ["X X"]


def test_a_line_break_inside_a_link_stays_in_the_link() -> None:
    html = '<p><a href="https://a.x/">a<br>b</a></p>'
    assert blocks_from_html(html) == [paragraph(Run("a\nb", frozenset(), "https://a.x/"))]


def test_a_list_inside_a_div_or_a_paragraph_of_an_item_is_nested_one_level() -> None:
    assert texts("<ul><li>a<div><ul><li>b</li></ul></div></li></ul>") == ["• a\n    • b"]
    assert texts("<ul><li>a<p><ol><li>b</li></ol></p></li></ul>") == ["• a\n    1. b"]


def test_a_list_inside_a_table_without_rows_inside_an_item_is_nested_one_level() -> None:
    assert texts("<ul><li>a<table><ul><li>b</li></ul></table></li></ul>") == ["• a\n    • b"]


def test_a_list_inside_a_div_that_is_not_a_code_block_is_nested_one_level() -> None:
    html = '<ul><li>a<div class="highlight"><ul><li>b</li></ul></div></li></ul>'
    assert texts(html) == ["• a\n    • b"]


def test_a_checkbox_of_a_nested_numbered_list_does_not_make_the_outer_item_a_task() -> None:
    html = "<ul><li>a<ol><li><input type=checkbox checked> b</li></ol></li></ul>"
    assert texts(html) == ["• a\n    ☑ b"]


def test_a_checkbox_after_text_in_the_item_is_found() -> None:
    assert texts("<ul><li>x <input type=checkbox checked></li></ul>") == ["☑ x"]


def test_an_input_without_a_type_is_not_a_checkbox() -> None:
    assert texts("<ul><li><input> a</li></ul>") == ["• a"]


def test_a_code_block_class_that_is_only_the_prefix_names_no_language() -> None:
    assert blocks_from_html('<pre><code class="language-">x</code></pre>')[0].language is None
    html = '<div class="highlight highlight-source-"><pre>x</pre></div>'
    assert blocks_from_html(html) == [Block("preformatted", (Run("x"),))]


def test_elements_nest_up_to_the_depth_the_tree_allows_and_no_deeper() -> None:
    inside = "<b>x</b>y"
    assert blocks_from_html("<div>" * (MAX_DEPTH - 2) + inside) == [
        paragraph(Run("x", BOLD), Run("y"))
    ]
    assert blocks_from_html("<div>" * (MAX_DEPTH - 1) + inside) == [paragraph(Run("xy"))]
