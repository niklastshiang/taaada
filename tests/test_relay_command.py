"""Tests for `taaada relay`: the configuration, the dry run and the real run, with Telegram,
Mastodon and Bluesky replaced by `httpx.MockTransport` or by stand-ins. No test reaches the
network or waits."""

import argparse
import inspect
import json
import signal
import time
from collections.abc import Callable
from io import StringIO
from pathlib import Path
from typing import Any

import httpx
import pytest

from taaada import cli
from taaada.relay import command
from taaada.relay.bluesky_api import BlueskyClient
from taaada.relay.mastodon_api import MastodonClient
from taaada.relay.state import StateError
from taaada.telegram import TelegramClient

CHANNEL = -1001234567890
BOT_TOKEN = "123456:TEST-bot-token-not-real"
MASTODON_TOKEN = "mastodon-secret-not-real"
BLUESKY_PASSWORD = "abcd-efgh-ijkl-mnop"
MASTODON_URL = "https://social.example"

REAL_VARIABLES = {
    "TELEGRAM_BOT_TOKEN": BOT_TOKEN,
    "TELEGRAM_CHANNEL": str(CHANNEL),
    "TELEGRAM_OWNER_ID": "42",
    "MASTODON_URL": MASTODON_URL,
    "MASTODON_TOKEN": MASTODON_TOKEN,
    "BLUESKY_HANDLE": "me.example.social",
    "BLUESKY_APP_PASSWORD": BLUESKY_PASSWORD,
    "TAAADA_STATE": "state.json",
}
DRY_VARIABLES = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHANNEL", "MASTODON_URL")
SECRETS = (BOT_TOKEN, MASTODON_TOKEN, BLUESKY_PASSWORD)


def environment(monkeypatch: pytest.MonkeyPatch, only: tuple[str, ...] | None = None) -> None:
    for name, value in REAL_VARIABLES.items():
        monkeypatch.delenv(name, raising=False)
        if only is None or name in only:
            monkeypatch.setenv(name, value)


def arguments(dry_run: bool) -> argparse.Namespace:
    return argparse.Namespace(dry_run=dry_run)


def execute(dry_run: bool = False, sleeps: list[float] | None = None) -> tuple[int, str, str]:
    """Run the command; the dry run's pauses are recorded in `sleeps` and not waited for."""
    out, err = StringIO(), StringIO()
    pauses = [] if sleeps is None else sleeps
    code = command.run(arguments(dry_run), out=out, err=err, sleep=pauses.append)
    return code, out.getvalue(), err.getvalue()


# --- the configuration


@pytest.mark.parametrize("name", REAL_VARIABLES)
def test_a_missing_variable_is_exit_2_and_names_it(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    environment(monkeypatch)
    monkeypatch.delenv(name)
    code, out, err = execute()
    assert (code, out) == (2, "")
    assert err == f"taaada: error: the environment variable {name} is not set\n"


@pytest.mark.parametrize("name", DRY_VARIABLES)
def test_a_missing_variable_of_the_dry_run_is_exit_2(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    monkeypatch.delenv(name)
    code, out, err = execute(dry_run=True)
    assert (code, out) == (2, "")
    assert err == f"taaada: error: the environment variable {name} is not set\n"


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_variable_counts_as_missing(monkeypatch: pytest.MonkeyPatch, blank: str) -> None:
    environment(monkeypatch)
    monkeypatch.setenv("BLUESKY_HANDLE", blank)
    code, _, err = execute()
    assert code == 2
    assert "BLUESKY_HANDLE" in err


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TELEGRAM_OWNER_ID", "forty-two"),
        ("TELEGRAM_OWNER_ID", "4.2"),
        ("MASTODON_URL", "http://social.example"),
        ("MASTODON_URL", "social.example"),
        ("MASTODON_URL", "https://"),
        ("TELEGRAM_CHANNEL", "channel"),
        ("TELEGRAM_CHANNEL", "100123"),
    ],
)
def test_a_malformed_variable_is_exit_2_and_never_shows_its_value(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    environment(monkeypatch)
    monkeypatch.setenv(name, value)
    code, out, err = execute()
    assert (code, out) == (2, "")
    assert err == f"taaada: error: the environment variable {name} is malformed\n"
    assert value not in err


def test_the_owner_id_is_not_needed_for_the_dry_run(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "nonsense")
    seen = serve(monkeypatch, [])
    assert execute(dry_run=True)[0] == 0
    assert seen


# --- the dry run

PAYLOAD = "x" * 190
FIXTURE_TEXT = f"Read the notes. #release\n\n{PAYLOAD}\n\n{'y' * 190}"
FIXTURE = {
    "update_id": 7,
    "channel_post": {
        "message_id": 42,
        "date": 1_700_000_000,
        "chat": {"id": CHANNEL, "type": "channel", "title": "A channel"},
        "text": FIXTURE_TEXT,
        "entities": [
            {"type": "text_link", "offset": 9, "length": 5, "url": "https://example.com/notes"},
            {"type": "hashtag", "offset": 16, "length": 8},
        ],
    },
}
FORWARD = {
    "update_id": 8,
    "channel_post": {
        "message_id": 43,
        "date": 1_700_000_001,
        "chat": {"id": CHANNEL, "type": "channel", "title": "A channel"},
        "text": "passed on",
        "forward_origin": {"type": "channel"},
    },
}
OTHER_CHAT = {
    "update_id": 9,
    "channel_post": {
        "message_id": 1,
        "date": 1_700_000_002,
        "chat": {"id": -5, "type": "channel", "title": "Elsewhere"},
        "text": "not ours",
    },
}


def serve(
    monkeypatch: pytest.MonkeyPatch,
    updates: list[dict[str, Any]],
    max_characters: int = 300,
    media: dict[str, Any] | None = None,
    telegram_answer: Callable[[httpx.Request], httpx.Response] | None = None,
) -> list[httpx.Request]:
    """Replace the HTTP client of the command with one that answers like the three services
    would, and return the requests it saw."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.telegram.org":
            if telegram_answer is not None:
                return telegram_answer(request)
            return httpx.Response(200, json={"ok": True, "result": updates})
        if request.url.host == "social.example":
            body: dict[str, Any] = {"statuses": {"max_characters": max_characters}}
            if media is not None:
                body["media_attachments"] = media
            return httpx.Response(200, json={"configuration": body})
        return httpx.Response(500, json={})

    monkeypatch.setattr(
        command, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(handler))
    )
    return seen


def test_the_dry_run_prints_the_parts_of_every_network(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    serve(monkeypatch, [FIXTURE])
    code, out, err = execute(dry_run=True)
    assert (code, err) == (0, "")
    expected = (
        "message 42\n"
        "Mastodon (2 parts)\n"
        "Read the notes (https://example.com/notes). #release\n"
        "\n"
        f"{PAYLOAD}\n"
        "\n"
        "(1/2)\n"
        "---\n"
        f"{'y' * 190}\n"
        "\n"
        "(2/2)\n"
        "---\n"
        "Bluesky (2 parts)\n"
        "Read the notes. #release\n"
        "\n"
        f"{PAYLOAD}\n"
        "\n"
        "(1/2)\n"
        "  link notes -> https://example.com/notes\n"
        "  tag #release\n"
        "---\n"
        f"{'y' * 190}\n"
        "\n"
        "(2/2)\n"
        "---\n"
    )
    assert out == expected


def test_a_skipped_update_is_one_line(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    serve(monkeypatch, [FORWARD, OTHER_CHAT])
    code, out, err = execute(dry_run=True)
    assert (code, err) == (0, "")
    assert out == "update 8: skipped (forward)\nupdate 9: skipped (other chat)\n"


def media_post(**more: object) -> dict[str, Any]:
    message = {
        "message_id": 43,
        "date": 1_700_000_001,
        "chat": {"id": CHANNEL, "type": "channel", "title": "A channel"},
    }
    return {"update_id": 8, "channel_post": {**message, **more}}


FIXTURE_ENTITIES = [
    {"type": "text_link", "offset": 9, "length": 5, "url": "https://example.com/notes"},
    {"type": "hashtag", "offset": 16, "length": 8},
]
MEDIA = {"image_size_limit": 1000, "video_size_limit": 5000}
"""Mastodon's file size limits in the tests: small, so that a size at and over them is easy."""


def with_picture(
    kind: str, size: int | None = 500, caption: str | None = None, number: int = 8, **more: object
) -> dict[str, Any]:
    """An update with a photo or a GIF ("gif") of 640 x 480; message id is number + 35."""
    entry: dict[str, object] = {"file_id": "SECRET-FILE-ID", "width": 640, "height": 480}
    if size is not None:
        entry["file_size"] = size
    fields: dict[str, object] = {"photo": [entry]} if kind == "photo" else {"animation": entry}
    if caption is not None:
        fields["caption"] = caption
    update = media_post(**fields, **more)
    update["update_id"] = number
    update["channel_post"]["message_id"] = number + 35
    return update


def dry(
    monkeypatch: pytest.MonkeyPatch,
    updates: list[dict[str, Any]],
    media: dict[str, Any] | None = MEDIA,
    max_characters: int = 300,
) -> tuple[str, list[httpx.Request]]:
    """Run the dry run against the stand-ins; it must end with 0 and say nothing on stderr."""
    environment(monkeypatch, DRY_VARIABLES)
    seen = serve(monkeypatch, updates, max_characters=max_characters, media=media)
    code, out, err = execute(dry_run=True)
    assert (code, err) == (0, "")
    return out, seen


def section(out: str, network: str) -> list[str]:
    """The lines of one network's section, without its heading."""
    lines = out.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"{network} ("))
    rest = lines[start + 1 :]
    ends = ("Mastodon (", "Bluesky (", "message ")
    stop = next((i for i, line in enumerate(rest) if line.startswith(ends)), len(rest))
    return rest[:stop]


def picture_line(out: str, network: str) -> str:
    """The one picture line of a section, which must be the last line of it."""
    lines = section(out, network)
    found = [line for line in lines if line.startswith("  picture:")]
    assert len(found) == 1
    assert lines[-1] == found[0]
    return found[0]


def instance_requests(seen: list[httpx.Request]) -> int:
    return [r.url.host for r in seen].count("social.example")


def test_a_photo_with_text_and_alt_text_is_shown_with_its_line_per_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    update = with_picture("photo", 500, "Hello\nAlt: A cat")
    out, _ = dry(monkeypatch, [update])
    assert out == (
        "message 43\n"
        "Mastodon (1 part)\n"
        "Hello\n"
        "---\n"
        '  picture: photo, 640 x 480, 500 bytes, alt "A cat", within the limit of 1000 bytes\n'
        "Bluesky (1 part)\n"
        "Hello\n"
        "---\n"
        '  picture: photo, 640 x 480, 500 bytes, alt "A cat", within the limit of 2000000 bytes\n'
    )


def test_a_gif_alone_is_one_part_with_no_text_and_no_alt_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out, _ = dry(monkeypatch, [with_picture("gif", 300)])
    assert out == (
        "message 43\n"
        "Mastodon (1 part)\n"
        "  (no text)\n"
        "---\n"
        "  picture: GIF, 640 x 480, 300 bytes, no alt text, within the limit of 5000 bytes\n"
        "Bluesky (1 part)\n"
        "  (no text)\n"
        "---\n"
        "  picture: GIF, 640 x 480, 300 bytes, no alt text, within the limit of 300000000 bytes\n"
    )


def test_a_picture_too_large_for_bluesky_only_goes_there_without_the_picture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    media = {"image_size_limit": 3_000_000, "video_size_limit": 5000}
    out, _ = dry(monkeypatch, [with_picture("photo", 2_000_001, "Hello")], media)
    assert picture_line(out, "Mastodon") == (
        "  picture: photo, 640 x 480, 2000001 bytes, no alt text, within the limit of 3000000 bytes"
    )
    assert picture_line(out, "Bluesky") == (
        "  picture: photo, 640 x 480, 2000001 bytes, no alt text, "
        "too large (the limit is 2000000 bytes), the post would go without the picture"
    )


def test_a_picture_too_large_and_without_text_says_nothing_would_be_posted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out, _ = dry(monkeypatch, [with_picture("photo", 2_000_001, "Alt: Big")])
    assert out == (
        "message 43\n"
        "Mastodon (1 part)\n"
        "  (no text)\n"
        "---\n"
        '  picture: photo, 640 x 480, 2000001 bytes, alt "Big", '
        "too large (the limit is 1000 bytes), nothing would be posted here, the post has no text\n"
        "Bluesky (1 part)\n"
        "  (no text)\n"
        "---\n"
        '  picture: photo, 640 x 480, 2000001 bytes, alt "Big", '
        "too large (the limit is 2000000 bytes), nothing would be posted here, "
        "the post has no text\n"
    )


@pytest.mark.parametrize(
    ("kind", "size", "too_large"),
    [("photo", 1000, False), ("photo", 1001, True), ("gif", 5000, False), ("gif", 5001, True)],
)
def test_mastodon_checks_the_size_against_its_own_limit_by_kind(
    monkeypatch: pytest.MonkeyPatch, kind: str, size: int, too_large: bool
) -> None:
    monkeypatch.setattr(command, "IMAGE_LIMIT", 10**9)
    monkeypatch.setattr(command, "VIDEO_LIMIT", 10**9)
    out, _ = dry(monkeypatch, [with_picture(kind, size, "Hello")])
    line = picture_line(out, "Mastodon")
    assert ("too large" in line) is too_large
    assert ("within the limit" in line) is not too_large
    assert "Telegram" not in line
    assert "too large" not in picture_line(out, "Bluesky")


@pytest.mark.parametrize(
    ("kind", "size", "too_large"),
    [("photo", 2_000_000, False), ("photo", 2_000_001, True)],
)
def test_bluesky_checks_a_photo_against_the_image_limit(
    monkeypatch: pytest.MonkeyPatch, kind: str, size: int, too_large: bool
) -> None:
    media = {"image_size_limit": 10**9, "video_size_limit": 10**9}
    out, _ = dry(monkeypatch, [with_picture(kind, size, "Hello")], media)
    line = picture_line(out, "Bluesky")
    assert ("too large (the limit is 2000000 bytes)" in line) is too_large
    assert ("within the limit of 2000000 bytes" in line) is not too_large
    assert "too large" not in picture_line(out, "Mastodon")


@pytest.mark.parametrize(("size", "too_large"), [(7000, False), (7001, True)])
def test_bluesky_checks_a_gif_against_the_video_limit(
    monkeypatch: pytest.MonkeyPatch, size: int, too_large: bool
) -> None:
    monkeypatch.setattr(command, "VIDEO_LIMIT", 7000)
    monkeypatch.setattr(command, "IMAGE_LIMIT", 1)
    media = {"image_size_limit": 10**9, "video_size_limit": 10**9}
    out, _ = dry(monkeypatch, [with_picture("gif", size, "Hello")], media)
    line = picture_line(out, "Bluesky")
    assert ("too large (the limit is 7000 bytes)" in line) is too_large
    assert ("within the limit of 7000 bytes" in line) is not too_large


def test_a_gif_is_not_checked_against_the_image_limit_and_a_photo_not_against_the_video_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    media = {"image_size_limit": 10, "video_size_limit": 10**9}
    out, _ = dry(monkeypatch, [with_picture("gif", 500, "Hello")], media)
    assert "within the limit of 1000000000 bytes" in picture_line(out, "Mastodon")
    media = {"image_size_limit": 10**9, "video_size_limit": 10}
    out, _ = dry(monkeypatch, [with_picture("photo", 500, "Hello")], media)
    assert "within the limit of 1000000000 bytes" in picture_line(out, "Mastodon")


def test_a_limit_mastodon_does_not_name_is_not_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    out, _ = dry(monkeypatch, [with_picture("photo", 10**7, "Hello")], media=None)
    assert picture_line(out, "Mastodon") == (
        "  picture: photo, 640 x 480, 10000000 bytes, no alt text, limit not known, not checked"
    )
    assert "too large" in picture_line(out, "Bluesky")


def test_a_size_over_what_telegram_hands_out_is_too_large_for_both(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(command, "VIDEO_LIMIT", 10**9)
    media = {"image_size_limit": 10**9, "video_size_limit": 10**9}
    limit = 20 * 1024 * 1024
    out, _ = dry(monkeypatch, [with_picture("gif", limit, "Hello")], media)
    assert "within the limit" in picture_line(out, "Mastodon")
    assert "within the limit" in picture_line(out, "Bluesky")
    out, _ = dry(monkeypatch, [with_picture("gif", limit + 1, "Hello")], media)
    for network in ("Mastodon", "Bluesky"):
        assert picture_line(out, network).endswith(
            f"{limit + 1} bytes, no alt text, "
            f"too large (Telegram hands out no file over {limit} bytes), "
            "the post would go without the picture"
        )
    out, _ = dry(monkeypatch, [with_picture("gif", limit + 1)], None)
    assert "too large (Telegram" in picture_line(out, "Mastodon")
    assert "nothing would be posted here" in picture_line(out, "Mastodon")


def test_an_unknown_size_is_said_and_not_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    out, _ = dry(monkeypatch, [with_picture("photo", None, "Hello")])
    assert picture_line(out, "Mastodon") == (
        "  picture: photo, 640 x 480, size unknown, no alt text, "
        "not checked against the limit of 1000 bytes"
    )
    assert picture_line(out, "Bluesky") == (
        "  picture: photo, 640 x 480, size unknown, no alt text, "
        "not checked against the limit of 2000000 bytes"
    )
    out, _ = dry(monkeypatch, [with_picture("photo", None, "Hello")], media=None)
    assert picture_line(out, "Mastodon").endswith(
        "size unknown, no alt text, limit not known, not checked"
    )


def test_the_alternative_text_is_one_quoted_line(monkeypatch: pytest.MonkeyPatch) -> None:
    out, _ = dry(monkeypatch, [with_picture("photo", 5, 'Hi\nAlt: He said "hi" \\ ü')])
    assert 'alt "He said \\"hi\\" \\\\ ü"' in picture_line(out, "Bluesky")


def test_a_thread_with_a_picture_has_one_picture_line_at_the_end_of_each_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    update = with_picture("photo", 500, FIXTURE_TEXT, caption_entities=FIXTURE_ENTITIES)
    out, _ = dry(monkeypatch, [update])
    assert "Mastodon (2 parts)" in out and "Bluesky (2 parts)" in out
    assert out.count("  picture:") == 2
    for network in ("Mastodon", "Bluesky"):
        assert picture_line(out, network).startswith("  picture: photo, 640 x 480, 500 bytes")
        assert section(out, network)[-2] == "---"
    assert out.count("(2/2)") == 2
    assert "  link notes -> https://example.com/notes" in section(out, "Bluesky")


def test_two_pictures_ask_mastodon_for_its_limits_once(monkeypatch: pytest.MonkeyPatch) -> None:
    updates = [with_picture("photo", 5, "One", 8), with_picture("gif", 5, "Two", 9)]
    out, seen = dry(monkeypatch, updates)
    assert out.count("  picture:") == 4
    assert instance_requests(seen) == 2  # the characters and the media limits, once each
    assert all(r.method == "GET" for r in seen if r.url.host == "social.example")
    assert not any(MASTODON_TOKEN in str(r.headers) for r in seen)


def test_a_picture_alone_asks_only_for_the_media_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    _, seen = dry(monkeypatch, [with_picture("photo", 5), with_picture("gif", 5, number=9)])
    assert instance_requests(seen) == 1


def test_a_post_without_a_picture_asks_only_for_the_characters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out, seen = dry(monkeypatch, [FIXTURE])
    assert "picture" not in out
    assert instance_requests(seen) == 1


def test_a_post_without_a_picture_prints_what_it_printed_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    update = media_post(text="Plain.")
    out, _ = dry(monkeypatch, [update], media=None)
    assert out == "message 43\nMastodon (1 part)\nPlain.\n---\nBluesky (1 part)\nPlain.\n---\n"


def test_a_mastodon_error_on_the_media_limits_ends_the_dry_run_with_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment(monkeypatch, DRY_VARIABLES)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.telegram.org":
            return httpx.Response(200, json={"ok": True, "result": [with_picture("photo", 5)]})
        return httpx.Response(404, json={"error": "gone"})

    monkeypatch.setattr(
        command, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(handler))
    )
    code, _, err = execute(dry_run=True)
    assert code == 1
    assert err == "taaada: error: Mastodon answered 404: gone\n"


def test_a_post_that_cannot_be_split_keeps_its_output_and_gets_no_picture_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    update = with_picture("photo", 5, FIXTURE_TEXT, caption_entities=FIXTURE_ENTITIES)
    out, seen = dry(monkeypatch, [update], max_characters=10)
    assert section(out, "Mastodon") == ["  cannot be relayed: the reserve leaves no room: 11 of 10"]
    assert "Mastodon (0 parts)" in out
    assert "picture" in picture_line(out, "Bluesky")
    assert instance_requests(seen) == 1  # the media limits are not needed


def test_bluesky_that_cannot_relay_gets_no_picture_line(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(blocks: object) -> list[object]:
        raise ValueError("too much")

    monkeypatch.setattr(command, "bluesky_parts", refuse)
    out, _ = dry(monkeypatch, [with_picture("photo", 5, "Hello")])
    assert out.endswith("Bluesky (0 parts)\n  cannot be relayed: too much\n")
    assert out.count("  picture:") == 1


def test_an_album_post_is_shown_with_its_own_picture_and_a_follow_up_is_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = with_picture("photo", 5, "Two pictures", 8, media_group_id="g")
    second = with_picture("photo", 5, None, 9, media_group_id="g")
    out, _ = dry(monkeypatch, [first, second])
    assert out.count("message 43\n") == 1
    assert out.count("  picture: photo, 640 x 480, 5 bytes") == 2
    assert out.endswith("update 9: skipped (album follow-up)\n")


def test_the_dry_run_loads_nothing_and_shows_no_file_id(monkeypatch: pytest.MonkeyPatch) -> None:
    updates = [with_picture("photo", 5, "Hello"), with_picture("gif", 5, number=9)]
    out, seen = dry(monkeypatch, updates)
    assert {r.url.host for r in seen} == {"api.telegram.org", "social.example"}
    assert not any("getFile" in str(r.url) or "/file/" in str(r.url) for r in seen)
    assert all(r.url.path.endswith("getUpdates") for r in seen if r.url.host == "api.telegram.org")
    assert "SECRET-FILE-ID" not in out
    assert BOT_TOKEN not in out and "api.telegram.org" not in out


def test_a_picture_with_text_is_shown_as_its_caption_without_the_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caption = "Hello there\nAlt: A made-up picture"
    out, _ = dry(monkeypatch, [with_picture("gif", 5, caption)])
    assert out.count("Hello there") == 2
    assert "Alt:" not in out
    # the alternative text is in the picture lines only
    assert out.count("made-up") == 2
    assert all(line.startswith("  picture:") for line in out.splitlines() if "made-up" in line)


def test_an_update_without_an_id_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    serve(monkeypatch, [{"channel_post": FIXTURE["channel_post"]}])
    code, out, _ = execute(dry_run=True)
    assert (code, out) == (0, "update ?: skipped (no update_id)\n")


def test_a_post_that_cannot_be_split_says_so_for_that_network_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    serve(monkeypatch, [FIXTURE], max_characters=10)
    code, out, err = execute(dry_run=True)
    assert (code, err) == (0, "")
    lines = out.splitlines()
    assert lines[:3] == [
        "message 42",
        "Mastodon (0 parts)",
        "  cannot be relayed: the reserve leaves no room: 11 of 10",
    ]
    assert lines[3] == "Bluesky (2 parts)"


def test_bluesky_cannot_relay_says_so_for_that_network_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    serve(monkeypatch, [FIXTURE])

    def refuse(blocks: object) -> list[object]:
        raise ValueError("too much")

    monkeypatch.setattr(command, "bluesky_parts", refuse)
    code, out, _ = execute(dry_run=True)
    assert code == 0
    assert out.endswith("Bluesky (0 parts)\n  cannot be relayed: too much\n")
    assert "Mastodon (2 parts)" in out


def test_the_dry_run_posts_nothing_and_confirms_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    seen = serve(monkeypatch, [FIXTURE, FORWARD])
    assert execute(dry_run=True)[0] == 0
    poll = ("POST", "api.telegram.org", f"/bot{BOT_TOKEN}/getUpdates")
    assert [(r.method, r.url.host, r.url.path) for r in seen] == [
        poll,
        poll,
        poll,
        ("GET", "social.example", "/api/v2/instance"),
    ]
    assert "Authorization" not in seen[3].headers


POLL_BODY = {"offset": 0, "timeout": 0, "allowed_updates": ["channel_post"]}


def post(number: int) -> dict[str, Any]:
    update: dict[str, Any] = json.loads(json.dumps(FIXTURE))
    update["update_id"] = number
    update["channel_post"]["message_id"] = 100 + number
    return update


def serve_polls(
    monkeypatch: pytest.MonkeyPatch, answers: Callable[[int], list[dict[str, Any]]]
) -> list[httpx.Request]:
    """Telegram answers poll number n (from 1) with `answers(n)`."""
    count = 0

    def answer(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return httpx.Response(200, json={"ok": True, "result": answers(count)})

    return serve(monkeypatch, [], telegram_answer=answer)


def telegram_polls(seen: list[httpx.Request]) -> list[httpx.Request]:
    return [r for r in seen if r.url.host == "api.telegram.org"]


def test_a_growing_answer_is_merged_and_printed_in_update_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    rounds = {1: [post(3)], 2: [post(3), post(1), post(2)], 3: [post(1), post(2), post(3)]}
    seen = serve_polls(monkeypatch, lambda n: rounds.get(n, rounds[3]))
    sleeps: list[float] = []
    code, out, err = execute(dry_run=True, sleeps=sleeps)
    assert (code, err) == (0, "")
    assert [line for line in out.splitlines() if line.startswith("message")] == [
        "message 101",
        "message 102",
        "message 103",
    ]
    assert len(telegram_polls(seen)) == 4
    assert sleeps == [1, 1, 1]


def test_an_unchanging_answer_takes_three_polls_two_pauses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    seen = serve_polls(monkeypatch, lambda n: [post(1)])
    sleeps: list[float] = []
    code, out, _ = execute(dry_run=True, sleeps=sleeps)
    assert code == 0
    assert len(telegram_polls(seen)) == 3
    assert sleeps == [1, 1]
    assert out.count("message 101\n") == 1


def test_an_empty_answer_takes_two_polls_one_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    seen = serve_polls(monkeypatch, lambda n: [])
    sleeps: list[float] = []
    assert execute(dry_run=True, sleeps=sleeps) == (0, "", "")
    assert len(telegram_polls(seen)) == 2
    assert sleeps == [1]


def test_the_dry_run_polls_at_most_five_times(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    seen = serve_polls(monkeypatch, lambda n: [post(i) for i in range(1, n + 1)])
    sleeps: list[float] = []
    code, out, _ = execute(dry_run=True, sleeps=sleeps)
    assert code == 0
    assert len(telegram_polls(seen)) == 5
    assert sleeps == [1, 1, 1, 1]
    assert out.count("message ") == 5


def test_a_new_update_resets_the_count_of_quiet_polls(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    rounds = {1: [post(1)], 2: [post(1)], 3: [post(1), post(2)]}
    seen = serve_polls(monkeypatch, lambda n: rounds.get(n, rounds[3]))
    assert execute(dry_run=True)[0] == 0
    assert len(telegram_polls(seen)) == 5


def test_every_poll_asks_with_offset_zero_and_confirms_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    seen = serve_polls(monkeypatch, lambda n: [post(n)] if n < 3 else [post(1), post(2)])
    assert execute(dry_run=True)[0] == 0
    polls = telegram_polls(seen)
    assert len(polls) >= 3
    assert all(json.loads(r.content) == POLL_BODY for r in polls)


def test_updates_without_an_id_are_skipped_once_each_from_the_last_poll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    nameless = {"channel_post": FIXTURE["channel_post"]}
    seen = serve_polls(monkeypatch, lambda n: [nameless, post(1)])
    code, out, _ = execute(dry_run=True)
    assert code == 0
    assert len(telegram_polls(seen)) == 3
    assert out.count("update ?: skipped (no update_id)\n") == 1


def test_one_part_says_part_and_the_rest_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    short = json.loads(json.dumps(FIXTURE))
    short["channel_post"]["text"] = "Short."
    short["channel_post"]["entities"] = []
    serve(monkeypatch, [short])
    _, out, _ = execute(dry_run=True)
    assert "Mastodon (1 part)\n" in out
    assert "Bluesky (1 part)\n" in out
    assert "(1 parts)" not in out


def test_the_default_pause_is_a_real_sleep() -> None:
    assert command.PAUSE == 1
    assert inspect.signature(command.dry_run).parameters["sleep"].default is time.sleep


def test_the_dry_run_asks_mastodon_once_for_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    seen = serve(monkeypatch, [FIXTURE, FIXTURE])
    execute(dry_run=True)
    assert [r.url.host for r in seen].count("social.example") == 1


def test_the_dry_run_without_posts_asks_mastodon_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    seen = serve(monkeypatch, [FORWARD])
    code, out, _ = execute(dry_run=True)
    assert code == 0
    assert out == "update 8: skipped (forward)\n"
    assert {r.url.host for r in seen} == {"api.telegram.org"}


def test_the_dry_run_uses_the_channel_name_too(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    monkeypatch.setenv("TELEGRAM_CHANNEL", "@AChannel")
    update = json.loads(json.dumps(FIXTURE))
    update["channel_post"]["chat"]["username"] = "AChannel"
    serve(monkeypatch, [update])
    code, out, _ = execute(dry_run=True)
    assert code == 0
    assert out.startswith("message 42\n")


def test_a_telegram_error_ends_the_dry_run_with_1(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    serve(
        monkeypatch,
        [],
        telegram_answer=lambda _: httpx.Response(
            409, json={"ok": False, "error_code": 409, "description": "Conflict"}
        ),
    )
    code, out, err = execute(dry_run=True)
    assert (code, out) == (1, "")
    assert err == "taaada: error: Telegram answered 409: Conflict\n"


def test_a_mastodon_error_ends_the_dry_run_with_1(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.telegram.org":
            return httpx.Response(200, json={"ok": True, "result": [FIXTURE]})
        return httpx.Response(404, json={"error": "gone"})

    monkeypatch.setattr(
        command, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(handler))
    )
    code, _, err = execute(dry_run=True)
    assert code == 1
    assert err == "taaada: error: Mastodon answered 404: gone\n"


def test_no_token_is_in_any_output(monkeypatch: pytest.MonkeyPatch) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    serve(monkeypatch, [FIXTURE], telegram_answer=None)
    _, out, err = execute(dry_run=True)
    for secret in SECRETS:
        assert secret not in out + err


# --- the real run


class FakeRelay:
    """Stands in for `Relay`: records how it was built and what it was asked to do."""

    built: list[dict[str, Any]] = []
    on_run: Callable[[Callable[[], bool]], None] | None = None
    fail_with: Exception | None = None

    def __init__(self, **kwargs: Any) -> None:
        if FakeRelay.fail_with is not None:
            raise FakeRelay.fail_with
        FakeRelay.built.append(kwargs)

    def run(self, stop: Callable[[], bool]) -> None:
        assert FakeRelay.on_run is not None
        FakeRelay.on_run(stop)


@pytest.fixture
def fake_relay(monkeypatch: pytest.MonkeyPatch) -> type[FakeRelay]:
    FakeRelay.built = []
    FakeRelay.on_run = None
    FakeRelay.fail_with = None
    monkeypatch.setattr(command, "Relay", FakeRelay)
    serve(monkeypatch, [])
    return FakeRelay


def test_the_real_run_builds_the_relay_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, fake_relay: type[FakeRelay]
) -> None:
    environment(monkeypatch)
    fake_relay.on_run = lambda stop: None
    code, out, err = execute()
    assert (code, out, err) == (0, "", "")
    (kwargs,) = fake_relay.built
    assert set(kwargs) == {
        "telegram",
        "mastodon",
        "bluesky",
        "channel",
        "owner_id",
        "state_path",
        "now",
        "sleep",
        "log",
    }
    assert isinstance(kwargs["telegram"], TelegramClient)
    assert isinstance(kwargs["mastodon"], MastodonClient)
    assert isinstance(kwargs["bluesky"], BlueskyClient)
    assert kwargs["channel"] == CHANNEL
    assert kwargs["owner_id"] == 42
    assert kwargs["state_path"] == Path("state.json")
    assert kwargs["now"] is time.time
    assert kwargs["sleep"] is time.sleep


def test_the_channel_may_be_a_name(
    monkeypatch: pytest.MonkeyPatch, fake_relay: type[FakeRelay]
) -> None:
    environment(monkeypatch)
    monkeypatch.setenv("TELEGRAM_CHANNEL", "@AChannel")
    fake_relay.on_run = lambda stop: None
    assert execute()[0] == 0
    assert fake_relay.built[0]["channel"] == "@AChannel"


def test_the_real_run_logs_one_flushed_line_to_standard_error(
    monkeypatch: pytest.MonkeyPatch, fake_relay: type[FakeRelay]
) -> None:
    environment(monkeypatch)
    fake_relay.on_run = lambda stop: fake_relay.built[0]["log"]("poll failed")
    code, out, err = execute()
    assert (code, out, err) == (0, "", "poll failed\n")


def test_the_log_flushes_every_line(
    monkeypatch: pytest.MonkeyPatch, fake_relay: type[FakeRelay]
) -> None:
    environment(monkeypatch)

    class Recording(StringIO):
        flushes = 0

        def flush(self) -> None:
            Recording.flushes += 1

    fake_relay.on_run = lambda stop: fake_relay.built[0]["log"]("a line")
    assert command.run(arguments(False), out=StringIO(), err=Recording()) == 0
    assert Recording.flushes >= 1


@pytest.mark.parametrize("name", ["SIGTERM", "SIGINT"])
def test_a_signal_sets_the_flag_and_the_run_ends_with_0(
    monkeypatch: pytest.MonkeyPatch, fake_relay: type[FakeRelay], name: str
) -> None:
    environment(monkeypatch)
    seen: list[bool] = []

    def run(stop: Callable[[], bool]) -> None:
        seen.append(stop())
        signal.raise_signal(getattr(signal, name))
        seen.append(stop())

    fake_relay.on_run = run
    before = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT))
    assert execute()[0] == 0
    assert seen == [False, True]
    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)) == before


def test_a_state_error_at_start_is_exit_1_with_its_message(
    monkeypatch: pytest.MonkeyPatch, fake_relay: type[FakeRelay]
) -> None:
    environment(monkeypatch)
    fake_relay.fail_with = StateError("state.json: cannot be read")
    code, out, err = execute()
    assert (code, out) == (1, "")
    assert err == "taaada: error: state.json: cannot be read\n"


def test_a_corrupt_state_file_stops_the_real_relay_at_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    environment(monkeypatch)
    state = tmp_path / "state.json"
    state.write_text("not json", encoding="utf-8")
    monkeypatch.setenv("TAAADA_STATE", str(state))
    serve(monkeypatch, [])
    code, _, err = execute()
    assert code == 1
    assert err.startswith(f"taaada: error: {state}: ")


def test_the_real_relay_stops_when_the_flag_is_set(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    environment(monkeypatch)
    monkeypatch.setenv("TAAADA_STATE", str(tmp_path / "state.json"))
    monkeypatch.setattr(time, "sleep", lambda seconds: None)

    def telegram_answer(request: httpx.Request) -> httpx.Response:
        signal.raise_signal(signal.SIGTERM)
        return httpx.Response(200, json={"ok": True, "result": []})

    seen = serve(monkeypatch, [], telegram_answer=telegram_answer)
    code, out, err = execute()
    assert (code, out, err) == (0, "", "")
    assert {r.url.host for r in seen} == {"api.telegram.org"}
    for secret in SECRETS:
        assert secret not in out + err


def test_a_default_run_writes_to_the_real_streams(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    environment(monkeypatch, DRY_VARIABLES)
    serve(monkeypatch, [FORWARD])
    assert command.run(arguments(True), sleep=lambda seconds: None) == 0
    captured = capsys.readouterr()
    assert captured.out == "update 8: skipped (forward)\n"
    environment(monkeypatch, ())
    assert command.run(arguments(True)) == 2
    assert "TELEGRAM_BOT_TOKEN" in capsys.readouterr().err


def test_the_default_http_client_is_an_httpx_client() -> None:
    client = command.http_client()
    assert isinstance(client, httpx.Client)
    client.close()


# --- the command line


def test_the_parser_knows_dry_run() -> None:
    parser = argparse.ArgumentParser()
    command.add_arguments(parser)
    assert parser.parse_args([]).dry_run is False
    assert parser.parse_args(["--dry-run"]).dry_run is True


def test_taaada_relay_help_works(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["relay", "--help"])
    assert exit_info.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    assert text.startswith("usage: taaada relay [-h] [--dry-run]")
    assert "--dry-run" in text


def test_taaada_relay_is_wired_to_the_command(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[bool] = []

    def fake_run(args: argparse.Namespace) -> int:
        calls.append(args.dry_run)
        return 0

    monkeypatch.setattr(command, "run", fake_run)
    assert cli.main(["relay", "--dry-run"]) == 0
    assert calls == [True]
