"""The relay loop: channel posts from Telegram to Mastodon and Bluesky, a thread per post.

Everything outside is injected (the three clients, the clock, sleep, the state path, a log
function), so a test runs with stand-ins and a clock it controls. The state keeps the blocks and
date of
every unfinished post, so a restart goes on without Telegram's copy; only a post from a
version-1 state file (no blocks) waits for Telegram to deliver it again, which it does until the
offset has passed it.

A post with a picture carries it on its first part only, on each network on its own: the file is
checked against the network's size limit, loaded from Telegram, uploaded and posted with the
part, every time that part is sent. A picture that cannot go out for good leaves the post going
without it, with a report (SPEC-pictures.md, rules 14 to 17)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from taaada.pictures import Picture, PictureKind, too_large
from taaada.relay.bluesky import BlueskyPart, bluesky_parts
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
from taaada.relay.mastodon import mastodon_parts
from taaada.relay.mastodon_api import MastodonError, MediaLimits, idempotency_key
from taaada.relay.mastodon_api import PictureRefusedError as MastodonPictureRefused
from taaada.relay.read import Skip, read
from taaada.relay.state import (
    NETWORKS,
    Network,
    Post,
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
    set_last_poll,
)
from taaada.split import Block
from taaada.telegram import FileRefusedError, FileTooLargeError, TelegramError, escape

POLL_SECONDS = 50
"""How long Telegram holds a poll when nothing is waiting."""

PAUSE = 5.0
"""Seconds to wait when posts are waiting for a retry, or after a failed poll."""

FIRST_WAIT = 60.0
LONGEST_WAIT = 3600.0
GIVE_UP_AFTER = 24 * 3600
PAUSE_REPORT_AFTER = 24 * 3600
"""A last poll older than this (seconds) at the first poll after a start is reported."""
"""Seconds of failing after which a post is given up on a network."""

EXCERPT = 60
"""Characters of a post that a report names."""

REASON = 200

NAMES = {"mastodon": "Mastodon", "bluesky": "Bluesky"}

NO_TEXT = "the picture without text"
"""What a report calls a post that is only a picture."""

GIVEN_UP_WITHOUT_TEXT = "was not posted, because the post has no text to go out without its picture"
LEFT_OUT = "goes out without its picture"
ALBUM = "went out with its first picture only"
ALBUM_WHY = "the other pictures of the album are not relayed"
PHRASES = {
    "given_up": "given up, it will not be posted",
    "refused": "refused, no retry",
    "too_large": GIVEN_UP_WITHOUT_TEXT,
    "picture_refused": GIVEN_UP_WITHOUT_TEXT,
}
"""What a report says when the post is given up on a network, by the kind of the report."""

TELEGRAM_LIMIT = "Telegram hands out no file over 20 MB"


class Telegram(Protocol):
    def get_updates(
        self, offset: int, timeout: int, allowed_updates: Sequence[str]
    ) -> list[dict[str, object]]: ...

    def send_message(
        self, chat: int | str, html: str, *, silent: bool = False, link_preview: bool = False
    ) -> int: ...

    def load_file(self, file_id: str) -> bytes:
        """The bytes of a file, held in memory."""


class Mastodon(Protocol):
    def max_characters(self) -> int:
        """The characters one status may hold."""

    def media_limits(self) -> MediaLimits:
        """The file sizes the server takes, each `None` when it does not say."""

    def upload_picture(self, data: bytes, kind: PictureKind, description: str | None = None) -> str:
        """Upload a picture; the id of the attachment."""

    def post(
        self,
        text: str,
        in_reply_to: str | None,
        idempotency_key: str,
        media_id: str | None = None,
    ) -> str:
        """Post one status, with the picture `media_id` if given; its id."""


class Bluesky(Protocol):
    def find(self, rkey: str) -> Ref | None:
        """The post under the key, or None."""

    def upload_photo(self, data: bytes) -> Blob:
        """Upload a photo; its blob."""

    def upload_video(self, data: bytes) -> Blob:
        """Upload a GIF (an MP4); its blob."""

    def post(
        self,
        part: BlueskyPart,
        created_at: str,
        rkey: str,
        root: Ref | None,
        parent: Ref | None,
        embed: dict[str, object] | None = None,
    ) -> Ref: ...


class _NoRoom(Exception):
    """The post cannot be split to fit the network."""


class _LoadError(Exception):
    """The picture cannot be loaded from Telegram yet: a failure of the part like any other.
    It holds nothing of what Telegram said, only the code."""

    retryable = True
    retry_after = None


class _NothingToPost(Exception):
    """The picture cannot go out on a network and the post has no text, so there is nothing to
    post there. `kind` is the report's, `why` its reason."""

    def __init__(self, kind: str, why: str) -> None:
        super().__init__(why)
        self.kind = kind
        self.why = why


@dataclass(frozen=True)
class _Withheld:
    """A picture that cannot go out on a network, for good: the kind of the report
    (`too_large` or `picture_refused`) and the reason."""

    kind: str
    why: str


def _too_large(size: int | None, limit: int | None) -> _Withheld:
    return _Withheld("too_large", f"too large ({size} bytes, the limit is {limit} bytes)")


def _telegram_too_large(size: int | None) -> _Withheld:
    named = "" if size is None else f"{size} bytes, "
    return _Withheld("too_large", f"too large ({named}{TELEGRAM_LIMIT})")


def _refused(detail: str) -> _Withheld:
    return _Withheld("picture_refused", f"refused ({detail})")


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
        self._pause_checked = False
        self._max_characters: int | None = None
        self._media_limits: MediaLimits | None = None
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
        else:
            self._answered()
        for update in updates:
            self._take(update)
        self._work()
        if waiting or self._state.posts:
            self._sleep(PAUSE)

    def _answered(self) -> None:
        """Note the poll Telegram answered; at the first one after a start, report a long pause."""
        now = int(self._now())
        previous = self._state.last_poll
        self._commit(set_last_poll(self._state, now))
        if self._pause_checked:
            return
        self._pause_checked = True
        if previous is not None and now - previous > PAUSE_REPORT_AFTER:
            since = datetime.fromtimestamp(previous, UTC).strftime("%Y-%m-%d %H:%M UTC")
            html = escape(
                f"The relay was paused since {since} for more than 24 hours: "
                "posts of that time may be missing and it cannot know which."
            )
            try:
                self._telegram.send_message(self._owner_id, html)
            except TelegramError as error:
                self._log(f"pause report not sent: {error}")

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
        self._commit(
            add_post(
                self._state,
                result.message_id,
                update_id,
                date=result.date,
                blocks=result.blocks,
                picture=result.picture,
                alt=result.alt,
                album=result.album,
            )
        )

    def _work(self) -> None:
        order = sorted(self._state.posts, key=lambda key: self._state.posts[key].update_id)
        for message_id in order:
            for network in NETWORKS:
                self._relay(message_id, network)
            self._commit(advance(self._state))

    def _ready(self, message_id: int, network: Network) -> bool:
        """Whether the post is waiting on the network, is read, is due, and no earlier post
        waits on that network."""
        post = self._state.posts.get(message_id)
        if post is None or post.progress(network).status != "pending":
            return False
        if post.blocks is None or self._due.get((message_id, network), 0) > self._now():
            return False
        return not any(
            other.update_id < post.update_id and other.progress(network).status == "pending"
            for other in self._state.posts.values()
        )

    # --- one post on one network

    def _relay(self, message_id: int, network: Network) -> None:
        if not self._ready(message_id, network):
            return
        post = self._state.posts[message_id]
        try:
            if network == "mastodon":
                self._send_mastodon(message_id, post)
            else:
                self._send_bluesky(message_id, post)
        except _NoRoom as error:
            self._give_up(message_id, network, "refused", f"no room: {error}")
        except _NothingToPost as error:
            self._give_up(message_id, network, error.kind, error.why)
        except (MastodonError, BlueskyError, _LoadError) as error:
            self._failed(message_id, network, error)
        else:
            self._commit(mark(self._state, message_id, network, "done"))
            count = len(self._state.posts[message_id].progress(network).parts)
            self._log(f"relayed message_id={message_id} network={network} parts={count}")

    def _parted(self, blocks: Sequence[Block]) -> list[str]:
        if self._max_characters is None:
            self._max_characters = self._mastodon.max_characters()
        try:
            return mastodon_parts(blocks, self._max_characters)
        except ValueError as error:
            raise _NoRoom(str(error)) from None

    def _send_mastodon(self, message_id: int, post: Post) -> None:
        texts = self._parted(post.blocks or ())
        has_text = bool(texts)
        picture = post.picture
        if picture is not None and not has_text:
            texts = [""]
        for index in range(len(self._parts(message_id, "mastodon")), len(texts)):
            parts = self._parts(message_id, "mastodon")
            reply_to = parts[-1].ref if parts else None
            media_id = None
            if index == 0 and picture is not None:
                media_id = self._mastodon_picture(message_id, post, picture, has_text)
            status = self._mastodon.post(
                texts[index],
                reply_to,
                idempotency_key(self._channel, message_id, index),
                media_id=media_id,
            )
            self._recorded(message_id, "mastodon", PostedPart(status))
            if media_id is not None:
                self._album_report(message_id, "mastodon")

    def _mastodon_picture(
        self, message_id: int, post: Post, picture: Picture, has_text: bool
    ) -> str | None:
        """The id of the picture uploaded to Mastodon, or None when it cannot go out for good
        (the owner is told; with no text the post is given up there)."""
        if self._media_limits is None:
            self._media_limits = self._mastodon.media_limits()
        is_photo = picture.kind is PictureKind.PHOTO
        limit = self._media_limits.image if is_photo else self._media_limits.video
        loaded = self._fetch(picture, limit)
        if isinstance(loaded, bytes):
            try:
                return self._mastodon.upload_picture(loaded, picture.kind, post.alt)
            except MastodonPictureRefused as error:
                loaded = _refused(str(error))
        self._left_out(message_id, "mastodon", loaded, has_text)
        return None

    def _send_bluesky(self, message_id: int, post: Post) -> None:
        date = post.date or 0
        try:
            texts = bluesky_parts(post.blocks or ())
        except ValueError as error:
            raise _NoRoom(str(error)) from None
        has_text = bool(texts)
        picture = post.picture
        if picture is not None and not has_text:
            texts = [BlueskyPart("", [])]
        created_at = datetime.fromtimestamp(date, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        for index in range(len(self._parts(message_id, "bluesky")), len(texts)):
            parts = self._parts(message_id, "bluesky")
            rkey = record_key(date, message_id, index)
            ref = self._bluesky.find(rkey)
            embed = None
            if ref is None:
                root = Ref(parts[0].ref, parts[0].cid or "") if parts else None
                parent = Ref(parts[-1].ref, parts[-1].cid or "") if parts else None
                if index == 0 and picture is not None:
                    embed = self._bluesky_picture(message_id, post, picture, has_text)
                ref = self._bluesky.post(texts[index], created_at, rkey, root, parent, embed=embed)
            self._recorded(message_id, "bluesky", PostedPart(ref.uri, ref.cid))
            if embed is not None:
                self._album_report(message_id, "bluesky")

    def _bluesky_picture(
        self, message_id: int, post: Post, picture: Picture, has_text: bool
    ) -> dict[str, object] | None:
        """The embed of the picture uploaded to Bluesky, or None when it cannot go out for good
        (the owner is told; with no text the post is given up there)."""
        is_photo = picture.kind is PictureKind.PHOTO
        loaded = self._fetch(picture, IMAGE_LIMIT if is_photo else VIDEO_LIMIT)
        if isinstance(loaded, bytes):
            try:
                if is_photo:
                    blob = self._bluesky.upload_photo(loaded)
                    return images_embed(blob, post.alt, picture.width, picture.height)
                blob = self._bluesky.upload_video(loaded)
                return video_embed(blob, post.alt, picture.width, picture.height)
            except BlueskyPictureRefused as error:
                loaded = _refused(str(error))
        self._left_out(message_id, "bluesky", loaded, has_text)
        return None

    def _fetch(self, picture: Picture, limit: int | None) -> bytes | _Withheld:
        """The picture's bytes from Telegram, or why it cannot go out on a network with that
        size `limit`. The size Telegram names is checked before the file is loaded, the length of
        the bytes after (Telegram may name none). A load that is not possible yet is a
        `_LoadError`."""
        if too_large(picture.size, limit):
            return _too_large(picture.size, limit)
        try:
            data = self._telegram.load_file(picture.file_id)
        except FileTooLargeError:
            return _telegram_too_large(picture.size)
        except FileRefusedError as error:
            code = "" if error.error_code is None else f", HTTP {error.error_code}"
            return _refused(f"Telegram would not hand out the file{code}")
        except TelegramError as error:
            code = "" if error.error_code is None else f" (HTTP {error.error_code})"
            raise _LoadError(f"could not load the picture from Telegram{code}") from None
        if too_large(len(data), limit):
            return _too_large(len(data), limit)
        return data

    def _left_out(
        self, message_id: int, network: Network, withheld: _Withheld, has_text: bool
    ) -> None:
        """The picture cannot go out on the network: the post goes without it and the owner is
        told, or, with no text, there is nothing to post there."""
        if not has_text:
            raise _NothingToPost(withheld.kind, withheld.why)
        self._log(
            f"left out the picture message_id={message_id} network={network}: "
            f"{withheld.why[:REASON]}"
        )
        self._report(message_id, network, withheld.kind, LEFT_OUT, withheld.why)

    def _album_report(self, message_id: int, network: Network) -> None:
        """After the first part went out with its picture: say that of an album only that one
        went out."""
        if self._state.posts[message_id].album:
            self._report(message_id, network, "album", ALBUM, ALBUM_WHY)

    def _parts(self, message_id: int, network: Network) -> tuple[PostedPart, ...]:
        return self._state.posts[message_id].progress(network).parts

    def _recorded(self, message_id: int, network: Network, part: PostedPart) -> None:
        self._commit(record_part(self._state, message_id, network, part))
        self._attempts.pop((message_id, network), None)

    # --- failures and reports

    def _failed(
        self, message_id: int, network: Network, error: MastodonError | BlueskyError | _LoadError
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
        self._report(message_id, network, kind, PHRASES[kind], why)

    def _report(
        self, message_id: int, network: Network, kind: str, phrase: str, why: object
    ) -> None:
        """Tell the owner once per post, network and kind. A report that cannot be sent is
        only logged."""
        post = self._state.posts[message_id]
        if kind in post.progress(network).reports:
            return
        text = " ".join(" ".join(block.text for block in post.blocks or ()).split())
        if text or post.picture is None:
            subject = f'the post "{text[:EXCERPT]}"'
        else:
            subject = NO_TEXT if not post.alt else f'{NO_TEXT} ("{post.alt[:EXCERPT]}")'
        html = escape(f"{NAMES[network]}: {subject} {phrase}: {str(why)[:REASON]}")
        try:
            self._telegram.send_message(self._owner_id, html)
        except TelegramError as error:
            self._log(f"report for message_id={message_id} network={network} not sent: {error}")
            return
        self._commit(record_report(self._state, message_id, network, kind))
