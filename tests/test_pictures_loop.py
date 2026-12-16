"""Tests for pictures in `relay.loop`: the first part of a post carries the picture, each network
on its own; too large, refused, not yet possible; the album report; the kinds of report kept.
Telegram and the networks are stand-ins (`loop_rig.py`); no test sleeps or reaches the network."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from loop_rig import (
    BYTES,
    CHANNEL,
    DATE,
    FILE_ID,
    LONG,
    OWNER,
    TOKEN,
    A,
    B,
    C,
    Rig,
    channel_post,
    down,
    part_texts,
    rig,
)

from taaada.pictures import PictureKind
from taaada.relay.bluesky_api import (
    IMAGE_LIMIT,
    VIDEO_LIMIT,
    Blob,
    BlueskyError,
    Ref,
    images_embed,
    record_key,
    video_embed,
)
from taaada.relay.bluesky_api import PictureRefusedError as BlueskyPictureRefused
from taaada.relay.mastodon_api import MastodonError, MediaLimits, idempotency_key
from taaada.relay.mastodon_api import PictureRefusedError as MastodonPictureRefused
from taaada.telegram import FileRefusedError, FileTooLargeError, TelegramError

Update = dict[str, object]


@dataclass(frozen=True)
class Case:
    """A photo or a GIF: how Telegram sends it and what each network does with it."""

    name: str
    kind: PictureKind
    width: int
    height: int
    bluesky_upload: str
    mime: str
    embed: Callable[[Blob, str | None, int, int], dict[str, object]]
    mastodon_limit: str
    bluesky_limit: int


PHOTO = Case(
    "photo", PictureKind.PHOTO, 1052, 780, "photo", "image/jpeg", images_embed, "image", IMAGE_LIMIT
)
GIF = Case(
    "gif", PictureKind.GIF, 320, 138, "video", "video/mp4", video_embed, "video", VIDEO_LIMIT
)
CASES = [PHOTO, GIF]
NETWORKS = ["mastodon", "bluesky"]


def update_of(
    case: Case,
    update_id: int,
    message_id: int,
    caption: str = "",
    *,
    size: int | None = 9,
    album: bool = False,
) -> Update:
    """The channel post of a photo or a GIF as Telegram sends it (a GIF as `animation` with a
    `document` beside it)."""
    update = channel_post(update_id, message_id, "")
    message = update["channel_post"]
    assert isinstance(message, dict)
    del message["text"]
    entry: dict[str, object] = {"file_id": FILE_ID, "width": case.width, "height": case.height}
    if size is not None:
        entry["file_size"] = size
    if case.kind is PictureKind.PHOTO:
        message["photo"] = [{"file_id": "small", "width": 2, "height": 2, "file_size": 1}, entry]
    else:
        message["animation"] = entry
        message["document"] = dict(entry)
    if caption:
        message["caption"] = caption
    if album:
        message["media_group_id"] = "group-1"
    return update


def blob_embed(case: Case, number: int, alt: str | None, data: bytes = BYTES) -> dict[str, object]:
    """The embed of the `number`-th upload of the Bluesky stand-in."""
    blob = Blob(f"bafkreitest{number}", case.mime, len(data))
    return case.embed(blob, alt, case.width, case.height)


def new(tmp_path: Path, case: Case, caption: str = "", **more: object) -> Rig:
    r = rig(tmp_path)
    size = more.pop("size", 9)
    assert size is None or isinstance(size, int)
    album = more.pop("album", False)
    assert isinstance(album, bool)
    r.telegram.updates = [update_of(case, 10, 5, caption, size=size, album=album)]
    r.mastodon.limits = MediaLimits(image=10_000_000, video=10_000_000)
    return r


def to(r: Rig, network: str) -> list[str]:
    """The reports the owner got about `network`."""
    return [html for chat, html in r.telegram.sent if chat == OWNER and html.startswith(network)]


def uploads(r: Rig, network: str) -> list[object]:
    return list(r.mastodon.uploads if network == "mastodon" else r.bluesky.uploads)


def refuse(r: Rig, network: str) -> None:
    """The network refuses every picture for good."""
    if network == "mastodon":
        r.mastodon.upload_always = MastodonPictureRefused(
            "Mastodon answered 422: bad file", status=422, retryable=False
        )
    else:
        r.bluesky.upload_always = BlueskyPictureRefused(
            "Bluesky answered 400: bad file", status=400, retryable=False
        )


def posted_with_picture(r: Rig, network: str) -> bool:
    """Whether the first part of the post went to `network` with a picture."""
    if network == "mastodon":
        return r.mastodon.media[:1] != [None] and bool(r.mastodon.media)
    return r.bluesky.embeds[:1] != [None] and bool(r.bluesky.embeds)


def posted(r: Rig, network: str) -> int:
    return len(r.mastodon.posted if network == "mastodon" else r.bluesky.posted)


# --- a picture goes out with its post


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_text_and_picture_go_out_on_both_networks(tmp_path: Path, case: Case) -> None:
    r = new(tmp_path, case, "Hello\nAlt: A drum score")
    r.relay.step()
    assert r.telegram.loaded == [FILE_ID, FILE_ID]
    assert r.mastodon.uploads == [(BYTES, case.kind, "A drum score")]
    assert r.mastodon.posted == [("Hello", None, idempotency_key(CHANNEL, 5, 0))]
    assert r.mastodon.media == ["media1"]
    assert r.bluesky.uploads == [(case.bluesky_upload, BYTES)]
    assert [p[0].text for p in r.bluesky.posted] == ["Hello"]
    assert r.bluesky.posted[0][2] == record_key(DATE, 5, 0)
    assert r.bluesky.embeds == [blob_embed(case, 1, "A drum score")]
    assert r.telegram.sent == []
    assert r.state().offset == 11 and r.state().posts == {}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_picture_without_an_alt_line_goes_out_without_alternative_text(
    tmp_path: Path, case: Case
) -> None:
    r = new(tmp_path, case, "Hello")
    r.relay.step()
    assert r.mastodon.uploads == [(BYTES, case.kind, None)]
    assert r.bluesky.embeds == [blob_embed(case, 1, None)]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
@pytest.mark.parametrize("caption", ["", "Alt: A drum score", "  \n Alt:"])
def test_a_picture_alone_is_one_part_with_empty_text(
    tmp_path: Path, case: Case, caption: str
) -> None:
    r = new(tmp_path, case, caption)
    r.relay.step()
    alt = "A drum score" if "drum" in caption else None
    assert r.mastodon.posted == [("", None, idempotency_key(CHANNEL, 5, 0))]
    assert r.mastodon.media == ["media1"]
    assert r.mastodon.uploads == [(BYTES, case.kind, alt)]
    [(part, created_at, rkey, root, parent)] = r.bluesky.posted
    assert (part.text, part.facets) == ("", [])
    assert (created_at, rkey, root, parent) == (
        "2023-11-14T22:13:20Z",
        record_key(DATE, 5, 0),
        None,
        None,
    )
    assert r.bluesky.embeds == [blob_embed(case, 1, alt)]
    assert r.telegram.sent == []
    assert r.state().offset == 11 and r.state().posts == {}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_thread_carries_the_picture_on_its_first_part_only(tmp_path: Path, case: Case) -> None:
    r = new(tmp_path, case, f"{LONG}\nAlt: A drum score")
    r.relay.step()
    expected = part_texts([A, B, C])
    assert [text for text, _, _ in r.mastodon.posted] == expected
    assert r.mastodon.media == ["media1", None, None]
    assert [p[0].text for p in r.bluesky.posted] == expected
    assert r.bluesky.embeds == [blob_embed(case, 1, "A drum score"), None, None]
    assert len(r.mastodon.uploads) == 1 and len(r.bluesky.uploads) == 1
    assert r.telegram.loaded == [FILE_ID, FILE_ID]
    assert r.state().posts == {}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_part_after_a_restart_loads_nothing_when_the_first_part_is_recorded(
    tmp_path: Path, case: Case
) -> None:
    r = new(tmp_path, case, LONG)
    r.mastodon.script = [None, down()]
    r.bluesky.script = [None, BlueskyError("Bluesky answered 503", status=503, retryable=True)]
    r.relay.step()
    assert r.telegram.loaded == [FILE_ID, FILE_ID]
    relay = r.restarted()
    r.clock.now += 61
    relay.step()
    assert r.telegram.loaded == [FILE_ID, FILE_ID]
    assert len(r.mastodon.uploads) == 1 and len(r.bluesky.uploads) == 1
    assert r.mastodon.media == ["media1", None, None]
    assert r.bluesky.embeds == [blob_embed(case, 1, None), None, None]
    assert r.state().posts == {}


def test_a_later_part_never_touches_the_picture_when_the_first_failed_nowhere(
    tmp_path: Path,
) -> None:
    r = new(tmp_path, PHOTO, LONG)
    r.relay.step()
    r.relay.step()
    assert r.telegram.loaded == [FILE_ID, FILE_ID]


def test_a_text_post_loads_nothing_and_never_asks_for_the_media_limits(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(1, 5, LONG)]
    r.relay.step()
    assert r.telegram.loaded == []
    assert r.mastodon.media_limit_calls == 0
    assert r.mastodon.uploads == [] and r.bluesky.uploads == []
    assert r.mastodon.media == [None, None, None] and r.bluesky.embeds == [None, None, None]


def test_the_media_limits_are_asked_when_first_needed_and_kept(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "one")
    r.telegram.updates = [update_of(PHOTO, 10, 5, "one"), update_of(GIF, 11, 6, "two")]
    r.relay.step()
    assert r.mastodon.media_limit_calls == 1
    assert len(r.mastodon.uploads) == 2


def test_a_text_post_after_a_picture_post_does_not_ask_again(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "one")
    r.telegram.updates = [update_of(PHOTO, 10, 5, "one"), channel_post(11, 6, "two")]
    r.relay.step()
    assert r.mastodon.media_limit_calls == 1
    assert r.mastodon.media == ["media1", None]


def test_a_limit_the_server_does_not_name_is_not_checked(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello", size=10**9)
    r.mastodon.limits = MediaLimits()
    r.relay.step()
    assert r.mastodon.media == ["media1"]
    assert to(r, "Mastodon") == []


def test_the_media_limits_that_cannot_be_asked_are_a_failure_of_the_part(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello")
    r.mastodon.limits_script = [down()]
    start = r.clock.now
    r.until("5")
    assert r.mastodon.media == ["media1"]
    assert r.mastodon.times == [start + 60]
    assert r.mastodon.media_limit_calls == 2


# --- Bluesky asks for the record first


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_record_found_on_bluesky_loads_and_uploads_nothing(tmp_path: Path, case: Case) -> None:
    r = new(tmp_path, case, "Hello")
    existing = Ref("at://did/app.bsky.feed.post/x", "cid-x")
    r.bluesky.records[record_key(DATE, 5, 0)] = existing
    r.relay.step()
    assert r.bluesky.found == [record_key(DATE, 5, 0)]
    assert r.bluesky.uploads == [] and r.bluesky.posted == []
    assert r.telegram.loaded == [FILE_ID]
    assert len(r.mastodon.uploads) == 1
    assert r.state().offset == 11
    assert to(r, "Bluesky") == []


def test_a_found_first_part_gives_no_album_report(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello", album=True)
    r.bluesky.records[record_key(DATE, 5, 0)] = Ref("at://did/app.bsky.feed.post/x", "cid-x")
    r.relay.step()
    assert to(r, "Bluesky") == []
    assert len(to(r, "Mastodon")) == 1


# --- too large


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
@pytest.mark.parametrize("network", NETWORKS)
@pytest.mark.parametrize("over", [0, 1], ids=["at the limit", "one byte over"])
def test_the_size_from_telegram_is_checked_before_loading(
    tmp_path: Path, case: Case, network: str, over: int
) -> None:
    mastodon_limit = 100 if case is PHOTO else 200
    limit = mastodon_limit if network == "mastodon" else case.bluesky_limit
    r = new(tmp_path, case, "Hello", size=limit + over)
    r.mastodon.limits = (
        MediaLimits(image=100, video=200) if network == "mastodon" else MediaLimits()
    )
    r.relay.step()
    other = "bluesky" if network == "mastodon" else "mastodon"
    assert posted(r, network) == 1 and posted(r, other) == 1
    assert posted_with_picture(r, other)
    assert len(uploads(r, other)) == 1
    if over == 0:
        assert uploads(r, network) != [] and posted_with_picture(r, network)
        assert r.telegram.sent == []
        assert r.telegram.loaded == [FILE_ID, FILE_ID]
        return
    assert uploads(r, network) == [] and not posted_with_picture(r, network)
    assert r.telegram.loaded == [FILE_ID]
    name = "Mastodon" if network == "mastodon" else "Bluesky"
    assert to(r, name) == [
        f'{name}: the post "Hello" goes out without its picture: '
        f"too large ({limit + 1} bytes, the limit is {limit} bytes)"
    ]
    assert to(r, "Mastodon" if network == "bluesky" else "Bluesky") == []
    assert r.state().offset == 11 and r.state().posts == {}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
@pytest.mark.parametrize("over", [0, 1], ids=["at the limit", "one byte over"])
def test_the_size_of_the_loaded_bytes_is_checked_when_telegram_names_none_mastodon(
    tmp_path: Path, case: Case, over: int
) -> None:
    limit = 100 if case is PHOTO else 200
    r = new(tmp_path, case, "Hello", size=None)
    r.mastodon.limits = MediaLimits(image=100, video=200)
    r.telegram.files[FILE_ID] = b"x" * (limit + over)
    r.relay.step()
    assert r.telegram.loaded == [FILE_ID, FILE_ID]
    assert len(r.bluesky.uploads) == 1
    if over == 0:
        assert len(r.mastodon.uploads) == 1 and r.mastodon.media == ["media1"]
        assert to(r, "Mastodon") == []
    else:
        assert r.mastodon.uploads == [] and r.mastodon.media == [None]
        assert to(r, "Mastodon") == [
            'Mastodon: the post "Hello" goes out without its picture: '
            f"too large ({limit + 1} bytes, the limit is {limit} bytes)"
        ]


@pytest.mark.parametrize("over", [0, 1], ids=["at the limit", "one byte over"])
def test_the_size_of_the_loaded_bytes_is_checked_when_telegram_names_none_bluesky_photo(
    tmp_path: Path, over: int
) -> None:
    r = new(tmp_path, PHOTO, "Hello", size=None)
    r.mastodon.limits = MediaLimits()
    r.telegram.files[FILE_ID] = b"x" * (IMAGE_LIMIT + over)
    r.relay.step()
    assert r.telegram.loaded == [FILE_ID, FILE_ID]
    if over == 0:
        assert len(r.bluesky.uploads) == 1 and to(r, "Bluesky") == []
    else:
        assert r.bluesky.uploads == [] and r.bluesky.embeds == [None]
        assert to(r, "Bluesky") == [
            'Bluesky: the post "Hello" goes out without its picture: '
            f"too large ({IMAGE_LIMIT + 1} bytes, the limit is {IMAGE_LIMIT} bytes)"
        ]


@pytest.mark.parametrize("over", [0, 1], ids=["at the limit", "one byte over"])
def test_the_size_of_the_loaded_bytes_is_checked_when_telegram_names_none_bluesky_gif(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, over: int
) -> None:
    monkeypatch.setattr("taaada.relay.loop.VIDEO_LIMIT", 50)
    r = new(tmp_path, GIF, "Hello", size=None)
    r.mastodon.limits = MediaLimits()
    r.telegram.files[FILE_ID] = b"x" * (50 + over)
    r.relay.step()
    if over == 0:
        assert len(r.bluesky.uploads) == 1 and to(r, "Bluesky") == []
    else:
        assert r.bluesky.uploads == [] and r.bluesky.embeds == [None]
        assert len(to(r, "Bluesky")) == 1


def test_a_photo_is_checked_against_the_image_limit_and_a_gif_against_the_video_limit(
    tmp_path: Path,
) -> None:
    (tmp_path / "p").mkdir()
    (tmp_path / "g").mkdir()
    photo = new(tmp_path / "p", PHOTO, "Hello", size=150)
    photo.mastodon.limits = MediaLimits(image=100, video=200)
    photo.relay.step()
    assert photo.mastodon.uploads == [] and len(to(photo, "Mastodon")) == 1
    gif = new(tmp_path / "g", GIF, "Hello", size=150)
    gif.mastodon.limits = MediaLimits(image=100, video=200)
    gif.relay.step()
    assert len(gif.mastodon.uploads) == 1 and to(gif, "Mastodon") == []


def test_a_gif_over_the_image_limit_of_bluesky_is_not_too_large(tmp_path: Path) -> None:
    r = new(tmp_path, GIF, "Hello", size=IMAGE_LIMIT + 1)
    r.relay.step()
    assert len(r.bluesky.uploads) == 1 and r.telegram.sent == []


@pytest.mark.parametrize("network", NETWORKS)
def test_a_file_telegram_calls_too_large_goes_without_the_picture(
    tmp_path: Path, network: str
) -> None:
    r = new(tmp_path, PHOTO, "Hello", size=1234)
    r.telegram.load_always = FileTooLargeError(f"too big {TOKEN} {FILE_ID}", error_code=400)
    r.relay.step()
    assert r.mastodon.uploads == [] and r.bluesky.uploads == []
    assert r.mastodon.media == [None] and r.bluesky.embeds == [None]
    assert [p[0] for p in r.mastodon.posted] == ["Hello"]
    [first] = to(r, "Mastodon" if network == "mastodon" else "Bluesky")
    name = "Mastodon" if network == "mastodon" else "Bluesky"
    assert first == (
        f'{name}: the post "Hello" goes out without its picture: '
        "too large (1234 bytes, Telegram hands out no file over 20 MB)"
    )
    assert r.state().offset == 11


def test_a_too_large_file_of_unknown_size_is_named_without_a_size(tmp_path: Path) -> None:
    r = new(tmp_path, GIF, "Hello", size=None)
    r.telegram.load_always = FileTooLargeError("too big")
    r.relay.step()
    assert to(r, "Bluesky") == [
        'Bluesky: the post "Hello" goes out without its picture: '
        "too large (Telegram hands out no file over 20 MB)"
    ]


# --- refused for good


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
@pytest.mark.parametrize("network", NETWORKS)
def test_one_network_refusing_the_picture_does_not_keep_it_from_the_other(
    tmp_path: Path, case: Case, network: str
) -> None:
    r = new(tmp_path, case, "Hello\nAlt: A drum score")
    refuse(r, network)
    r.relay.step()
    other = "bluesky" if network == "mastodon" else "mastodon"
    assert posted(r, network) == 1 and posted(r, other) == 1
    assert not posted_with_picture(r, network)
    assert posted_with_picture(r, other)
    name = "Mastodon" if network == "mastodon" else "Bluesky"
    answer = (
        "Mastodon answered 422: bad file"
        if network == "mastodon"
        else ("Bluesky answered 400: bad file")
    )
    assert to(r, name) == [
        f'{name}: the post "Hello" goes out without its picture: refused ({answer})'
    ]
    assert to(r, "Bluesky" if network == "mastodon" else "Mastodon") == []
    assert r.state().offset == 11 and r.state().posts == {}
    assert r.state().offset == 11


@pytest.mark.parametrize("network", NETWORKS)
def test_a_refused_picture_does_not_end_in_the_handler_that_gives_the_post_up(
    tmp_path: Path, network: str
) -> None:
    r = new(tmp_path, PHOTO, LONG)
    refuse(r, network)
    r.relay.step()
    assert posted(r, network) == 3
    assert len(to(r, "Mastodon" if network == "mastodon" else "Bluesky")) == 1
    assert not any("gave up" in line for line in r.logs)


def test_a_file_telegram_refuses_for_good_goes_without_the_picture(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello")
    r.telegram.load_always = FileRefusedError(f"gone {TOKEN} {FILE_ID}", error_code=400)
    r.relay.step()
    assert r.mastodon.media == [None] and r.bluesky.embeds == [None]
    for name in ("Mastodon", "Bluesky"):
        assert to(r, name) == [
            f'{name}: the post "Hello" goes out without its picture: '
            "refused (Telegram would not hand out the file, HTTP 400)"
        ]
    assert r.state().offset == 11


def test_a_file_telegram_refuses_without_a_code_names_no_code(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello")
    r.telegram.load_always = FileRefusedError("gone")
    r.relay.step()
    assert to(r, "Mastodon") == [
        'Mastodon: the post "Hello" goes out without its picture: '
        "refused (Telegram would not hand out the file)"
    ]


# --- not yet possible


@pytest.mark.parametrize("network", NETWORKS)
def test_a_load_that_fails_is_retried_on_the_schedule(tmp_path: Path, network: str) -> None:
    r = new(tmp_path, PHOTO, "Hello")
    start = r.clock.now
    boom = TelegramError(f"could not reach Telegram {TOKEN} {FILE_ID}", error_code=502)
    r.telegram.load_script = [boom] if network == "mastodon" else [None, boom]
    r.until("5")
    times = r.mastodon.times if network == "mastodon" else r.bluesky.times
    assert [t - start for t in times] == [60]
    assert r.mastodon.media == ["media1"] and len(r.bluesky.uploads) == 1
    assert r.telegram.loaded == [FILE_ID] * 3
    name = "Mastodon" if network == "mastodon" else "Bluesky"
    assert to(r, name) == [
        f'{name}: the post "Hello" could not be posted, trying again: '
        "could not load the picture from Telegram (HTTP 502)"
    ]
    assert len(r.telegram.sent) == 1


def test_a_load_failure_without_a_code_names_none(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello")
    r.telegram.load_script = [TelegramError("could not reach Telegram: ReadTimeout")]
    r.relay.step()
    assert to(r, "Mastodon") == [
        'Mastodon: the post "Hello" could not be posted, trying again: '
        "could not load the picture from Telegram"
    ]


def test_a_load_that_never_works_is_given_up_after_24_hours(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello")
    r.telegram.load_always = TelegramError("could not reach Telegram", error_code=502)
    start = r.clock.now
    r.relay.step()
    while r.state().offset == 0:
        r.clock.now += 300
        r.relay.step()
        assert r.clock.now < start + 2 * 86_400
    assert r.clock.now >= start + 86_400
    assert r.mastodon.posted == [] and r.bluesky.posted == []
    for name in ("Mastodon", "Bluesky"):
        failed, gave_up = to(r, name)
        assert "trying again" in failed
        assert gave_up == (
            f'{name}: the post "Hello" given up, it will not be posted: '
            "could not load the picture from Telegram (HTTP 502)"
        )
    assert r.state().offset == 11


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_failed_mastodon_upload_is_retried_and_posted_once(tmp_path: Path, case: Case) -> None:
    r = new(tmp_path, case, "Hello")
    r.mastodon.upload_script = [down(), down(429, retry_after=600)]
    start = r.clock.now
    r.until("5")
    assert r.mastodon.media == ["media1"]
    assert len(r.mastodon.posted) == 1
    assert r.telegram.loaded == [FILE_ID] * 4
    assert r.mastodon.times == [start + 60 + 600]
    assert [m for m in to(r, "Mastodon")].count(
        'Mastodon: the post "Hello" could not be posted, trying again: Mastodon answered 5xx'
    ) == 1


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_failed_bluesky_upload_is_retried_and_posted_once(tmp_path: Path, case: Case) -> None:
    r = new(tmp_path, case, "Hello")
    r.bluesky.upload_script = [
        BlueskyError("Bluesky answered 503", status=503, retryable=True),
        BlueskyError("Bluesky answered 503", status=503, retryable=True),
    ]
    r.until("5")
    assert len(r.bluesky.posted) == 1
    assert r.bluesky.embeds == [blob_embed(case, 1, None)]
    assert r.bluesky.found == [record_key(DATE, 5, 0)] * 3
    assert r.telegram.loaded == [FILE_ID] * 4


def test_processing_over_time_is_a_failure_of_the_part_not_a_refusal(tmp_path: Path) -> None:
    r = new(tmp_path, GIF, "Hello")
    r.mastodon.upload_script = [
        MastodonError(
            "Mastodon was still processing the picture after 2 minutes",
            reason="processing took longer than 2 minutes",
            retryable=True,
        )
    ]
    r.until("5")
    assert r.mastodon.media == ["media1"]
    assert not any("refused" in html for _, html in r.telegram.sent)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_a_failed_mastodon_post_loads_and_uploads_again_and_posts_once(
    tmp_path: Path, case: Case
) -> None:
    r = new(tmp_path, case, "Hello")
    r.mastodon.script = [down()]
    r.until("5")
    assert len(r.mastodon.uploads) == 2
    assert r.mastodon.posted == [("Hello", None, idempotency_key(CHANNEL, 5, 0))]
    assert r.mastodon.media == ["media2"]
    assert r.telegram.loaded == [FILE_ID] * 3


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
@pytest.mark.parametrize("restart", [False, True], ids=["same process", "after a restart"])
def test_a_failed_bluesky_post_loads_and_uploads_again_and_posts_once(
    tmp_path: Path, case: Case, restart: bool
) -> None:
    r = new(tmp_path, case, "Hello")
    r.bluesky.script = [BlueskyError("Bluesky answered 503", status=503, retryable=True)]
    r.relay.step()
    assert len(r.bluesky.uploads) == 1 and r.bluesky.posted == []
    relay = r.restarted() if restart else r.relay
    r.clock.now += 61
    relay.step()
    assert len(r.bluesky.uploads) == 2
    assert [p[2] for p in r.bluesky.posted] == [record_key(DATE, 5, 0)]
    assert r.bluesky.embeds == [blob_embed(case, 2, None)]
    assert r.telegram.loaded == [FILE_ID] * 3
    assert r.state().posts == {}


def test_a_telegram_error_from_a_load_never_escapes_the_loop(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello")
    for error in (
        TelegramError("x"),
        TelegramError("x", error_code=500),
        FileTooLargeError("x"),
        FileRefusedError("x"),
    ):
        r.telegram.load_always = error
        r.relay.step()


# --- a post without text and a picture that cannot go out


CANNOT = [
    pytest.param("over", id="too large"),
    pytest.param("refused", id="refused"),
    pytest.param("too_big_file", id="telegram too large"),
    pytest.param("refused_file", id="telegram refuses"),
]


def make_it_fail(r: Rig, network: str, how: str) -> None:
    """The picture cannot go out on `network` (and, for Telegram's answers, on any)."""
    if how == "over":
        if network == "mastodon":
            r.mastodon.limits = MediaLimits(image=5, video=5)
        else:
            r.telegram.updates = [
                update_of(PHOTO, 10, 5, "Alt: A drum score", size=IMAGE_LIMIT + 1)
            ]
    elif how == "refused":
        refuse(r, network)
    elif how == "too_big_file":
        r.telegram.load_always = FileTooLargeError("too big")
    else:
        r.telegram.load_always = FileRefusedError("gone", error_code=400)


@pytest.mark.parametrize("how", CANNOT)
@pytest.mark.parametrize("network", NETWORKS)
def test_no_text_and_no_picture_gives_the_post_up_there_with_one_report(
    tmp_path: Path, network: str, how: str
) -> None:
    r = new(tmp_path, PHOTO, "Alt: A drum score")
    make_it_fail(r, network, how)
    r.relay.step()
    name = "Mastodon" if network == "mastodon" else "Bluesky"
    mine = to(r, name)
    assert len(mine) == 1
    assert mine[0].startswith(
        f'{name}: the picture without text ("A drum score") was not posted, because the post '
        "has no text to go out without its picture: "
    )
    assert len(r.telegram.sent) == (1 if how in ("over", "refused") else 2)
    assert posted(r, network) == 0
    assert r.state().offset == 11
    assert not any(f"network={network}" in line and "relayed" in line for line in r.logs)
    assert any(f"gave up message_id=5 network={network}" in line for line in r.logs)
    if how in ("over", "refused"):
        other = "bluesky" if network == "mastodon" else "mastodon"
        assert posted(r, other) == 1 and posted_with_picture(r, other)


@pytest.mark.parametrize(
    ("how", "reason"),
    [
        ("over", "too large (6 bytes, the limit is 5 bytes)"),
        ("refused", "refused (Mastodon answered 422: bad file)"),
        ("too_big_file", "too large (9 bytes, Telegram hands out no file over 20 MB)"),
        ("refused_file", "refused (Telegram would not hand out the file, HTTP 400)"),
    ],
)
def test_the_report_of_a_post_given_up_for_want_of_text_says_why(
    tmp_path: Path, how: str, reason: str
) -> None:
    r = new(tmp_path, PHOTO, "Alt: A drum score", size=6 if how == "over" else 9)
    r.mastodon.limits = MediaLimits(image=5 if how == "over" else 10_000_000, video=5)
    if how != "over":
        make_it_fail(r, "mastodon", how)
    r.relay.step()
    assert to(r, "Mastodon")[0] == (
        'Mastodon: the picture without text ("A drum score") was not posted, because the post '
        f"has no text to go out without its picture: {reason}"
    )


def test_a_picture_without_text_and_without_alt_is_named_plainly(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "")
    refuse(r, "mastodon")
    r.relay.step()
    assert to(r, "Mastodon") == [
        "Mastodon: the picture without text was not posted, because the post has no text to "
        "go out without its picture: refused (Mastodon answered 422: bad file)"
    ]


def test_the_alt_in_a_report_is_cut_to_the_start(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Alt: " + "y" * 200)
    refuse(r, "mastodon")
    r.relay.step()
    [html] = to(r, "Mastodon")
    assert "y" * 60 in html and "y" * 61 not in html


def test_a_picture_that_cannot_go_out_with_text_goes_on_with_the_text_and_one_report(
    tmp_path: Path,
) -> None:
    r = new(tmp_path, PHOTO, "Hello")
    refuse(r, "mastodon")
    r.relay.step()
    assert [p[0] for p in r.mastodon.posted] == ["Hello"]
    assert len(r.telegram.sent) == 1


def test_a_post_given_up_for_want_of_text_waits_for_nothing_else_on_that_network(
    tmp_path: Path,
) -> None:
    r = new(tmp_path, PHOTO, "")
    refuse(r, "mastodon")
    r.telegram.updates = [update_of(PHOTO, 10, 5, ""), channel_post(11, 6, "next")]
    r.relay.step()
    assert [p[0] for p in r.mastodon.posted] == ["next"]
    assert r.state().offset == 12


# --- the album


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_an_album_gets_one_report_per_network_that_sent_the_picture(
    tmp_path: Path, case: Case
) -> None:
    r = new(tmp_path, case, "Hello", album=True)
    r.relay.step()
    for name in ("Mastodon", "Bluesky"):
        assert to(r, name) == [
            f'{name}: the post "Hello" went out with its first picture only: '
            "the other pictures of the album are not relayed"
        ]
    assert len(r.telegram.sent) == 2


def test_an_album_report_comes_once_for_a_thread(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, LONG, album=True)
    r.relay.step()
    assert len(to(r, "Mastodon")) == 1 and len(to(r, "Bluesky")) == 1


def test_an_album_picture_alone_is_reported_too(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Alt: A drum score", album=True)
    r.relay.step()
    assert to(r, "Mastodon") == [
        'Mastodon: the picture without text ("A drum score") went out with its first picture '
        "only: the other pictures of the album are not relayed"
    ]


@pytest.mark.parametrize("network", NETWORKS)
def test_there_is_no_album_report_where_the_picture_did_not_go_out(
    tmp_path: Path, network: str
) -> None:
    r = new(tmp_path, PHOTO, "Hello", album=True)
    refuse(r, network)
    r.relay.step()
    name = "Mastodon" if network == "mastodon" else "Bluesky"
    other = "Bluesky" if network == "mastodon" else "Mastodon"
    assert len(to(r, name)) == 1 and "refused" in to(r, name)[0]
    assert to(r, other) == [
        f'{other}: the post "Hello" went out with its first picture only: '
        "the other pictures of the album are not relayed"
    ]


def test_there_is_no_album_report_for_a_post_without_an_album(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello")
    r.relay.step()
    assert r.telegram.sent == []


def test_there_is_no_album_report_for_a_text_post(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(1, 5, "Hello")]
    r.relay.step()
    assert r.telegram.sent == []


def test_the_album_report_is_not_repeated_after_a_restart(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, LONG, album=True)
    r.mastodon.script = [None, down()]
    r.relay.step()
    assert len(to(r, "Mastodon")) == 2
    relay = r.restarted()
    r.clock.now += 61
    relay.step()
    assert len(to(r, "Mastodon")) == 2
    assert r.state().posts == {}


def test_an_album_report_that_cannot_be_sent_is_only_logged(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello", album=True)
    r.telegram.send_fails = True
    r.relay.step()
    assert r.state().offset == 11
    assert any("report" in line and "not sent" in line for line in r.logs)
    assert len(r.mastodon.posted) == 1


def test_the_album_is_remembered_across_a_restart_before_the_first_part_is_sent(
    tmp_path: Path,
) -> None:
    r = new(tmp_path, PHOTO, "Hello", album=True)
    r.mastodon.script = [down()]
    r.relay.step()
    assert r.state().posts[5].album is True
    r.telegram.updates = []
    relay = r.restarted()
    r.clock.now += 61
    relay.step()
    assert len(to(r, "Mastodon")) == 2
    assert "went out with its first picture only" in to(r, "Mastodon")[1]


# --- reports: once per post, network and kind, also with several kinds


def test_each_kind_of_report_is_sent_once_also_across_a_restart(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello", size=150)
    r.mastodon.limits = MediaLimits(image=100, video=100)
    r.mastodon.script = [down(), down()]
    r.relay.step()
    assert [html.split(": ", 2)[1] for html in to(r, "Mastodon")] == [
        'the post "Hello" goes out without its picture',
        'the post "Hello" could not be posted, trying again',
    ]
    relay = r.restarted()
    r.clock.now += 61
    relay.step()
    r.clock.now += 121
    r.restarted().step()
    assert len(to(r, "Mastodon")) == 2
    assert r.state().posts == {}
    assert r.mastodon.posted == [("Hello", None, idempotency_key(CHANNEL, 5, 0))]


def test_the_kinds_already_sent_are_kept_in_the_state(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello", size=150)
    r.mastodon.limits = MediaLimits(image=100, video=100)
    r.mastodon.always = down()
    r.relay.step()
    assert r.state().posts[5].mastodon.reports == ("too_large", "failed")
    assert r.state().posts[5].bluesky.reports == ()


def test_a_refusal_after_a_picture_report_is_a_report_of_its_own(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello", size=150)
    r.mastodon.limits = MediaLimits(image=100, video=100)
    r.mastodon.always = MastodonError("Mastodon answered 401: bad token", status=401)
    r.bluesky.script = [
        BlueskyError("Bluesky answered 503", status=503, retryable=True, retry_after=10_000_000)
    ]
    r.relay.step()
    assert r.state().posts[5].mastodon.reports == ("too_large", "refused")
    assert len(to(r, "Mastodon")) == 2


def test_a_picture_report_and_a_report_of_the_failures_do_not_hide_each_other(
    tmp_path: Path,
) -> None:
    r = new(tmp_path, PHOTO, "Hello", album=True)
    r.mastodon.script = [None, down()]
    r.telegram.updates = [update_of(PHOTO, 10, 5, LONG, album=True)]
    r.relay.step()
    assert [html.split(": ", 2)[1] for html in to(r, "Mastodon")] == [
        f'the post "{f"{A} {B} {C}"[:60]}" went out with its first picture only',
        f'the post "{f"{A} {B} {C}"[:60]}" could not be posted, trying again',
    ]


# --- what a report and a log line never hold


@pytest.mark.parametrize(
    "error",
    [
        TelegramError(f"plain {TOKEN} {FILE_ID}", error_code=502),
        FileTooLargeError(f"big {TOKEN} {FILE_ID}", error_code=400, description=FILE_ID),
        FileRefusedError(f"refused {TOKEN} {FILE_ID}", error_code=400, description=FILE_ID),
    ],
    ids=["plain", "too large", "refused"],
)
@pytest.mark.parametrize("caption", ["Hello", "Alt: A drum score"], ids=["text", "no text"])
def test_no_report_and_no_log_line_shows_a_token_or_a_file_id(
    tmp_path: Path, error: TelegramError, caption: str
) -> None:
    r = new(tmp_path, PHOTO, caption, album=True)
    r.telegram.load_always = error
    for _ in range(3):
        r.relay.step()
        r.clock.now += 61
    everything = "\n".join([*r.logs, *(html for _, html in r.telegram.sent)])
    assert TOKEN not in everything and FILE_ID not in everything
    assert "small" not in everything
    assert "photo" not in everything.replace("picture", "")


def test_no_report_and_no_log_line_shows_a_token_or_a_file_id_when_a_post_goes_out(
    tmp_path: Path,
) -> None:
    r = new(tmp_path, GIF, "Hello", album=True)
    refuse(r, "mastodon")
    r.relay.step()
    everything = "\n".join([*r.logs, *(html for _, html in r.telegram.sent)])
    assert TOKEN not in everything and FILE_ID not in everything


def test_the_album_report_is_kept_under_its_own_kind(tmp_path: Path) -> None:
    r = new(tmp_path, PHOTO, "Hello", album=True)
    r.bluesky.script = [
        BlueskyError("Bluesky answered 503", status=503, retryable=True, retry_after=10_000_000)
    ]
    r.relay.step()
    assert r.state().posts[5].mastodon.reports == ("album",)
    assert r.state().posts[5].bluesky.reports == ("failed",)
