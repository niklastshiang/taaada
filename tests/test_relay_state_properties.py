"""Property tests for `state`: any run of operations survives save and load."""

import json
import tempfile
from collections.abc import Callable
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from taaada.pictures import Picture, PictureKind
from taaada.relay.state import (
    NETWORKS,
    Network,
    PostedPart,
    State,
    StateError,
    Status,
    add_post,
    advance,
    confirmable,
    from_json,
    load,
    mark,
    record_failure,
    record_part,
    record_report,
    save,
    set_last_poll,
    to_json,
)
from taaada.split import Block, Run, Style

FAST = settings(max_examples=60, deadline=None, derandomize=True, database=None)

type Operation = Callable[[State], State]

TEXT = st.text(max_size=8)
KEY = st.integers(0, 4)
NETWORK = st.sampled_from(NETWORKS)


def only_known(key: int, change: Operation) -> Operation:
    return lambda state: change(state) if key in state.posts else state


RUN = st.builds(
    Run,
    TEXT,
    st.frozensets(st.sampled_from(list(Style))),
    st.none() | TEXT,
    st.booleans(),
)
BLOCK = st.builds(
    Block,
    st.sampled_from(["paragraph", "preformatted", "quote"]),
    st.lists(RUN, max_size=3).map(tuple),
    st.none() | TEXT,
)


PICTURE = st.builds(
    Picture,
    st.sampled_from(list(PictureKind)),
    st.text(min_size=1, max_size=8),
    st.integers(1, 10**6),
    st.integers(1, 10**6),
    st.none() | st.integers(0, 10**9),
)


def add(
    key: int,
    update_id: int,
    date: int | None,
    blocks: list[Block] | None,
    picture: Picture | None = None,
    alt: str | None = None,
    album: bool = False,
) -> Operation:
    return lambda state: add_post(
        state, key, update_id, date=date, blocks=blocks, picture=picture, alt=alt, album=album
    )


def poll(at: int) -> Operation:
    return lambda state: set_last_poll(state, at)


def part(key: int, network: Network, value: PostedPart) -> Operation:
    return only_known(key, lambda state: record_part(state, key, network, value))


def status(key: int, network: Network, value: Status) -> Operation:
    return only_known(key, lambda state: mark(state, key, network, value))


def failure(key: int, network: Network, at: int) -> Operation:
    return only_known(key, lambda state: record_failure(state, key, network, at))


def report(key: int, network: Network, text: str) -> Operation:
    return only_known(key, lambda state: record_report(state, key, network, text))


OPERATION: st.SearchStrategy[Operation] = st.one_of(
    st.builds(
        add,
        KEY,
        st.integers(0, 50),
        st.none() | st.integers(0, 10**10),
        st.none() | st.lists(BLOCK, max_size=3),
        st.none() | PICTURE,
        st.none() | st.text(min_size=1, max_size=8),
        st.booleans(),
    ),
    st.builds(poll, st.integers(0, 10**10)),
    st.builds(part, KEY, NETWORK, st.builds(PostedPart, TEXT, st.none() | TEXT)),
    st.builds(status, KEY, NETWORK, st.sampled_from(["pending", "done", "given_up"])),
    st.builds(failure, KEY, NETWORK, st.integers(0, 10**10)),
    st.builds(report, KEY, NETWORK, TEXT),
    st.just(advance),
)


@FAST
@given(st.lists(OPERATION, max_size=30))
def test_save_load_gives_back_an_equal_state(operations: list[Operation]) -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "state.json"
        state = State()
        for operation in operations:
            state = operation(state)
            save(path, state)
            assert load(path) == state


@FAST
@given(st.lists(OPERATION, max_size=30))
def test_confirmable_is_a_finished_prefix_in_update_order(operations: list[Operation]) -> None:
    state = State()
    for operation in operations:
        state = operation(state)
    ids = confirmable(state)
    assert list(ids) == sorted(ids)
    unfinished = [p.update_id for p in state.posts.values() if not p.finished]
    assert all(not unfinished or i < min(unfinished) for i in ids)
    assert advance(state).offset >= state.offset


SECRET = "SECRET-FILE-ID"
ODD = st.recursive(
    st.none() | st.booleans() | st.integers(-5, 10**30) | st.floats() | st.text(max_size=6),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=6), inner, max_size=3)
    ),
    max_leaves=6,
)
ODD_PICTURE = st.fixed_dictionaries(
    {},
    optional={
        "kind": ODD | st.sampled_from(["photo", "gif"]),
        "file_id": ODD | st.just(SECRET),
        "width": ODD | st.just(3),
        "height": ODD | st.just(3),
        "size": ODD | st.just(3),
    },
)


@FAST
@given(
    picture=ODD | ODD_PICTURE,
    alt=ODD | st.text(max_size=4),
    album=ODD | st.booleans(),
    version=st.sampled_from([1, 2, 3, 4]),
)
def test_odd_picture_entries_raise_only_state_error(
    picture: object, alt: object, album: object, version: int
) -> None:
    document = json.loads(to_json(add_post(State(), 1, 1, date=1, blocks=[])))
    document["version"] = version
    document["posts"]["1"].update(picture=picture, alt=alt, album=album)
    try:
        loaded = from_json(json.dumps(document))
    except StateError as error:
        assert SECRET not in str(error)
    else:
        if version < 3:
            assert loaded.posts[1].picture is None
        assert from_json(to_json(loaded)) == loaded


@FAST
@given(reports=ODD | st.lists(st.text(max_size=4), max_size=4), version=st.sampled_from([2, 3]))
def test_odd_reports_raise_only_state_error(reports: object, version: int) -> None:
    document = json.loads(to_json(add_post(State(), 1, 1, date=1, blocks=[])))
    document["version"] = version
    progress = document["posts"]["1"]["bluesky"]
    del progress["reports"]
    progress["reports" if version == 3 else "last_report"] = reports
    try:
        loaded = from_json(json.dumps(document))
    except StateError:
        return
    kept = loaded.posts[1].bluesky.reports
    assert len(set(kept)) == len(kept)
    assert from_json(to_json(loaded)) == loaded
