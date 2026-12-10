"""Tests for `telegram`: rendering blocks as Telegram's HTML style, and the client."""

import inspect
import json
import time
import traceback
from collections.abc import Callable

import httpx
import pytest

from taaada.split import Block, Run, Style
from taaada.telegram import TelegramClient, TelegramError, formatted_stretches, render

TOKEN = "123456:TEST-not-a-real-token"  # obviously fake; no test reaches the network
Handler = Callable[[httpx.Request], httpx.Response]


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


def test_render_gives_adjacent_runs_with_the_same_styles_one_tag_and_plain_text_none() -> None:
    blocks = [paragraph(styled("a", Style.BOLD), styled("b", Style.BOLD), Run("c"))]
    assert render(blocks) == "<b>ab</b>c"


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


# Sending: the request


def sent_message(message_id: int = 7) -> httpx.Response:
    return httpx.Response(200, json={"ok": True, "result": {"message_id": message_id}})


def error_answer(status: int, code: int, description: str) -> httpx.Response:
    return httpx.Response(
        status, json={"ok": False, "error_code": code, "description": description}
    )


def make_client(handler: Handler, sleeps: list[float] | None = None) -> TelegramClient:
    """A client on a mock transport. It never sleeps: its waits go to `sleeps`, if given."""
    waits = sleeps if sleeps is not None else []
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return TelegramClient(http, TOKEN, sleep=waits.append)


def record(answer: httpx.Response) -> tuple[TelegramClient, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return answer

    return make_client(handler), requests


def body_of(request: httpx.Request) -> dict[str, object]:
    body: dict[str, object] = json.loads(request.content)
    return body


def test_send_message_posts_to_the_send_message_method_of_the_bot() -> None:
    client, requests = record(sent_message())
    client.send_message(-1001, "hi")
    [request] = requests
    assert request.method == "POST"
    assert str(request.url) == f"https://api.telegram.org/bot{TOKEN}/sendMessage"


def test_send_message_sends_a_json_body_with_exactly_the_documented_fields() -> None:
    client, requests = record(sent_message())
    client.send_message(-1001, "<b>hi</b>")
    [request] = requests
    assert request.headers["content-type"] == "application/json"
    assert body_of(request) == {
        "chat_id": -1001,
        "text": "<b>hi</b>",
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
    }


def test_send_message_sends_a_channel_name_as_a_string() -> None:
    client, requests = record(sent_message())
    client.send_message("@my_channel", "hi")
    assert body_of(requests[0])["chat_id"] == "@my_channel"


def test_send_message_leaves_the_preview_enabled_when_asked_for_one() -> None:
    client, requests = record(sent_message())
    client.send_message(1, "hi", link_preview=True)
    assert "link_preview_options" not in body_of(requests[0])


def test_send_message_asks_for_no_sound_only_when_silent() -> None:
    client, requests = record(sent_message())
    client.send_message(1, "hi", silent=True)
    client.send_message(1, "hi", silent=False)
    assert body_of(requests[0])["disable_notification"] is True
    assert "disable_notification" not in body_of(requests[1])


def test_send_message_gives_every_request_a_timeout_of_30_seconds() -> None:
    client, requests = record(sent_message())
    client.send_message(1, "hi")
    timeout = requests[0].extensions["timeout"]
    assert timeout == {"connect": 30.0, "read": 30.0, "write": 30.0, "pool": 30.0}


def test_send_message_returns_the_id_of_the_sent_message() -> None:
    client, _ = record(sent_message(4711))
    assert client.send_message(1, "hi") == 4711


def test_send_message_sends_the_text_it_is_given_unchanged() -> None:
    client, requests = record(sent_message())
    text = 'line\n\n<i>é😀</i> &amp; "quoted"'
    client.send_message(1, text)
    assert body_of(requests[0])["text"] == text


# Sending: answers that are not a success (rule 8)


def test_an_answer_with_ok_false_raises_with_the_code_and_the_description() -> None:
    client, requests = record(error_answer(400, 400, "Bad Request: chat not found"))
    with pytest.raises(TelegramError) as caught:
        client.send_message("@nowhere", "hi")
    assert caught.value.error_code == 400
    assert caught.value.description == "Bad Request: chat not found"
    assert "400" in str(caught.value)
    assert "Bad Request: chat not found" in str(caught.value)
    assert len(requests) == 1


def test_an_error_answer_without_a_code_takes_the_http_status() -> None:
    client, _ = record(httpx.Response(403, json={"ok": False, "description": "Forbidden"}))
    with pytest.raises(TelegramError) as caught:
        client.send_message(1, "hi")
    assert caught.value.error_code == 403
    assert caught.value.description == "Forbidden"


def test_an_answer_that_is_not_json_raises_without_the_raw_response() -> None:
    client, _ = record(httpx.Response(200, text="<html>secret raw body</html>"))
    with pytest.raises(TelegramError) as caught:
        client.send_message(1, "hi")
    assert "secret raw body" not in str(caught.value)
    assert "unexpected answer" in str(caught.value)


@pytest.mark.parametrize(
    "payload",
    [
        [1, 2],
        {"ok": True},
        {"ok": True, "result": "text"},
        {"ok": True, "result": {"message_id": "7"}},
        {"ok": True, "result": {"message_id": True}},
        {"ok": "yes", "result": {"message_id": 7}},
        {},
    ],
)
def test_an_answer_of_an_unexpected_shape_raises_telegram_error(payload: object) -> None:
    client, _ = record(httpx.Response(200, json=payload))
    with pytest.raises(TelegramError, match="unexpected answer"):
        client.send_message(1, "hi")


def test_an_error_answer_with_odd_fields_still_raises_telegram_error() -> None:
    odd = {"ok": False, "error_code": "x", "description": 5}
    client, _ = record(httpx.Response(400, json=odd))
    with pytest.raises(TelegramError) as caught:
        client.send_message(1, "hi")
    assert caught.value.error_code == 400
    assert caught.value.description is None


# Sending: the token stays out of everything (rule 9)


def everything_printed(error: BaseException, client: TelegramClient) -> str:
    return "\n".join(
        [
            str(error),
            repr(error),
            repr(client),
            str(client),
            "".join(traceback.format_exception(error)),
            repr(error.args),
            repr(error.__dict__),
        ]
    )


def raise_from(error: Callable[[httpx.Request], Exception]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error(request)

    return handler


NETWORK_FAILURES: dict[str, Callable[[httpx.Request], Exception]] = {
    "connect error": lambda r: httpx.ConnectError("no route", request=r),
    "connect error that names the address": lambda r: httpx.ConnectError(f"to {r.url}", request=r),
    "read timeout": lambda r: httpx.ReadTimeout(f"slow {r.url}", request=r),
    "write timeout": lambda r: httpx.WriteTimeout("slow", request=r),
    "connect timeout": lambda r: httpx.ConnectTimeout("slow", request=r),
    "protocol error": lambda r: httpx.RemoteProtocolError(f"bad {r.url}", request=r),
    "invalid url": lambda r: httpx.InvalidURL(f"bad {r.url}"),
    "plain error": lambda r: RuntimeError(f"broke at {r.url}"),
}


@pytest.mark.parametrize("name", NETWORK_FAILURES)
def test_a_failed_request_raises_telegram_error_with_no_token_and_no_chained_error(
    name: str,
) -> None:
    client = make_client(raise_from(NETWORK_FAILURES[name]))
    with pytest.raises(TelegramError) as caught:
        client.send_message(1, "hi")
    error = caught.value
    assert TOKEN not in everything_printed(error, client)
    assert "123456" not in everything_printed(error, client)
    assert error.__cause__ is None
    assert error.__context__ is None


def test_a_failed_request_says_what_kind_of_failure_it_was() -> None:
    client = make_client(raise_from(NETWORK_FAILURES["read timeout"]))
    with pytest.raises(TelegramError, match="ReadTimeout"):
        client.send_message(1, "hi")


def test_an_error_answer_keeps_the_token_out_even_if_telegram_echoes_it() -> None:
    answer = error_answer(400, 400, f"Bad Request: bot{TOKEN} is odd")
    client, _ = record(answer)
    with pytest.raises(TelegramError) as caught:
        client.send_message(1, "hi")
    assert TOKEN not in everything_printed(caught.value, client)
    assert "Bad Request" in str(caught.value)


def test_an_unexpected_answer_keeps_the_token_out() -> None:
    client, _ = record(httpx.Response(200, text=f"echo {TOKEN}"))
    with pytest.raises(TelegramError) as caught:
        client.send_message(1, "hi")
    assert TOKEN not in everything_printed(caught.value, client)


def test_the_repr_of_the_client_does_not_show_the_token() -> None:
    client = make_client(lambda request: sent_message())
    assert TOKEN not in repr(client)
    assert repr(client) == "TelegramClient(...)"


# Sending: trying again (rules 6 and 7)

Answer = httpx.Response | Exception


class Script:
    """Gives one prepared answer (or raises one prepared error) per request, and counts them."""

    def __init__(self, *steps: Answer) -> None:
        self.steps = list(steps)
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []
        self.client = make_client(self, self.sleeps)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert len(self.requests) <= len(self.steps), "more requests than prepared answers"
        step = self.steps[len(self.requests) - 1]
        if isinstance(step, Exception):
            raise step
        return step


def too_many(retry_after: object, status: int = 429) -> httpx.Response:
    return httpx.Response(
        status,
        json={
            "ok": False,
            "error_code": 429,
            "description": "Too Many Requests",
            "parameters": {"retry_after": retry_after},
        },
    )


def server_error(status: int = 500) -> httpx.Response:
    return error_answer(status, status, "Internal Server Error")


def test_the_client_sleeps_with_time_sleep_unless_given_another() -> None:
    assert inspect.signature(TelegramClient).parameters["sleep"].default is time.sleep


def test_after_a_429_the_client_waits_the_retry_after_and_tries_again() -> None:
    script = Script(too_many(3), sent_message(9))
    assert script.client.send_message(1, "hi") == 9
    assert script.sleeps == [3]
    assert len(script.requests) == 2


def test_the_repeated_request_is_the_same_request() -> None:
    script = Script(too_many(1), sent_message())
    script.client.send_message(-5, "hi", silent=True)
    first, second = script.requests
    assert first.url == second.url
    assert first.content == second.content
    assert first.extensions["timeout"] == second.extensions["timeout"]


def test_an_answer_with_a_retry_after_is_waited_for_whatever_its_status() -> None:
    script = Script(too_many(5, status=400), sent_message())
    script.client.send_message(1, "hi")
    assert script.sleeps == [5]


def test_the_client_tries_again_at_most_3_times_after_a_retry_after() -> None:
    script = Script(too_many(1), too_many(2), too_many(3), too_many(4))
    with pytest.raises(TelegramError) as caught:
        script.client.send_message(1, "hi")
    assert script.sleeps == [1, 2, 3]
    assert len(script.requests) == 4
    assert caught.value.error_code == 429
    assert caught.value.description == "Too Many Requests"


def test_the_client_succeeds_on_the_third_repeat_after_a_retry_after() -> None:
    script = Script(too_many(1), too_many(2), too_many(3), sent_message(5))
    assert script.client.send_message(1, "hi") == 5
    assert script.sleeps == [1, 2, 3]


def test_a_retry_after_of_60_seconds_is_waited_for() -> None:
    script = Script(too_many(60), sent_message())
    script.client.send_message(1, "hi")
    assert script.sleeps == [60]


def test_a_retry_after_above_60_seconds_fails_at_once_without_waiting() -> None:
    script = Script(too_many(61))
    with pytest.raises(TelegramError) as caught:
        script.client.send_message(1, "hi")
    assert script.sleeps == []
    assert len(script.requests) == 1
    assert caught.value.error_code == 429


def test_a_retry_after_of_0_is_waited_for_and_the_request_repeated() -> None:
    script = Script(too_many(0), sent_message())
    script.client.send_message(1, "hi")
    assert script.sleeps == [0]


@pytest.mark.parametrize("retry_after", ["5", 5.5, -1, True, None, [5]])
def test_a_429_without_a_usable_retry_after_fails_at_once(retry_after: object) -> None:
    script = Script(too_many(retry_after))
    with pytest.raises(TelegramError) as caught:
        script.client.send_message(1, "hi")
    assert script.sleeps == []
    assert len(script.requests) == 1
    assert caught.value.error_code == 429


def test_a_429_without_any_parameters_fails_at_once() -> None:
    script = Script(error_answer(429, 429, "Too Many Requests"))
    with pytest.raises(TelegramError):
        script.client.send_message(1, "hi")
    assert script.sleeps == []
    assert len(script.requests) == 1


def test_a_429_that_is_not_json_fails_at_once() -> None:
    script = Script(httpx.Response(429, text="slow down"))
    with pytest.raises(TelegramError) as caught:
        script.client.send_message(1, "hi")
    assert script.sleeps == []
    assert caught.value.error_code == 429


def test_after_a_server_error_the_client_tries_again_after_2_4_and_8_seconds() -> None:
    script = Script(server_error(500), server_error(502), server_error(503), sent_message(3))
    assert script.client.send_message(1, "hi") == 3
    assert script.sleeps == [2, 4, 8]
    assert len(script.requests) == 4


def test_after_a_server_error_the_client_fails_when_the_third_repeat_fails_too() -> None:
    script = Script(server_error(500), server_error(500), server_error(500), server_error(504))
    with pytest.raises(TelegramError) as caught:
        script.client.send_message(1, "hi")
    assert script.sleeps == [2, 4, 8]
    assert len(script.requests) == 4
    assert caught.value.error_code == 504
    assert caught.value.description == "Internal Server Error"


def test_every_5xx_status_is_tried_again_and_a_4xx_is_not() -> None:
    for status in (500, 501, 502, 503, 504, 599):
        script = Script(server_error(status), sent_message())
        script.client.send_message(1, "hi")
        assert script.sleeps == [2]
    script = Script(error_answer(499, 499, "odd"))
    with pytest.raises(TelegramError):
        script.client.send_message(1, "hi")
    assert script.sleeps == []


def test_a_server_error_that_is_not_json_is_tried_again_and_then_reports_its_status() -> None:
    script = Script(*[httpx.Response(502, text="<html>bad gateway</html>")] * 4)
    with pytest.raises(TelegramError) as caught:
        script.client.send_message(1, "hi")
    assert script.sleeps == [2, 4, 8]
    assert caught.value.error_code == 502
    assert "bad gateway" not in str(caught.value)


def test_a_server_error_with_a_retry_after_waits_the_retry_after_not_the_backoff() -> None:
    script = Script(too_many(7, status=503), sent_message())
    script.client.send_message(1, "hi")
    assert script.sleeps == [7]


@pytest.mark.parametrize(
    "failure", [NETWORK_FAILURES["connect error"], NETWORK_FAILURES["connect timeout"]]
)
def test_after_a_connect_failure_the_client_tries_again_after_2_4_and_8_seconds(
    failure: Callable[[httpx.Request], Exception],
) -> None:
    request = httpx.Request("POST", "https://example.invalid/")
    script = Script(failure(request), failure(request), failure(request), sent_message(2))
    assert script.client.send_message(1, "hi") == 2
    assert script.sleeps == [2, 4, 8]


def test_the_client_fails_when_it_cannot_connect_after_the_third_repeat() -> None:
    request = httpx.Request("POST", "https://example.invalid/")
    script = Script(*[httpx.ConnectError("no route", request=request)] * 4)
    with pytest.raises(TelegramError, match="could not reach Telegram: ConnectError"):
        script.client.send_message(1, "hi")
    assert script.sleeps == [2, 4, 8]
    assert len(script.requests) == 4


@pytest.mark.parametrize(
    "name",
    ["read timeout", "write timeout", "protocol error", "plain error", "invalid url"],
)
def test_a_failure_after_the_request_may_have_been_sent_is_not_repeated(name: str) -> None:
    request = httpx.Request("POST", "https://example.invalid/")
    script = Script(NETWORK_FAILURES[name](request), sent_message())
    with pytest.raises(TelegramError):
        script.client.send_message(1, "hi")
    assert script.sleeps == []
    assert len(script.requests) == 1


def test_the_retry_after_and_the_backoff_have_a_budget_each() -> None:
    steps = [too_many(1), too_many(2), too_many(3)]
    steps += [server_error(), server_error(), server_error(), sent_message(8)]
    script = Script(*steps)
    assert script.client.send_message(1, "hi") == 8
    assert script.sleeps == [1, 2, 3, 2, 4, 8]


def test_a_timeout_after_a_server_error_is_not_repeated() -> None:
    request = httpx.Request("POST", "https://example.invalid/")
    script = Script(server_error(), httpx.ReadTimeout("slow", request=request), sent_message())
    with pytest.raises(TelegramError, match="ReadTimeout"):
        script.client.send_message(1, "hi")
    assert script.sleeps == [2]
    assert len(script.requests) == 2


def test_an_error_after_retries_holds_no_token_and_no_chained_error() -> None:
    request = httpx.Request("POST", "https://example.invalid/")
    script = Script(*[httpx.ConnectError(f"to {request.url}", request=request)] * 4)
    with pytest.raises(TelegramError) as caught:
        script.client.send_message(1, "hi")
    assert TOKEN not in everything_printed(caught.value, script.client)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


# Neighbouring runs of one formatting are one tag, and the tags are counted


def test_render_writes_neighbouring_runs_with_the_same_styles_as_one_tag() -> None:
    bold = [styled(word, Style.BOLD) for word in ("Pro", "ject ", "one")]
    assert render([paragraph(*bold)]) == "<b>Project one</b>"


def test_render_writes_neighbouring_runs_with_the_same_link_as_one_link() -> None:
    link = "https://a.example/"
    runs = [styled("a", link=link), styled("b", link=link)]
    assert render([paragraph(*runs)]) == f'<a href="{link}">ab</a>'


def test_render_keeps_runs_with_another_link_apart() -> None:
    runs = [styled("a", link="https://a.example/"), styled("b", link="https://b.example/")]
    assert render([paragraph(*runs)]) == (
        '<a href="https://a.example/">a</a><a href="https://b.example/">b</a>'
    )


def test_render_keeps_runs_with_other_styles_apart() -> None:
    runs = [styled("a", Style.BOLD), styled("b", Style.BOLD, Style.ITALIC)]
    assert render([paragraph(*runs)]) == "<b>a</b><b><i>b</i></b>"


def test_render_writes_neighbouring_code_runs_as_one_code_tag() -> None:
    runs = [styled("a", Style.CODE), styled("b", Style.CODE, Style.BOLD, link="https://x.y/")]
    assert render([paragraph(*runs)]) == "<code>ab</code>"


def test_render_writes_runs_whose_link_is_not_written_as_one_tag() -> None:
    runs = [styled("a", Style.BOLD), styled("b", Style.BOLD, link="javascript:alert(1)")]
    assert render([paragraph(*runs)]) == "<b>ab</b>"


def test_render_joins_runs_across_an_empty_run() -> None:
    runs = [styled("a", Style.BOLD), Run(""), styled("b", Style.BOLD)]
    assert render([paragraph(*runs)]) == "<b>ab</b>"


def test_render_does_not_join_formatted_runs_across_plain_text() -> None:
    runs = [styled("a", Style.BOLD), Run(" "), styled("b", Style.BOLD)]
    assert render([paragraph(*runs)]) == "<b>a</b> <b>b</b>"


def test_formatted_stretches_of_plain_text_is_zero() -> None:
    assert formatted_stretches([paragraph(Run("plain"))]) == 0


def test_formatted_stretches_counts_each_style_of_a_run() -> None:
    assert formatted_stretches([paragraph(styled("a", Style.BOLD, Style.ITALIC))]) == 2


def test_formatted_stretches_counts_a_bold_link_as_two() -> None:
    assert formatted_stretches([paragraph(styled("a", Style.BOLD, link="https://a.x/"))]) == 2


def test_formatted_stretches_counts_a_link_that_is_not_written_as_none() -> None:
    assert formatted_stretches([paragraph(styled("a", link="javascript:1"))]) == 0


def test_formatted_stretches_counts_code_as_one_whatever_else_the_run_has() -> None:
    run = styled("a", Style.CODE, Style.BOLD, link="https://a.x/")
    assert formatted_stretches([paragraph(run)]) == 1


def test_formatted_stretches_counts_a_heading_of_three_runs_as_one() -> None:
    runs = [styled(word, Style.BOLD) for word in ("a", "b", "c")]
    assert formatted_stretches([paragraph(*runs)]) == 1


def test_formatted_stretches_counts_a_quote_as_one_and_its_formatting_too() -> None:
    quote = Block("quote", (styled("a", Style.BOLD), Run(" b")))
    assert formatted_stretches([quote]) == 2


def test_formatted_stretches_counts_a_code_block_as_one_with_or_without_a_language() -> None:
    plain = Block("preformatted", (styled("x", Style.BOLD),))
    named = Block("preformatted", (Run("x"),), "python")
    assert formatted_stretches([plain]) == 1
    assert formatted_stretches([named]) == 1


def test_formatted_stretches_adds_up_over_blocks_and_skips_blocks_render_skips() -> None:
    blocks = [paragraph(styled("a", Style.BOLD)), paragraph(styled("  ", Style.BOLD))]
    blocks.append(Block("quote", (styled("b", Style.ITALIC),)))
    assert formatted_stretches(blocks) == 1 + 0 + 2


def test_formatted_stretches_does_not_count_formatting_in_white_space_trimmed_off() -> None:
    assert formatted_stretches([paragraph(styled(" ", Style.BOLD), Run("a"))]) == 0


# Fetching updates (relay-8)


def updates_answer(updates: object) -> httpx.Response:
    return httpx.Response(200, json={"ok": True, "result": updates})


def test_get_updates_posts_the_documented_body_and_returns_the_updates() -> None:
    client, requests = record(updates_answer([{"update_id": 5}, {"update_id": 6}]))
    result = client.get_updates(5, 50, ["channel_post"])
    assert result == [{"update_id": 5}, {"update_id": 6}]
    [request] = requests
    assert str(request.url) == f"https://api.telegram.org/bot{TOKEN}/getUpdates"
    assert body_of(request) == {"offset": 5, "timeout": 50, "allowed_updates": ["channel_post"]}


def test_get_updates_waits_longer_for_the_answer_than_telegram_holds_the_poll() -> None:
    client, requests = record(updates_answer([]))
    client.get_updates(0, 50, ["channel_post"])
    read = requests[0].extensions["timeout"]["read"]
    assert read > 50


def test_get_updates_fails_with_telegrams_error_and_no_token() -> None:
    client, _ = record(error_answer(409, 409, "Conflict: a webhook is active"))
    with pytest.raises(TelegramError, match="409") as caught:
        client.get_updates(0, 50, ["channel_post"])
    assert TOKEN not in str(caught.value)


@pytest.mark.parametrize("result", [None, "x", {"a": 1}, [1], [{"update_id": 1}, "x"]])
def test_get_updates_rejects_an_answer_that_is_not_a_list_of_objects(result: object) -> None:
    client, _ = record(updates_answer(result))
    with pytest.raises(TelegramError, match="unexpected answer"):
        client.get_updates(0, 50, ["channel_post"])


# Fetching and sending: what counts as an error answer, and how the error is worded


def _fetch(client: TelegramClient) -> object:
    return client.get_updates(0, 0, ["channel_post"])


def _send(client: TelegramClient) -> object:
    return client.send_message(1, "hi")


@pytest.mark.parametrize("call", [_fetch, _send])
@pytest.mark.parametrize("status", [400, 401, 403])
def test_an_http_error_status_raises_even_when_the_body_says_ok(
    call: Callable[[TelegramClient], object], status: int
) -> None:
    body = {"ok": True, "result": [] if call is _fetch else {"message_id": 7}}
    client, _ = record(httpx.Response(status, json=body))
    with pytest.raises(TelegramError) as caught:
        call(client)
    assert str(caught.value) == f"Telegram answered {status}"
    assert caught.value.error_code == status


@pytest.mark.parametrize("call", [_fetch, _send])
def test_ok_false_raises_the_error_of_the_body_not_an_unexpected_answer(
    call: Callable[[TelegramClient], object],
) -> None:
    client, _ = record(error_answer(200, 409, "Conflict"))
    with pytest.raises(TelegramError) as caught:
        call(client)
    assert str(caught.value) == "Telegram answered 409: Conflict"
    assert caught.value.error_code == 409
    assert caught.value.description == "Conflict"


@pytest.mark.parametrize("call", [_fetch, _send])
def test_an_error_code_in_the_body_wins_over_the_http_status_unless_it_is_a_bool(
    call: Callable[[TelegramClient], object],
) -> None:
    client, _ = record(error_answer(400, 409, "x"))
    with pytest.raises(TelegramError) as caught:
        call(client)
    assert caught.value.error_code == 409
    odd = {"ok": False, "error_code": True, "description": "x"}
    client, _ = record(httpx.Response(403, json=odd))
    with pytest.raises(TelegramError) as caught:
        call(client)
    assert caught.value.error_code == 403
    assert str(caught.value) == "Telegram answered 403: x"


def test_the_token_in_a_description_becomes_the_word_token_in_brackets() -> None:
    client, _ = record(error_answer(400, 400, f"bad {TOKEN} here"))
    with pytest.raises(TelegramError) as caught:
        _send(client)
    assert caught.value.description == "bad [token] here"
    assert str(caught.value) == "Telegram answered 400: bad [token] here"


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"result": []}),
        httpx.Response(200, json={"ok": "yes", "result": []}),
    ],
)
def test_get_updates_without_ok_true_is_an_unexpected_answer(answer: httpx.Response) -> None:
    client, _ = record(answer)
    with pytest.raises(TelegramError) as caught:
        _fetch(client)
    assert str(caught.value) == "unexpected answer from Telegram (HTTP 200)"


def test_an_answer_without_a_body_object_but_an_error_status_says_the_status() -> None:
    client, _ = record(httpx.Response(502, text="bad gateway"))
    with pytest.raises(TelegramError) as caught:
        _fetch(client)
    assert str(caught.value) == "Telegram answered 502"
