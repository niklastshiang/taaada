"""The relay loop: channel posts from Telegram to Mastodon and Bluesky, a thread per post.

Everything outside is injected (the three clients, the clock, sleep, the state path, a log
function), so a test runs with stand-ins and a clock it controls. The loop keeps the posts it has
read in memory; Telegram re-delivers an update until its offset has passed it, which is how a
post that was not finished comes back after a restart."""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from taaada.relay.bluesky import BlueskyPart, bluesky_parts
from taaada.relay.bluesky_api import BlueskyError, Ref, record_key
from taaada.relay.mastodon import mastodon_parts
from taaada.relay.mastodon_api import MastodonError, idempotency_key
from taaada.relay.read import Post, Skip, read
from taaada.relay.state import (
    NETWORKS,
    Network,
    PostedPart,
    State,
    add_post,
    advance,
    load,
    mark,
    record_failure,
    record_part,
    record_report,
    save,
)
from taaada.telegram import TelegramError, escape

POLL_SECONDS = 50
"""How long Telegram holds a poll when nothing is waiting."""

PAUSE = 5.0
"""Seconds to wait when posts are waiting for a retry, or after a failed poll."""

FIRST_WAIT = 60.0
LONGEST_WAIT = 3600.0
GIVE_UP_AFTER = 24 * 3600
"""Seconds of failing after which a post is given up on a network."""

EXCERPT = 60
"""Characters of a post that a report names."""

REASON = 200

NAMES = {"mastodon": "Mastodon", "bluesky": "Bluesky"}


class Telegram(Protocol):
    def get_updates(
        self, offset: int, timeout: int, allowed_updates: Sequence[str]
    ) -> list[dict[str, object]]: ...

    def send_message(
        self, chat: int | str, html: str, *, silent: bool = False, link_preview: bool = False
    ) -> int: ...


class Mastodon(Protocol):
    def max_characters(self) -> int:
        """The characters one status may hold."""

    def post(self, text: str, in_reply_to: str | None, idempotency_key: str) -> str:
        """Post one status; its id."""


class Bluesky(Protocol):
    def find(self, rkey: str) -> Ref | None:
        """The post under the key, or None."""

    def post(
        self,
        part: BlueskyPart,
        created_at: str,
        rkey: str,
        root: Ref | None,
        parent: Ref | None,
    ) -> Ref: ...


class _NoRoom(Exception):
    """The post cannot be split to fit the network."""


class Relay:
    """Reads channel posts and posts them on both networks, each independent of the other."""

    def __init__(
        self,
        *,
        telegram: Telegram,
        mastodon: Mastodon,
        bluesky: Bluesky,
        channel: int | str,
        owner_id: int,
        state_path: Path,
        now: Callable[[], float],
        sleep: Callable[[float], None],
        log: Callable[[str], None],
    ) -> None:
        self._telegram = telegram
        self._mastodon = mastodon
        self._bluesky = bluesky
        self._channel = channel
        self._owner_id = owner_id
        self._path = state_path
        self._now = now
        self._sleep = sleep
        self._log = log
        self._state = load(state_path)
        self._known: dict[int, Post] = {}
        self._max_characters: int | None = None
        self._due: dict[tuple[int, Network], float] = {}
        self._attempts: dict[tuple[int, Network], int] = {}

    def __repr__(self) -> str:
        return "Relay(...)"

    # --- the loop

    def run(self, stop: Callable[[], bool] = lambda: False) -> None:
        """Step until `stop()` says so."""
        while not stop():
            self.step()

    def step(self) -> None:
        """One poll, the work it brings, and every retry that is due."""
        waiting = bool(self._state.posts)
        try:
            updates = self._telegram.get_updates(
                self._state.offset, 0 if waiting else POLL_SECONDS, ["channel_post"]
            )
        except TelegramError as error:
            self._log(f"poll failed: {error}")
            updates = []
            waiting = True
        for update in updates:
            self._take(update)
        self._work()
        if waiting or self._state.posts:
            self._sleep(PAUSE)

    def _commit(self, state: State) -> None:
        self._state = state
        save(self._path, state)

    def _take(self, update: dict[str, object]) -> None:
        update_id = update.get("update_id")
        if not isinstance(update_id, int) or isinstance(update_id, bool):
            self._log("ignored an update without an id")
            return
        result = read(update, self._channel)
        if isinstance(result, Skip):
            key = -update_id - 1
            state = add_post(self._state, key, update_id)
            for network in NETWORKS:
                state = mark(state, key, network, "done")
            self._commit(state)
            self._log(f"skipped update_id={update_id}: {result.reason.value}")
            return
        self._known[result.message_id] = result
        self._commit(add_post(self._state, result.message_id, update_id))

    def _work(self) -> None:
        order = sorted(self._state.posts, key=lambda key: self._state.posts[key].update_id)
        for message_id in order:
            for network in NETWORKS:
                self._relay(message_id, network)
            self._commit(advance(self._state))
        self._known = {key: post for key, post in self._known.items() if key in self._state.posts}

    def _ready(self, message_id: int, network: Network) -> bool:
        """Whether the post is waiting on the network, is read, is due, and no earlier post
        waits on that network."""
        post = self._state.posts.get(message_id)
        if post is None or post.progress(network).status != "pending":
            return False
        if message_id not in self._known or self._due.get((message_id, network), 0) > self._now():
            return False
        return not any(
            other.update_id < post.update_id and other.progress(network).status == "pending"
            for other in self._state.posts.values()
        )

    # --- one post on one network

    def _relay(self, message_id: int, network: Network) -> None:
        if not self._ready(message_id, network):
            return
        post = self._known[message_id]
        try:
            if network == "mastodon":
                self._send_mastodon(post)
            else:
                self._send_bluesky(post)
        except _NoRoom as error:
            self._give_up(message_id, network, "refused", f"no room: {error}")
        except (MastodonError, BlueskyError) as error:
            self._failed(message_id, network, error)
        else:
            self._commit(mark(self._state, message_id, network, "done"))
            count = len(self._state.posts[message_id].progress(network).parts)
            self._log(f"relayed message_id={message_id} network={network} parts={count}")

    def _parted(self, post: Post) -> list[str]:
        if self._max_characters is None:
            self._max_characters = self._mastodon.max_characters()
        try:
            return mastodon_parts(post.blocks, self._max_characters)
        except ValueError as error:
            raise _NoRoom(str(error)) from None

    def _send_mastodon(self, post: Post) -> None:
        texts = self._parted(post)
        for index in range(len(self._parts(post.message_id, "mastodon")), len(texts)):
            parts = self._parts(post.message_id, "mastodon")
            reply_to = parts[-1].ref if parts else None
            status = self._mastodon.post(
                texts[index], reply_to, idempotency_key(self._channel, post.message_id, index)
            )
            self._recorded(post.message_id, "mastodon", PostedPart(status))

    def _send_bluesky(self, post: Post) -> None:
        try:
            texts = bluesky_parts(post.blocks)
        except ValueError as error:
            raise _NoRoom(str(error)) from None
        created_at = datetime.fromtimestamp(post.date, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        for index in range(len(self._parts(post.message_id, "bluesky")), len(texts)):
            parts = self._parts(post.message_id, "bluesky")
            rkey = record_key(post.date, post.message_id, index)
            ref = self._bluesky.find(rkey)
            if ref is None:
                root = Ref(parts[0].ref, parts[0].cid or "") if parts else None
                parent = Ref(parts[-1].ref, parts[-1].cid or "") if parts else None
                ref = self._bluesky.post(texts[index], created_at, rkey, root, parent)
            self._recorded(post.message_id, "bluesky", PostedPart(ref.uri, ref.cid))

    def _parts(self, message_id: int, network: Network) -> tuple[PostedPart, ...]:
        return self._state.posts[message_id].progress(network).parts

    def _recorded(self, message_id: int, network: Network, part: PostedPart) -> None:
        self._commit(record_part(self._state, message_id, network, part))
        self._attempts.pop((message_id, network), None)

    # --- failures and reports

    def _failed(
        self, message_id: int, network: Network, error: MastodonError | BlueskyError
    ) -> None:
        if not error.retryable:
            self._give_up(message_id, network, "refused", str(error))
            return
        now = self._now()
        self._commit(record_failure(self._state, message_id, network, int(now)))
        progress = self._state.posts[message_id].progress(network)
        first = progress.first_failure
        if first is not None and now - first >= GIVE_UP_AFTER:
            self._give_up(message_id, network, "given_up", str(error))
            return
        attempts = self._attempts.get((message_id, network), 0) + 1
        self._attempts[(message_id, network)] = attempts
        wait = min(LONGEST_WAIT, FIRST_WAIT * 2 ** (attempts - 1))
        wait = max(wait, error.retry_after or 0)
        self._due[(message_id, network)] = now + wait
        count = len(progress.parts)
        self._log(
            f"failed message_id={message_id} network={network} parts={count} "
            f"retry_in={wait:.0f}s: {str(error)[:REASON]}"
        )
        self._report(message_id, network, "failed", "could not be posted, trying again", error)

    def _give_up(self, message_id: int, network: Network, kind: str, why: str) -> None:
        self._commit(mark(self._state, message_id, network, "given_up"))
        count = len(self._state.posts[message_id].progress(network).parts)
        self._log(
            f"gave up message_id={message_id} network={network} parts={count}: {why[:REASON]}"
        )
        phrase = "given up, it will not be posted" if kind == "given_up" else "refused, no retry"
        self._report(message_id, network, kind, phrase, why)

    def _report(
        self, message_id: int, network: Network, kind: str, phrase: str, why: object
    ) -> None:
        """Tell the owner once per post, network and kind. A report that cannot be sent is
        only logged."""
        if self._state.posts[message_id].progress(network).last_report == kind:
            return
        text = " ".join(" ".join(block.text for block in self._known[message_id].blocks).split())
        html = escape(
            f'{NAMES[network]}: the post "{text[:EXCERPT]}" {phrase}: {str(why)[:REASON]}'
        )
        try:
            self._telegram.send_message(self._owner_id, html)
        except TelegramError as error:
            self._log(f"report for message_id={message_id} network={network} not sent: {error}")
            return
        self._commit(record_report(self._state, message_id, network, kind))
