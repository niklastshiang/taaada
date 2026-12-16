"""`taaada relay`: the relay loop as a command, and `--dry-run`, one look at what it would post.

Everything comes from the environment (SPEC-relay.md, *Configuration*). No token is in anything
this module prints: a missing or malformed variable is named, never shown."""

import argparse
import json
import os
import signal
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import Any, TextIO

import httpx

from taaada.announce_release.send import parse_channel
from taaada.pictures import PictureKind, too_large
from taaada.relay.bluesky import LINK, BlueskyPart, bluesky_parts
from taaada.relay.bluesky_api import IMAGE_LIMIT, VIDEO_LIMIT, BlueskyClient
from taaada.relay.loop import Relay
from taaada.relay.mastodon import mastodon_parts
from taaada.relay.mastodon_api import MastodonClient, MastodonError, MediaLimits
from taaada.relay.read import Post, Skip, read
from taaada.relay.state import StateError
from taaada.telegram import MAX_FILE_BYTES, TelegramClient, TelegramError

DRY_VARIABLES = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHANNEL", "MASTODON_URL")
REAL_VARIABLES = (
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHANNEL",
    "TELEGRAM_OWNER_ID",
    "MASTODON_URL",
    "MASTODON_TOKEN",
    "BLUESKY_HANDLE",
    "BLUESKY_APP_PASSWORD",
    "TAAADA_STATE",
)
PAUSE = 1
"""Seconds between two polls of the dry run."""
POLLS = 5
"""Most polls of the dry run."""
QUIET_POLLS = 2
"""Polls in a row without a new update that end the dry run."""
RULE = "---"
"""A line between two parts in the dry run's output."""
NO_TEXT = "  (no text)"
"""What the dry run shows for the one part of a picture without text."""


class ConfigError(Exception):
    """A variable is missing or malformed; the message names it and never shows a value."""


@dataclass(frozen=True)
class Config:
    values: Mapping[str, str]

    def __getitem__(self, name: str) -> str:
        return self.values[name]


def read_config(names: tuple[str, ...]) -> Config:
    """The variables `names` from the environment, each non-blank and well formed."""
    values: dict[str, str] = {}
    for name in names:
        value = os.environ.get(name, "")
        if not value.strip():
            raise ConfigError(f"the environment variable {name} is not set")
        values[name] = value
    if "TELEGRAM_CHANNEL" in values:
        _channel(values["TELEGRAM_CHANNEL"], "TELEGRAM_CHANNEL")
    if "TELEGRAM_OWNER_ID" in values:
        _owner_id(values["TELEGRAM_OWNER_ID"])
    if not _is_https_address(values["MASTODON_URL"]):
        raise ConfigError("the environment variable MASTODON_URL is malformed")
    return Config(values)


def _is_https_address(value: str) -> bool:
    address = httpx.URL(value) if value.lower().startswith("https://") else None
    return address is not None and bool(address.host)


def _channel(value: str, name: str) -> int | str:
    try:
        return parse_channel(value)
    except argparse.ArgumentTypeError:
        raise ConfigError(f"the environment variable {name} is malformed") from None


def _owner_id(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        raise ConfigError("the environment variable TELEGRAM_OWNER_ID is malformed") from None


def http_client() -> httpx.Client:
    """The one HTTP client of the command. Looked up when it is used, so that a test can put
    its own in."""
    return httpx.Client()


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what the posts Telegram holds would become on each network, post nothing "
        "and confirm nothing; needs only TELEGRAM_BOT_TOKEN, TELEGRAM_CHANNEL and MASTODON_URL",
    )


def _facet_line(text: str, facet: Mapping[str, Any]) -> str:
    """A facet of a Bluesky part as one line: a link with the words it covers, or a tag."""
    index = facet["index"]
    feature = facet["features"][0]
    if feature["$type"] == LINK:
        words = text.encode()[index["byteStart"] : index["byteEnd"]].decode()
        return f"  link {words} -> {feature['uri']}"
    return f"  tag #{feature['tag']}"


def _plural(count: int) -> str:
    return "1 part" if count == 1 else f"{count} parts"


@dataclass
class _Mastodon:
    """What the dry run asks Mastodon for, each once and only when a post needs it."""

    client: MastodonClient
    characters: int | None = None
    media: MediaLimits | None = None

    def max_characters(self) -> int:
        if self.characters is None:
            self.characters = self.client.max_characters()
        return self.characters

    def media_limit(self, kind: PictureKind) -> int | None:
        if self.media is None:
            self.media = self.client.media_limits()
        return self.media.image if kind is PictureKind.PHOTO else self.media.video


def _picture_line(post: Post, limit: int | None) -> str:
    """The one line about the picture of `post` for a network whose size limit for it is
    `limit` (None: not known): what it is, whether it is too large, and what would follow.
    The size is the one Telegram names; a size over what Telegram hands out is too large for
    every network (SPEC-pictures.md, rule 14)."""
    picture = post.picture
    assert picture is not None
    kind = "photo" if picture.kind is PictureKind.PHOTO else "GIF"
    size = "size unknown" if picture.size is None else f"{picture.size} bytes"
    alt = "no alt text" if post.alt is None else f"alt {json.dumps(post.alt, ensure_ascii=False)}"
    line = f"  picture: {kind}, {picture.width} x {picture.height}, {size}, {alt}, "
    if too_large(picture.size, limit):
        line += f"too large (the limit is {limit} bytes)"
    elif too_large(picture.size, MAX_FILE_BYTES):
        line += f"too large (Telegram hands out no file over {MAX_FILE_BYTES} bytes)"
    elif limit is None:
        return line + "limit not known, not checked"
    elif picture.size is None:
        return line + f"not checked against the limit of {limit} bytes"
    else:
        return line + f"within the limit of {limit} bytes"
    if post.blocks:
        return line + ", the post would go without the picture"
    return line + ", nothing would be posted here, the post has no text"


def _show_mastodon(post: Post, mastodon: _Mastodon, out: TextIO) -> None:
    try:
        texts = mastodon_parts(post.blocks, mastodon.max_characters()) if post.blocks else [""]
    except ValueError as error:
        print("Mastodon (0 parts)", file=out)
        print(f"  cannot be relayed: {error}", file=out)
        return
    print(f"Mastodon ({_plural(len(texts))})", file=out)
    for text in texts:
        print(text or NO_TEXT, file=out)
        print(RULE, file=out)
    if post.picture is not None:
        print(_picture_line(post, mastodon.media_limit(post.picture.kind)), file=out)


def _show_bluesky(post: Post, out: TextIO) -> None:
    try:
        parts = bluesky_parts(post.blocks) if post.blocks else [BlueskyPart("", [])]
    except ValueError as error:
        print("Bluesky (0 parts)", file=out)
        print(f"  cannot be relayed: {error}", file=out)
        return
    print(f"Bluesky ({_plural(len(parts))})", file=out)
    for part in parts:
        print(part.text or NO_TEXT, file=out)
        for facet in part.facets:
            print(_facet_line(part.text, facet), file=out)
        print(RULE, file=out)
    if post.picture is not None:
        limit = IMAGE_LIMIT if post.picture.kind is PictureKind.PHOTO else VIDEO_LIMIT
        print(_picture_line(post, limit), file=out)


def _collect(telegram: TelegramClient, sleep: Callable[[float], None]) -> list[dict[str, object]]:
    """Poll (offset 0, no waiting, nothing confirmed) until `QUIET_POLLS` polls in a row bring
    no `update_id` not seen before, at most `POLLS` times, pausing `PAUSE` seconds between
    polls. The updates with an int `update_id`, merged and in its order; then those of the last
    poll without one (they cannot be merged)."""
    merged: dict[int, dict[str, object]] = {}
    nameless: list[dict[str, object]] = []
    quiet = 0
    for poll in range(POLLS):
        if poll:
            sleep(PAUSE)
        fresh = False
        nameless = []
        for update in telegram.get_updates(0, 0, ["channel_post"]):
            number = update.get("update_id")
            if not isinstance(number, int) or isinstance(number, bool):
                nameless.append(update)
                continue
            fresh = fresh or number not in merged
            merged[number] = update
        quiet = 0 if fresh else quiet + 1
        if quiet == QUIET_POLLS:
            break
    return nameless + [merged[number] for number in sorted(merged)]


def dry_run(out: TextIO, sleep: Callable[[float], None] = time.sleep) -> None:
    """What the posts Telegram holds would become on each network (see `_collect` for how they
    are fetched; nothing is confirmed). Mastodon's limits (characters, file sizes) are each
    asked for once, when a post needs them; no file is loaded from Telegram."""
    config = read_config(DRY_VARIABLES)
    channel = _channel(config["TELEGRAM_CHANNEL"], "TELEGRAM_CHANNEL")
    with http_client() as http:
        telegram = TelegramClient(http, config["TELEGRAM_BOT_TOKEN"])
        mastodon = _Mastodon(MastodonClient(http, config["MASTODON_URL"], ""))
        for update in _collect(telegram, sleep):
            number = update.get("update_id")
            if not isinstance(number, int) or isinstance(number, bool):
                print("update ?: skipped (no update_id)", file=out)
                continue
            result = read(update, channel)
            if isinstance(result, Skip):
                print(f"update {number}: skipped ({result.reason.value})", file=out)
                continue
            print(f"message {result.message_id}", file=out)
            _show_mastodon(result, mastodon, out)
            _show_bluesky(result, out)


class _Stop:
    """The flag SIGTERM and SIGINT set."""

    def __init__(self) -> None:
        self.requested = False

    def __call__(self) -> bool:
        return self.requested

    def handle(self, number: int, frame: FrameType | None) -> None:
        self.requested = True


def relay(err: TextIO) -> None:
    """The real run: until SIGTERM or SIGINT, then after the step it is in."""
    config = read_config(REAL_VARIABLES)

    def log(line: str) -> None:
        print(line, file=err, flush=True)

    with http_client() as http:
        loop = Relay(
            telegram=TelegramClient(http, config["TELEGRAM_BOT_TOKEN"]),
            mastodon=MastodonClient(http, config["MASTODON_URL"], config["MASTODON_TOKEN"]),
            bluesky=BlueskyClient(http, config["BLUESKY_HANDLE"], config["BLUESKY_APP_PASSWORD"]),
            channel=_channel(config["TELEGRAM_CHANNEL"], "TELEGRAM_CHANNEL"),
            owner_id=_owner_id(config["TELEGRAM_OWNER_ID"]),
            state_path=Path(config["TAAADA_STATE"]),
            now=time.time,
            sleep=time.sleep,
            log=log,
        )
        stop = _Stop()
        previous = {
            number: signal.signal(number, stop.handle) for number in (signal.SIGTERM, signal.SIGINT)
        }
        try:
            loop.run(stop=stop)
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)


def run(
    args: argparse.Namespace,
    out: TextIO | None = None,
    err: TextIO | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """The command: 0 after a dry run or after a stop by signal; 2 for a missing or malformed
    variable (the message names it); 1 with a message for a failure of Telegram, of Mastodon in
    a dry run, or of the state file. The dry run's output goes to `out`, messages to `err`
    (default: standard output and standard error); `sleep` is the dry run's pause."""
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    try:
        if args.dry_run:
            dry_run(out, sleep)
        else:
            relay(err)
    except ConfigError as error:
        print(f"taaada: error: {error}", file=err)
        return 2
    except (TelegramError, MastodonError, StateError) as error:
        print(f"taaada: error: {error}", file=err)
        return 1
    return 0
