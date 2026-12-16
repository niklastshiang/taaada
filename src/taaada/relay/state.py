"""The relay's state: Telegram's offset and the posts not yet finished, with a JSON file behind.

Pure data and small functions. Every operation returns a new `State`; the loop decides when to
call what and when to `save`. The file holds no secret; it is written with mode 0600 anyway."""

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, cast

from taaada.pictures import Picture, PictureKind
from taaada.split import Block, BlockKind, Run, Style

Network = Literal["mastodon", "bluesky"]
Status = Literal["pending", "done", "given_up"]

NETWORKS: tuple[Network, ...] = ("mastodon", "bluesky")
STATUSES: tuple[Status, ...] = ("pending", "done", "given_up")
VERSION = 3
"""The version written. Version 1 files (no blocks, date or last poll) and version 2 files (no
picture, alternative text or album mark; one `last_report` where version 3 has the list
`reports`) are still read."""

KINDS: tuple[BlockKind, ...] = ("paragraph", "preformatted", "quote")
STYLE_NAMES = {style.name.lower(): style for style in Style}


class StateError(Exception):
    """The state file cannot be read as a state. The message says why; nothing is reset."""


@dataclass(frozen=True)
class PostedPart:
    """What a network returned for a part: Mastodon the status id (`ref`), Bluesky the uri
    (`ref`) and the cid (`cid`)."""

    ref: str
    cid: str | None = None


@dataclass(frozen=True)
class Progress:
    """One network's progress with one post. Times are Unix seconds. `reports` names the kinds
    of report already sent (the loop's own words), in the order they were sent and without
    repeats, so each is sent once, also after a restart."""

    status: Status = "pending"
    parts: tuple[PostedPart, ...] = ()
    first_failure: int | None = None
    reports: tuple[str, ...] = ()


@dataclass(frozen=True)
class Post:
    """A channel post not yet confirmed to Telegram: the update that carried it, its time
    (Unix seconds) and its blocks, and its progress on each network. `date` and `blocks` are
    None for a post from a version-1 file and for a skip. A post with a picture keeps it
    (Telegram's `file_id` and the rest, so that a restart can load it again), its alternative
    text and whether its message belongs to an album; its blocks may be none."""

    update_id: int
    date: int | None = None
    blocks: tuple[Block, ...] | None = None
    picture: Picture | None = None
    alt: str | None = None
    album: bool = False
    mastodon: Progress = Progress()
    bluesky: Progress = Progress()

    def progress(self, network: Network) -> Progress:
        return self.mastodon if network == "mastodon" else self.bluesky

    @property
    def finished(self) -> bool:
        """Done or given up on both networks."""
        return self.mastodon.status != "pending" and self.bluesky.status != "pending"


@dataclass(frozen=True)
class State:
    """`offset` is the next update id to ask Telegram for; `last_poll` is the time (Unix
    seconds) of the last poll Telegram answered, None if there was none; `posts` is keyed by
    message id."""

    offset: int = 0
    posts: dict[int, Post] = field(default_factory=dict)
    last_poll: int | None = None


def add_post(
    state: State,
    message_id: int,
    update_id: int,
    *,
    date: int | None = None,
    blocks: Sequence[Block] | None = None,
    picture: Picture | None = None,
    alt: str | None = None,
    album: bool = False,
) -> State:
    """Start tracking a post (both networks pending). An id already tracked is left as it is,
    except that a post without blocks (from a version-1 file) takes the ones given, with the
    picture, the alternative text and the album mark."""
    stored = None if blocks is None else tuple(blocks)
    known = state.posts.get(message_id)
    if known is not None:
        if known.blocks is not None or stored is None:
            return state
        filled = replace(known, date=date, blocks=stored, picture=picture, alt=alt, album=album)
        return replace(state, posts={**state.posts, message_id: filled})
    post = Post(update_id, date, stored, picture, alt, album)
    return replace(state, posts={**state.posts, message_id: post})


def set_last_poll(state: State, at: int) -> State:
    """Note the time of a poll that Telegram answered."""
    return replace(state, last_poll=at)


def _update(state: State, message_id: int, network: Network, change: Progress) -> State:
    post = state.posts[message_id]
    post = (
        replace(post, mastodon=change) if network == "mastodon" else replace(post, bluesky=change)
    )
    return replace(state, posts={**state.posts, message_id: post})


def record_part(state: State, message_id: int, network: Network, part: PostedPart) -> State:
    """Append a part the network has accepted (parts are in order)."""
    progress = state.posts[message_id].progress(network)
    return _update(state, message_id, network, replace(progress, parts=(*progress.parts, part)))


def mark(state: State, message_id: int, network: Network, status: Status) -> State:
    """Set the network's status for the post: pending, done or given_up."""
    progress = state.posts[message_id].progress(network)
    return _update(state, message_id, network, replace(progress, status=status))


def record_failure(state: State, message_id: int, network: Network, at: int) -> State:
    """Note a failure at time `at`; only the first one is kept."""
    progress = state.posts[message_id].progress(network)
    if progress.first_failure is not None:
        return state
    return _update(state, message_id, network, replace(progress, first_failure=at))


def record_report(state: State, message_id: int, network: Network, report: str) -> State:
    """Note that a report of the kind `report` was sent; a kind already noted stays where it is."""
    progress = state.posts[message_id].progress(network)
    if report in progress.reports:
        return state
    return _update(
        state, message_id, network, replace(progress, reports=(*progress.reports, report))
    )


def confirmable(state: State) -> tuple[int, ...]:
    """The update ids that may be confirmed now, in order: the posts that are finished, taken
    from the oldest update on, up to the first one that is not. A finished later post does not
    let the offset jump over an unfinished earlier one."""
    ids: list[int] = []
    for post in sorted(state.posts.values(), key=lambda post: post.update_id):
        if not post.finished:
            break
        ids.append(post.update_id)
    return tuple(ids)


def advance(state: State) -> State:
    """Move the offset past the confirmable updates and forget those posts."""
    ids = confirmable(state)
    if not ids:
        return state
    kept = {key: post for key, post in state.posts.items() if post.update_id > ids[-1]}
    return replace(state, offset=max(state.offset, ids[-1] + 1), posts=kept)


# --- the file ---------------------------------------------------------------------------------


def _progress_to_json(progress: Progress) -> dict[str, Any]:
    return {
        "status": progress.status,
        "parts": [{"ref": part.ref, "cid": part.cid} for part in progress.parts],
        "first_failure": progress.first_failure,
        "reports": list(progress.reports),
    }


def _run_to_json(run: Run) -> dict[str, Any]:
    return {
        "text": run.text,
        "styles": sorted(style.name.lower() for style in run.styles),
        "link": run.link,
        "tag": run.tag,
    }


def _block_to_json(block: Block) -> dict[str, Any]:
    return {
        "kind": block.kind,
        "language": block.language,
        "runs": [_run_to_json(run) for run in block.runs],
    }


def _picture_to_json(picture: Picture | None) -> dict[str, Any] | None:
    if picture is None:
        return None
    return {
        "kind": picture.kind.value,
        "file_id": picture.file_id,
        "width": picture.width,
        "height": picture.height,
        "size": picture.size,
    }


def to_json(state: State) -> str:
    """The state as JSON text (version 3).

    A post is `{"update_id", "date", "blocks", "picture", "alt", "album", "mastodon",
    "bluesky"}`. `picture` is null or `{"kind": "photo" | "gif", "file_id", "width", "height",
    "size"}` (`size` a number of bytes or null), `alt` a string or null, `album` a boolean.
    `date` is Unix seconds
    or null; `blocks` is null or a list of `{"kind": "paragraph" | "preformatted" | "quote",
    "language": string or null, "runs": [...]}`, a run being `{"text", "styles", "link", "tag"}`
    with `styles` a sorted list of lower-case style names (bold, italic, underline,
    strikethrough, code), `link` a string or null and `tag` a boolean. The file's top level is
    `{"version", "offset", "last_poll", "posts"}`."""
    posts = {
        str(key): {
            "update_id": post.update_id,
            "date": post.date,
            "blocks": None
            if post.blocks is None
            else [_block_to_json(block) for block in post.blocks],
            "picture": _picture_to_json(post.picture),
            "alt": post.alt,
            "album": post.album,
            "mastodon": _progress_to_json(post.mastodon),
            "bluesky": _progress_to_json(post.bluesky),
        }
        for key, post in sorted(state.posts.items())
    }
    document = {
        "version": VERSION,
        "offset": state.offset,
        "last_poll": state.last_poll,
        "posts": posts,
    }
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def _get(data: object, key: str, kinds: tuple[type, ...], where: str) -> Any:
    if not isinstance(data, dict) or key not in data:
        raise StateError(f"{where}: missing '{key}'")
    value = data[key]
    if (isinstance(value, bool) and bool not in kinds) or not isinstance(value, kinds):
        raise StateError(f"{where}: '{key}' has the wrong type")
    return value


def _optional(data: object, key: str, kinds: tuple[type, ...], where: str) -> Any:
    """Like `_get`, but a missing key is None."""
    if isinstance(data, dict) and key not in data:
        return None
    return _get(data, key, kinds, where)


def _whole(data: object, key: str, least: int, where: str) -> int:
    value: int = _get(data, key, (int,), where)
    if value < least:
        raise StateError(f"{where}: '{key}' must be at least {least}")
    return value


def _picture_from_json(data: object, where: str) -> Picture:
    kind = _get(data, "kind", (str,), where)
    if kind not in {member.value for member in PictureKind}:
        raise StateError(f"{where}: unknown kind")
    file_id = _get(data, "file_id", (str,), where)
    if not file_id:
        raise StateError(f"{where}: 'file_id' must not be empty")
    width, height = _whole(data, "width", 1, where), _whole(data, "height", 1, where)
    size = _optional(data, "size", (int, type(None)), where)
    if size is not None and size < 0:
        raise StateError(f"{where}: 'size' must not be negative")
    return Picture(PictureKind(kind), file_id, width, height, size)


def _reports_from_json(data: object, version: int, where: str) -> tuple[str, ...]:
    """The kinds of report sent: the list of a version-3 file, or the one `last_report` of an
    older file (a tuple of one, or none)."""
    if version < 3:
        last: str | None = _get(data, "last_report", (str, type(None)), where)
        return () if last is None else (last,)
    stored = _get(data, "reports", (list,), where)
    if not all(isinstance(kind, str) for kind in stored):
        raise StateError(f"{where}: 'reports' must hold strings")
    if len(set(stored)) != len(stored):
        raise StateError(f"{where}: 'reports' must not repeat a report")
    return tuple(stored)


def _progress_from_json(data: object, version: int, where: str) -> Progress:
    status = _get(data, "status", (str,), where)
    if status not in STATUSES:
        raise StateError(f"{where}: unknown status")
    parts = tuple(
        PostedPart(
            _get(part, "ref", (str,), where),
            _get(part, "cid", (str, type(None)), where),
        )
        for part in _get(data, "parts", (list,), where)
    )
    return Progress(
        cast(Status, status),
        parts,
        _get(data, "first_failure", (int, type(None)), where),
        _reports_from_json(data, version, where),
    )


def _run_from_json(data: object, where: str) -> Run:
    names = _get(data, "styles", (list,), where)
    if not all(isinstance(name, str) and name in STYLE_NAMES for name in names):
        raise StateError(f"{where}: unknown style")
    return Run(
        _get(data, "text", (str,), where),
        frozenset(STYLE_NAMES[name] for name in names),
        _get(data, "link", (str, type(None)), where),
        _get(data, "tag", (bool,), where),
    )


def _block_from_json(data: object, where: str) -> Block:
    kind = _get(data, "kind", (str,), where)
    if kind not in KINDS:
        raise StateError(f"{where}: unknown kind")
    runs = tuple(
        _run_from_json(run, f"{where}, run {index}")
        for index, run in enumerate(_get(data, "runs", (list,), where))
    )
    return Block(cast(BlockKind, kind), runs, _get(data, "language", (str, type(None)), where))


def _blocks_from_json(blocks: list[object], where: str) -> tuple[Block, ...]:
    return tuple(
        _block_from_json(block, f"{where}, block {index}") for index, block in enumerate(blocks)
    )


def _post_from_json(data: object, version: int, where: str) -> Post:
    date: int | None = None
    blocks: tuple[Block, ...] | None = None
    if version >= 2:
        date = _get(data, "date", (int, type(None)), where)
        stored = _get(data, "blocks", (list, type(None)), where)
        blocks = None if stored is None else _blocks_from_json(stored, where)
    picture: Picture | None = None
    alt: str | None = None
    album = False
    if version >= 3:
        stored_picture = _get(data, "picture", (dict, type(None)), where)
        if stored_picture is not None:
            picture = _picture_from_json(stored_picture, f"{where}, picture")
        alt = _optional(data, "alt", (str, type(None)), where)
        if alt == "":
            raise StateError(f"{where}: 'alt' must not be empty")
        album = _get(data, "album", (bool,), where)
    return Post(
        _get(data, "update_id", (int,), where),
        date,
        blocks,
        picture,
        alt,
        album,
        _progress_from_json(_get(data, "mastodon", (dict,), where), version, f"{where}, mastodon"),
        _progress_from_json(_get(data, "bluesky", (dict,), where), version, f"{where}, bluesky"),
    )


def from_json(text: str) -> State:
    """The state from JSON text (version 1, 2 or 3); `StateError` when it is not a valid state."""
    try:
        document = json.loads(text)
    except ValueError as error:
        raise StateError(f"not valid JSON: {error}") from error
    version = _get(document, "version", (int,), "file")
    if version not in (1, 2, 3):
        raise StateError("file: unknown version")
    posts: dict[int, Post] = {}
    for key, data in _get(document, "posts", (dict,), "file").items():
        where = f"post {key}"
        try:
            message_id = int(key)
        except ValueError as error:
            raise StateError(f"{where}: the key is not a message id") from error
        posts[message_id] = _post_from_json(data, version, where)
    last_poll = _get(document, "last_poll", (int, type(None)), "file") if version >= 2 else None
    return State(_get(document, "offset", (int,), "file"), posts, last_poll)


def load(path: Path) -> State:
    """The state in `path`. A missing file is a fresh state (offset 0); an unreadable or
    corrupt one is a `StateError` that names the file. It is never reset silently."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return State()
    except (OSError, UnicodeDecodeError) as error:
        raise StateError(f"{path}: cannot be read: {error}") from error
    try:
        return from_json(text)
    except StateError as error:
        raise StateError(f"{path}: {error}") from error


def save(path: Path, state: State) -> None:
    """Write the state atomically: a temporary file in the same directory (mode 0600), fsync,
    then `os.replace`. A crash leaves the old file or the new one, never half of one."""
    temporary = path.with_name(f"{path.name}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(to_json(state))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
