"""Tests for `announce_release.prepare`: a release as the parts of a Telegram announcement, and
the command that writes them. GitHub is a `httpx.MockTransport`; nothing reaches the network."""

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
    "Nothing changes for an installed Stickler.\n\n"
    "<b>Changed</b>\n\n"
    '• <b>"Check for Updates…" in a Flatpak from a remote</b> says that your Software app or '
    '<code>flatpak update</code> brings the new release, and offers "Close" only, instead of '
    "naming a file to download. The <code>.flatpak</code> file from this page behaves as "
    "before.\n\n"
    "<b>Fixed</b>\n\n"
    "• <b>The </b><code>.deb</code><b> unpacked somewhere else than </b><code>/usr</code> "
    "finds its translations and icons.\n\n"
    '<b>Full changelog:</b> <a href="https://github.com/niklastshiang/stickler/compare/'
    'v16...v17">v16...v17</a>'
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


def paragraphs_of_words(count: int) -> tuple[str, list[str]]:
    """`count` paragraphs of 400 words (3999 characters) each: every one needs a part of its
    own. The HTML, and the words in order."""
    words = [f"word{n:04d}" for n in range(400 * count)]
    html_text = "".join(f"<p>{' '.join(words[i : i + 400])}</p>" for i in range(0, len(words), 400))
    return html_text, words


def test_notes_that_need_exactly_three_parts_pass_within_both_limits_and_lose_nothing() -> None:
    html_text, words = paragraphs_of_words(3)
    parts = build_announcement(release(), "Proj", html_text)
    assert len(parts) == 3
    for part in parts:
        assert 0 < len(visible(part)) <= 4096
    assert parts[0].startswith(f'<a href="{URL}"><b>Proj · One</b></a>\n\n')
    for part in parts[1:]:
        assert "Proj · One" not in part
    joined = " ".join(visible(part) for part in parts)
    assert [w for w in joined.split() if w.startswith("word")] == words


def test_notes_that_need_four_parts_are_an_error_that_says_how_many_and_the_limit() -> None:
    html_text, _ = paragraphs_of_words(4)
    with pytest.raises(PartsError) as error:
        build_announcement(release(), "Proj", html_text)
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


def test_more_than_100_links_in_one_list_are_split_so_that_no_part_holds_more_than_100() -> None:
    items = "".join(f'<li><a href="https://e.example/{n}">l{n}</a></li>' for n in range(250))
    parts = build_announcement(release(), "Proj", f"<ul>{items}</ul>")
    assert len(parts) >= 3
    for part in parts:
        assert part.count("<a ") <= 100
    assert sum(part.count("<a ") for part in parts) == 251
    assert "l0<" in parts[0] and "l249<" in parts[-1]


def test_more_than_100_links_in_separate_paragraphs_are_split_the_same_way() -> None:
    paragraphs = "".join(f'<p><a href="https://e.example/{n}">l{n}</a></p>' for n in range(150))
    parts = build_announcement(release(), "Proj", paragraphs)
    assert len(parts) == 2
    assert all(part.count("<a ") <= 100 for part in parts)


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
    html_text, _ = paragraphs_of_words(4)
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
