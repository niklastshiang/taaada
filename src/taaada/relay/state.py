"""The relay's state: Telegram's offset and the posts not yet finished, with a JSON file behind.

Pure data and small functions. Every operation returns a new `State`; the loop decides when to
call what and when to `save`. The file holds no secret; it is written with mode 0600 anyway."""

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, cast

from taaada.split import Block, BlockKind, Run, Style

Network = Literal["mastodon", "bluesky"]
Status = Literal["pending", "done", "given_up"]

NETWORKS: tuple[Network, ...] = ("mastodon", "bluesky")
STATUSES: tuple[Status, ...] = ("pending", "done", "given_up")
VERSION = 2
"""The version written. Version 1 files (no blocks, date or last poll) are still read."""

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
    """One network's progress with one post. Times are Unix seconds. `last_report` names the
    report sent last (the loop's own word), so each is sent once."""

    status: Status = "pending"
    parts: tuple[PostedPart, ...] = ()
    first_failure: int | None = None
    last_report: str | None = None


@dataclass(frozen=True)
class Post:
    """A channel post not yet confirmed to Telegram: the update that carried it, its time
    (Unix seconds) and its blocks, and its progress on each network. `date` and `blocks` are
    None for a post from a version-1 file and for a skip."""

    update_id: int
    date: int | None = None
    blocks: tuple[Block, ...] | None = None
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
) -> State:
    """Start tracking a post (both networks pending). An id already tracked is left as it is,
    except that a post without blocks (from a version-1 file) takes the ones given."""
    stored = None if blocks is None else tuple(blocks)
    known = state.posts.get(message_id)
    if known is not None:
        if known.blocks is not None or stored is None:
            return state
        return replace(
            state, posts={**state.posts, message_id: replace(known, date=date, blocks=stored)}
        )
    return replace(state, posts={**state.posts, message_id: Post(update_id, date, stored)})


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
    """Note that the report `report` was sent."""
    progress = state.posts[message_id].progress(network)
    return _update(state, message_id, network, replace(progress, last_report=report))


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
        "last_report": progress.last_report,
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


def to_json(state: State) -> str:
    """The state as JSON text (version 2).

    A post is `{"update_id", "date", "blocks", "mastodon", "bluesky"}`. `date` is Unix seconds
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


def _progress_from_json(data: object, where: str) -> Progress:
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
        _get(data, "last_report", (str, type(None)), where),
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
    return Post(
        _get(data, "update_id", (int,), where),
        date,
        blocks,
        _progress_from_json(_get(data, "mastodon", (dict,), where), f"{where}, mastodon"),
        _progress_from_json(_get(data, "bluesky", (dict,), where), f"{where}, bluesky"),
    )


def from_json(text: str) -> State:
    """The state from JSON text (version 1 or 2); `StateError` when it is not a valid state."""
    try:
        document = json.loads(text)
    except ValueError as error:
        raise StateError(f"not valid JSON: {error}") from error
    version = _get(document, "version", (int,), "file")
    if version not in (1, 2):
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
