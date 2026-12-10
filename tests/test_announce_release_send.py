"""Tests for `announce_release.send`: the parts sent to Telegram, in order. Telegram is a
`httpx.MockTransport`, the clock is a list; nothing reaches the network or a real token."""

import io
import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from taaada import cli
from taaada.announce_release import prepare, send
from taaada.announce_release.send import parse_channel, send_parts
from taaada.telegram import TelegramClient, TelegramError

TOKEN = "123456:TEST-not-a-real-token"  # obviously fake; no test reaches the network
CHANNEL_ID = -1001234567890
Handler = Callable[[httpx.Request], httpx.Response]


class Telegram:
    """A stand-in for Telegram: it records every request and answers with message ids 101,
    102, ...; the parts named in `failing` are refused (1-based, by the order of the requests)."""

    def __init__(self, failing: dict[int, tuple[int, str]] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.failing = failing or {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        number = len(self.requests)
        if number in self.failing:
            code, description = self.failing[number]
            return httpx.Response(
                code, json={"ok": False, "error_code": code, "description": description}
            )
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 100 + number}})

    @property
    def bodies(self) -> list[dict[str, object]]:
        return [json.loads(request.content) for request in self.requests]


def client_for(handler: Handler) -> TelegramClient:
    return TelegramClient(httpx.Client(transport=httpx.MockTransport(handler)), TOKEN)


class Clock:
    def __init__(self) -> None:
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)


# parse_channel


def test_a_negative_integer_id_is_a_channel() -> None:
    assert parse_channel("-1001234567890") == CHANNEL_ID
    assert parse_channel("-5") == -5


def test_a_username_is_a_channel_and_stays_text() -> None:
    assert parse_channel("@taaada_ng") == "@taaada_ng"
    assert parse_channel("@abcde") == "@abcde"
    assert parse_channel("@a" + "b" * 31) == "@a" + "b" * 31


@pytest.mark.parametrize(
    "text",
    [
        "",
        "1001234567890",
        "0",
        "-",
        "--1001",
        "-10x",
        "-1 ",
        " -1",
        "-1\n",
        "taaada_ng",
        "@",
        "@abcd",
        "@a" + "b" * 32,
        "@1abcde",
        "@abc de",
        "@abc-de",
        "@abcde\n",
        "https://t.me/taaada_ng",
        "@ünicode",
        "-١٢٣",
    ],
)
def test_anything_else_is_not_a_channel(text: str) -> None:
    with pytest.raises(Exception, match="must be a negative integer id or @name"):
        parse_channel(text)


# send_parts


def test_the_parts_go_out_in_order_the_first_with_sound_and_the_rest_silent() -> None:
    telegram = Telegram()
    reported: list[str] = []
    send_parts(
        ["one", "two", "three"], client_for(telegram), CHANNEL_ID, Clock().sleep, reported.append
    )
    assert [b["text"] for b in telegram.bodies] == ["one", "two", "three"]
    assert ["disable_notification" in b for b in telegram.bodies] == [False, True, True]
    assert [b["disable_notification"] for b in telegram.bodies[1:]] == [True, True]
    assert [b["chat_id"] for b in telegram.bodies] == [CHANNEL_ID] * 3
    assert [b["parse_mode"] for b in telegram.bodies] == ["HTML"] * 3
    assert [b["link_preview_options"] for b in telegram.bodies] == [{"is_disabled": True}] * 3
    assert reported == [
        "part 1 of 3: message 101",
        "part 2 of 3: message 102",
        "part 3 of 3: message 103",
    ]


def test_a_second_passes_between_two_parts_and_not_before_the_first() -> None:
    telegram = Telegram()
    clock = Clock()
    events: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        events.append("request")
        return telegram(request)

    def sleep(seconds: float) -> None:
        events.append(f"sleep {seconds}")
        clock.sleep(seconds)

    send_parts(["a", "b", "c"], client_for(handler), CHANNEL_ID, sleep, lambda line: None)
    assert events == ["request", "sleep 1.0", "request", "sleep 1.0", "request"]


def test_one_part_needs_no_pause_and_is_loud() -> None:
    telegram = Telegram()
    clock = Clock()
    send_parts(["only"], client_for(telegram), "@taaada_ng", clock.sleep, lambda line: None)
    assert clock.slept == []
    assert telegram.bodies[0]["chat_id"] == "@taaada_ng"
    assert "disable_notification" not in telegram.bodies[0]


def test_a_failure_at_part_2_of_3_stops_and_says_so() -> None:
    telegram = Telegram({2: (400, "Bad Request: can't parse entities")})
    reported: list[str] = []
    with pytest.raises(TelegramError) as error:
        send_parts(
            ["a", "b", "c"], client_for(telegram), CHANNEL_ID, Clock().sleep, reported.append
        )
    assert str(error.value) == (
        "part 2 of 3: Telegram answered 400: Bad Request: can't parse entities"
    )
    assert error.value.error_code == 400
    assert error.value.description == "Bad Request: can't parse entities"
    assert len(telegram.requests) == 2
    assert reported == ["part 1 of 3: message 101"]


def test_a_failure_does_not_wait_before_giving_up() -> None:
    telegram = Telegram({1: (400, "Bad Request: chat not found")})
    clock = Clock()
    with pytest.raises(TelegramError, match="part 1 of 2: .*chat not found"):
        send_parts(["a", "b"], client_for(telegram), CHANNEL_ID, clock.sleep, lambda line: None)
    assert clock.slept == []
    assert len(telegram.requests) == 1


# The command


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(send, "pause", fake.sleep)
    return fake


def install(monkeypatch: pytest.MonkeyPatch, handler: Handler) -> None:
    """Put the stand-in for Telegram where the command builds its client."""

    def make(token: str) -> TelegramClient:
        return TelegramClient(
            httpx.Client(transport=httpx.MockTransport(handler)), token, sleep=send.pause
        )

    monkeypatch.setattr(send, "telegram_client", make)


def parts_file(tmp_path: Path, parts: list[str]) -> Path:
    path = tmp_path / "parts.json"
    path.write_text(prepare.parts_to_json(parts), encoding="utf-8")
    return path


def test_the_command_sends_the_parts_of_a_file_and_prints_a_line_for_each(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    clock: Clock,
) -> None:
    telegram = Telegram()
    install(monkeypatch, telegram)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    path = parts_file(tmp_path, ["<b>one</b>", "two"])
    code = cli.main(
        ["announce-release", "send", "--channel", "-1001234567890", "--parts", str(path)]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert captured.out == "part 1 of 2: message 101\npart 2 of 2: message 102\n"
    assert captured.err == ""
    assert [b["text"] for b in telegram.bodies] == ["<b>one</b>", "two"]
    assert clock.slept == [1.0]
    assert all(request.url.path == f"/bot{TOKEN}/sendMessage" for request in telegram.requests)


def test_the_command_reads_the_parts_from_standard_input_without_a_file(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clock: Clock,
) -> None:
    telegram = Telegram()
    install(monkeypatch, telegram)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setattr("sys.stdin", io.StringIO(prepare.parts_to_json(["from stdin"])))
    assert cli.main(["announce-release", "send", "--channel", "@taaada_ng"]) == 0
    assert capsys.readouterr().out == "part 1 of 1: message 101\n"
    assert telegram.bodies[0]["text"] == "from stdin"
    assert telegram.bodies[0]["chat_id"] == "@taaada_ng"


@pytest.mark.parametrize("argv", [["--channel=-1001234567890"], ["--channel", "-1001234567890"]])
def test_a_negative_channel_id_is_not_taken_for_an_option(
    argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    clock: Clock,
) -> None:
    telegram = Telegram()
    install(monkeypatch, telegram)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    path = parts_file(tmp_path, ["x"])
    assert cli.main(["announce-release", "send", *argv, "--parts", str(path)]) == 0
    assert telegram.bodies[0]["chat_id"] == CHANNEL_ID
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("channel", ["1001234567890", "taaada_ng", "@x", "", "-1x"])
def test_a_channel_that_is_neither_is_refused_with_exit_code_2_before_any_request(
    channel: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError("a request was made")

    install(monkeypatch, never)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    path = parts_file(tmp_path, ["x"])
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["announce-release", "send", f"--channel={channel}", "--parts", str(path)])
    assert exit_info.value.code == 2
    err = capsys.readouterr().err
    assert "must be a negative integer id or @name" in err
    assert TOKEN not in err


def test_the_channel_is_required(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["announce-release", "send"])
    assert exit_info.value.code == 2
    assert "--channel" in capsys.readouterr().err


@pytest.mark.parametrize("value", [None, "", "   "])
def test_without_a_token_nothing_is_read_or_sent_and_the_exit_code_is_2(
    value: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError("a request was made")

    install(monkeypatch, never)
    if value is None:
        monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    else:
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", value)
    path = parts_file(tmp_path, ["x"])
    code = cli.main(["announce-release", "send", "--channel=-100123", "--parts", str(path)])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert captured.err == "taaada: error: the environment variable TELEGRAM_BOT_TOKEN is not set\n"


def test_a_failure_at_part_2_of_3_exits_with_1_and_names_the_part_and_telegrams_words(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    clock: Clock,
) -> None:
    telegram = Telegram({2: (400, "Bad Request: message is too long")})
    install(monkeypatch, telegram)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    path = parts_file(tmp_path, ["a", "b", "c"])
    code = cli.main(["announce-release", "send", "--channel=-100123", "--parts", str(path)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == "part 1 of 3: message 101\n"
    assert captured.err == (
        "taaada: error: part 2 of 3: Telegram answered 400: Bad Request: message is too long\n"
    )
    assert len(telegram.requests) == 2


@pytest.mark.parametrize(
    "text",
    ["", "nonsense", '{"version": 1, "parts": []}', '{"version": 1, "parts": ["a", 5]}'],
)
def test_parts_that_cannot_be_trusted_send_nothing_and_exit_with_1(
    text: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError("a request was made")

    install(monkeypatch, never)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    path = tmp_path / "parts.json"
    path.write_text(text, encoding="utf-8")
    code = cli.main(["announce-release", "send", "--channel=-100123", "--parts", str(path)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err.startswith("taaada: error: ")
    assert "Traceback" not in captured.err


def test_one_part_that_is_too_long_stops_the_whole_run_before_the_first_is_sent(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError("a request was made")

    install(monkeypatch, never)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    path = tmp_path / "parts.json"
    path.write_text(json.dumps({"version": 1, "parts": ["fine", "a" * 4097]}), encoding="utf-8")
    code = cli.main(["announce-release", "send", "--channel=-100123", "--parts", str(path)])
    assert code == 1
    assert "part 2: " in capsys.readouterr().err


def test_a_missing_parts_file_is_a_message_and_exit_code_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    missing = tmp_path / "nope.json"
    code = cli.main(["announce-release", "send", "--channel=-100123", "--parts", str(missing)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.err == "taaada: error: the parts cannot be read: FileNotFoundError\n"


def test_parts_that_are_not_utf8_are_a_message_and_exit_code_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    path = tmp_path / "parts.json"
    path.write_bytes(b"\xff\xfe")
    code = cli.main(["announce-release", "send", "--channel=-100123", "--parts", str(path)])
    assert code == 1
    assert "UnicodeDecodeError" in capsys.readouterr().err


def test_the_token_is_in_nothing_that_is_printed_on_any_path(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    clock: Clock,
) -> None:
    good = parts_file(tmp_path, ["a", "b"])
    bad = tmp_path / "bad.json"
    bad.write_text("nonsense", encoding="utf-8")
    leaky = f"bad token {TOKEN} in {TOKEN}"
    handlers: list[tuple[Handler, Path]] = [
        (Telegram(), good),
        (Telegram({1: (401, leaky)}), good),
        (Telegram({2: (400, leaky)}), good),
        (Telegram({1: (429, leaky)}), good),
        (lambda request: httpx.Response(200, text="not json"), good),
        (lambda request: (_ for _ in ()).throw(httpx.ReadTimeout(str(request.url))), good),
        (lambda request: (_ for _ in ()).throw(httpx.ConnectError(str(request.url))), good),
        (Telegram(), bad),
        (Telegram(), tmp_path / "missing.json"),
    ]
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    for handler, path in handlers:
        install(monkeypatch, handler)
        cli.main(["announce-release", "send", "--channel=-100123", "--parts", str(path)])
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    cli.main(["announce-release", "send", "--channel=-100123", "--parts", str(good)])
    captured = capsys.readouterr()
    assert captured.out + captured.err != ""
    assert TOKEN not in captured.out
    assert TOKEN not in captured.err
    assert "TEST-not-a-real-token" not in captured.out + captured.err


def test_the_network_object_is_a_client_with_the_token_and_the_real_pause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[httpx.Request] = []
    real_client = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    monkeypatch.setattr(
        httpx, "Client", lambda: real_client(transport=httpx.MockTransport(handler))
    )
    assert send.telegram_client(TOKEN).send_message(CHANNEL_ID, "x") == 7
    assert seen[0].url.path == f"/bot{TOKEN}/sendMessage"
    assert repr(send.telegram_client(TOKEN)) == "TelegramClient(...)"


def test_the_real_pause_sleeps_for_the_seconds_it_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    slept: list[float] = []
    monkeypatch.setattr("time.sleep", slept.append)
    send.pause(1.5)
    assert slept == [1.5]


def test_a_document_of_four_parts_sends_nothing_and_exits_with_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError("a request was made")

    install(monkeypatch, never)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    path = tmp_path / "parts.json"
    path.write_text(json.dumps({"version": 1, "parts": ["a", "b", "c", "d"]}), encoding="utf-8")
    code = cli.main(["announce-release", "send", "--channel=-100123", "--parts", str(path)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err == "taaada: error: the document has 4 parts; at most 3 are sent\n"
