"""A small client for the Telegram Bot API, and the blocks of `split` as Telegram's HTML style."""

import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import httpx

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


def _written_link(run: Run) -> str | None:
    """The address of the run if a link is written for it."""
    if run.link is not None and run.link.lower().startswith(LINK_SCHEMES):
        return run.link
    return None


def _as_written(run: Run) -> Run:
    """The run with only the formatting `render` writes: code loses its other styles and its
    link, and an address that gets no link is gone."""
    if Style.CODE in run.styles:
        return Run(run.text, frozenset({Style.CODE}))
    return Run(run.text, run.styles, _written_link(run))


def _merged(runs: Sequence[Run]) -> list[Run]:
    """The runs as written, neighbours with the same styles and link made one; empty runs go."""
    merged: list[Run] = []
    for run in map(_as_written, runs):
        if not run.text:
            continue
        if merged and merged[-1].styles == run.styles and merged[-1].link == run.link:
            merged[-1] = Run(merged[-1].text + run.text, run.styles, run.link)
        else:
            merged.append(run)
    return merged


def _render_run(run: Run) -> str:
    """A merged run: `_merged` has already removed what is not written."""
    text = escape(run.text)
    if Style.CODE in run.styles:
        return f"<code>{text}</code>"
    for style, tag in reversed(STYLE_TAGS):
        if style in run.styles:
            text = f"<{tag}>{text}</{tag}>"
    if run.link is not None:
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


def _written_runs(block: Block) -> list[Run]:
    """The runs of a paragraph or quote as `render` writes them, one per tag group."""
    return _merged(_trimmed(block.runs))


def _render_block(block: Block) -> str:
    if block.kind == "preformatted":
        text = escape(block.text)
        if block.language:
            language = escape_attribute(block.language)
            return f'<pre><code class="language-{language}">{text}</code></pre>'
        return f"<pre>{text}</pre>"
    inner = "".join(_render_run(run) for run in _written_runs(block))
    return f"<blockquote>{inner}</blockquote>" if block.kind == "quote" else inner


def _stretches_of_run(run: Run) -> int:
    """The tags written for a merged run: code is one; otherwise one per style and one for the
    link."""
    if Style.CODE in run.styles:
        return 1
    return len(run.styles) + (run.link is not None)


def _stretches_of_block(block: Block) -> int:
    if block.kind == "preformatted":
        return 1
    inner = sum(_stretches_of_run(run) for run in _written_runs(block))
    return inner + (block.kind == "quote")


def formatted_stretches(blocks: Sequence[Block]) -> int:
    """The number of tags `render` writes for the blocks, which is the number of formatted
    stretches Telegram counts against its limit of 100 per message.

    Nested tags each count (a bold link is 2). `<pre>`, with or without a language, is 1: the
    Bot API's `pre` entity carries the language, so `<pre><code class=...>` is one entity.
    """
    return sum(_stretches_of_block(block) for block in blocks if block.text.strip())


def render(blocks: Sequence[Block]) -> str:
    """The blocks as Telegram's HTML style, a blank line between two blocks.

    A run that is code loses its other styles and its link; preformatted text loses all
    formatting; a link is written only for `http`, `https` and `tg` addresses. A block without
    text is skipped, and a paragraph or quote loses the white space at its start and end, so the
    result never starts or ends with white space.
    """
    return "\n\n".join(_render_block(block) for block in blocks if block.text.strip())


API = "https://api.telegram.org"
TIMEOUT = 30.0
"""Seconds every request may take, for each of connecting, writing, reading and the pool."""

LONG_POLL_SLACK = 10.0
"""Seconds a long poll's HTTP request may take beyond the seconds Telegram holds it."""

BACKOFF = (2.0, 4.0, 8.0)
"""Seconds to wait before each repeat after a connect failure or a server error."""
RETRY_AFTER_REPEATS = 3
"""How often a request is repeated after Telegram said how long to wait."""
LONGEST_WAIT = 60
"""Seconds; a `retry_after` above this fails at once."""


class TelegramError(Exception):
    """What Telegram answered, or why it could not be asked. It holds no token and no raw
    response, and the address of a request is never part of it."""

    def __init__(
        self,
        message: str,
        *,
        error_code: int | None = None,
        description: str | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.description = description


class FileTooLargeError(TelegramError):
    """Telegram will not hand out the file because it is too big: over the 20 MB a bot may
    load, or a body that went over `MAX_FILE_BYTES`. The caller counts it as too large for
    every network, and repeating it changes nothing."""


class FileRefusedError(TelegramError):
    """Telegram refuses the file for good for another reason (a 4xx other than 429, for
    example an unknown or expired `file_id`). Repeating it changes nothing. Any other
    `TelegramError` from loading a file is "not yet possible": a network error, a timeout, a
    5xx, a 429 after the repeats, or an answer that cannot be used."""


MAX_FILE_BYTES = 20 * 1024 * 1024
"""Bytes of a file that are read. Telegram documents 20 MB as the most a bot may load; this
is 20 MiB, so a body is never cut short, and a body above it is cut off while it is read, so
the memory held stays near the limit (a body may overshoot it by one network chunk)."""

_FILE_PATH = re.compile(r"[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*")
"""A file path as Telegram makes them (`photos/file_1.jpg`): segments of letters, digits and
`_ . -` between single slashes. Anything else could change the address that holds the token."""


def _safe_file_path(path: str) -> bool:
    """True when `path` stays under `/file/bot<token>/` once it is added to the address: no
    absolute address, no leading or double slash, no `.` or `..` segment, no backslash, query,
    fragment, percent sign, white space, control or other character outside the list."""
    return _FILE_PATH.fullmatch(path) is not None and not any(
        segment in (".", "..") for segment in path.split("/")
    )


@dataclass(frozen=True)
class _Reply:
    """An answer of Telegram: the HTTP status and the JSON object in its body, if any. For a
    download, `content` is the body of a 200."""

    status: int
    data: dict[str, object] | None
    content: bytes = b""

    @property
    def retry_after(self) -> int | None:
        """The seconds Telegram asks to wait (`parameters.retry_after`), if it says so."""
        parameters = (self.data or {}).get("parameters")
        value = parameters.get("retry_after") if isinstance(parameters, dict) else None
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
        return None


@dataclass(frozen=True)
class _NoAnswer:
    """A request that got no answer; `reason` is the kind of failure, never its message."""

    reason: str
    repeatable: bool = False
    """True when the request surely never reached Telegram (it could not connect)."""


def _read(response: httpx.Response) -> _Reply:
    try:
        data = response.json()
    except ValueError:
        data = None
    return _Reply(response.status_code, data if isinstance(data, dict) else None)


class _Encoded(Exception):
    """A file body that says it is compressed; only its name is ever shown."""


def _read_file(response: httpx.Response) -> _Reply:
    """The status of a download and, for a 200, its body, read in chunks and given up as soon as
    it goes over `MAX_FILE_BYTES` (the content is then longer than the limit, by less than one
    chunk). The body of any other status is not read."""
    if response.status_code != 200:
        return _Reply(response.status_code, None)
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise _Encoded
    content = bytearray()
    for chunk in response.iter_bytes():
        content += chunk
        if len(content) > MAX_FILE_BYTES:
            break
    return _Reply(200, None, bytes(content))


class TelegramClient:
    """Sends messages and loads files through the Bot API, with an `httpx.Client` and the bot's
    token."""

    def __init__(
        self,
        http: httpx.Client,
        token: str,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = http
        self._token = token
        self._sleep = sleep

    def __repr__(self) -> str:
        return "TelegramClient(...)"

    def _post(
        self, method: str, body: dict[str, object], timeout: float = TIMEOUT
    ) -> _Reply | _NoAnswer:
        """One request. No `httpx` error gets out: its message and its request carry the
        address, which holds the token. The failure is told by its type only, and what is
        raised is raised outside the `except`, so nothing is chained."""
        url = f"{API}/bot{self._token}/{method}"
        reason: str
        repeatable = False
        try:
            response = self._http.post(url, json=body, timeout=timeout, follow_redirects=False)
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            reason = type(error).__name__
            repeatable = True
        except Exception as error:
            reason = type(error).__name__
        else:
            return _read(response)
        return _NoAnswer(reason, repeatable)

    def _get_file(self, path: str) -> _Reply | _NoAnswer:
        """One download, with the same care as `_post`: no redirect is followed and no `httpx`
        error gets out."""
        url = f"{API}/file/bot{self._token}/{path}"
        try:
            with self._http.stream(
                "GET",
                url,
                headers={"Accept-Encoding": "identity"},
                timeout=TIMEOUT,
                follow_redirects=False,
            ) as response:
                reply = _read_file(response)
        except Exception as error:
            reason = type(error).__name__
            repeatable = isinstance(error, httpx.ConnectError | httpx.ConnectTimeout)
        else:
            return reply
        return _NoAnswer(reason, repeatable)

    def _error(self, reply: _Reply) -> TelegramError:
        data = reply.data or {}
        code = data.get("error_code")
        description = data.get("description")
        error_code = code if isinstance(code, int) and not isinstance(code, bool) else reply.status
        text = description.replace(self._token, "[token]") if isinstance(description, str) else None
        said = f"Telegram answered {error_code}"
        return TelegramError(
            said if text is None else f"{said}: {text}", error_code=error_code, description=text
        )

    def _post_with_repeats(
        self, method: str, body: dict[str, object], timeout: float = TIMEOUT
    ) -> _Reply:
        return self._with_repeats(lambda: self._post(method, body, timeout))

    def _with_repeats(self, send: Callable[[], _Reply | _NoAnswer]) -> _Reply:
        """The answer to a request, repeated where that is safe: after the `retry_after`
        Telegram names (at most 3 times, none above 60 s), and after 2, 4 and 8 s when it could
        not connect or answered 5xx. A timeout after the request was sent is not repeated."""
        waited = 0
        backed_off = 0
        while True:
            reply = send()
            if isinstance(reply, _NoAnswer):
                if not reply.repeatable or backed_off == len(BACKOFF):
                    raise TelegramError(f"could not reach Telegram: {reply.reason}")
                self._sleep(BACKOFF[backed_off])
                backed_off += 1
                continue
            retry_after = reply.retry_after
            if retry_after is not None:
                if retry_after > LONGEST_WAIT or waited == RETRY_AFTER_REPEATS:
                    raise self._error(reply)
                self._sleep(retry_after)
                waited += 1
            elif reply.status >= 500 and backed_off < len(BACKOFF):
                self._sleep(BACKOFF[backed_off])
                backed_off += 1
            else:
                return reply

    def send_message(
        self,
        chat: int | str,
        html: str,
        *,
        silent: bool = False,
        link_preview: bool = False,
    ) -> int:
        """Send `html` (Telegram's HTML style) to `chat`, a number or `@name`; the message's id.

        Raises `TelegramError`, which holds no token.
        """
        body: dict[str, object] = {"chat_id": chat, "text": html, "parse_mode": "HTML"}
        if not link_preview:
            body["link_preview_options"] = {"is_disabled": True}
        if silent:
            body["disable_notification"] = True
        reply = self._post_with_repeats("sendMessage", body)
        data = reply.data
        if reply.status >= 400 or (data is not None and data.get("ok") is False):
            raise self._error(reply)
        result = data.get("result") if data is not None and data.get("ok") is True else None
        message_id = result.get("message_id") if isinstance(result, dict) else None
        if isinstance(message_id, int) and not isinstance(message_id, bool):
            return message_id
        raise TelegramError(f"unexpected answer from Telegram (HTTP {reply.status})")

    def get_updates(
        self, offset: int, timeout: int, allowed_updates: Sequence[str]
    ) -> list[dict[str, object]]:
        """The updates from `offset` on, waiting up to `timeout` seconds for one (long polling).

        `allowed_updates` is sent with every call, because Telegram keeps the last setting. The
        request may take `LONG_POLL_SLACK` seconds longer than Telegram holds it. Raises
        `TelegramError`, which holds no token."""
        body: dict[str, object] = {
            "offset": offset,
            "timeout": timeout,
            "allowed_updates": list(allowed_updates),
        }
        reply = self._post_with_repeats("getUpdates", body, timeout + LONG_POLL_SLACK)
        data = reply.data
        if reply.status >= 400 or (data is not None and data.get("ok") is False):
            raise self._error(reply)
        result = data.get("result") if data is not None and data.get("ok") is True else None
        if isinstance(result, list) and all(isinstance(item, dict) for item in result):
            return result
        raise TelegramError(f"unexpected answer from Telegram (HTTP {reply.status})")

    def _file_error(self, reply: _Reply) -> TelegramError:
        """The error for a request for a file that failed: a 4xx other than 429 is a refusal
        for good, told from "too big" by its text; anything else may pass."""
        error = self._error(reply)
        code = error.error_code
        if code is None or not 400 <= code < 500 or code == 429:
            return error
        # Reported for the Bot API, not tried: 400 "Bad Request: file is too big".
        text = error.description
        too_big = text is not None and ("too big" in text.lower() or "too large" in text.lower())
        kind = FileTooLargeError if too_big else FileRefusedError
        return kind(str(error), error_code=code, description=error.description)

    def load_file(self, file_id: str) -> bytes:
        """The bytes of the file `file_id` names: `getFile`, then the file itself, held in memory.

        Raises `FileTooLargeError` when Telegram will not hand the file out because it is too big
        or the body is over `MAX_FILE_BYTES`, `FileRefusedError` when it refuses it for good
        for another reason (a 4xx other than 429), and `TelegramError` itself when it is not
        possible yet (no answer, 5xx, 429 after the repeats, an answer that cannot be used, a
        redirect, a `file_path` that is not safe). No error holds the token or an address.
        """
        reply = self._post_with_repeats("getFile", {"file_id": file_id})
        data = reply.data
        if reply.status >= 400 or (data is not None and data.get("ok") is False):
            raise self._file_error(reply)
        ok = reply.status == 200 and data is not None and data.get("ok") is True
        result = data.get("result") if ok and data is not None else None
        path = result.get("file_path") if isinstance(result, dict) else None
        if not isinstance(path, str) or not _safe_file_path(path):
            raise TelegramError(f"unexpected answer from Telegram (HTTP {reply.status})")
        download = self._with_repeats(lambda: self._get_file(path))
        if download.status >= 400:
            raise self._file_error(download)
        if len(download.content) > MAX_FILE_BYTES:
            raise FileTooLargeError(f"the file is larger than {MAX_FILE_BYTES // 1024 // 1024} MiB")
        if download.status != 200:
            raise TelegramError(f"unexpected answer from Telegram (HTTP {download.status})")
        return download.content
