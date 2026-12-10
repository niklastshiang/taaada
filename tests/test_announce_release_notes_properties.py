"""Property tests for `announce_release.notes`: no input makes it raise or give an empty block."""

from hypothesis import given, settings
from hypothesis import strategies as st

from taaada.announce_release.notes import blocks_from_html
from taaada.split import Block

FAST = settings(max_examples=300, deadline=None, derandomize=True, database=None)

SNIPPETS = [
    "<p>", "</p>", "<b>", "</b>", "<i>", "</i>", "<del>", "<code>", "</code>", "<br>", "<hr>",
    "<h1>", "</h1>", "<ul>", "</ul>", "<ol start='3'>", "<ol start='x'>", "</ol>", "<li>",
    "</li>", "<input type=checkbox checked>", "<pre>", "</pre>", "<pre lang='c'>",
    "<div class='highlight highlight-source-go'>", "</div>", "<blockquote>", "</blockquote>",
    "<table>", "</table>", "<tr>", "<td>", "</td>", "<th>", "<details>", "<summary>",
    "</summary>", "</details>", "<img src='https://a.x/y' alt='z'>", "<img>",
    "<a href='https://a.x/'>", "<a href='javascript:1'>", "<a>", "</a>", "<script>", "</script>",
    "<style>", "</style>", "<!--", "-->", "<![CDATA[", "<!", "<?", "&lt;b&gt;", "&amp;", "&#x0;",
    "&#99999999;", "&bogus;", "<", ">", "&", '"', "'", "=", "/", " ", "\n", "\t", "\x00", "é", "😀",
    "text", "<span>", "</span>", "<x-y>",
]  # fmt: skip

SOUP = st.lists(st.sampled_from(SNIPPETS), max_size=40).map("".join)
ANYTHING = st.one_of(st.text(max_size=200), SOUP)


def assert_all_have_text(blocks: list[Block]) -> None:
    for block in blocks:
        assert block.text
        assert block.text.strip()
        assert all(run.text for run in block.runs)


@FAST
@given(html=ANYTHING)
def test_no_input_makes_blocks_from_html_raise_and_every_block_has_text(html: str) -> None:
    assert_all_have_text(blocks_from_html(html))


@FAST
@given(
    tag=st.sampled_from(["b", "div", "ul", "li", "blockquote", "table", "a", "details"]),
    depth=st.integers(0, 1500),
)
def test_nesting_of_any_depth_does_not_raise(tag: str, depth: int) -> None:
    html = f"<{tag}>" * depth + "x" + f"</{tag}>" * depth
    assert_all_have_text(blocks_from_html(html))


@FAST
@given(text=st.text(alphabet=st.characters(exclude_characters="<"), max_size=100))
def test_text_inside_script_tags_never_shows_up(text: str) -> None:
    blocks = blocks_from_html(f"<p>kept</p><script>{text}</script>")
    assert [block.text for block in blocks] == ["kept"]
