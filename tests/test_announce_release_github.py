"""Tests for `announce_release.github`: the two calls to GitHub, against `httpx.MockTransport`."""

import json
import traceback
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from taaada.announce_release.github import GitHubClient, GitHubError, Release

TOKEN = "ghs_TEST-not-a-real-token"  # obviously fake; no test reaches the network
DATA = Path(__file__).parent / "data"
Handler = Callable[[httpx.Request], httpx.Response]


def client(handler: Handler, token: str | None = None) -> GitHubClient:
    return GitHubClient(httpx.Client(transport=httpx.MockTransport(handler)), token)


def answering(status: int, body: object) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body)

    return handler


def never_called(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"a request was made: {request.method} {request.url}")


RELEASE_BODY = {
    "tag_name": "v1",
    "name": "One",
    "body": "text",
    "html_url": "https://github.com/o/r/releases/tag/v1",
    "prerelease": False,
}


# release_by_tag: the request


def test_the_release_is_asked_for_with_get_on_the_tags_path() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=RELEASE_BODY)

    client(handler).release_by_tag("niklastshiang/stickler", "v17")
    assert [(r.method, str(r.url)) for r in seen] == [
        ("GET", "https://api.github.com/repos/niklastshiang/stickler/releases/tags/v17")
    ]
    assert seen[0].content == b""


def test_a_request_carries_the_headers_github_asks_for_and_no_token_unless_given() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=RELEASE_BODY)

    client(handler).release_by_tag("o/r", "v1")
    headers = seen[0].headers
    assert headers["accept"] == "application/vnd.github+json"
    assert headers["x-github-api-version"] == "2026-03-10"
    assert headers["user-agent"] == "taaada"
    assert "authorization" not in headers
    names = {name for name, _ in headers.raw}
    assert {b"Accept", b"X-GitHub-Api-Version", b"User-Agent"} <= names


def test_a_given_token_goes_into_a_bearer_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=RELEASE_BODY)

    client(handler, TOKEN).release_by_tag("o/r", "v1")
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert b"Authorization" in [name for name, _ in seen[0].headers.raw]


def test_an_empty_token_is_no_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=RELEASE_BODY)

    client(handler, "").release_by_tag("o/r", "v1")
    assert "authorization" not in seen[0].headers


def test_every_request_has_a_timeout_of_thirty_seconds() -> None:
    timeouts: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"])
        if request.method == "GET":
            return httpx.Response(200, json=RELEASE_BODY)
        return httpx.Response(200, text="<p>x</p>")

    github = client(handler)
    github.release_by_tag("o/r", "v1")
    github.render_markdown("x", "o/r")
    expected = {"connect": 30.0, "read": 30.0, "write": 30.0, "pool": 30.0}
    assert timeouts == [expected, expected]


def test_a_tag_with_a_slash_stays_a_path_and_other_characters_are_escaped() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.raw_path.decode())
        return httpx.Response(200, json=RELEASE_BODY)

    github = client(handler)
    github.release_by_tag("o/r", "release/1.0")
    github.release_by_tag("o/r", "a b?c#d%e")
    assert paths == [
        "/repos/o/r/releases/tags/release/1.0",
        "/repos/o/r/releases/tags/a%20b%3Fc%23d%25e",
    ]


@pytest.mark.parametrize("tag", ["", ".", "..", "../x", "a/../b", "a/./b", "a//b", "/a", "a/"])
def test_a_tag_that_is_not_a_path_of_names_is_refused_before_a_request(tag: str) -> None:
    with pytest.raises(ValueError, match="tag"):
        client(never_called).release_by_tag("o/r", tag)


@pytest.mark.parametrize("repository", ["niklastshiang/stickler", "a/b", "A-1/b_2.c", "a.b/.c"])
def test_a_repository_of_the_form_owner_slash_name_is_accepted(repository: str) -> None:
    github = client(answering(200, RELEASE_BODY))
    assert github.release_by_tag(repository, "v1").tag == "v1"


BAD_REPOSITORIES = [
    "",
    "owner",
    "a/b/c",
    "a/",
    "/b",
    "a b/c",
    "a/.",
    "../..",
    "a/b c",
    "../x",
    "a/..",
    "./b",
    "a/b\n",
    "a/b?x=1",
    "a/b#x",
    "a/b%2f",
    "a\\b/c",
    "ä/b",
    "https://github.com/a/b",
]


@pytest.mark.parametrize("repository", BAD_REPOSITORIES)
def test_a_repository_that_is_not_owner_slash_name_is_refused_before_a_request(
    repository: str,
) -> None:
    github = client(never_called)
    with pytest.raises(ValueError, match="repository"):
        github.release_by_tag(repository, "v1")
    with pytest.raises(ValueError, match="repository"):
        github.render_markdown("text", repository)


# release_by_tag: the answer


def test_the_recorded_release_17_of_stickler_is_read() -> None:
    recorded = json.loads((DATA / "stickler-v17-release.json").read_text(encoding="utf-8"))
    release = client(answering(200, recorded)).release_by_tag("niklastshiang/stickler", "v17")
    assert release == Release(
        tag="v17",
        name="Release 17",
        body=recorded["body"],
        url="https://github.com/niklastshiang/stickler/releases/tag/v17",
        prerelease=False,
    )
    assert release.body.startswith("Stickler is ready for FlatPark")


def test_a_release_without_a_name_has_none_and_one_without_notes_has_an_empty_body() -> None:
    body = {**RELEASE_BODY, "name": None, "body": None, "prerelease": True}
    release = client(answering(200, body)).release_by_tag("o/r", "v1")
    assert (release.name, release.body, release.prerelease) == (None, "", True)


def test_a_release_is_frozen_so_it_can_be_hashed() -> None:
    release = client(answering(200, RELEASE_BODY)).release_by_tag("o/r", "v1")
    assert len({release, release}) == 1


@pytest.mark.parametrize(
    "body",
    [
        [],
        "text",
        {},
        {**RELEASE_BODY, "tag_name": None},
        {**RELEASE_BODY, "tag_name": 1},
        {**RELEASE_BODY, "name": 1},
        {**RELEASE_BODY, "body": 1},
        {**RELEASE_BODY, "html_url": None},
        {**RELEASE_BODY, "prerelease": "no"},
        {**RELEASE_BODY, "prerelease": 0},
    ],
)
def test_an_answer_of_another_shape_is_an_unexpected_answer(body: object) -> None:
    with pytest.raises(GitHubError) as caught:
        client(answering(200, body)).release_by_tag("o/r", "v1")
    assert str(caught.value) == "unexpected answer from GitHub (HTTP 200)"
    assert caught.value.status == 200


def test_an_answer_that_is_not_json_is_an_unexpected_answer() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>not json</html>")

    with pytest.raises(GitHubError, match=r"unexpected answer from GitHub \(HTTP 200\)") as caught:
        client(handler).release_by_tag("o/r", "v1")
    assert "not json" not in str(caught.value)


# Errors


def test_a_missing_release_says_which_repository_and_tag() -> None:
    body = {
        "message": "Not Found",
        "documentation_url": "https://docs.github.com/x",
        "status": "404",
    }
    with pytest.raises(GitHubError) as caught:
        client(answering(404, body)).release_by_tag("niklastshiang/stickler", "v99")
    assert caught.value.status == 404
    assert str(caught.value) == "GitHub has no release with the tag v99 in niklastshiang/stickler"


def test_another_refusal_gives_the_status_and_githubs_message() -> None:
    body = {"message": "API rate limit exceeded for 1.2.3.4.", "documentation_url": "https://x"}
    with pytest.raises(GitHubError) as caught:
        client(answering(403, body)).release_by_tag("o/r", "v1")
    assert caught.value.status == 403
    assert str(caught.value) == "GitHub answered 403: API rate limit exceeded for 1.2.3.4."


def test_a_refusal_without_a_message_gives_the_status_only_and_never_the_raw_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="<html>Bad gateway: secret-details</html>")

    with pytest.raises(GitHubError) as caught:
        client(handler).release_by_tag("o/r", "v1")
    assert str(caught.value) == "GitHub answered 502"
    assert caught.value.status == 502


@pytest.mark.parametrize("body", [{"message": 5}, {"message": None}, ["message"], "message"])
def test_a_message_that_is_not_a_string_is_not_used(body: object) -> None:
    with pytest.raises(GitHubError) as caught:
        client(answering(500, body)).release_by_tag("o/r", "v1")
    assert str(caught.value) == "GitHub answered 500"


def test_the_raw_body_of_a_refusal_is_not_in_the_error_but_its_message_is() -> None:
    body = {"message": "Bad credentials", "extra": "RAW-FIELD", "errors": ["RAW-ERROR"]}
    with pytest.raises(GitHubError) as caught:
        client(answering(401, body)).release_by_tag("o/r", "v1")
    assert str(caught.value) == "GitHub answered 401: Bad credentials"


def test_the_token_is_in_no_error_even_if_githubs_message_repeats_it() -> None:
    body = {"message": f"Bad credentials: {TOKEN}"}
    github = client(answering(401, body), TOKEN)
    with pytest.raises(GitHubError) as caught:
        github.release_by_tag("o/r", "v1")
    shown = "".join(traceback.format_exception(caught.value)) + repr(caught.value)
    assert TOKEN not in shown
    assert str(caught.value) == "GitHub answered 401: Bad credentials: [token]"


def test_a_failure_to_connect_is_an_error_that_says_what_kind_and_carries_no_cause() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach, Authorization: Bearer {TOKEN}")

    github = client(handler, TOKEN)
    with pytest.raises(GitHubError) as caught:
        github.release_by_tag("o/r", "v1")
    assert str(caught.value) == "could not reach GitHub: ConnectError"
    assert caught.value.status is None
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ or caught.value.__context__ is None
    assert TOKEN not in "".join(traceback.format_exception(caught.value))


def test_a_timeout_is_an_error_too() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(GitHubError, match="could not reach GitHub: ReadTimeout"):
        client(handler).render_markdown("x", "o/r")


def test_the_client_does_not_show_its_token_in_its_repr_or_str() -> None:
    github = client(answering(200, RELEASE_BODY), TOKEN)
    assert repr(github) == "GitHubClient(...)"
    assert TOKEN not in repr(github)
    assert TOKEN not in str(github)


# render_markdown


def test_markdown_is_rendered_with_a_post_of_text_mode_gfm_and_the_repository_as_context() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text="<p>hi</p>", headers={"content-type": "text/html"})

    html = client(handler, TOKEN).render_markdown("**hi** #12", "o/r")
    assert html == "<p>hi</p>"
    assert (seen[0].method, str(seen[0].url)) == ("POST", "https://api.github.com/markdown")
    assert json.loads(seen[0].content) == {"text": "**hi** #12", "mode": "gfm", "context": "o/r"}
    assert seen[0].headers["accept"] == "application/vnd.github+json"
    assert seen[0].headers["x-github-api-version"] == "2026-03-10"
    assert seen[0].headers["user-agent"] == "taaada"
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert seen[0].headers["content-type"] == "application/json"


def test_rendered_html_with_other_characters_is_read_as_utf8() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content="<p>Updates… 😀</p>".encode())

    assert client(handler).render_markdown("x", "o/r") == "<p>Updates… 😀</p>"


def test_no_token_means_no_authorization_header_on_a_render_either() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text="")

    assert client(handler).render_markdown("x", "o/r") == ""
    assert "authorization" not in seen[0].headers


def test_a_refused_render_gives_the_status_and_githubs_message() -> None:
    body = {"message": "Payload Too Large"}
    with pytest.raises(GitHubError) as caught:
        client(answering(413, body), TOKEN).render_markdown("x", "o/r")
    assert caught.value.status == 413
    assert str(caught.value) == "GitHub answered 413: Payload Too Large"


def test_a_refused_render_never_says_the_notes_back() -> None:
    body = {"message": "Server Error"}
    with pytest.raises(GitHubError) as caught:
        client(answering(500, body)).render_markdown("SECRET NOTES", "o/r")
    assert "SECRET NOTES" not in str(caught.value)


def test_the_recorded_render_of_release_17_is_what_the_client_returns() -> None:
    notes = (DATA / "stickler-v17-notes.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=notes.encode())

    assert client(handler).render_markdown("any", "niklastshiang/stickler") == notes
