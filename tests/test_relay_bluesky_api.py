"""Tests for `relay.bluesky_api`: TIDs, record keys and the client, against a mock transport."""

import json
import traceback
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any

import httpx
import pytest

from taaada.relay.bluesky import BlueskyPart
from taaada.relay.bluesky_api import (
    IMAGE_LIMIT,
    Blob,
    BlueskyClient,
    BlueskyError,
    PictureRefusedError,
    Ref,
    images_embed,
    record_key,
    tid,
)

PASSWORD = "TEST-app-password-not-real"  # obviously fake; no test reaches the network
ACCESS = "TEST-access-jwt-1"
REFRESH = "TEST-refresh-jwt-1"
ACCESS2 = "TEST-access-jwt-2"
REFRESH2 = "TEST-refresh-jwt-2"
SECRETS = (PASSWORD, ACCESS, REFRESH, ACCESS2, REFRESH2)
HANDLE = "someone.example"
DID = "did:plc:abc123"
PDS = "https://pds.bsky.network"
NOW = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)
Handler = Callable[[httpx.Request], httpx.Response]

DID_DOC = {
    "service": [
        {"id": "#other", "serviceEndpoint": "https://other.example"},
        {"id": "#atproto_pds", "type": "AtprotoPersonalDataServer", "serviceEndpoint": PDS},
    ]
}


def session(
    access: str = ACCESS, refresh: str = REFRESH, doc: object = DID_DOC
) -> dict[str, object]:
    body: dict[str, object] = {
        "did": DID,
        "handle": HANDLE,
        "accessJwt": access,
        "refreshJwt": refresh,
    }
    if doc is not None:
        body["didDoc"] = doc
    return body


def route(on_call: Handler, doc: object = DID_DOC) -> Handler:
    """Answers createSession itself; everything else goes to `on_call`."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("createSession"):
            return httpx.Response(200, json=session(doc=doc))
        return on_call(request)

    return handler


def make(handler: Handler) -> tuple[BlueskyClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    http = httpx.Client(transport=httpx.MockTransport(record))
    return BlueskyClient(http, HANDLE, PASSWORD, now=lambda: NOW), seen


def created(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"uri": f"at://{DID}/app.bsky.feed.post/k", "cid": "bafy1"})


PART = BlueskyPart("hello", [])
LINK: dict[str, object] = {
    "index": {"byteStart": 0, "byteEnd": 5},
    "features": [{"$type": "x", "uri": "u"}],
}


def body_of(request: httpx.Request) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(request.content)
    return data


# tid


def test_tid_known_values() -> None:
    assert tid(0, 0) == "2222222222222"
    assert tid(0, 1) == "2222222222223"
    assert tid(0, 1023) == "22222222222zz"
    assert tid(1, 0) == "2222222222322"
    assert tid(2**53 - 1, 1023) == "bzzzzzzzzzzzz"


def test_tid_is_thirteen_characters_of_base32_sortable() -> None:
    alphabet = set("234567abcdefghijklmnopqrstuvwxyz")
    for micros, clock in [(0, 0), (1, 1023), (1_800_000_000_000_000, 5), (2**53 - 1, 1023)]:
        text = tid(micros, clock)
        assert len(text) == 13
        assert set(text) <= alphabet
        assert text[0] in "234567abcdefghij"  # top bit of the 64 is 0


def test_tid_matches_the_shifted_number() -> None:
    alphabet = "234567abcdefghijklmnopqrstuvwxyz"
    micros, clock = 1_800_000_123_456_789, 77
    number = 0
    for character in tid(micros, clock):
        number = number * 32 + alphabet.index(character)
    assert number == (micros << 10) | clock


def test_tid_sorts_like_its_time_then_clock() -> None:
    assert tid(1000, 5) < tid(1001, 0)
    assert tid(1000, 5) < tid(1000, 6)
    assert tid(1_800_000_000_000_000, 0) < tid(1_800_000_000_000_001, 0)


@pytest.mark.parametrize("micros, clock", [(-1, 0), (2**53, 0), (0, -1), (0, 1024)])
def test_tid_refuses_numbers_out_of_range(micros: int, clock: int) -> None:
    with pytest.raises(ValueError):
        tid(micros, clock)


# record_key


def test_record_key_is_deterministic_and_a_tid() -> None:
    key = record_key(1_800_000_000, 4711, 0)
    assert key == record_key(1_800_000_000, 4711, 0)
    assert key == tid(1_800_000_000 * 1_000_000, 4711 % 1024)


def test_record_key_parts_ascend_in_order() -> None:
    keys = [record_key(1_800_000_000, 9, part) for part in range(5)]
    assert keys == sorted(keys)
    assert len(set(keys)) == 5
    assert keys[1] == tid(1_800_000_000 * 1_000_000 + 1, 9)


def test_record_key_differs_for_neighbouring_posts_in_the_same_second() -> None:
    assert record_key(1_800_000_000, 10, 0) != record_key(1_800_000_000, 11, 0)
    assert record_key(1_800_000_000, 10, 0) != record_key(1_800_000_001, 10, 0)


def test_record_key_refuses_numbers_out_of_range() -> None:
    for args in [(-1, 1, 0), (1, -1, 0), (1, 1, -1), (1, 1, 1_000_000)]:
        with pytest.raises(ValueError):
            record_key(*args)


# login


def test_login_asks_the_login_host_and_takes_the_pds_from_the_did_document() -> None:
    client, seen = make(route(created))
    client.login()
    assert str(seen[0].url) == "https://bsky.social/xrpc/com.atproto.server.createSession"
    assert body_of(seen[0]) == {"identifier": HANDLE, "password": PASSWORD}
    client.post(PART, "t", "k", None, None)
    assert str(seen[1].url) == f"{PDS}/xrpc/com.atproto.repo.createRecord"
    assert seen[1].headers["Authorization"] == f"Bearer {ACCESS}"


@pytest.mark.parametrize(
    "doc", [None, {}, {"service": []}, {"service": [{"id": "#atproto_pds"}]}, {"service": "x"}, "x"]
)
def test_login_falls_back_to_the_login_host_without_a_pds(doc: object) -> None:
    client, seen = make(route(created, doc=doc))
    client.post(PART, "t", "k", None, None)
    assert str(seen[-1].url).startswith("https://bsky.social/xrpc/com.atproto.repo.createRecord")


def test_post_logs_in_by_itself_once() -> None:
    client, seen = make(route(created))
    client.post(PART, "t", "k1", None, None)
    client.post(PART, "t", "k2", None, None)
    assert sum(r.url.path.endswith("createSession") for r in seen) == 1


def test_login_with_an_incomplete_answer_is_an_error() -> None:
    client, _ = make(lambda r: httpx.Response(200, json={"did": DID}))
    with pytest.raises(BlueskyError):
        client.login()
    client, _ = make(lambda r: httpx.Response(200, json={"accessJwt": "a", "refreshJwt": "b"}))
    with pytest.raises(BlueskyError):
        client.login()


def test_login_refused_is_not_retryable() -> None:
    client, _ = make(lambda r: httpx.Response(401, json={"error": "AuthenticationRequired"}))
    with pytest.raises(BlueskyError) as caught:
        client.login()
    assert caught.value.status == 401
    assert caught.value.reason == "AuthenticationRequired"
    assert not caught.value.retryable


# post


def test_post_sends_the_exact_record() -> None:
    client, seen = make(route(created))
    ref = client.post(PART, "2026-12-10T10:00:00Z", "3abc", None, None)
    assert ref == Ref(f"at://{DID}/app.bsky.feed.post/k", "bafy1")
    assert seen[-1].method == "POST"
    assert body_of(seen[-1]) == {
        "repo": DID,
        "collection": "app.bsky.feed.post",
        "rkey": "3abc",
        "record": {
            "$type": "app.bsky.feed.post",
            "text": "hello",
            "createdAt": "2026-12-10T10:00:00Z",
        },
    }


def test_post_includes_facets_only_when_there_are_some() -> None:
    client, seen = make(route(created))
    client.post(BlueskyPart("hello", []), "t", "k", None, None)
    assert "facets" not in body_of(seen[-1])["record"]
    client.post(BlueskyPart("hello", [LINK]), "t", "k", None, None)
    assert body_of(seen[-1])["record"]["facets"] == [LINK]


def test_post_reply_carries_root_and_parent() -> None:
    client, seen = make(route(created))
    root, parent = Ref("at://r", "cr"), Ref("at://p", "cp")
    client.post(PART, "t", "k", root, parent)
    assert body_of(seen[-1])["record"]["reply"] == {
        "root": {"uri": "at://r", "cid": "cr"},
        "parent": {"uri": "at://p", "cid": "cp"},
    }


def test_post_without_a_usable_answer_is_an_error() -> None:
    client, _ = make(route(lambda r: httpx.Response(200, json={"uri": "at://x"})))
    with pytest.raises(BlueskyError):
        client.post(PART, "t", "k", None, None)
    client, _ = make(route(lambda r: httpx.Response(200, text="no json")))
    with pytest.raises(BlueskyError):
        client.post(PART, "t", "k", None, None)


# find


def test_find_asks_get_record_and_returns_the_ref() -> None:
    client, seen = make(route(created))
    assert client.find("3abc") == Ref(f"at://{DID}/app.bsky.feed.post/k", "bafy1")
    assert seen[-1].method == "GET"
    assert seen[-1].url.path == "/xrpc/com.atproto.repo.getRecord"
    assert dict(seen[-1].url.params) == {
        "repo": DID,
        "collection": "app.bsky.feed.post",
        "rkey": "3abc",
    }
    assert seen[-1].headers["Authorization"] == f"Bearer {ACCESS}"


def test_find_is_none_when_the_record_is_not_found() -> None:
    client, _ = make(route(lambda r: httpx.Response(400, json={"error": "RecordNotFound"})))
    assert client.find("3abc") is None


def test_find_raises_on_other_errors() -> None:
    client, _ = make(route(lambda r: httpx.Response(400, json={"error": "InvalidRequest"})))
    with pytest.raises(BlueskyError) as caught:
        client.find("bad")
    assert caught.value.reason == "InvalidRequest"
    assert not caught.value.retryable


# refresh


def expiring(status: int) -> tuple[BlueskyClient, list[httpx.Request]]:
    state = {"expired": True}

    def on_call(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("refreshSession"):
            assert request.headers["Authorization"] == f"Bearer {REFRESH}"
            return httpx.Response(200, json=session(ACCESS2, REFRESH2))
        if request.headers["Authorization"] == f"Bearer {ACCESS}":
            return httpx.Response(status, json={"error": "ExpiredToken", "message": "x"})
        state["expired"] = False
        return created(request)

    return make(route(on_call))


@pytest.mark.parametrize("status", [400, 401])
def test_expired_token_is_refreshed_and_the_call_repeated_once(status: int) -> None:
    client, seen = expiring(status)
    assert client.post(PART, "t", "k", None, None) == Ref(
        f"at://{DID}/app.bsky.feed.post/k", "bafy1"
    )
    paths = [r.url.path.rsplit(".", 1)[-1] for r in seen]
    assert paths == ["createSession", "createRecord", "refreshSession", "createRecord"]
    assert str(seen[2].url).startswith(PDS)
    assert seen[3].headers["Authorization"] == f"Bearer {ACCESS2}"
    assert body_of(seen[1]) == body_of(seen[3])
    client.find("k")
    assert seen[-1].headers["Authorization"] == f"Bearer {ACCESS2}"


def test_a_second_expiry_after_the_refresh_is_raised() -> None:
    def on_call(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("refreshSession"):
            return httpx.Response(200, json=session(ACCESS2, REFRESH2))
        return httpx.Response(400, json={"error": "ExpiredToken"})

    client, seen = make(route(on_call))
    with pytest.raises(BlueskyError) as caught:
        client.post(PART, "t", "k", None, None)
    assert caught.value.reason == "ExpiredToken"
    assert sum(r.url.path.endswith("createRecord") for r in seen) == 2


def test_login_again_when_the_refresh_is_refused() -> None:
    logins = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("createSession"):
            logins["n"] += 1
            if logins["n"] == 1:
                return httpx.Response(200, json=session())
            return httpx.Response(200, json=session(ACCESS2, REFRESH2))
        if request.url.path.endswith("refreshSession"):
            return httpx.Response(400, json={"error": "ExpiredToken"})
        if request.headers["Authorization"] == f"Bearer {ACCESS}":
            return httpx.Response(400, json={"error": "ExpiredToken"})
        return created(request)

    client, seen = make(handler)
    assert client.post(PART, "t", "k", None, None).cid == "bafy1"
    assert logins["n"] == 2
    assert seen[-1].headers["Authorization"] == f"Bearer {ACCESS2}"


def test_a_failing_refresh_that_may_pass_is_raised_not_replaced_by_a_login() -> None:
    def on_call(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("refreshSession"):
            return httpx.Response(503, json={"error": "Unavailable"})
        return httpx.Response(400, json={"error": "ExpiredToken"})

    client, seen = make(route(on_call))
    with pytest.raises(BlueskyError) as caught:
        client.post(PART, "t", "k", None, None)
    assert caught.value.retryable
    assert sum(r.url.path.endswith("createSession") for r in seen) == 1


def test_other_auth_errors_are_not_refreshed() -> None:
    client, seen = make(route(lambda r: httpx.Response(401, json={"error": "InvalidToken"})))
    with pytest.raises(BlueskyError):
        client.post(PART, "t", "k", None, None)
    assert not any(r.url.path.endswith("refreshSession") for r in seen)


# errors


def failing(
    status: int, headers: dict[str, str] | None = None, body: object = None
) -> BlueskyError:
    payload = {"error": "Nope"} if body is None else body
    client, _ = make(route(lambda r: httpx.Response(status, json=payload, headers=headers)))
    with pytest.raises(BlueskyError) as caught:
        client.post(PART, "t", "k", None, None)
    return caught.value


@pytest.mark.parametrize("status", [400, 401, 403, 404, 413])
def test_other_4xx_is_not_retryable(status: int) -> None:
    error = failing(status, {"Retry-After": "5"})
    assert (error.status, error.reason) == (status, "Nope")
    assert not error.retryable
    assert error.retry_after is None


@pytest.mark.parametrize("status", [500, 502, 503])
def test_5xx_is_retryable(status: int) -> None:
    error = failing(status)
    assert error.status == status
    assert error.retryable
    assert error.retry_after is None


def test_the_duplicate_key_500_is_retryable_with_its_name() -> None:
    error = failing(500, body={"error": "InternalServerError"})
    assert error.retryable
    assert error.reason == "InternalServerError"


def test_429_is_retryable_with_the_wait_in_seconds_or_as_a_date() -> None:
    assert failing(429, {"Retry-After": "12"}).retry_after == 12.0
    assert failing(429, {"Retry-After": "Thu, 10 Dec 2026 12:01:00 GMT"}).retry_after == 60.0
    assert failing(429, {"Retry-After": "Thu, 10 Dec 2026 11:00:00 GMT"}).retry_after == 0.0
    assert failing(429, {"Retry-After": "soon"}).retry_after is None
    assert failing(429).retry_after is None
    assert failing(429).retryable


def test_an_answer_without_an_error_name_has_no_reason() -> None:
    for body in ({"message": "x"}, {"error": 5}, ["x"], {"error": ""}):
        error = failing(400, body=body)
        assert error.reason is None
        assert str(error) == "Bluesky answered 400"


def test_a_long_reason_is_cut() -> None:
    assert len(failing(400, body={"error": "x " * 500}).reason or "") == 200


@pytest.mark.parametrize(
    "raised", [httpx.ConnectError("boom"), httpx.ReadTimeout("slow"), RuntimeError("odd")]
)
def test_network_failures_are_retryable_and_not_chained(raised: Exception) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise raised

    client, _ = make(handler)
    with pytest.raises(BlueskyError) as caught:
        client.login()
    error = caught.value
    assert error.status is None
    assert error.retryable
    assert error.reason == type(raised).__name__
    assert error.__cause__ is None
    assert error.__suppress_context__ or error.__context__ is None


# secrets


def everything_about(error: BaseException) -> str:
    return " ".join([str(error), repr(error), repr(error.args), repr(vars(error))])


def test_no_secret_is_in_any_error() -> None:
    echoing = {"error": f"bad {PASSWORD} {ACCESS} {REFRESH}"}
    cases = [
        failing(400, body=echoing),
        failing(500, body=echoing),
    ]
    client, _ = make(route(lambda r: httpx.Response(200, text="x")))
    with pytest.raises(BlueskyError) as caught:
        client.post(PART, "t", "k", None, None)
    cases.append(caught.value)

    def refused_after_login(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json=echoing)

    client, _ = make(route(refused_after_login))
    with pytest.raises(BlueskyError) as caught:
        client.find("k")
    cases.append(caught.value)
    for error in cases:
        text = everything_about(error)
        for secret in SECRETS:
            assert secret not in text


def test_the_error_of_a_failed_login_holds_no_secret() -> None:
    client, _ = make(lambda r: httpx.Response(401, json={"error": f"no {PASSWORD}"}))
    with pytest.raises(BlueskyError) as caught:
        client.login()
    assert PASSWORD not in everything_about(caught.value)


def test_the_client_shows_no_secret() -> None:
    client, _ = make(route(created))
    client.post(PART, "t", "k", None, None)
    text = f"{client!r} {client!s}"
    for secret in SECRETS:
        assert secret not in text


# killing mutants: messages, boundaries, methods, timeouts, token handling


def test_tid_errors_name_the_argument() -> None:
    with pytest.raises(ValueError, match=r"^micros out of range$"):
        tid(-1, 0)
    with pytest.raises(ValueError, match=r"^clock out of range$"):
        tid(0, 1024)


def test_record_key_boundaries_and_clock_modulo() -> None:
    assert record_key(0, 0, 0) == tid(0, 0)
    assert record_key(1, 1500, 3) == tid(1_000_003, 1500 % 1024)
    assert record_key(1, 1024, 0) == tid(1_000_000, 0)
    for args in ((-1, 0, 0), (0, -1, 0), (0, 0, -1), (0, 0, 1_000_000)):
        with pytest.raises(ValueError, match=r"^date, message id or part out of range$"):
            record_key(*args)


def test_error_defaults_to_not_retryable_and_the_client_repr_is_fixed() -> None:
    error = BlueskyError("x")
    assert (error.status, error.reason, error.retryable, error.retry_after) == (
        None,
        None,
        False,
        None,
    )
    client, _ = make(route(created))
    assert repr(client) == "BlueskyClient(...)"


def test_requests_use_the_right_methods_and_the_timeout() -> None:
    client, seen = make(route(created))
    client.post(PART, "t", "k", None, None)
    client.find("k")
    assert [r.method for r in seen] == ["POST", "POST", "GET"]
    assert all(
        r.extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 30.0)
        for r in seen
    )
    assert "authorization" not in seen[0].headers


def test_a_service_that_is_not_an_object_is_skipped_not_the_end_of_the_list() -> None:
    doc = {"service": ["junk", {"id": "#atproto_pds", "serviceEndpoint": PDS}]}
    client, seen = make(route(created, doc=doc))
    client.post(PART, "t", "k", None, None)
    assert str(seen[-1].url).startswith(PDS)


def test_the_pds_endpoint_loses_its_trailing_slashes_only() -> None:
    doc = {"service": [{"id": "x#atproto_pds", "serviceEndpoint": "https://pds.example//"}]}
    client, seen = make(route(created, doc=doc))
    client.post(PART, "t", "k", None, None)
    assert str(seen[-1].url) == "https://pds.example/xrpc/com.atproto.repo.createRecord"


def _answer(body: object, request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=body)


def test_a_session_needs_both_tokens_and_an_object() -> None:
    for answer in (
        {"did": DID, "accessJwt": "a"},
        {"did": DID, "refreshJwt": "b"},
        {"did": DID},
        ["x"],
    ):
        client, _ = make(partial(_answer, answer))
        with pytest.raises(BlueskyError) as caught:
            client.login()
        assert str(caught.value) == "unexpected answer from Bluesky (HTTP 200)"
        assert caught.value.status == 200


def test_a_session_without_a_did_is_an_error_with_message_and_status() -> None:
    client, _ = make(lambda r: httpx.Response(200, json={"accessJwt": "a", "refreshJwt": "b"}))
    with pytest.raises(BlueskyError) as caught:
        client.login()
    assert str(caught.value) == "unexpected answer from Bluesky (HTTP 200)"
    assert caught.value.status == 200


def test_a_reply_needs_both_root_and_parent() -> None:
    ref = Ref("at://x/y/z", "c")
    client, seen = make(route(created))
    client.post(PART, "t", "k", ref, None)
    client.post(PART, "t", "k", None, ref)
    posts = [body_of(r) for r in seen if r.url.path.endswith("createRecord")]
    assert all("reply" not in p["record"] for p in posts)


def test_a_refusal_with_a_reason_says_it_in_the_message() -> None:
    assert str(failing(400)) == "Bluesky answered 400: Nope"


def test_the_reason_hides_secrets_and_collapses_white_space() -> None:
    error = failing(400, body={"error": f"a {PASSWORD}\n\t b   c"})
    assert error.reason == "a [secret] b c"


def test_a_network_failure_message_names_the_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    client, _ = make(handler)
    with pytest.raises(BlueskyError) as caught:
        client.login()
    assert str(caught.value) == "could not reach Bluesky: ConnectError"


def test_the_refresh_token_is_replaced_by_each_refresh() -> None:
    current = {"access": "none-yet", "refresh": REFRESH}
    refreshed: list[str] = []

    def on_call(request: httpx.Request) -> httpx.Response:
        auth = request.headers["Authorization"]
        if request.url.path.endswith("refreshSession"):
            assert auth == f"Bearer {current['refresh']}"
            refreshed.append(auth)
            current["access"] = f"A{len(refreshed)}"
            current["refresh"] = f"R{len(refreshed)}"
            return httpx.Response(200, json=session(current["access"], current["refresh"]))
        if auth != f"Bearer {current['access']}":
            return httpx.Response(400, json={"error": "ExpiredToken"})
        return created(request)

    client, _ = make(route(on_call))
    client.post(PART, "t", "k", None, None)
    current["access"] = "revoked"
    client.post(PART, "t", "k", None, None)
    assert len(refreshed) == 2


def test_a_refresh_answer_without_tokens_logs_in_again() -> None:
    logins = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("createSession"):
            logins["n"] += 1
            return httpx.Response(200, json=session(f"A{logins['n']}", f"R{logins['n']}"))
        if request.url.path.endswith("refreshSession"):
            return httpx.Response(200, json={"accessJwt": "only"})
        if request.headers["Authorization"] == "Bearer A1":
            return httpx.Response(400, json={"error": "ExpiredToken"})
        return created(request)

    client, _ = make(handler)
    client.post(PART, "t", "k", None, None)
    assert logins["n"] == 2


def test_the_repeat_after_a_refresh_keeps_the_query_parameters() -> None:
    def on_call(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("refreshSession"):
            return httpx.Response(200, json=session(ACCESS2, REFRESH2))
        if request.headers["Authorization"] == f"Bearer {ACCESS}":
            return httpx.Response(400, json={"error": "ExpiredToken"})
        return created(request)

    client, seen = make(route(on_call))
    client.find("kk")
    assert dict(seen[-1].url.params) == {
        "repo": DID,
        "collection": "app.bsky.feed.post",
        "rkey": "kk",
    }


def test_a_retry_after_date_with_an_offset_or_without_one() -> None:
    assert failing(429, {"Retry-After": "Thu, 10 Dec 2026 14:01:00 +0200"}).retry_after == 60.0
    assert failing(429, {"Retry-After": "Thu, 10 Dec 2026 14:01:00 +0100"}).retry_after == 3660.0
    # no zone at all is read as UTC
    assert failing(429, {"Retry-After": "Thu, 10 Dec 2026 12:01:00 -0000"}).retry_after == 60.0


def test_the_xrpc_call_logs_in_when_there_is_no_session_yet() -> None:
    client, seen = make(route(created))
    client._xrpc("GET", "com.atproto.repo.getRecord")
    assert [r.url.path.rsplit(".", 1)[-1] for r in seen] == ["createSession", "getRecord"]


def test_the_refresh_is_a_post_to_the_refresh_session_method() -> None:
    def on_call(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("refreshSession"):
            return httpx.Response(200, json=session(ACCESS2, REFRESH2))
        if request.headers["Authorization"] == f"Bearer {ACCESS}":
            return httpx.Response(400, json={"error": "ExpiredToken"})
        return created(request)

    client, seen = make(route(on_call))
    client.post(PART, "t", "k", None, None)
    [refresh] = [r for r in seen if r.url.path.endswith("refreshSession")]
    assert refresh.method == "POST"


def test_a_pds_endpoint_ending_in_x_keeps_its_x() -> None:
    doc = {"service": [{"id": "#atproto_pds", "serviceEndpoint": "https://pds.example/baseX/"}]}
    client, seen = make(route(created, doc=doc))
    client.post(PART, "t", "k", None, None)
    assert str(seen[-1].url) == "https://pds.example/baseX/xrpc/com.atproto.repo.createRecord"


def test_an_answer_without_uri_and_cid_is_unexpected_with_message_and_status() -> None:
    client, _ = make(route(lambda r: httpx.Response(200, json={"uri": "u"})))
    calls: list[Callable[[], object]] = [
        lambda: client.post(PART, "t", "k", None, None),
        lambda: client.find("k"),
    ]
    for call in calls:
        with pytest.raises(BlueskyError) as caught:
            call()
        assert str(caught.value) == "unexpected answer from Bluesky (HTTP 200)"
        assert caught.value.status == 200


# pictures: uploadBlob, the blob in the answer and the images embed

CID = "bafkreihdwdcefgh4dqkjv67uzcmw7ojee6xedzdetojuzjevtenxquvyku"
PHOTO = b"\xff\xd8\xffTEST-PHOTO-BYTES-NOT-REAL\x00\x01" * 20
UPLOAD = "com.atproto.repo.uploadBlob"
BLOB = Blob(CID, "image/jpeg", 1234)


def blob_json(**changes: object) -> dict[str, object]:
    blob: dict[str, object] = {
        "$type": "blob",
        "ref": {"$link": CID},
        "mimeType": "image/jpeg",
        "size": 1234,
    }
    blob.update(changes)
    return blob


def uploaded(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"blob": blob_json()})


def on_upload(answer: Handler) -> Handler:
    """Answers uploadBlob with `answer`; every other call is a created post."""

    def handler(request: httpx.Request) -> httpx.Response:
        return answer(request) if request.url.path.endswith(UPLOAD) else created(request)

    return handler


def uploads(seen: list[httpx.Request]) -> list[httpx.Request]:
    return [r for r in seen if r.url.path.endswith(UPLOAD)]


def test_the_image_limit_is_two_million_bytes() -> None:
    assert IMAGE_LIMIT == 2_000_000


def test_upload_sends_the_raw_bytes_to_the_pds_with_the_session() -> None:
    client, seen = make(route(uploaded))
    assert client.upload_photo(PHOTO) == BLOB
    request = seen[-1]
    assert request.method == "POST"
    assert str(request.url) == f"{PDS}/xrpc/{UPLOAD}"
    assert request.content == PHOTO
    assert request.headers["Content-Type"] == "image/jpeg"
    assert request.headers["Authorization"] == f"Bearer {ACCESS}"
    assert request.extensions["timeout"] == dict.fromkeys(
        ("connect", "read", "write", "pool"), 30.0
    )
    assert [r.url.path.rsplit(".", 1)[-1] for r in seen] == ["createSession", "uploadBlob"]


def test_the_upload_headers_are_spelled_as_usual() -> None:
    client, seen = make(route(uploaded))
    client.upload_photo(PHOTO)
    raw = dict(seen[-1].headers.raw)
    assert raw[b"Content-Type"] == b"image/jpeg"
    assert raw[b"Authorization"] == f"Bearer {ACCESS}".encode()


def test_upload_does_not_check_the_size() -> None:
    client, seen = make(route(uploaded))
    client.upload_photo(b"x" * (IMAGE_LIMIT + 1))
    assert len(seen[-1].content) == IMAGE_LIMIT + 1


def test_the_blob_for_the_record_has_the_four_values_only() -> None:
    answer = {
        "blob": blob_json(extra="x", ref={"$link": CID, "other": 1}, size=99),
        "other": "y",
    }
    client, _ = make(route(lambda r: httpx.Response(200, json=answer)))
    blob = client.upload_photo(PHOTO)
    assert blob.record() == {
        "$type": "blob",
        "ref": {"$link": CID},
        "mimeType": "image/jpeg",
        "size": 99,
    }


@pytest.mark.parametrize(
    "mime", ["image/png", "image/webp", "image/svg+xml", "image/vnd.microsoft.icon"]
)
def test_other_image_types_are_taken(mime: str) -> None:
    client, _ = make(route(lambda r: httpx.Response(200, json={"blob": blob_json(mimeType=mime)})))
    assert client.upload_photo(PHOTO).mime_type == mime


@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"blob": None},
        {"blob": "x"},
        {"blob": [blob_json()]},
        {"blob": blob_json(**{"$type": "other"})},
        {"blob": blob_json(**{"$type": None})},
        {"blob": {k: v for k, v in blob_json().items() if k != "$type"}},
        {"blob": blob_json(ref=None)},
        {"blob": blob_json(ref="bafy")},
        {"blob": blob_json(ref={})},
        {"blob": blob_json(ref={"$link": 5})},
        {"blob": blob_json(ref={"$link": ""})},
        {"blob": blob_json(ref={"$link": "not a cid"})},
        {
            "blob": blob_json(
                ref={"$link": "Bafkreihdwdcefgh4dqkjv67uzcmw7ojee6xedzdetojuzjevtenxq"}
            )
        },
        {"blob": blob_json(ref={"$link": "bafkrei\nhdwdcefgh4dqkjv67uzcmw7ojee6xedzdetojuzjevt"})},
        {"blob": blob_json(ref={"$link": "bafkrei/../x" + "a" * 40})},
        {"blob": blob_json(ref={"$link": "bafy"})},
        {"blob": blob_json(ref={"$link": "b" + "a" * 200})},
        {"blob": blob_json(ref={"$link": "q" + CID[1:]})},
        {"blob": {k: v for k, v in blob_json().items() if k != "mimeType"}},
        {"blob": blob_json(mimeType=None)},
        {"blob": blob_json(mimeType=5)},
        {"blob": blob_json(mimeType="video/mp4")},
        {"blob": blob_json(mimeType="imagejpeg")},
        {"blob": blob_json(mimeType="image/")},
        {"blob": blob_json(mimeType="application/image/x")},
        {"blob": blob_json(mimeType=" image/jpeg")},
        {"blob": blob_json(mimeType="image/jpeg\n")},
        {"blob": blob_json(mimeType="image/jpeg; charset=x")},
        {"blob": {k: v for k, v in blob_json().items() if k != "size"}},
        {"blob": blob_json(size=0)},
        {"blob": blob_json(size=-5)},
        {"blob": blob_json(size=True)},
        {"blob": blob_json(size="5")},
        {"blob": blob_json(size=1.5)},
        {"blob": blob_json(size=None)},
        ["blob"],
    ],
)
def test_an_unusable_blob_is_an_unexpected_answer_to_try_again(answer: object) -> None:
    client, seen = make(route(lambda r: httpx.Response(200, json=answer)))
    with pytest.raises(BlueskyError) as caught:
        client.upload_photo(PHOTO)
    error = caught.value
    assert type(error) is BlueskyError
    assert error.retryable is True
    assert error.status == 200
    assert str(error) == "unexpected answer from Bluesky (HTTP 200)"
    assert len(uploads(seen)) == 1


def test_an_answer_that_is_not_json_is_an_unexpected_answer_to_try_again() -> None:
    client, _ = make(route(lambda r: httpx.Response(200, text="<html>")))
    with pytest.raises(BlueskyError) as caught:
        client.upload_photo(PHOTO)
    assert type(caught.value) is BlueskyError
    assert caught.value.retryable is True


# the session during an upload


def renewing(status: int) -> tuple[BlueskyClient, list[httpx.Request]]:
    def on_call(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("refreshSession"):
            return httpx.Response(200, json=session(ACCESS2, REFRESH2))
        if request.headers["Authorization"] == f"Bearer {ACCESS}":
            return httpx.Response(status, json={"error": "ExpiredToken"})
        return uploaded(request)

    return make(route(on_call))


@pytest.mark.parametrize("status", [400, 401])
def test_an_expired_token_is_renewed_and_the_whole_file_is_sent_again(status: int) -> None:
    client, seen = renewing(status)
    assert client.upload_photo(PHOTO) == BLOB
    sent = uploads(seen)
    assert [r.headers["Authorization"] for r in sent] == [f"Bearer {ACCESS}", f"Bearer {ACCESS2}"]
    assert [r.content for r in sent] == [PHOTO, PHOTO]
    assert all(r.headers["Content-Type"] == "image/jpeg" for r in sent)
    assert [r.url.path.rsplit(".", 1)[-1] for r in seen].count("refreshSession") == 1


def test_a_session_that_is_still_expired_after_the_renewal_is_not_a_refusal() -> None:
    def on_call(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("refreshSession"):
            return httpx.Response(200, json=session(ACCESS2, REFRESH2))
        return httpx.Response(400, json={"error": "ExpiredToken"})

    client, seen = make(route(on_call))
    with pytest.raises(BlueskyError) as caught:
        client.upload_photo(PHOTO)
    error = caught.value
    assert type(error) is BlueskyError
    assert (error.status, error.reason, error.retryable) == (400, "ExpiredToken", False)
    assert len(uploads(seen)) == 2


@pytest.mark.parametrize(
    ("status", "name"),
    [
        (401, "AuthenticationRequired"),
        (401, "InvalidToken"),
        (400, "InvalidToken"),
        (401, "AuthMissing"),
        (401, "Whatever"),
        (400, "AuthenticationRequired"),
        (400, "AuthMissing"),
    ],
)
def test_an_invalid_session_is_not_a_refusal_of_the_picture(status: int, name: str) -> None:
    client, seen = make(route(on_upload(lambda r: httpx.Response(status, json={"error": name}))))
    with pytest.raises(BlueskyError) as caught:
        client.upload_photo(PHOTO)
    error = caught.value
    assert type(error) is BlueskyError
    assert (error.status, error.reason, error.retryable) == (status, name, False)
    assert len(uploads(seen)) == 1


def test_a_login_that_is_refused_during_an_upload_is_not_a_refusal_of_the_picture() -> None:
    client, seen = make(lambda r: httpx.Response(400, json={"error": "AuthFactorTokenRequired"}))
    with pytest.raises(BlueskyError) as caught:
        client.upload_photo(PHOTO)
    assert type(caught.value) is BlueskyError
    assert seen[-1].url.path.endswith("createSession")


# refused for good, or not yet possible


@pytest.mark.parametrize("size", [1, 2, 2_000_000])
def test_the_smallest_blob_size_is_one(size: int) -> None:
    client, _ = make(route(lambda r: httpx.Response(200, json={"blob": blob_json(size=size)})))
    assert client.upload_photo(PHOTO).size == size


def test_a_refusal_after_the_renewal_is_still_a_refusal_of_the_picture() -> None:
    def on_call(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("refreshSession"):
            return httpx.Response(200, json=session(ACCESS2, REFRESH2))
        if request.headers["Authorization"] == f"Bearer {ACCESS}":
            return httpx.Response(400, json={"error": "ExpiredToken"})
        return httpx.Response(413, json={"error": "PayloadTooLarge"})

    client, seen = make(route(on_call))
    with pytest.raises(PictureRefusedError) as caught:
        client.upload_photo(PHOTO)
    assert (caught.value.status, caught.value.retryable) == (413, False)
    assert len(uploads(seen)) == 2


def failed_upload(
    status: int, headers: dict[str, str] | None = None, body: object = None
) -> tuple[BlueskyError, list[httpx.Request]]:
    payload = {"error": "Nope"} if body is None else body
    client, seen = make(
        route(on_upload(lambda r: httpx.Response(status, json=payload, headers=headers)))
    )
    with pytest.raises(BlueskyError) as caught:
        client.upload_photo(PHOTO)
    return caught.value, seen


@pytest.mark.parametrize("status", [400, 403, 404, 405, 413, 415, 422, 499])
def test_a_4xx_on_the_upload_refuses_the_picture_for_good(status: int) -> None:
    error, seen = failed_upload(status, {"Retry-After": "5"})
    assert isinstance(error, PictureRefusedError)
    assert isinstance(error, BlueskyError)
    assert (error.status, error.reason, error.retryable) == (status, "Nope", False)
    assert error.retry_after is None
    assert str(error) == f"Bluesky answered {status}: Nope"
    assert len(uploads(seen)) == 1


def test_a_refusal_without_a_name_is_still_a_refusal() -> None:
    error, _ = failed_upload(400, body={"message": "x"})
    assert isinstance(error, PictureRefusedError)
    assert error.reason is None


@pytest.mark.parametrize("status", [500, 502, 503, 599])
def test_a_5xx_on_the_upload_is_not_yet_possible(status: int) -> None:
    error, seen = failed_upload(status)
    assert type(error) is BlueskyError
    assert (error.status, error.retryable) == (status, True)
    assert len(uploads(seen)) == 1


def test_a_429_on_the_upload_is_not_yet_possible_with_its_wait() -> None:
    error, seen = failed_upload(429, {"Retry-After": "12"})
    assert type(error) is BlueskyError
    assert (error.status, error.retryable, error.retry_after) == (429, True, 12.0)
    assert len(uploads(seen)) == 1


@pytest.mark.parametrize(
    "raised", [httpx.ConnectError("boom"), httpx.ReadTimeout("slow"), RuntimeError("odd")]
)
def test_a_network_failure_on_the_upload_is_not_yet_possible_and_not_chained(
    raised: Exception,
) -> None:
    attempts: list[int] = []

    def fail(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        raise raised

    client, _ = make(route(on_upload(fail)))
    with pytest.raises(BlueskyError) as caught:
        client.upload_photo(PHOTO)
    error = caught.value
    assert type(error) is BlueskyError
    assert (error.status, error.retryable, error.reason) == (None, True, type(raised).__name__)
    assert error.__cause__ is None
    assert error.__suppress_context__ or error.__context__ is None
    assert len(attempts) == 1


def test_the_other_calls_do_not_make_picture_refusals() -> None:
    client, _ = make(route(lambda r: httpx.Response(400, json={"error": "InvalidRequest"})))
    with pytest.raises(BlueskyError) as caught:
        client.post(PART, "t", "k", None, None)
    assert type(caught.value) is BlueskyError


# secrets and bytes


def test_no_upload_error_holds_a_secret_the_file_or_the_raw_answer() -> None:
    marker = "RAW-ANSWER-MARKER"
    echoing = {
        "error": f"bad {PASSWORD} {ACCESS} {REFRESH}",
        "message": f"{marker} {PASSWORD}",
    }
    cases = [failed_upload(status, body=echoing)[0] for status in (400, 413, 429, 500)]
    client, _ = make(route(on_upload(lambda r: httpx.Response(200, text=f"{marker} {ACCESS}"))))
    with pytest.raises(BlueskyError) as caught:
        client.upload_photo(PHOTO)
    cases.append(caught.value)
    client, _ = make(
        route(on_upload(lambda r: httpx.Response(200, json={"blob": blob_json(size=0)})))
    )
    with pytest.raises(BlueskyError) as caught:
        client.upload_photo(PHOTO)
    cases.append(caught.value)

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"boom {ACCESS} {PHOTO[3:20].decode('latin-1')}")

    client, _ = make(route(on_upload(refused)))
    with pytest.raises(BlueskyError) as caught:
        client.upload_photo(PHOTO)
    cases.append(caught.value)
    assert any(isinstance(case, PictureRefusedError) for case in cases)
    for error in cases:
        text = everything_about(error) + "".join(traceback.format_exception(error))
        for secret in (*SECRETS, marker, PHOTO.decode("latin-1")[3:20], repr(PHOTO)[:30]):
            assert secret not in text
        assert error.__cause__ is None
        assert error.__suppress_context__ or error.__context__ is None


# redirects


@pytest.mark.parametrize("step", ["login", "upload", "post", "find", "refresh"])
def test_no_request_with_a_credential_follows_a_redirect(step: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path.endswith("createSession") and step != "login":
            return httpx.Response(200, json=session())
        if path.endswith("refreshSession"):
            return httpx.Response(302, headers={"Location": "https://evil.example/x"})
        if step == "refresh":
            return httpx.Response(400, json={"error": "ExpiredToken"})
        return httpx.Response(307, headers={"Location": "https://evil.example/x"})

    http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    client = BlueskyClient(http, HANDLE, PASSWORD, now=lambda: NOW)
    calls: dict[str, Callable[[], object]] = {
        "login": client.login,
        "upload": lambda: client.upload_photo(PHOTO),
        "post": lambda: client.post(PART, "t", "k", None, None),
        "find": lambda: client.find("k"),
        "refresh": lambda: client.upload_photo(PHOTO),
    }
    with pytest.raises(BlueskyError):
        calls[step]()
    assert seen
    assert all(request.url.host != "evil.example" for request in seen)
    assert not any(request.url.path == "/x" for request in seen)


# the images embed


def test_the_images_embed_is_the_structure_of_rule_11() -> None:
    assert images_embed(BLOB, "A drum score", 1280, 960) == {
        "$type": "app.bsky.embed.images",
        "images": [
            {
                "image": {
                    "$type": "blob",
                    "ref": {"$link": CID},
                    "mimeType": "image/jpeg",
                    "size": 1234,
                },
                "alt": "A drum score",
                "aspectRatio": {"width": 1280, "height": 960},
            }
        ],
    }


@pytest.mark.parametrize("alt", [None, ""])
def test_the_alt_is_always_there_an_empty_string_without_a_text(alt: str | None) -> None:
    image = images_embed(BLOB, alt, 3, 4)["images"]
    assert isinstance(image, list)
    assert image[0]["alt"] == ""


def test_the_aspect_ratio_holds_width_and_height_as_given() -> None:
    images = images_embed(BLOB, None, 7, 11)["images"]
    assert isinstance(images, list)
    assert images[0]["aspectRatio"] == {"width": 7, "height": 11}


def test_the_alt_is_sent_as_it_is() -> None:
    text = '  <b>"quoted"</b> \n ünï 🥁 {x}  '
    images = images_embed(BLOB, text, 1, 1)["images"]
    assert isinstance(images, list)
    assert images[0]["alt"] == text


# a post with an embed


def test_post_puts_the_embed_in_the_record_and_changes_nothing_else() -> None:
    client, seen = make(route(created))
    embed = images_embed(BLOB, "alt", 640, 480)
    root, parent = Ref("at://r", "cr"), Ref("at://p", "cp")
    client.post(BlueskyPart("hello", [LINK]), "2026-12-10T10:00:00Z", "3abc", root, parent, embed)
    assert body_of(seen[-1]) == {
        "repo": DID,
        "collection": "app.bsky.feed.post",
        "rkey": "3abc",
        "record": {
            "$type": "app.bsky.feed.post",
            "text": "hello",
            "createdAt": "2026-12-10T10:00:00Z",
            "facets": [LINK],
            "reply": {
                "root": {"uri": "at://r", "cid": "cr"},
                "parent": {"uri": "at://p", "cid": "cp"},
            },
            "embed": embed,
        },
    }


def test_post_has_no_embed_by_default() -> None:
    client, seen = make(route(created))
    client.post(PART, "t", "k", None, None)
    client.post(PART, "t", "k", None, None, None)
    assert all("embed" not in body_of(r)["record"] for r in seen if "createRecord" in r.url.path)


def test_a_picture_without_text_has_an_empty_text_in_the_record() -> None:
    client, seen = make(route(created))
    client.post(BlueskyPart("", []), "t", "k", None, None, images_embed(BLOB, None, 1, 2))
    record = body_of(seen[-1])["record"]
    assert record["text"] == ""
    assert "facets" not in record
    assert record["embed"]["images"][0]["alt"] == ""


def test_an_upload_and_a_post_in_a_row_use_one_session() -> None:
    client, seen = make(route(on_upload(uploaded)))
    blob = client.upload_photo(PHOTO)
    client.post(PART, "t", "k", None, None, images_embed(blob, "a", 1, 1))
    assert [r.url.path.rsplit(".", 1)[-1] for r in seen] == [
        "createSession",
        "uploadBlob",
        "createRecord",
    ]
    assert body_of(seen[-1])["record"]["embed"]["images"][0]["image"]["ref"] == {"$link": CID}


def test_a_repeat_with_a_new_blob_finds_the_existing_record_and_posts_nothing() -> None:
    other = "bafkreiaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    blobs = iter([blob_json(), blob_json(ref={"$link": other})])

    def on_call(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith(UPLOAD):
            return httpx.Response(200, json={"blob": next(blobs)})
        if path.endswith("getRecord"):
            return httpx.Response(
                200, json={"uri": f"at://{DID}/app.bsky.feed.post/3abc", "cid": "c1"}
            )
        return created(request)

    client, seen = make(route(on_call))
    first = client.upload_photo(PHOTO)
    again = client.upload_photo(PHOTO)
    assert first.cid != again.cid
    assert client.find("3abc") == Ref(f"at://{DID}/app.bsky.feed.post/3abc", "c1")
    assert dict(seen[-1].url.params) == {
        "repo": DID,
        "collection": "app.bsky.feed.post",
        "rkey": "3abc",
    }
    assert not any(r.url.path.endswith("createRecord") for r in seen)
