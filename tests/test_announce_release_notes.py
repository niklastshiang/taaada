"""Tests for `announce_release.notes`: GitHub's rendered release notes (HTML) as blocks."""

import pytest

from taaada.announce_release.notes import blocks_from_html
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
