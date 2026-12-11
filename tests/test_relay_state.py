"""Tests for `state`: the file, the atomic save, resuming, and the order of the offset."""

import json
import os
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from taaada.relay import state as state_module
from taaada.relay.state import (
    Post,
    PostedPart,
    Progress,
    State,
    StateError,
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


def full_state() -> State:
    s = add_post(State(offset=7), 100, 7)
    s = record_part(s, 100, "mastodon", PostedPart("111"))
    s = record_part(s, 100, "bluesky", PostedPart("at://x/1", "cid1"))
    s = record_failure(s, 100, "bluesky", 1000)
    s = record_report(s, 100, "bluesky", "failed")
    s = mark(s, 100, "mastodon", "done")
    return add_post(s, 101, 8)


def test_fresh_state_when_file_missing(tmp_path: Path) -> None:
    assert load(tmp_path / "state.json") == State(0, {})


def test_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    s = full_state()
    save(path, s)
    assert load(path) == s
    assert from_json(to_json(s)) == s


def test_json_shape() -> None:
    s = add_post(State(offset=3), 100, 3)
    s = record_part(s, 100, "bluesky", PostedPart("at://x/1", "c"))
    assert json.loads(to_json(s)) == {
        "version": 2,
        "offset": 3,
        "last_poll": None,
        "posts": {
            "100": {
                "update_id": 3,
                "date": None,
                "blocks": None,
                "mastodon": {
                    "status": "pending",
                    "parts": [],
                    "first_failure": None,
                    "last_report": None,
                },
                "bluesky": {
                    "status": "pending",
                    "parts": [{"ref": "at://x/1", "cid": "c"}],
                    "first_failure": None,
                    "last_report": None,
                },
            }
        },
    }


def test_save_mode_and_no_temp_left(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    save(path, State())
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


def test_crash_between_write_and_replace_keeps_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "state.json"
    old = full_state()
    save(path, old)

    def crash(*_: object) -> None:
        raise OSError("power cut")

    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError, match="power cut"):
        save(path, State(offset=99))
    monkeypatch.undo()
    assert load(path) == old
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


def test_save_over_stale_temp_file(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    (tmp_path / "state.json.tmp").write_text("x" * 10_000)
    save(path, State(offset=1))
    assert load(path) == State(offset=1)


def test_resume_after_part_two_of_three(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    s = add_post(State(), 5, 40)
    s = record_part(s, 5, "mastodon", PostedPart("a"))
    s = record_part(s, 5, "mastodon", PostedPart("b"))
    save(path, s)
    resumed = load(path)
    progress = resumed.posts[5].mastodon
    assert [p.ref for p in progress.parts] == ["a", "b"]
    assert progress.status == "pending"
    assert resumed.posts[5].bluesky == Progress()
    assert not resumed.posts[5].finished


def test_finished_needs_both_networks() -> None:
    s = add_post(State(), 1, 1)
    assert not s.posts[1].finished
    s = mark(s, 1, "mastodon", "done")
    assert not s.posts[1].finished
    s = mark(s, 1, "bluesky", "given_up")
    assert s.posts[1].finished
    s = mark(s, 1, "mastodon", "pending")
    assert not s.posts[1].finished


def test_add_post_keeps_existing() -> None:
    s = record_part(add_post(State(), 1, 1), 1, "mastodon", PostedPart("a"))
    assert add_post(s, 1, 9) == s


def test_first_failure_is_kept() -> None:
    s = add_post(State(), 1, 1)
    s = record_failure(s, 1, "mastodon", 10)
    s = record_failure(s, 1, "mastodon", 20)
    assert s.posts[1].mastodon.first_failure == 10
    assert s.posts[1].bluesky.first_failure is None


def test_operations_leave_the_old_state_alone() -> None:
    s = add_post(State(), 1, 1)
    mark(s, 1, "mastodon", "done")
    assert s.posts[1].mastodon.status == "pending"


def finish(s: State, message_id: int) -> State:
    return mark(mark(s, message_id, "mastodon", "done"), message_id, "bluesky", "given_up")


def test_offset_moves_only_in_order() -> None:
    s = add_post(add_post(add_post(State(), 10, 4), 11, 5), 12, 6)
    s = finish(s, 11)
    assert confirmable(s) == ()
    assert advance(s) == s
    s = finish(s, 10)
    assert confirmable(s) == (4, 5)
    s = advance(s)
    assert s.offset == 6
    assert list(s.posts) == [12]
    s = advance(finish(s, 12))
    assert s.offset == 7
    assert s.posts == {}


def test_order_is_by_update_id_not_message_id() -> None:
    s = add_post(add_post(State(), 20, 9), 10, 8)
    s = finish(s, 20)
    assert confirmable(s) == ()
    assert advance(finish(s, 10)).offset == 10


def test_advance_never_lowers_offset() -> None:
    s = finish(add_post(State(offset=50), 1, 3), 1)
    assert advance(s).offset == 50


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[]",
        "{}",
        '{"version": 3, "offset": 0, "posts": {}}',
        '{"version": 2, "offset": 0, "posts": {}}',
        '{"version": true, "offset": 0, "posts": {}}',
        '{"version": 1, "offset": "0", "posts": {}}',
        '{"version": 1, "offset": true, "posts": {}}',
        '{"version": 1, "offset": 0}',
        '{"version": 1, "offset": 0, "posts": []}',
        '{"version": 1, "offset": 0, "posts": {"x": {}}}',
    ],
)
def test_corrupt_text_is_an_error(text: str) -> None:
    with pytest.raises(StateError):
        from_json(text)


def valid() -> Any:
    return json.loads(to_json(full_state()))


def corrupt_cases() -> list[Any]:
    mutations: list[Callable[[Any], object]] = [
        lambda d: d["posts"]["100"].pop("update_id"),
        lambda d: d["posts"]["100"].update(update_id="1"),
        lambda d: d["posts"]["100"]["mastodon"].update(status="finished"),
        lambda d: d["posts"]["100"]["mastodon"].update(status=1),
        lambda d: d["posts"]["100"]["mastodon"].update(parts={}),
        lambda d: d["posts"]["100"]["mastodon"].update(parts=[{"ref": 1, "cid": None}]),
        lambda d: d["posts"]["100"]["mastodon"].update(parts=[{"ref": "a"}]),
        lambda d: d["posts"]["100"]["mastodon"].update(parts=[{"ref": "a", "cid": 3}]),
        lambda d: d["posts"]["100"]["bluesky"].update(first_failure="now"),
        lambda d: d["posts"]["100"]["bluesky"].update(last_report=5),
        lambda d: d["posts"]["100"]["bluesky"].pop("last_report"),
        lambda d: d["posts"]["100"].pop("bluesky"),
        lambda d: d["posts"].update(abc=d["posts"]["100"]),
    ]
    cases = []
    for mutate in mutations:
        data = valid()
        mutate(data)
        cases.append(data)
    return cases


@pytest.mark.parametrize("data", corrupt_cases())
def test_corrupt_content_is_an_error(data: Any) -> None:
    with pytest.raises(StateError):
        from_json(json.dumps(data))


def test_valid_baseline_loads() -> None:
    assert from_json(json.dumps(valid())) == full_state()


def test_load_corrupt_file_names_it_and_leaves_it(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text("{broken")
    with pytest.raises(StateError, match="state.json"):
        load(path)
    assert path.read_text() == "{broken"


def test_load_unreadable_file(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(StateError, match="cannot be read"):
        load(path)
    with pytest.raises(StateError, match="cannot be read"):
        load(tmp_path)


def test_public_names() -> None:
    assert state_module.NETWORKS == ("mastodon", "bluesky")
    assert Post(1).progress("bluesky") == Progress()


# survivors of the mutation run


def test_progress_and_changes_address_each_network_on_its_own() -> None:
    s = add_post(State(), 1, 1)
    s = record_report(s, 1, "bluesky", "failed")
    s = mark(s, 1, "bluesky", "given_up")
    assert s.posts[1].mastodon == Progress()
    assert s.posts[1].bluesky == Progress(status="given_up", last_report="failed")
    assert s.posts[1].progress("bluesky") is s.posts[1].bluesky
    assert s.posts[1].progress("mastodon") is s.posts[1].mastodon
    s = record_report(s, 1, "mastodon", "late")
    assert s.posts[1].mastodon == Progress(last_report="late")
    assert s.posts[1].bluesky.last_report == "failed"
    s = mark(s, 1, "mastodon", "done")
    assert s.posts[1].mastodon == Progress(status="done", last_report="late")


def test_the_file_text_is_indented_sorted_and_ends_with_a_newline() -> None:
    s = add_post(State(offset=3), 100, 3)
    s = add_post(s, 20, 4)
    text = to_json(s)
    assert text.endswith("}\n")
    lines = text.splitlines()
    assert lines[1] == '  "last_poll": null,'
    assert lines[2] == '  "offset": 3,'
    assert lines[3] == '  "posts": {'
    assert lines[4] == '    "100": {'  # keys sort as text
    assert text.index('"bluesky"') < text.index('"mastodon"')
    assert text.index('"first_failure"') < text.index('"last_report"') < text.index('"parts"')
    assert text.index('"posts"') < text.index('"version"')


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d.pop("version"), r"^file: missing 'version'$"),
        (lambda d: d.update(version="1"), r"^file: 'version' has the wrong type$"),
        (lambda d: d.update(version=3), r"^file: unknown version$"),
        (lambda d: d.pop("posts"), r"^file: missing 'posts'$"),
        (lambda d: d.update(posts=[]), r"^file: 'posts' has the wrong type$"),
        (lambda d: d.pop("offset"), r"^file: missing 'offset'$"),
        (lambda d: d.update(offset="0"), r"^file: 'offset' has the wrong type$"),
        (lambda d: d["posts"].update(abc={}), r"^post abc: the key is not a message id$"),
        (lambda d: d["posts"]["100"].pop("update_id"), r"^post 100: missing 'update_id'$"),
        (lambda d: d["posts"]["100"].pop("mastodon"), r"^post 100: missing 'mastodon'$"),
        (
            lambda d: d["posts"]["100"].update(bluesky=1),
            r"^post 100: 'bluesky' has the wrong type$",
        ),
        (lambda d: d["posts"]["100"].pop("bluesky"), r"^post 100: missing 'bluesky'$"),
        (
            lambda d: d["posts"]["100"]["mastodon"].pop("status"),
            r"^post 100, mastodon: missing 'status'$",
        ),
        (
            lambda d: d["posts"]["100"]["bluesky"].update(status="finished"),
            r"^post 100, bluesky: unknown status$",
        ),
        (
            lambda d: d["posts"]["100"]["mastodon"].update(parts={}),
            r"^post 100, mastodon: 'parts' has the wrong type$",
        ),
        (
            lambda d: d["posts"]["100"]["mastodon"].update(parts=[{"cid": None}]),
            r"^post 100, mastodon: missing 'ref'$",
        ),
        (
            lambda d: d["posts"]["100"]["mastodon"].update(parts=[{"ref": "a"}]),
            r"^post 100, mastodon: missing 'cid'$",
        ),
        (
            lambda d: d["posts"]["100"]["bluesky"].update(first_failure="now"),
            r"^post 100, bluesky: 'first_failure' has the wrong type$",
        ),
        (
            lambda d: d["posts"]["100"]["bluesky"].update(last_report=5),
            r"^post 100, bluesky: 'last_report' has the wrong type$",
        ),
    ],
)
def test_a_corrupt_file_says_where_and_why(mutate: Callable[[Any], object], message: str) -> None:
    data = valid()
    mutate(data)
    with pytest.raises(StateError, match=message):
        from_json(json.dumps(data))


def test_text_that_is_not_json_says_so() -> None:
    with pytest.raises(StateError, match=r"^not valid JSON: "):
        from_json("{broken")


def run_in_ascii_locale(code: str, path: Path) -> None:
    """Run `code` (which gets `path`) in a Python whose default text encoding is not UTF-8."""
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(sys.path),
        "LC_ALL": "C",
        "PYTHONUTF8": "0",
        "PYTHONCOERCECLOCALE": "0",
    }
    subprocess.run([sys.executable, "-X", "utf8=0", "-c", code, str(path)], env=env, check=True)


def test_a_file_in_utf8_loads_whatever_the_locale(tmp_path: Path) -> None:
    """A hand-edited file may hold raw UTF-8 (the program itself writes ASCII escapes)."""
    path = tmp_path / "state.json"
    report = "gr\u00f6\u00dfe \u4e2d\U0001f642"
    s = record_report(add_post(State(), 1, 1), 1, "mastodon", report)
    path.write_bytes(json.dumps(json.loads(to_json(s)), ensure_ascii=False).encode("utf-8"))
    assert load(path) == s
    run_in_ascii_locale(
        "import sys\nfrom pathlib import Path\nfrom taaada.relay.state import load, save\n"
        "p = Path(sys.argv[1])\nsave(p.with_name('b.json'), load(p))\n",
        path,
    )
    assert load(tmp_path / "b.json") == s


def test_a_failed_save_raises_the_original_error_even_if_the_temp_file_is_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "state.json"

    def crash(source: str | os.PathLike[str], *_: object) -> None:
        Path(source).unlink()
        raise OSError("power cut")

    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError, match="power cut"):
        save(path, State())


# --- version 2: blocks, date and the last poll

BLOCKS = (
    Block(
        "paragraph",
        (
            Run("plain "),
            Run("both", frozenset({Style.ITALIC, Style.BOLD}), link="https://example.org/"),
            Run("#tag", tag=True),
        ),
    ),
    Block("preformatted", (Run("x = 1", frozenset({Style.CODE})),), language="python"),
    Block("quote", (Run("q"),)),
)


def stored_post() -> dict[str, Any]:
    return {
        "update_id": 3,
        "date": 1_700_000_000,
        "blocks": [
            {
                "kind": "paragraph",
                "language": None,
                "runs": [
                    {"text": "plain ", "styles": [], "link": None, "tag": False},
                    {
                        "text": "both",
                        "styles": ["bold", "italic"],
                        "link": "https://example.org/",
                        "tag": False,
                    },
                    {"text": "#tag", "styles": [], "link": None, "tag": True},
                ],
            },
            {
                "kind": "preformatted",
                "language": "python",
                "runs": [{"text": "x = 1", "styles": ["code"], "link": None, "tag": False}],
            },
            {
                "kind": "quote",
                "language": None,
                "runs": [{"text": "q", "styles": [], "link": None, "tag": False}],
            },
        ],
    }


def with_blocks() -> State:
    s = add_post(State(offset=3), 100, 3, date=1_700_000_000, blocks=BLOCKS)
    return set_last_poll(s, 1_700_000_500)


def test_a_version_2_state_with_blocks_round_trips(tmp_path: Path) -> None:
    s = with_blocks()
    assert from_json(to_json(s)) == s
    path = tmp_path / "state.json"
    save(path, s)
    assert load(path) == s
    assert load(path).posts[100].blocks == BLOCKS


def test_the_json_of_a_stored_post_and_the_last_poll() -> None:
    document = json.loads(to_json(with_blocks()))
    assert document["version"] == 2
    assert document["last_poll"] == 1_700_000_500
    stored = document["posts"]["100"]
    assert {k: stored[k] for k in ("update_id", "date", "blocks")} == stored_post()


def test_the_styles_of_a_run_are_written_sorted() -> None:
    run = Run("x", frozenset(Style))
    s = add_post(State(), 1, 1, date=1, blocks=(Block("paragraph", (run,)),))
    styles = json.loads(to_json(s))["posts"]["1"]["blocks"][0]["runs"][0]["styles"]
    assert styles == sorted(styles) == ["bold", "code", "italic", "strikethrough", "underline"]


def test_a_version_1_file_still_loads_without_blocks() -> None:
    text = json.dumps(
        {
            "version": 1,
            "offset": 4,
            "posts": {
                "9": {
                    "update_id": 4,
                    "mastodon": {
                        "status": "pending",
                        "parts": [{"ref": "m", "cid": None}],
                        "first_failure": None,
                        "last_report": None,
                    },
                    "bluesky": {
                        "status": "done",
                        "parts": [],
                        "first_failure": 5,
                        "last_report": "failed",
                    },
                }
            },
        }
    )
    loaded = from_json(text)
    assert loaded.last_poll is None
    assert loaded.offset == 4
    post = loaded.posts[9]
    assert post.blocks is None and post.date is None
    assert post.mastodon.parts == (PostedPart("m"),)
    assert post.bluesky.status == "done"
    assert json.loads(to_json(loaded))["version"] == 2


def test_add_post_without_blocks_is_for_skips() -> None:
    post = add_post(State(), 1, 1).posts[1]
    assert post.blocks is None and post.date is None


def test_set_last_poll_changes_only_the_time() -> None:
    s = with_blocks()
    t = set_last_poll(s, 5)
    assert t.last_poll == 5
    assert t.offset == s.offset and t.posts == s.posts
    assert s.last_poll == 1_700_000_500


def test_advance_keeps_the_last_poll() -> None:
    s = add_post(State(), 1, 1)
    s = mark(mark(set_last_poll(s, 77), 1, "mastodon", "done"), 1, "bluesky", "done")
    assert advance(s).last_poll == 77


def test_add_post_fills_the_blocks_of_a_post_that_has_none() -> None:
    s = add_post(State(), 1, 1)
    s = add_post(s, 1, 1, date=5, blocks=BLOCKS)
    assert s.posts[1].blocks == BLOCKS and s.posts[1].date == 5
    again = add_post(s, 1, 1, date=6, blocks=(Block("quote", (Run("other"),)),))
    assert again == s


def valid_v2() -> Any:
    return json.loads(to_json(with_blocks()))


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d.pop("last_poll"), r"^file: missing 'last_poll'$"),
        (lambda d: d.update(last_poll="x"), r"^file: 'last_poll' has the wrong type$"),
        (lambda d: d["posts"]["100"].pop("blocks"), r"^post 100: missing 'blocks'$"),
        (lambda d: d["posts"]["100"].pop("date"), r"^post 100: missing 'date'$"),
        (lambda d: d["posts"]["100"].update(date="1"), r"^post 100: 'date' has the wrong type$"),
        (lambda d: d["posts"]["100"].update(blocks={}), r"^post 100: 'blocks' has the wrong type$"),
        (
            lambda d: d["posts"]["100"]["blocks"][0].update(kind="list"),
            r"^post 100, block 0: unknown kind$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"][1].update(kind=1),
            r"^post 100, block 1: 'kind' has the wrong type$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"][1].pop("language"),
            r"^post 100, block 1: missing 'language'$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"][1].update(language=3),
            r"^post 100, block 1: 'language' has the wrong type$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"][0].update(runs="x"),
            r"^post 100, block 0: 'runs' has the wrong type$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"].append(5),
            r"^post 100, block 3: missing 'kind'$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"][0]["runs"][1].update(styles=["bold", "blink"]),
            r"^post 100, block 0, run 1: unknown style$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"][0]["runs"][1].update(styles=[3]),
            r"^post 100, block 0, run 1: unknown style$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"][0]["runs"][1].update(styles="bold"),
            r"^post 100, block 0, run 1: 'styles' has the wrong type$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"][0]["runs"][0].update(text=1),
            r"^post 100, block 0, run 0: 'text' has the wrong type$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"][0]["runs"][0].update(link=1),
            r"^post 100, block 0, run 0: 'link' has the wrong type$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"][0]["runs"][0].update(tag=1),
            r"^post 100, block 0, run 0: 'tag' has the wrong type$",
        ),
        (
            lambda d: d["posts"]["100"]["blocks"][0]["runs"][2].pop("tag"),
            r"^post 100, block 0, run 2: missing 'tag'$",
        ),
    ],
)
def test_malformed_blocks_are_rejected_with_the_place(
    mutate: Callable[[Any], object], message: str
) -> None:
    data = valid_v2()
    mutate(data)
    with pytest.raises(StateError, match=message):
        from_json(json.dumps(data))
