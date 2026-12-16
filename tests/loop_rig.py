"""Stand-ins and helpers shared by the tests of the relay loop (`test_relay_loop.py`,
`test_pictures_loop.py`): Telegram, Mastodon and Bluesky replaced by fakes, a clock the test
controls. Nothing here sleeps or reaches the network."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from taaada.pictures import PictureKind
from taaada.relay.bluesky import BlueskyPart
from taaada.relay.bluesky_api import Blob, BlueskyError, Ref
from taaada.relay.loop import Relay
from taaada.relay.mastodon_api import MastodonError, MediaLimits
from taaada.relay.state import State, load
from taaada.telegram import TelegramError

CHANNEL = -1001
OWNER = 42
TOKEN = "123456:TEST-not-a-real-token"  # obviously fake
FILE_ID = "AgAC-TEST-not-a-real-file-id"  # obviously fake
DATE = 1_700_000_000
A, B, C = "a" * 200, "b" * 200, "c" * 200
LONG = f"{A}\n\n{B}\n\n{C}"
BYTES = b"PICTURE-BYTES"
"""What the stand-in of Telegram hands out for a file it has no other bytes for."""


def down(status: int = 503, retry_after: float | None = None) -> MastodonError:
    return MastodonError(
        "Mastodon answered 5xx", status=status, retryable=True, retry_after=retry_after
    )


def refused() -> MastodonError:
    return MastodonError("Mastodon answered 401: bad token", status=401, retryable=False)


@dataclass
class Clock:
    now: float = 1_000_000.0
    slept: list[float] = field(default_factory=list)

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class FakeTelegram:
    def __init__(self) -> None:
        self.updates: list[dict[str, object]] = []
        self.calls: list[tuple[int, int, list[str]]] = []
        self.sent: list[tuple[int | str, str]] = []
        self.poll_errors: list[TelegramError] = []
        self.send_fails = False
        self.files: dict[str, bytes] = {}
        self.loaded: list[str] = []
        self.load_script: list[Exception | None] = []
        self.load_always: Exception | None = None

    def get_updates(
        self, offset: int, timeout: int, allowed_updates: Sequence[str]
    ) -> list[dict[str, object]]:
        self.calls.append((offset, timeout, list(allowed_updates)))
        if self.poll_errors:
            raise self.poll_errors.pop(0)
        return [
            u for u in self.updates if isinstance(u["update_id"], int) and u["update_id"] >= offset
        ]

    def send_message(
        self, chat: int | str, html: str, *, silent: bool = False, link_preview: bool = False
    ) -> int:
        if self.send_fails:
            raise TelegramError("Telegram answered 403: bot was blocked")
        self.sent.append((chat, html))
        return len(self.sent)

    def load_file(self, file_id: str) -> bytes:
        self.loaded.append(file_id)
        outcome = self.load_script.pop(0) if self.load_script else self.load_always
        if outcome is not None:
            raise outcome
        return self.files.get(file_id, BYTES)


class FakeMastodon:
    def __init__(self, clock: Clock, limit: int = 250) -> None:
        self.clock = clock
        self.limit = limit
        self.limit_calls = 0
        self.script: list[MastodonError | None] = []
        self.always: MastodonError | None = None
        self.posted: list[tuple[str, str | None, str]] = []
        self.media: list[str | None] = []
        self.times: list[float] = []
        self.limits = MediaLimits(image=1_000_000, video=10_000_000)
        self.media_limit_calls = 0
        self.limits_script: list[MastodonError | None] = []
        self.upload_script: list[MastodonError | None] = []
        self.upload_always: MastodonError | None = None
        self.uploads: list[tuple[bytes, PictureKind, str | None]] = []

    def max_characters(self) -> int:
        self.limit_calls += 1
        return self.limit

    def media_limits(self) -> MediaLimits:
        self.media_limit_calls += 1
        outcome = self.limits_script.pop(0) if self.limits_script else None
        if outcome is not None:
            raise outcome
        return self.limits

    def upload_picture(self, data: bytes, kind: PictureKind, description: str | None = None) -> str:
        outcome = self.upload_script.pop(0) if self.upload_script else self.upload_always
        if outcome is not None:
            raise outcome
        self.uploads.append((data, kind, description))
        return f"media{len(self.uploads)}"

    def post(
        self, text: str, in_reply_to: str | None, idempotency_key: str, media_id: str | None = None
    ) -> str:
        self.times.append(self.clock.now)
        outcome = self.script.pop(0) if self.script else self.always
        if outcome is not None:
            raise outcome
        self.posted.append((text, in_reply_to, idempotency_key))
        self.media.append(media_id)
        return f"m{len(self.posted)}"


class FakeBluesky:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.records: dict[str, Ref] = {}
        self.script: list[BlueskyError | None] = []
        self.posted: list[tuple[BlueskyPart, str, str, Ref | None, Ref | None]] = []
        self.embeds: list[dict[str, object] | None] = []
        self.found: list[str] = []
        self.times: list[float] = []
        self.upload_script: list[BlueskyError | None] = []
        self.upload_always: BlueskyError | None = None
        self.uploads: list[tuple[str, bytes]] = []

    def find(self, rkey: str) -> Ref | None:
        self.found.append(rkey)
        return self.records.get(rkey)

    def _upload(self, what: str, data: bytes, mime_type: str) -> Blob:
        outcome = self.upload_script.pop(0) if self.upload_script else self.upload_always
        if outcome is not None:
            raise outcome
        self.uploads.append((what, data))
        return Blob(f"bafkreitest{len(self.uploads)}", mime_type, len(data))

    def upload_photo(self, data: bytes) -> Blob:
        return self._upload("photo", data, "image/jpeg")

    def upload_video(self, data: bytes) -> Blob:
        return self._upload("video", data, "video/mp4")

    def post(
        self,
        part: BlueskyPart,
        created_at: str,
        rkey: str,
        root: Ref | None,
        parent: Ref | None,
        embed: dict[str, object] | None = None,
    ) -> Ref:
        self.times.append(self.clock.now)
        outcome = self.script.pop(0) if self.script else None
        if outcome is not None:
            raise outcome
        ref = Ref(f"at://did/app.bsky.feed.post/{rkey}", f"cid-{rkey}")
        self.records[rkey] = ref
        self.posted.append((part, created_at, rkey, root, parent))
        self.embeds.append(embed)
        return ref


@dataclass
class Rig:
    relay: Relay
    clock: Clock
    telegram: FakeTelegram
    mastodon: FakeMastodon
    bluesky: FakeBluesky
    logs: list[str]
    path: Path

    def state(self) -> State:
        return load(self.path)

    def steps(self, count: int) -> None:
        for _ in range(count):
            self.relay.step()

    def until(self, done: str, limit: int = 100_000) -> None:
        """Step until the post of that message id is gone from the state (confirmed)."""
        for _ in range(limit):
            self.relay.step()
            if int(done) not in self.state().posts and self.state().offset > 0:
                return
        raise AssertionError("never finished")

    def restarted(self) -> Relay:
        """A new relay on the same state file and the same stand-ins, as after a restart."""
        self.relay = restart(
            self.path, self.clock, self.telegram, self.mastodon, self.bluesky, self.logs
        )
        return self.relay


def rig(tmp_path: Path, clock: Clock | None = None) -> Rig:
    clock = clock or Clock()
    telegram = FakeTelegram()
    mastodon = FakeMastodon(clock)
    bluesky = FakeBluesky(clock)
    logs: list[str] = []
    path = tmp_path / "state.json"
    return Rig(
        restart(path, clock, telegram, mastodon, bluesky, logs),
        clock,
        telegram,
        mastodon,
        bluesky,
        logs,
        path,
    )


def restart(
    path: Path,
    clock: Clock,
    telegram: FakeTelegram,
    mastodon: FakeMastodon,
    bluesky: FakeBluesky,
    logs: list[str],
) -> Relay:
    return Relay(
        telegram=telegram,
        mastodon=mastodon,
        bluesky=bluesky,
        channel=CHANNEL,
        owner_id=OWNER,
        state_path=path,
        now=lambda: clock.now,
        sleep=clock.sleep,
        log=logs.append,
    )


def channel_post(
    update_id: int, message_id: int, text: str, chat: int = CHANNEL
) -> dict[str, object]:
    return {
        "update_id": update_id,
        "channel_post": {
            "message_id": message_id,
            "date": DATE,
            "chat": {"id": chat, "type": "channel"},
            "text": text,
        },
    }


def part_texts(texts: Sequence[str]) -> list[str]:
    return [f"{text}\n\n({i}/{len(texts)})" for i, text in enumerate(texts, 1)]
