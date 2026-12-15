"""Property tests for `render`: the three properties of SPEC-telegram.md, for any blocks."""

import html
import re
from html.parser import HTMLParser

import httpx
from hypothesis import given, settings
from hypothesis import strategies as st

from taaada.split import Block, Run, Style
from taaada.telegram import TelegramClient, TelegramError, formatted_stretches, render

FAST = settings(max_examples=200, deadline=None, derandomize=True, database=None)

TOKENS = ["a", "word", "é", "😀", " ", "  ", "\n", "\t", "<", ">", "&", '"', "&lt;", "<b>", "</b>"]
ADDRESSES = [
    None,
    "https://a.example/",
    'http://a.example/?q="x"&r=<1>',
    "tg://resolve?domain=x",
    "javascript:alert(1)",
    "ftp://a.example/",
    "",
]
TEXTS = st.lists(st.sampled_from(TOKENS), max_size=6).map("".join)
RUNS = st.builds(
    Run,
    TEXTS,
    st.frozensets(st.sampled_from(list(Style)), max_size=5),
    st.sampled_from(ADDRESSES),
)
RUN_LISTS = st.lists(RUNS, max_size=4).map(tuple)
BLOCKS = st.lists(
    st.one_of(
        st.builds(Block, st.sampled_from(["paragraph", "quote"]), RUN_LISTS),
        st.builds(
            Block, st.just("preformatted"), RUN_LISTS, st.sampled_from([None, "", "python", 'a"<&'])
        ),
    ),
    max_size=5,
)

TAG = re.compile(
    r"<(?:(?P<close>/)?(?P<name>b|i|u|s|code|pre|blockquote|a)"
    r'(?P<attr> href="[^"<>]*"| class="language-[^"<>]*")?)>'
)


def tokens(rendered: str) -> list[tuple[str, str]]:
    """Cut the rendered text into ("tag", name), ("close", name) and ("text", text) tokens.

    Raises if a `<` or a `>` is outside an allowed tag.
    """
    result: list[tuple[str, str]] = []
    position = 0
    for match in TAG.finditer(rendered):
        text = rendered[position : match.start()]
        assert "<" not in text
        assert ">" not in text
        if text:
            result.append(("text", text))
        kind = "close" if match["close"] else "open"
        assert kind == "open" or match["attr"] is None
        result.append((kind, match["name"]))
        position = match.end()
    rest = rendered[position:]
    assert "<" not in rest
    assert ">" not in rest
    if rest:
        result.append(("text", rest))
    return result


def expected_text(blocks: list[Block]) -> str:
    """The text the reader sees: blocks with a blank line between, paragraphs and quotes trimmed."""
    shown = [b.text if b.kind == "preformatted" else b.text.strip() for b in blocks]
    return "\n\n".join(text for text in shown if text.strip())


@FAST
@given(blocks=BLOCKS)
def test_every_less_than_belongs_to_an_allowed_tag(blocks: list[Block]) -> None:
    tokens(render(blocks))


@FAST
@given(blocks=BLOCKS)
def test_tags_are_balanced_and_correctly_nested(blocks: list[Block]) -> None:
    stack: list[str] = []
    for kind, name in tokens(render(blocks)):
        if kind == "open":
            stack.append(name)
        elif kind == "close":
            assert stack
            assert stack.pop() == name
    assert stack == []


@FAST
@given(blocks=BLOCKS)
def test_code_and_pre_contain_no_other_tag_and_quotes_are_not_nested(blocks: list[Block]) -> None:
    stack: list[str] = []
    for kind, name in tokens(render(blocks)):
        if kind == "open":
            assert "code" not in stack
            assert "pre" not in stack or (name == "code" and stack[-1] == "pre")
            assert not (name == "blockquote" and "blockquote" in stack)
            stack.append(name)
        elif kind == "close":
            stack.pop()


@FAST
@given(blocks=BLOCKS)
def test_unescaping_the_text_gives_back_the_blocks_text(blocks: list[Block]) -> None:
    text = "".join(html.unescape(t) for kind, t in tokens(render(blocks)) if kind == "text")
    assert text == expected_text(blocks)


@FAST
@given(blocks=BLOCKS)
def test_the_rendered_text_never_starts_or_ends_with_white_space(blocks: list[Block]) -> None:
    rendered = render(blocks)
    assert rendered == rendered.strip()


class _OpeningTags(HTMLParser):
    """Counts the opening tags; `<pre><code class=...>` is one entity for Telegram, so it is one."""

    def __init__(self) -> None:
        super().__init__()
        self.count = 0
        self._stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not (tag == "code" and self._stack and self._stack[-1] == "pre"):
            self.count += 1
        self._stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        self._stack.pop()


@FAST
@given(blocks=BLOCKS)
def test_formatted_stretches_is_the_number_of_opening_tags_in_the_rendered_text(
    blocks: list[Block],
) -> None:
    parser = _OpeningTags()
    parser.feed(render(blocks))
    parser.close()
    assert formatted_stretches(blocks) == parser.count


SAFE_SEGMENT = st.from_regex(r"[A-Za-z0-9_.\-]{1,12}", fullmatch=True).filter(
    lambda segment: segment not in (".", "..")
)
SAFE_PATHS = st.lists(SAFE_SEGMENT, min_size=1, max_size=4).map("/".join)
ANY_PATHS = st.lists(
    st.sampled_from(
        [
            "a",
            "b.jpg",
            ".",
            "..",
            "",
            "/",
            "\\",
            "?",
            "#",
            "%2e",
            "%",
            " ",
            "\n",
            "\x00",
            "@",
            "\xe9",
        ]
    ),
    max_size=8,
).map("".join)
FAKE_TOKEN = "123456:TEST-not-a-real-token"


def load(path: str) -> tuple[list[httpx.Request], bytes | TelegramError]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "POST":
            result = {"file_path": path}
            return httpx.Response(200, json={"ok": True, "result": result})
        return httpx.Response(200, content=b"data")

    http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    client = TelegramClient(http, FAKE_TOKEN, sleep=lambda seconds: None)
    try:
        return requests, client.load_file("id")
    except TelegramError as error:
        return requests, error


@FAST
@given(path=SAFE_PATHS)
def test_a_path_of_safe_segments_is_always_loaded_from_under_the_file_address(path: str) -> None:
    requests, outcome = load(path)
    assert outcome == b"data"
    assert str(requests[1].url) == f"https://api.telegram.org/file/bot{FAKE_TOKEN}/{path}"


@FAST
@given(path=ANY_PATHS)
def test_whatever_the_path_a_download_never_leaves_the_file_address(path: str) -> None:
    requests, outcome = load(path)
    assert len(requests) in (1, 2)
    for request in requests[1:]:
        assert request.url.host == "api.telegram.org"
        assert request.url.scheme == "https"
        assert request.url.query == b""
        assert request.url.fragment == ""
        prefix = f"/file/bot{FAKE_TOKEN}/"
        assert request.url.path.startswith(prefix)
        assert ".." not in request.url.path.split("/")
        assert request.url.path[len(prefix) :] == path
    assert (len(requests) == 2) == (outcome == b"data")
