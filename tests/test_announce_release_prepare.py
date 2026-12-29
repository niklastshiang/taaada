"""Tests for `announce_release.prepare`: a release as the parts of a Telegram announcement, and
the command that writes them. GitHub is a `httpx.MockTransport`; nothing reaches the network."""

import argparse
import io
import json
import traceback
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from taaada import cli
from taaada.announce_release import prepare
from taaada.announce_release.github import GitHubClient, Release
from taaada.announce_release.prepare import (
    PartsError,
    build_announcement,
    check_part,
    header_block,
    parts_from_json,
    parts_to_json,
)
from taaada.split import Style

DATA = Path(__file__).parent / "data"
TOKEN = "ghs_TEST-not-a-real-token"  # obviously fake
URL = "https://github.com/o/r/releases/tag/v1"
Handler = Callable[[httpx.Request], httpx.Response]

RELEASE_17 = json.loads((DATA / "stickler-v17-release.json").read_text(encoding="utf-8"))
NOTES_17 = (DATA / "stickler-v17-notes.html").read_text(encoding="utf-8")

EXPECTED_17 = (
    '<a href="https://github.com/niklastshiang/stickler/releases/tag/v17">'
    "<b>Stickler · Release 17</b></a>\n\n"
    "Stickler is ready for FlatPark, a Flatpak remote that installs the official "
    "<code>.deb</code> and keeps it up to date "
    '(<a href="https://github.com/niklastshiang/stickler#-install-the-app">how to install</a>). '
    "Nothing changes for an installed Stickler."
)


def release(
    name: str | None = "One", body: str = "text", prerelease: bool = False, tag: str = "v1"
) -> Release:
    return Release(tag, name, body, URL, prerelease)


def release_17() -> Release:
    return Release(
        RELEASE_17["tag_name"],
        RELEASE_17["name"],
        RELEASE_17["body"],
        RELEASE_17["html_url"],
        RELEASE_17["prerelease"],
    )


def visible(part: str) -> str:
    """The text of a part without its tags, entities resolved (what Telegram counts)."""
    import html
    import re

    return html.unescape(re.sub(r"<[^>]*>", "", part))


# The first line


def test_the_first_line_is_bold_and_links_to_the_release_page() -> None:
    [part] = build_announcement(release(), "Proj", "")
    assert part == f'<a href="{URL}"><b>Proj · One</b></a>'


def test_the_first_line_names_the_tag_when_the_release_has_no_name() -> None:
    [part] = build_announcement(release(name=None, tag="v9"), "Proj", "")
    assert part == f'<a href="{URL}"><b>Proj · v9</b></a>'


def test_the_first_line_names_the_tag_when_the_name_is_blank() -> None:
    [part] = build_announcement(release(name="  \t", tag="v9"), "Proj", "")
    assert part == f'<a href="{URL}"><b>Proj · v9</b></a>'


def test_a_pre_release_adds_pre_release_to_the_first_line() -> None:
    [part] = build_announcement(release(prerelease=True), "Proj", "")
    assert part == f'<a href="{URL}"><b>Proj · One (pre-release)</b></a>'


def test_the_first_line_is_one_line_and_its_markup_is_escaped() -> None:
    [part] = build_announcement(release(name="A\n  <b> & B"), "P  q", "")
    assert part == f'<a href="{URL}"><b>P q · A &lt;b&gt; &amp; B</b></a>'


def test_the_header_block_is_a_bold_link() -> None:
    block = header_block(release(), "Proj")
    assert block.kind == "paragraph"
    [run] = block.runs
    assert (run.text, run.styles, run.link) == ("Proj · One", frozenset({Style.BOLD}), URL)


# The notes below it


def test_release_17_is_exactly_one_part_that_reads_as_the_spec_shows() -> None:
    assert build_announcement(release_17(), "Stickler", NOTES_17) == [EXPECTED_17]


def test_a_release_without_notes_is_the_first_line_alone() -> None:
    assert build_announcement(release(body=""), "Proj", "") == [
        f'<a href="{URL}"><b>Proj · One</b></a>'
    ]


def test_notes_that_render_to_nothing_are_the_first_line_alone() -> None:
    assert build_announcement(release(), "Proj", " \n<p> </p>") == [
        f'<a href="{URL}"><b>Proj · One</b></a>'
    ]


FIRST_LINE = f'<a href="{URL}"><b>Proj · One</b></a>'


def only_the_first_paragraph(notes: str) -> str:
    [part] = build_announcement(release(), "Proj", notes)
    return part


def test_only_the_first_paragraph_follows_the_first_line() -> None:
    notes = "<p>first</p><p>second</p><ul><li>third</li></ul><blockquote>fourth</blockquote>"
    assert only_the_first_paragraph(notes) == f"{FIRST_LINE}\n\nfirst"


def test_release_17_notes_after_the_first_paragraph_do_not_appear() -> None:
    [part] = build_announcement(release_17(), "Stickler", NOTES_17)
    for later in ("Changed", "Fixed", "Full changelog", "Close"):
        assert later not in part


@pytest.mark.parametrize(
    "start",
    [
        "<h2>Heading</h2>",
        "<p><strong>Heading</strong></p>",
        "<ul><li>one</li><li>two</li></ul>",
        "<ol><li>one</li></ol>",
        '<ul><li><input type="checkbox"> task</li></ul>',
        "<blockquote><p>quoted</p></blockquote>",
        "<pre>code</pre>",
        "<hr>",
        "<p><img></p>",
        "<h2>A</h2><ul><li>x</li></ul><hr><pre>c</pre>",
    ],
)
def test_the_first_real_paragraph_after_a_heading_a_list_or_the_like_is_taken(
    start: str,
) -> None:
    notes = f"{start}<p>the real one</p><p>another</p>"
    assert only_the_first_paragraph(notes) == f"{FIRST_LINE}\n\nthe real one"


def test_a_first_paragraph_keeps_its_formatting_and_links() -> None:
    notes = '<p>a <strong>b</strong> <a href="https://e.example/">c</a></p><p>x</p>'
    assert only_the_first_paragraph(notes) == (
        f'{FIRST_LINE}\n\na <b>b</b> <a href="https://e.example/">c</a>'
    )


@pytest.mark.parametrize(
    "notes",
    [
        "<h2>Only</h2><ul><li>a</li></ul>",
        "<ul><li>a</li></ul><blockquote>q</blockquote><pre>c</pre><hr>",
        "<p><strong>All bold</strong></p>",
    ],
)
def test_notes_without_a_paragraph_are_the_first_line_alone(notes: str) -> None:
    assert only_the_first_paragraph(notes) == FIRST_LINE


def test_a_first_paragraph_of_10000_characters_gives_three_parts_within_the_limit() -> None:
    words = [f"word{n:04d}" for n in range(1115)]
    text = " ".join(words)
    assert 10_000 <= len(text) < 10_200
    parts = build_announcement(release(), "Proj", f"<p>{text}</p><p>second</p>")
    assert len(parts) == 3
    for part in parts:
        assert 0 < len(visible(part)) <= 4096
    assert parts[0].startswith(f"{FIRST_LINE}\n\n")
    joined = " ".join(visible(part) for part in parts)
    assert [w for w in joined.split() if w.startswith("word")] == words
    assert "second" not in joined


def test_a_first_paragraph_that_needs_four_parts_is_an_error_that_says_how_many() -> None:
    text = " ".join(f"word{n:05d}" for n in range(1500))
    with pytest.raises(PartsError) as error:
        build_announcement(release(), "Proj", f"<p>{text}</p>")
    assert str(error.value) == "the notes would need 4 parts; at most 3 are sent"


def test_at_most_three_parts_is_the_rule() -> None:
    assert prepare.MAX_PARTS == 3


def test_one_long_paragraph_is_cut_and_the_first_line_stays_with_its_start() -> None:
    text = "x" * 3000 + " " + "y" * 3000
    parts = build_announcement(release(), "Proj", f"<p>{text}</p>")
    assert len(parts) == 2
    assert visible(parts[0]).startswith("Proj · One\n\nxxx")
    assert all(len(visible(part)) <= 4096 for part in parts)


def test_the_first_line_is_not_left_alone_when_the_first_block_fits_a_part_only_without_it() -> (
    None
):
    block = "a" * 4090
    parts = build_announcement(release(), "Proj", f"<p>{block}</p><p>b</p>")
    assert visible(parts[0]).startswith("Proj · One\n\naaa")
    assert len(visible(parts[0])) <= 4096


def test_more_than_100_links_in_one_paragraph_are_split_so_that_no_part_holds_more_than_100() -> (
    None
):
    links = " ".join(f'<a href="https://e.example/{n}">l{n}</a>' for n in range(250))
    parts = build_announcement(release(), "Proj", f"<p>{links}</p>")
    assert len(parts) >= 3
    for part in parts:
        assert part.count("<a ") <= 100
    assert sum(part.count("<a ") for part in parts) == 251
    assert "l0<" in parts[0] and "l249<" in parts[-1]


def test_links_in_the_paragraphs_after_the_first_do_not_appear() -> None:
    paragraphs = "".join(f'<p><a href="https://e.example/{n}">l{n}</a></p>' for n in range(150))
    [part] = build_announcement(release(), "Proj", paragraphs)
    assert part.count("<a ") == 2


def test_a_part_with_exactly_100_stretches_is_accepted() -> None:
    check_part("".join(f"<b>{n}</b>" for n in range(100)))


def test_script_and_javascript_links_and_telegram_tags_in_the_notes_come_out_as_plain_text() -> (
    None
):
    notes = (
        "<script>alert(1)</script><p>&lt;b&gt;not bold&lt;/b&gt; "
        '<a href="javascript:alert(1)">click</a></p>'
    )
    [part] = build_announcement(release(), "Proj", notes)
    assert part == f'<a href="{URL}"><b>Proj · One</b></a>\n\n&lt;b&gt;not bold&lt;/b&gt; click'


def test_a_first_line_longer_than_a_message_is_an_error() -> None:
    with pytest.raises(PartsError, match="cannot be split"):
        build_announcement(release(), "P" * 5000, "<p>x</p>")


def test_a_first_line_longer_than_a_message_without_notes_is_an_error() -> None:
    with pytest.raises(PartsError, match="4096"):
        build_announcement(release(), "P" * 5000, "")


# check_part and the JSON


def test_a_part_of_4096_characters_is_accepted_and_one_more_is_not() -> None:
    check_part("a" * 4096)
    with pytest.raises(PartsError, match="4097 characters"):
        check_part("a" * 4097)


def test_tags_do_not_count_as_characters_and_entities_count_once() -> None:
    check_part('<a href="https://e.example/' + "x" * 5000 + '">' + "a" * 4090 + "</a>")
    check_part("&amp;" * 4096)
    with pytest.raises(PartsError, match="4097 characters"):
        check_part("&amp;" * 4097)


def test_a_part_with_101_formatted_stretches_is_refused() -> None:
    with pytest.raises(PartsError, match="101 formatted stretches"):
        check_part("".join(f"<b>{n}</b>" for n in range(101)))


def test_a_code_block_with_a_language_is_one_stretch() -> None:
    check_part('<pre><code class="language-py">x</code></pre>' + "<b>a</b>" * 99)
    with pytest.raises(PartsError, match="101 formatted"):
        check_part('<pre><code class="language-py">x</code></pre>' + "<b>a</b>" * 100)


def test_a_code_paragraph_after_a_pre_without_language_is_counted() -> None:
    check_part("<pre>a</pre>\n\n" + "\n\n".join(["<code>b</code>"] * 99))
    with pytest.raises(PartsError, match="101 formatted stretches"):
        check_part("<pre>a</pre>\n\n" + "\n\n".join(["<code>b</code>"] * 100))


def test_a_pre_with_a_language_followed_by_code_paragraphs_counts_one_for_the_block() -> None:
    block = '<pre><code class="language-py">x</code></pre>\n\n'
    check_part(block + "\n\n".join(["<code>b</code>"] * 99))
    with pytest.raises(PartsError, match="101 formatted stretches"):
        check_part(block + "\n\n".join(["<code>b</code>"] * 100))


def test_two_pre_blocks_in_a_row_are_each_counted_with_and_without_a_language() -> None:
    plain = "<pre>a</pre>\n\n<pre>b</pre>\n\n"
    check_part(plain + "\n\n".join(["<code>c</code>"] * 98))
    with pytest.raises(PartsError, match="101 formatted stretches"):
        check_part(plain + "\n\n".join(["<code>c</code>"] * 99))
    langs = (
        '<pre><code class="language-py">a</code></pre>\n\n'
        '<pre><code class="language-py">b</code></pre>\n\n'
    )
    check_part(langs + "\n\n".join(["<code>c</code>"] * 98))
    with pytest.raises(PartsError, match="101 formatted stretches"):
        check_part(langs + "\n\n".join(["<code>c</code>"] * 99))


def test_a_part_without_text_is_refused() -> None:
    for part in ("", "  \n", "<b></b>"):
        with pytest.raises(PartsError, match="empty"):
            check_part(part)


def test_the_parts_are_written_as_a_versioned_document() -> None:
    text = parts_to_json(["one <b>é</b>", "two"])
    assert json.loads(text) == {"version": 1, "parts": ["one <b>é</b>", "two"]}
    assert "é" in text
    assert text.endswith("\n")


def test_what_is_written_is_read_back() -> None:
    parts = build_announcement(release_17(), "Stickler", NOTES_17)
    assert parts_from_json(parts_to_json(parts)) == parts


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[]",
        '"parts"',
        "null",
        "{}",
        '{"version": 1}',
        '{"parts": ["a"]}',
        '{"version": 2, "parts": ["a"]}',
        '{"version": "1", "parts": ["a"]}',
        '{"version": true, "parts": ["a"]}',
        '{"version": 1, "parts": []}',
        '{"version": 1, "parts": "a"}',
        '{"version": 1, "parts": {"0": "a"}}',
        '{"version": 1, "parts": [1]}',
        '{"version": 1, "parts": [null]}',
        '{"version": 1, "parts": ["a", ""]}',
        '{"version": 1, "parts": ["a", "   "]}',
        '{"version": 1, "parts": ["a"], "extra": 1}',
    ],
)
def test_a_document_of_any_other_shape_is_refused(text: str) -> None:
    with pytest.raises(PartsError):
        parts_from_json(text)


def test_a_document_of_three_parts_is_read_and_one_of_four_is_refused() -> None:
    three = json.dumps({"version": 1, "parts": ["a", "b", "c"]})
    assert parts_from_json(three) == ["a", "b", "c"]
    four = json.dumps({"version": 1, "parts": ["a", "b", "c", "d"]})
    with pytest.raises(PartsError, match="4 parts; at most 3 are sent"):
        parts_from_json(four)


def test_a_part_that_is_too_long_is_refused_and_named() -> None:
    text = json.dumps({"version": 1, "parts": ["fine", "a" * 4097]})
    with pytest.raises(PartsError, match="part 2: .*4097 characters"):
        parts_from_json(text)


def test_a_part_that_is_not_a_string_is_named() -> None:
    with pytest.raises(PartsError, match="part 2 is not a string"):
        parts_from_json('{"version": 1, "parts": ["a", 2]}')


# The command


def github(handler: Handler, token: str | None = None) -> Callable[[], GitHubClient]:
    def make() -> GitHubClient:
        return GitHubClient(httpx.Client(transport=httpx.MockTransport(handler)), token)

    return make


def serving(release_body: dict[str, object], html: str, seen: list[httpx.Request]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json=release_body)
        return httpx.Response(200, text=html)

    return handler


COMMAND = ["announce-release", "prepare", "--repository", "niklastshiang/stickler"]


def test_the_command_writes_the_parts_of_release_17_to_standard_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[httpx.Request] = []
    monkeypatch.setattr(prepare, "github_client", github(serving(RELEASE_17, NOTES_17, seen)))
    code = cli.main([*COMMAND, "--tag", "v17", "--project", "Stickler"])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    assert json.loads(captured.out) == {"version": 1, "parts": [EXPECTED_17]}
    assert [(r.method, r.url.path) for r in seen] == [
        ("GET", "/repos/niklastshiang/stickler/releases/tags/v17"),
        ("POST", "/markdown"),
    ]
    assert json.loads(seen[1].content) == {
        "text": RELEASE_17["body"],
        "mode": "gfm",
        "context": "niklastshiang/stickler",
    }


def test_the_command_writes_to_a_file_when_asked_and_prints_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setattr(prepare, "github_client", github(serving(RELEASE_17, NOTES_17, [])))
    target = tmp_path / "parts.json"
    code = cli.main([*COMMAND, "--tag", "v17", "--project", "Stickler", "--output", str(target)])
    captured = capsys.readouterr()
    assert code == 0
    assert (captured.out, captured.err) == ("", "")
    assert parts_from_json(target.read_text(encoding="utf-8")) == [EXPECTED_17]


def test_a_release_without_notes_asks_github_only_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[httpx.Request] = []
    body = {**RELEASE_17, "body": None}
    monkeypatch.setattr(prepare, "github_client", github(serving(body, "unused", seen)))
    assert cli.main([*COMMAND, "--tag", "v17", "--project", "Stickler"]) == 0
    assert [r.method for r in seen] == ["GET"]
    parts = json.loads(capsys.readouterr().out)["parts"]
    assert len(parts) == 1
    assert visible(parts[0]) == "Stickler · Release 17"


def test_the_command_with_notes_for_four_parts_writes_nothing_and_exits_with_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    html_text = "<p>" + " ".join(f"word{n:05d}" for n in range(1500)) + "</p>"
    monkeypatch.setattr(prepare, "github_client", github(serving(RELEASE_17, html_text, [])))
    target = tmp_path / "parts.json"
    argv = [*COMMAND, "--tag", "v17", "--project", "Stickler"]
    assert cli.main([*argv, "--output", str(target)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "taaada: error: the notes would need 4 parts; at most 3 are sent\n"
    assert not target.exists()
    assert cli.main(argv) == 1
    assert capsys.readouterr().out == ""


def test_the_command_checks_before_it_writes_anything(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setattr(prepare, "github_client", github(serving(RELEASE_17, NOTES_17, [])))
    target = tmp_path / "parts.json"
    code = cli.main([*COMMAND, "--tag", "v17", "--project", "P" * 5000, "--output", str(target)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err.startswith("taaada: error: ")
    assert not target.exists()


def test_a_missing_release_is_a_readable_message_and_exit_code_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    monkeypatch.setattr(prepare, "github_client", github(handler))
    code = cli.main([*COMMAND, "--tag", "v99", "--project", "Stickler"])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err == (
        "taaada: error: GitHub has no release with the tag v99 in niklastshiang/stickler\n"
    )
    assert "Traceback" not in captured.err


def test_a_refused_markdown_call_is_a_readable_message_and_exit_code_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=RELEASE_17)
        return httpx.Response(403, json={"message": "This API renders Markdown text up to 400 KB"})

    monkeypatch.setattr(prepare, "github_client", github(handler))
    code = cli.main([*COMMAND, "--tag", "v17", "--project", "Stickler"])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err == (
        "taaada: error: GitHub answered 403: This API renders Markdown text up to 400 KB\n"
    )


def test_an_unreachable_github_is_a_message_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(prepare, "github_client", github(handler))
    code = cli.main([*COMMAND, "--tag", "v17", "--project", "Stickler"])
    err = capsys.readouterr().err
    assert code == 1
    assert err == "taaada: error: could not reach GitHub: ConnectError\n"


def test_a_malformed_repository_is_a_message_and_exit_code_1_before_any_request(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("a request was made")

    monkeypatch.setattr(prepare, "github_client", github(handler))
    code = cli.main(
        ["announce-release", "prepare", "--repository", "nonsense", "--tag", "v1", "--project", "P"]
    )
    assert code == 1
    assert "owner/name" in capsys.readouterr().err


def test_a_file_that_cannot_be_written_is_a_message_and_exit_code_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setattr(prepare, "github_client", github(serving(RELEASE_17, NOTES_17, [])))
    target = tmp_path / "missing-directory" / "parts.json"
    code = cli.main([*COMMAND, "--tag", "v17", "--project", "S", "--output", str(target)])
    err = capsys.readouterr().err
    assert code == 1
    assert err.startswith("taaada: error: ")
    assert "Traceback" not in err


def test_the_github_token_goes_to_github_and_to_nothing_that_is_printed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json=RELEASE_17)
        return httpx.Response(403, json={"message": f"bad credentials {TOKEN}"})

    monkeypatch.setattr(prepare, "github_client", github(handler, TOKEN))
    code = cli.main([*COMMAND, "--tag", "v17", "--project", "Stickler"])
    captured = capsys.readouterr()
    assert code == 1
    assert seen[0].headers["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in captured.out + captured.err
    assert TOKEN not in "".join(traceback.format_exception_only(PartsError("x")))


def test_the_network_objects_send_the_token_of_github_token_and_none_when_it_is_not_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[httpx.Request] = []
    real_client = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=RELEASE_17)

    def mocked() -> httpx.Client:
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "Client", mocked)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    prepare.github_client().release_by_tag("o/r", "v1")
    monkeypatch.delenv("GITHUB_TOKEN")
    prepare.github_client().release_by_tag("o/r", "v1")
    assert seen[0].headers["Authorization"] == f"Bearer {TOKEN}"
    assert "Authorization" not in seen[1].headers


# killing mutants: counting, exact messages and the exact document


def test_a_code_tag_at_the_very_start_is_a_stretch_of_its_own() -> None:
    check_part("<code>x</code>" + "<b>a</b>" * 99)
    with pytest.raises(PartsError, match="101 formatted stretches"):
        check_part("<code>x</code>" + "<b>a</b>" * 100)


def test_the_characters_of_all_the_text_pieces_are_added_up() -> None:
    check_part("a" * 4095 + "<b>b</b>")
    with pytest.raises(PartsError, match="^a part has 4097 characters; Telegram allows 4096$"):
        check_part("a" * 4096 + "<b>b</b>")


def test_an_empty_part_says_so_in_exactly_these_words() -> None:
    with pytest.raises(PartsError, match="^a part is empty$"):
        check_part("<b></b>")


def test_too_many_stretches_say_so_in_exactly_these_words() -> None:
    with pytest.raises(
        PartsError, match="^a part has 101 formatted stretches; Telegram keeps only 100$"
    ):
        check_part("".join(f"<b>{n}</b>" for n in range(101)))


def test_the_document_is_indented_by_two_and_keeps_non_ascii_text() -> None:
    assert parts_to_json(["é"]) == '{\n  "version": 1,\n  "parts": [\n    "é"\n  ]\n}\n'


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("not json", "the parts are not JSON"),
        ("[]", 'the parts must be an object with "version" and "parts"'),
        ('{"version": 1}', 'the parts must be an object with "version" and "parts"'),
        ('{"version": 2, "parts": ["a"]}', "the format version must be 1"),
        ('{"version": true, "parts": ["a"]}', "the format version must be 1"),
        ('{"version": 1, "parts": []}', '"parts" must be a list with at least one part'),
        ('{"version": 1, "parts": "a"}', '"parts" must be a list with at least one part'),
        ('{"version": 1, "parts": ["a", ""]}', "part 2: a part is empty"),
    ],
)
def test_a_refused_document_says_why_in_exactly_these_words(text: str, message: str) -> None:
    with pytest.raises(PartsError) as caught:
        parts_from_json(text)
    assert str(caught.value) == message


def test_a_blank_tag_or_project_is_refused_by_the_parser(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as caught:
        cli.main([*COMMAND, "--tag", "  ", "--project", "Stickler"])
    assert caught.value.code == 2
    assert "--tag: must not be blank\n" in capsys.readouterr().err


def test_the_command_writes_to_the_stream_it_is_given(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(prepare, "github_client", github(serving(RELEASE_17, NOTES_17, [])))
    args = argparse.Namespace(
        repository="niklastshiang/stickler", tag="v17", project="Stickler", output=None
    )
    out = io.StringIO()
    assert prepare.run(args, out) == 0
    assert json.loads(out.getvalue()) == {"version": 1, "parts": [EXPECTED_17]}
    assert capsys.readouterr().out == ""


def test_the_file_is_written_as_utf_8(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(prepare, "github_client", github(serving(RELEASE_17, NOTES_17, [])))
    used: list[object] = []
    original = Path.write_text

    def spy(self: Path, data: str, *args: object, **kwargs: object) -> int:
        used.append((args, kwargs.get("encoding")))
        return original(self, data, encoding="utf-8")

    monkeypatch.setattr(Path, "write_text", spy)
    target = tmp_path / "parts.json"
    cli.main([*COMMAND, "--tag", "v17", "--project", "Stickler", "--output", str(target)])
    assert used == [((), "utf-8")]


# Only major releases are announced (owner, 2026-12-29)


@pytest.mark.parametrize(
    "tag",
    [
        "v22",
        "v22.0",
        "v7.0.0",
        "v1",
        "v10.0",
        # Not of a release number's forms: announced, as every tag was before.
        "v7.1.2",
        "v7.0.1",
        "v07.1",
        "v7.01",
        "v7.1.00",
        "v7.1.0.0",
        "v7.1-rc1",
        "v7.1\n",
        "xv7.1",
        "7.1",
        "version-7.1",
        "deps-ffmpeg-9.1",
    ],
)
def test_a_major_release_and_any_other_tag_is_announced(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tag: str
) -> None:
    seen: list[httpx.Request] = []
    monkeypatch.setattr(prepare, "github_client", github(serving(RELEASE_17, NOTES_17, seen)))

    code = cli.main([*COMMAND, "--tag", tag, "--project", "Stickler"])

    captured = capsys.readouterr()
    assert (code, captured.err) == (0, "")
    assert parts_from_json(captured.out) == [EXPECTED_17]


@pytest.mark.parametrize("tag", ["v21.1", "v22.10", "v7.1.0", "v0.1", "v10.2"])
def test_a_minor_release_is_not_announced_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    tag: str,
) -> None:
    seen: list[httpx.Request] = []
    monkeypatch.setattr(prepare, "github_client", github(serving(RELEASE_17, NOTES_17, seen)))
    target = tmp_path / "parts.json"
    argv = [*COMMAND, "--tag", tag, "--project", "Stickler"]

    assert cli.main(argv) == 0
    assert cli.main([*argv, "--output", str(target)]) == 0

    captured = capsys.readouterr()
    line = f"taaada: {tag} is a minor release; only major releases are announced\n"
    assert (captured.out, captured.err) == ("", line * 2)
    assert not target.exists()
    assert seen == []
