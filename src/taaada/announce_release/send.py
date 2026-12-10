"""`taaada announce-release send`: the parts of `prepare`, sent to the channel in order.

The bot's token comes from the environment variable `TELEGRAM_BOT_TOKEN` and from nowhere else,
and it is in nothing this module prints.
"""

import argparse
import os
import re
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import httpx

from taaada.announce_release.prepare import PartsError, parts_from_json
from taaada.telegram import TelegramClient, TelegramError

TOKEN_VARIABLE = "TELEGRAM_BOT_TOKEN"
PAUSE = 1.0
"""Seconds to wait between two parts, so that they arrive in order and Telegram's rate limit
for a chat is kept."""

CHANNEL_ID = re.compile(r"-[0-9]+")
CHANNEL_NAME = re.compile(r"@[A-Za-z][A-Za-z0-9_]{4,31}")
"""A public channel's username: 5 to 32 letters, digits and underscores, starting with a
letter (https://core.telegram.org/bots/api, Chat; read 2026-12-10)."""


def parse_channel(text: str) -> int | str:
    """The channel as Telegram wants it: a negative integer id, or `@name`. Anything else is an
    `argparse.ArgumentTypeError`, which does not repeat what was given."""
    if CHANNEL_ID.fullmatch(text):
        return int(text)
    if CHANNEL_NAME.fullmatch(text):
        return text
    raise argparse.ArgumentTypeError("must be a negative integer id or @name")


def send_parts(
    parts: Sequence[str],
    client: TelegramClient,
    channel: int | str,
    sleep: Callable[[float], None],
    report: Callable[[str], None],
) -> None:
    """Send the parts in order, the first with sound and the rest silent, without a link
    preview, `PAUSE` seconds apart; `report` gets one line for every part sent.

    Stops at the first part that fails, with a `TelegramError` that says `part k of n` and what
    Telegram said; the parts after it are not sent.
    """
    total = len(parts)
    for number, part in enumerate(parts, start=1):
        if number > 1:
            sleep(PAUSE)
        try:
            message_id = client.send_message(channel, part, silent=number > 1, link_preview=False)
        except TelegramError as error:
            raise TelegramError(
                f"part {number} of {total}: {error}",
                error_code=error.error_code,
                description=error.description,
            ) from None
        report(f"part {number} of {total}: message {message_id}")


def pause(seconds: float) -> None:
    """Wait. Looked up when it is used, so that a test can replace it."""
    time.sleep(seconds)


def telegram_client(token: str) -> TelegramClient:
    """The client for Telegram. The one place the network objects of the command are made, so
    that a test can put its own in."""
    return TelegramClient(httpx.Client(), token, sleep=pause)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--channel",
        required=True,
        type=parse_channel,
        help="the channel: a negative integer id (--channel=-100...) or @name",
    )
    parser.add_argument(
        "--parts", type=Path, help="the file `prepare` wrote (default: standard input)"
    )


def _read_parts(path: Path | None) -> list[str]:
    try:
        text = sys.stdin.read() if path is None else path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise PartsError(f"the parts cannot be read: {type(error).__name__}") from None
    return parts_from_json(text)


def run(args: argparse.Namespace) -> int:
    """The command: 0 when every part was sent; 2 without a token, before anything is read or
    sent; 1 with a message on standard error for unusable parts or a part that failed."""
    token = os.environ.get(TOKEN_VARIABLE, "")
    if not token.strip():
        print(
            f"taaada: error: the environment variable {TOKEN_VARIABLE} is not set", file=sys.stderr
        )
        return 2
    try:
        parts = _read_parts(args.parts)
        send_parts(parts, telegram_client(token), args.channel, pause, print)
    except (PartsError, TelegramError) as error:
        print(f"taaada: error: {error}", file=sys.stderr)
        return 1
    return 0
