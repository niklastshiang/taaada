"""Tests for `relay.loop`: the relay loop, with stand-ins for Telegram, Mastodon and Bluesky and a
clock the test controls. No test sleeps and none reaches the network."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from taaada.relay.bluesky import BlueskyPart
from taaada.relay.bluesky_api import BlueskyError, Ref, record_key
from taaada.relay.loop import Relay
from taaada.relay.mastodon_api import MastodonError, idempotency_key
from taaada.relay.state import (
    PostedPart,
    State,
    add_post,
    load,
    record_part,
    save,
    set_last_poll,
)
from taaada.split import Block, Run
from taaada.telegram import TelegramError

CHANNEL = -1001
OWNER = 42
TOKEN = "123456:TEST-not-a-real-token"  # obviously fake
DATE = 1_700_000_000
A, B, C = "a" * 200, "b" * 200, "c" * 200
LONG = f"{A}\n\n{B}\n\n{C}"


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


class FakeMastodon:
    def __init__(self, clock: Clock, limit: int = 250) -> None:
        self.clock = clock
        self.limit = limit
        self.limit_calls = 0
        self.script: list[MastodonError | None] = []
        self.always: MastodonError | None = None
        self.posted: list[tuple[str, str | None, str]] = []
        self.times: list[float] = []

    def max_characters(self) -> int:
        self.limit_calls += 1
        return self.limit

    def post(self, text: str, in_reply_to: str | None, idempotency_key: str) -> str:
        self.times.append(self.clock.now)
        outcome = self.script.pop(0) if self.script else self.always
        if outcome is not None:
            raise outcome
        self.posted.append((text, in_reply_to, idempotency_key))
        return f"m{len(self.posted)}"


class FakeBluesky:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.records: dict[str, Ref] = {}
        self.script: list[BlueskyError | None] = []
        self.posted: list[tuple[BlueskyPart, str, str, Ref | None, Ref | None]] = []
        self.found: list[str] = []
        self.times: list[float] = []

    def find(self, rkey: str) -> Ref | None:
        self.found.append(rkey)
        return self.records.get(rkey)

    def post(
        self, part: BlueskyPart, created_at: str, rkey: str, root: Ref | None, parent: Ref | None
    ) -> Ref:
        self.times.append(self.clock.now)
        outcome = self.script.pop(0) if self.script else None
        if outcome is not None:
            raise outcome
        ref = Ref(f"at://did/app.bsky.feed.post/{rkey}", f"cid-{rkey}")
        self.records[rkey] = ref
        self.posted.append((part, created_at, rkey, root, parent))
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


# --- a new post


def test_a_new_post_becomes_a_thread_on_each_network(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(10, 5, LONG)]
    r.relay.step()
    expected = part_texts([A, B, C])
    assert r.mastodon.posted == [
        (expected[0], None, idempotency_key(CHANNEL, 5, 0)),
        (expected[1], "m1", idempotency_key(CHANNEL, 5, 1)),
        (expected[2], "m2", idempotency_key(CHANNEL, 5, 2)),
    ]
    assert [p[0].text for p in r.bluesky.posted] == expected
    first, second, third = (record_key(DATE, 5, i) for i in range(3))
    refs = [r.bluesky.records[k] for k in (first, second, third)]
    assert [p[2] for p in r.bluesky.posted] == [first, second, third]
    assert [p[3] for p in r.bluesky.posted] == [None, refs[0], refs[0]]
    assert [p[4] for p in r.bluesky.posted] == [None, refs[0], refs[1]]
    assert {p[1] for p in r.bluesky.posted} == {"2023-11-14T22:13:20Z"}
    assert r.state().offset == 11
    assert r.state().posts == {}


def test_a_post_of_one_part_has_no_number_and_is_no_reply(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(1, 5, "hello")]
    r.relay.step()
    assert r.mastodon.posted == [("hello", None, idempotency_key(CHANNEL, 5, 0))]
    assert r.bluesky.posted[0][0].text == "hello"
    assert r.bluesky.posted[0][3:] == (None, None)


def test_bluesky_is_asked_for_the_record_before_every_part(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(1, 5, LONG)]
    r.relay.step()
    assert r.bluesky.found == [record_key(DATE, 5, i) for i in range(3)]


def test_max_characters_is_read_once(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(1, 5, "one"), channel_post(2, 6, "two")]
    r.relay.step()
    assert r.mastodon.limit_calls == 1


def test_every_poll_asks_for_channel_posts_only_with_the_long_timeout(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(10, 5, "hi")]
    r.steps(2)
    assert r.telegram.calls == [(0, 50, ["channel_post"]), (11, 50, ["channel_post"])]


def test_the_state_file_is_saved_after_every_part(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(1, 5, LONG)]
    r.mastodon.script = [None, None, down()]
    r.relay.step()
    progress = r.state().posts[5].mastodon
    assert [p.ref for p in progress.parts] == ["m1", "m2"]
    assert progress.status == "pending"
    assert progress.first_failure == 1_000_000


# --- skips and the offset


def test_a_skip_moves_the_offset_and_posts_nothing(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(10, 5, "elsewhere", chat=-77), {"update_id": 11}]
    r.relay.step()
    assert r.state().offset == 12
    assert r.state().posts == {}
    assert r.mastodon.posted == [] and r.bluesky.posted == []
    assert any("skipped" in line and "update_id=10" in line for line in r.logs)


def picture_post(update_id: int, message_id: int, caption: str) -> dict[str, object]:
    update = channel_post(update_id, message_id, "")
    message = update["channel_post"]
    assert isinstance(message, dict)
    del message["text"]
    message["photo"] = [{"file_id": "f", "width": 4, "height": 3, "file_size": 9}]
    message["caption"] = caption
    return update


@pytest.mark.parametrize("caption", ["", "Alt: A made-up picture", "  \n Alt:"])
def test_a_picture_without_text_is_not_relayed_and_is_no_error(
    tmp_path: Path, caption: str
) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [picture_post(10, 5, caption)]
    r.relay.step()
    assert r.state().offset == 11
    assert r.state().posts == {}
    assert r.mastodon.posted == [] and r.bluesky.posted == []
    assert r.telegram.sent == []
    assert "skipped update_id=10: no text" in r.logs


def test_a_picture_without_text_waits_behind_an_unfinished_post(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.always = down()
    r.telegram.updates = [channel_post(10, 5, "first"), picture_post(11, 6, "")]
    r.relay.step()
    assert r.state().offset == 0
    r.mastodon.always = None
    r.clock.now += 61
    r.relay.step()
    assert r.state().offset == 12
    assert r.state().posts == {}


def test_a_picture_with_text_goes_out_as_its_caption_without_the_line(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [picture_post(10, 5, "Hello world\n\nAlt: A made-up picture")]
    r.until("5")
    assert [text for text, _, _ in r.mastodon.posted] == ["Hello world"]
    assert [part.text for part, *_ in r.bluesky.posted] == ["Hello world"]


def test_a_skip_behind_an_unfinished_post_waits_for_it(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.always = down()
    r.telegram.updates = [channel_post(10, 5, "first"), channel_post(11, 6, "x", chat=-77)]
    r.relay.step()
    assert r.state().offset == 0
    r.mastodon.always = None
    r.clock.now += 61
    r.relay.step()
    assert r.state().offset == 12


def test_the_offset_moves_only_when_both_networks_are_done_or_given_up(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.always = down()
    r.telegram.updates = [channel_post(10, 5, "first")]
    r.relay.step()
    assert r.state().offset == 0
    assert r.state().posts[5].bluesky.status == "done"
    assert r.state().posts[5].mastodon.status == "pending"


# --- resume


def test_resume_after_part_two_of_three_posts_only_part_three(tmp_path: Path) -> None:
    r = rig(tmp_path)
    state = add_post(State(), 5, 10)
    for part in (PostedPart("m1"), PostedPart("m2")):
        state = record_part(state, 5, "mastodon", part)
    for n in (1, 2):
        state = record_part(state, 5, "bluesky", PostedPart(f"at://u{n}", f"cid{n}"))
    save(r.path, state)
    relay = restart(r.path, r.clock, r.telegram, r.mastodon, r.bluesky, r.logs)
    r.telegram.updates = [channel_post(10, 5, LONG)]
    relay.step()
    assert r.mastodon.posted == [(part_texts([A, B, C])[2], "m2", idempotency_key(CHANNEL, 5, 2))]
    [(sent, _, rkey, root, parent)] = r.bluesky.posted
    assert sent.text == part_texts([A, B, C])[2]
    assert rkey == record_key(DATE, 5, 2)
    assert root == Ref("at://u1", "cid1") and parent == Ref("at://u2", "cid2")
    assert r.bluesky.found == [rkey]
    assert load(r.path).offset == 11


def test_a_part_found_on_bluesky_is_not_posted_again(tmp_path: Path) -> None:
    r = rig(tmp_path)
    existing = Ref("at://did/app.bsky.feed.post/x", "cid-x")
    r.bluesky.records[record_key(DATE, 5, 0)] = existing
    r.telegram.updates = [channel_post(1, 5, LONG)]
    r.relay.step()
    assert [p[2] for p in r.bluesky.posted] == [record_key(DATE, 5, 1), record_key(DATE, 5, 2)]
    assert r.bluesky.posted[0][3:] == (existing, existing)


# --- retries


def test_mastodon_503_is_retried_after_one_and_then_two_minutes(tmp_path: Path) -> None:
    r = rig(tmp_path)
    start = r.clock.now
    r.mastodon.script = [down(), down()]
    r.telegram.updates = [channel_post(1, 5, "hi")]
    r.until("5")
    assert [t - start for t in r.mastodon.times] == [0, 60, 180]
    assert len(r.mastodon.posted) == 1
    assert len(r.bluesky.posted) == 1


def test_the_wait_doubles_and_stops_at_an_hour(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.always = down()
    r.telegram.updates = [channel_post(1, 5, "hi")]
    for _ in range(3000):
        r.relay.step()
        if len(r.mastodon.times) == 9:
            break
    gaps = [b - a for a, b in zip(r.mastodon.times, r.mastodon.times[1:], strict=False)]
    assert gaps == [60, 120, 240, 480, 960, 1920, 3600, 3600]


def test_a_longer_retry_after_wins(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.script = [down(429, retry_after=600)]
    r.telegram.updates = [channel_post(1, 5, "hi")]
    r.until("5")
    assert r.mastodon.times[1] - r.mastodon.times[0] == 600


def test_an_unfinished_poll_is_short_and_pauses_so_telegram_is_not_hammered(
    tmp_path: Path,
) -> None:
    r = rig(tmp_path)
    r.mastodon.always = down()
    r.telegram.updates = [channel_post(1, 5, "hi")]
    r.steps(3)
    assert [call[1] for call in r.telegram.calls] == [50, 0, 0]
    assert r.clock.slept == [5, 5, 5]


def test_bluesky_503_is_retried_too(tmp_path: Path) -> None:
    r = rig(tmp_path)
    start = r.clock.now
    r.bluesky.script = [BlueskyError("Bluesky answered 503", status=503, retryable=True)]
    r.telegram.updates = [channel_post(1, 5, "hi")]
    r.until("5")
    assert [t - start for t in r.bluesky.times] == [0, 60]


def test_a_restart_tries_pending_posts_at_once(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.always = down()
    r.telegram.updates = [channel_post(1, 5, "hi")]
    r.relay.step()
    r.mastodon.always = None
    relay = restart(r.path, r.clock, r.telegram, r.mastodon, r.bluesky, r.logs)
    relay.step()
    assert len(r.mastodon.posted) == 1
    assert r.state().offset == 2


# --- reports


def test_a_401_gives_up_at_once_with_one_report(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.always = refused()
    r.telegram.updates = [channel_post(1, 5, "hello world")]
    r.steps(3)
    assert len(r.mastodon.times) == 1
    assert len(r.bluesky.posted) == 1
    assert r.state().offset == 2
    [(chat, html)] = r.telegram.sent
    assert chat == OWNER
    assert "Mastodon" in html and "hello world" in html and "401" in html


def test_24_hours_of_failures_give_up_with_a_failed_and_a_given_up_report(
    tmp_path: Path,
) -> None:
    r = rig(tmp_path)
    r.mastodon.always = down()
    r.telegram.updates = [channel_post(1, 5, "hello world")]
    r.relay.step()
    assert len(r.telegram.sent) == 1
    while r.state().offset == 0:
        r.clock.now += 300
        r.relay.step()
        assert r.clock.now < 1_000_000 + 2 * 86_400
    assert r.clock.now >= 1_000_000 + 86_400
    assert len(r.telegram.sent) == 2
    failed, gave_up = (html for _, html in r.telegram.sent)
    assert "again" in failed and "given up" in gave_up
    assert all("Mastodon" in html and "hello world" in html for html in (failed, gave_up))
    assert r.state().offset == 2


def test_a_report_names_only_the_start_of_the_post(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.always = refused()
    r.telegram.updates = [channel_post(1, 5, "x" * 200)]
    r.relay.step()
    [(_, html)] = r.telegram.sent
    assert "x" * 60 in html and "x" * 80 not in html


def test_a_report_that_cannot_be_sent_is_only_logged(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.send_fails = True
    r.mastodon.always = refused()
    r.telegram.updates = [channel_post(1, 5, "hi")]
    r.relay.step()
    assert r.state().offset == 2
    assert any("report" in line and "5" in line for line in r.logs)


# --- independence and order


def test_mastodon_down_does_not_block_bluesky_and_a_later_post_waits_behind(
    tmp_path: Path,
) -> None:
    r = rig(tmp_path)
    r.mastodon.always = down()
    r.telegram.updates = [channel_post(10, 5, "first"), channel_post(11, 6, "second")]
    r.relay.step()
    assert [p[0].text for p in r.bluesky.posted] == ["first", "second"]
    assert len(r.mastodon.times) == 1
    assert r.state().offset == 0
    r.mastodon.always = None
    r.clock.now += 60
    r.relay.step()
    assert [p[0] for p in r.mastodon.posted] == ["first", "second"]
    assert r.state().offset == 12


def test_no_room_on_a_network_gives_up_on_it_and_reports(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.limit = 3
    r.telegram.updates = [channel_post(1, 5, "this will not fit")]
    r.relay.step()
    assert r.mastodon.posted == []
    assert len(r.bluesky.posted) == 1
    assert r.state().offset == 2
    [(_, html)] = r.telegram.sent
    assert "Mastodon" in html and "this will not fit" in html


# --- telegram trouble, run, secrets


def test_a_failed_poll_is_logged_and_waited_out(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.poll_errors = [TelegramError("could not reach Telegram: ReadTimeout")]
    r.relay.step()
    assert r.clock.slept == [5]
    assert any("ReadTimeout" in line for line in r.logs)


def test_run_steps_until_stopped(tmp_path: Path) -> None:
    r = rig(tmp_path)
    left = [3]

    def stop() -> bool:
        left[0] -= 1
        return left[0] < 0

    r.relay.run(stop)
    assert len(r.telegram.calls) == 3


def test_log_lines_name_the_post_and_never_its_text_or_a_token(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.always = down()
    r.telegram.updates = [
        channel_post(1, 5, LONG),
        channel_post(2, 6, "elsewhere", chat=-77),
    ]
    r.relay.step()
    r.mastodon.always = refused()
    r.clock.now += 61
    r.relay.step()
    text = "\n".join(r.logs)
    assert "message_id=5" in text and "mastodon" in text and "bluesky" in text
    assert "relayed" in text
    assert "b" * 20 not in text
    assert TOKEN not in text
    assert all(TOKEN not in html for _, html in r.telegram.sent)


def test_an_update_without_an_id_is_ignored_and_logged(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [{"update_id": True}]
    r.relay.step()
    assert r.state().offset == 0
    assert any("without an id" in line for line in r.logs)


def test_no_room_on_bluesky_gives_up_on_it_and_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_room(blocks: object) -> list[BlueskyPart]:
        raise ValueError("no room")

    monkeypatch.setattr("taaada.relay.loop.bluesky_parts", no_room)
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(1, 5, "hi")]
    r.relay.step()
    assert r.bluesky.posted == [] and len(r.mastodon.posted) == 1
    assert r.state().offset == 2
    [(_, html)] = r.telegram.sent
    assert "Bluesky" in html and "no room" in html


def test_the_relay_shows_nothing_of_its_parts_in_its_repr(tmp_path: Path) -> None:
    assert repr(rig(tmp_path).relay) == "Relay(...)"


# --- killing mutants: exact texts, keys, boundaries, memory


def bluesky_stalled(r: Rig) -> None:
    """Bluesky fails once and is told to wait for a long time, so the post stays in the state."""
    r.bluesky.script = [
        BlueskyError("Bluesky answered 503", status=503, retryable=True, retry_after=10_000_000)
    ]


def test_an_update_without_an_id_is_logged_with_exactly_this_line(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [{"update_id": True}]
    r.relay.step()
    assert r.logs == ["ignored an update without an id"]


def test_a_skip_is_kept_under_its_own_key_until_the_posts_before_it_are_done(
    tmp_path: Path,
) -> None:
    r = rig(tmp_path)
    r.mastodon.always = down()
    r.telegram.updates = [channel_post(10, 5, "first"), channel_post(11, 6, "x", chat=-77)]
    r.relay.step()
    posts = r.state().posts
    assert sorted(posts) == [-12, 5]
    assert posts[-12].update_id == 11
    assert posts[-12].mastodon.status == posts[-12].bluesky.status == "done"
    assert "skipped update_id=11: other chat" in r.logs


def test_posts_are_worked_in_the_order_of_their_updates(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(10, 9, "older update"), channel_post(11, 5, "newer update")]
    r.relay.step()
    assert [p[0] for p in r.mastodon.posted] == ["older update", "newer update"]
    assert [p[0].text for p in r.bluesky.posted] == ["older update", "newer update"]


def test_a_waiting_post_stays_in_memory_when_telegram_does_not_send_it_again(
    tmp_path: Path,
) -> None:
    r = rig(tmp_path)
    r.mastodon.script = [down()]
    r.telegram.updates = [channel_post(10, 5, "hello")]
    r.relay.step()
    r.telegram.updates = []
    r.clock.now += 60
    r.relay.step()
    assert [p[0] for p in r.mastodon.posted] == ["hello"]
    assert r.state().offset == 11


def test_a_post_is_due_at_once_when_the_clock_reads_zero(tmp_path: Path) -> None:
    r = rig(tmp_path, Clock(now=0.0))
    r.telegram.updates = [channel_post(10, 5, "hello")]
    r.relay.step()
    assert [p[0] for p in r.mastodon.posted] == ["hello"]


def test_no_room_is_reported_and_logged_with_exact_words(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.limit = 3
    bluesky_stalled(r)
    r.telegram.updates = [channel_post(1, 5, "this will not fit")]
    r.relay.step()
    [(chat, html)] = [m for m in r.telegram.sent if m[1].startswith("Mastodon")]
    assert chat == OWNER
    assert html == (
        'Mastodon: the post "this will not fit" refused, no retry: '
        "no room: the reserve leaves no room: 7 of 3"
    )
    assert r.state().posts[5].mastodon.last_report == "refused"
    assert r.state().posts[5].mastodon.status == "given_up"
    [line] = [x for x in r.logs if x.startswith("gave up")]
    assert line == (
        "gave up message_id=5 network=mastodon parts=0: no room: the reserve leaves no room: 7 of 3"
    )


def test_no_room_on_bluesky_names_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_room(blocks: object) -> list[BlueskyPart]:
        raise ValueError("too long for me")

    monkeypatch.setattr("taaada.relay.loop.bluesky_parts", no_room)
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(1, 5, "hi")]
    r.relay.step()
    [(_, html)] = r.telegram.sent
    assert html == 'Bluesky: the post "hi" refused, no retry: no room: too long for me'


def test_a_refusal_is_reported_once_with_its_word_and_kept_as_the_last_report(
    tmp_path: Path,
) -> None:
    r = rig(tmp_path)
    r.mastodon.always = refused()
    bluesky_stalled(r)
    r.telegram.updates = [channel_post(1, 5, "hello")]
    r.relay.step()
    assert r.state().posts[5].mastodon.last_report == "refused"
    assert [m for m in r.telegram.sent if m[1].startswith("Mastodon")] == [
        (OWNER, 'Mastodon: the post "hello" refused, no retry: Mastodon answered 401: bad token')
    ]
    assert r.logs.count("gave up message_id=5 network=mastodon parts=0: " + str(refused())) == 1


def test_a_retryable_failure_is_logged_and_reported_in_exact_words(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.script = [None, down(), down()]
    r.telegram.updates = [channel_post(1, 5, LONG)]
    r.relay.step()
    assert r.state().posts[5].mastodon.last_report == "failed"
    assert (
        "failed message_id=5 network=mastodon parts=1 retry_in=60s: Mastodon answered 5xx" in r.logs
    )
    assert r.telegram.sent[0] == (
        OWNER,
        f'Mastodon: the post "{f"{A} {B} {C}"[:60]}" could not be posted, trying again: '
        "Mastodon answered 5xx",
    )


def test_the_retry_schedule_starts_again_after_progress(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.script = [None, down(), None, down(), None]
    r.telegram.updates = [channel_post(1, 5, LONG)]
    r.relay.step()
    r.clock.now += 60
    r.relay.step()
    assert any("parts=2 retry_in=60s" in line for line in r.logs)
    assert not any("retry_in=120s" in line for line in r.logs)


def test_the_relayed_line_counts_the_parts(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(1, 5, LONG)]
    r.relay.step()
    assert "relayed message_id=5 network=mastodon parts=3" in r.logs
    assert "relayed message_id=5 network=bluesky parts=3" in r.logs


def stalled_mastodon(tmp_path: Path, at: float) -> Rig:
    r = rig(tmp_path)
    r.mastodon.always = down()
    bluesky_stalled(r)
    r.telegram.updates = [channel_post(1, 5, "hello")]
    r.relay.step()
    r.clock.now = at
    r.relay.step()
    return r


def test_it_keeps_trying_when_the_failures_are_one_second_short_of_24_hours(
    tmp_path: Path,
) -> None:
    r = stalled_mastodon(tmp_path, 1_000_000 + 24 * 3600 - 1)
    assert r.state().posts[5].mastodon.status == "pending"


def test_it_gives_up_when_the_failures_are_exactly_24_hours_old(tmp_path: Path) -> None:
    r = stalled_mastodon(tmp_path, 1_000_000 + 24 * 3600)
    assert r.state().posts[5].mastodon.status == "given_up"
    assert r.state().posts[5].mastodon.last_report == "given_up"
    assert r.telegram.sent[-1] == (
        OWNER,
        'Mastodon: the post "hello" given up, it will not be posted: Mastodon answered 5xx',
    )
    assert "gave up message_id=5 network=mastodon parts=0: Mastodon answered 5xx" in r.logs


def test_a_report_joins_the_blocks_with_one_space_and_collapses_white_space(
    tmp_path: Path,
) -> None:
    r = rig(tmp_path)
    r.mastodon.always = refused()
    r.telegram.updates = [channel_post(1, 5, "one   two\n\nthree\nfour")]
    r.relay.step()
    [(_, html)] = r.telegram.sent
    assert html.startswith('Mastodon: the post "one two three four" refused')


def test_a_bluesky_thread_resumed_from_a_part_without_cid_uses_an_empty_cid(
    tmp_path: Path,
) -> None:
    r = rig(tmp_path)
    save(
        r.path,
        record_part(add_post(State(), 5, 10), 5, "bluesky", PostedPart("at://did/x/first")),
    )
    r.relay = restart(r.path, r.clock, r.telegram, r.mastodon, r.bluesky, r.logs)
    r.telegram.updates = [channel_post(10, 5, LONG)]
    r.relay.step()
    _, _, _, root, parent = r.bluesky.posted[0]
    assert root == Ref("at://did/x/first", "")
    assert parent == Ref("at://did/x/first", "")


# --- the state keeps the post (relay-10)


def seeded(r: Rig, *, blocks: bool, last_poll: int | None = None) -> Relay:
    """A state file with post 5 (update 10) unfinished, then a restart on it."""
    state = (
        add_post(State(), 5, 10, date=DATE, blocks=(Block("paragraph", (Run("kept"),)),))
        if blocks
        else add_post(State(), 5, 10)
    )
    save(r.path, set_last_poll(state, last_poll) if last_poll is not None else state)
    return restart(r.path, r.clock, r.telegram, r.mastodon, r.bluesky, r.logs)


def test_a_read_post_is_stored_with_its_blocks_and_date(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.mastodon.always = down()
    r.telegram.updates = [channel_post(10, 5, "hello")]
    r.relay.step()
    post = r.state().posts[5]
    assert post.date == DATE
    assert post.blocks == (Block("paragraph", (Run("hello"),)),)


def test_after_a_restart_an_unfinished_post_is_relayed_without_telegram(tmp_path: Path) -> None:
    r = rig(tmp_path)
    relay = seeded(r, blocks=True)
    relay.step()
    assert r.mastodon.posted == [("kept", None, idempotency_key(CHANNEL, 5, 0))]
    assert [p[0].text for p in r.bluesky.posted] == ["kept"]
    assert r.bluesky.posted[0][1] == "2023-11-14T22:13:20Z"
    assert load(r.path).posts == {} and load(r.path).offset == 11


def test_a_post_from_a_version_1_file_waits_for_telegram(tmp_path: Path) -> None:
    r = rig(tmp_path)
    relay = seeded(r, blocks=False)
    relay.step()
    assert r.mastodon.posted == [] and r.bluesky.posted == []
    assert 5 in load(r.path).posts
    r.telegram.updates = [channel_post(10, 5, "again")]
    relay.step()
    assert [p[0] for p in r.mastodon.posted] == ["again"]
    assert load(r.path).posts == {}


def test_a_report_after_a_restart_names_the_stored_post(tmp_path: Path) -> None:
    r = rig(tmp_path)
    relay = seeded(r, blocks=True)
    r.mastodon.always = refused()
    relay.step()
    [(_, html)] = r.telegram.sent
    assert html.startswith('Mastodon: the post "kept" refused')


# --- the last poll and the pause report


def test_last_poll_is_written_after_an_answered_poll(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.relay.step()
    assert r.state().last_poll == 1_000_000
    r.clock.now = 1_000_123.9
    r.relay.step()
    assert r.state().last_poll == 1_000_123


def test_last_poll_is_not_written_after_a_failed_poll(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.relay.step()
    r.clock.now = 2_000_000.0
    r.telegram.poll_errors = [TelegramError("Telegram answered 502")]
    r.relay.step()
    assert r.state().last_poll == 1_000_000


def test_last_poll_survives_the_offset_moving(tmp_path: Path) -> None:
    r = rig(tmp_path)
    r.telegram.updates = [channel_post(10, 5, "hi")]
    r.relay.step()
    assert r.state().offset == 11 and r.state().last_poll == 1_000_000


DAY = 24 * 3600


def paused(tmp_path: Path, ago: int | None) -> Rig:
    r = rig(tmp_path)
    if ago is not None:
        save(r.path, set_last_poll(State(), 1_700_000_000))
        r.clock.now = float(1_700_000_000 + ago)
        r.relay = restart(r.path, r.clock, r.telegram, r.mastodon, r.bluesky, r.logs)
    return r


def test_a_pause_of_more_than_24_hours_is_reported_once(tmp_path: Path) -> None:
    r = paused(tmp_path, DAY + 1)
    r.steps(3)
    assert r.telegram.sent == [
        (
            OWNER,
            "The relay was paused since 2023-11-14 22:13 UTC for more than 24 hours: "
            "posts of that time may be missing and it cannot know which.",
        )
    ]


def test_a_pause_of_exactly_24_hours_is_not_reported(tmp_path: Path) -> None:
    r = paused(tmp_path, DAY)
    r.steps(2)
    assert r.telegram.sent == []


def test_a_shorter_pause_is_not_reported(tmp_path: Path) -> None:
    r = paused(tmp_path, 3600)
    r.steps(2)
    assert r.telegram.sent == []


def test_a_fresh_state_has_no_pause_to_report(tmp_path: Path) -> None:
    r = paused(tmp_path, None)
    r.steps(2)
    assert r.telegram.sent == []


def test_the_pause_report_waits_for_the_first_answered_poll(tmp_path: Path) -> None:
    r = paused(tmp_path, 3 * DAY)
    r.telegram.poll_errors = [TelegramError("Telegram answered 502")]
    r.relay.step()
    assert r.telegram.sent == []
    r.relay.step()
    assert len(r.telegram.sent) == 1


def test_a_pause_report_that_cannot_be_sent_is_logged_and_not_repeated(tmp_path: Path) -> None:
    r = paused(tmp_path, 3 * DAY)
    r.telegram.send_fails = True
    r.steps(2)
    assert any("pause report not sent" in line for line in r.logs)
    r.telegram.send_fails = False
    r.steps(2)
    assert r.telegram.sent == []


def test_the_pause_report_is_escaped_and_holds_no_token(tmp_path: Path) -> None:
    r = paused(tmp_path, 3 * DAY)
    r.relay.step()
    [(_, html)] = r.telegram.sent
    assert TOKEN not in html and "<" not in html and "&" not in html
