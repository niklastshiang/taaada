"""Tests for `relay.mastodon_api`: the Mastodon client, against a mock transport."""

import json
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest

from taaada.relay.mastodon_api import MastodonClient, MastodonError, idempotency_key

TOKEN = "TEST-mastodon-token-not-real"  # obviously fake; no test reaches the network
BASE = "https://social.example"
NOW = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)
Handler = Callable[[httpx.Request], httpx.Response]


def make(handler: Handler, base_url: str = BASE) -> tuple[MastodonClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    http = httpx.Client(transport=httpx.MockTransport(record))
    return MastodonClient(http, base_url, TOKEN, now=lambda: NOW), seen


def answering(status: int, body: object = None, headers: dict[str, str] | None = None) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        if body is None:
            return httpx.Response(status, headers=headers)
        return httpx.Response(status, json=body, headers=headers)

    return handler


def failing(status: int, headers: dict[str, str] | None = None) -> MastodonError:
    client, _ = make(answering(status, {"error": "nope"}, headers))
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    return caught.value


# idempotency_key


def test_idempotency_key_is_made_of_channel_message_and_part() -> None:
    assert idempotency_key(-1001234, 77, 2) == "taaada--1001234-77-2"
    assert idempotency_key("@name", 5, 0) == "taaada-@name-5-0"


def test_idempotency_key_is_deterministic_and_differs_by_each_part() -> None:
    assert idempotency_key(1, 2, 3) == idempotency_key(1, 2, 3)
    keys = {
        idempotency_key(1, 2, 3),
        idempotency_key(9, 2, 3),
        idempotency_key(1, 9, 3),
        idempotency_key(1, 2, 9),
    }
    assert len(keys) == 4


# post: the request


def test_post_sends_exactly_the_documented_request() -> None:
    client, seen = make(answering(200, {"id": "109"}))
    assert client.post("hello", None, "key-1") == "109"
    (request,) = seen
    assert request.method == "POST"
    assert str(request.url) == f"{BASE}/api/v1/statuses"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["Idempotency-Key"] == "key-1"
    assert request.headers["Content-Type"] == "application/json"
    assert json.loads(request.content) == {"status": "hello", "visibility": "public"}
    assert request.extensions["timeout"] == {
        "connect": 30.0,
        "read": 30.0,
        "write": 30.0,
        "pool": 30.0,
    }


def test_post_sends_in_reply_to_id_when_given() -> None:
    client, seen = make(answering(200, {"id": "110"}))
    assert client.post("two", "109", "key-2") == "110"
    assert json.loads(seen[0].content) == {
        "status": "two",
        "visibility": "public",
        "in_reply_to_id": "109",
    }


def test_post_chain_replies_to_the_part_before() -> None:
    counter = iter(["1", "2", "3"])
    client, seen = make(lambda request: httpx.Response(200, json={"id": next(counter)}))
    parent: str | None = None
    for number in range(3):
        parent = client.post(f"part {number}", parent, idempotency_key(1, 2, number))
    bodies = [json.loads(request.content) for request in seen]
    assert [body.get("in_reply_to_id") for body in bodies] == [None, "1", "2"]
    assert [request.headers["Idempotency-Key"] for request in seen] == [
        "taaada-1-2-0",
        "taaada-1-2-1",
        "taaada-1-2-2",
    ]


def test_post_keeps_the_text_as_it_is() -> None:
    text = '  line\n\nüñí 🙂 "quoted" & <b>  '
    client, seen = make(answering(200, {"id": "1"}))
    client.post(text, None, "k")
    assert json.loads(seen[0].content)["status"] == text


def test_a_trailing_slash_of_the_base_url_is_ignored() -> None:
    client, seen = make(answering(200, {"id": "1"}), base_url=BASE + "/")
    client.post("x", None, "k")
    assert str(seen[0].url) == f"{BASE}/api/v1/statuses"


# post: the answer


@pytest.mark.parametrize("body", [{}, {"id": None}, {"id": 5}, {"id": ""}, {"id": True}, [1], "x"])
def test_post_without_a_string_id_is_an_error(body: object) -> None:
    error = failing_with_body(body)
    assert error.status == 200
    assert error.retryable is False
    assert "unexpected answer" in str(error)


def failing_with_body(body: object) -> MastodonError:
    client, _ = make(answering(200, body))
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    return caught.value


def test_post_with_a_body_that_is_not_json_is_an_error() -> None:
    client, _ = make(lambda request: httpx.Response(200, content=b"<html>raw body</html>"))
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    assert "raw body" not in str(caught.value)
    assert caught.value.retryable is False


# errors


@pytest.mark.parametrize("status", [500, 502, 503, 504, 599])
def test_5xx_is_retryable(status: int) -> None:
    error = failing(status)
    assert error.status == status
    assert error.retryable is True
    assert error.retry_after is None


def test_429_is_retryable() -> None:
    error = failing(429)
    assert error.status == 429
    assert error.retryable is True


@pytest.mark.parametrize("status", [400, 401, 403, 404, 410, 422, 499])
def test_other_4xx_is_not_retryable(status: int) -> None:
    error = failing(status)
    assert error.status == status
    assert error.retryable is False
    assert error.retry_after is None


def test_the_reason_is_the_error_field() -> None:
    client, _ = make(
        answering(
            422, {"error": "Validation failed: Text can't be blank", "error_description": "other"}
        )
    )
    with pytest.raises(MastodonError) as caught:
        client.post("", None, "k")
    assert caught.value.reason == "Validation failed: Text can't be blank"
    assert str(caught.value) == "Mastodon answered 422: Validation failed: Text can't be blank"


def test_the_reason_is_cut_and_holds_no_raw_body() -> None:
    client, _ = make(answering(500, {"error": "x" * 500, "secret": "RAW-SECRET"}))
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    assert caught.value.reason == "x" * 200
    assert "RAW-SECRET" not in str(caught.value)


def test_a_reason_of_exactly_the_limit_is_kept_whole() -> None:
    error = failing_reason("y" * 200)
    assert error.reason == "y" * 200


def failing_reason(reason: object) -> MastodonError:
    client, _ = make(answering(422, {"error": reason}))
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    return caught.value


@pytest.mark.parametrize("reason", [None, 5, ["a"], "", "   "])
def test_a_missing_or_odd_error_field_gives_no_reason(reason: object) -> None:
    error = failing_reason(reason)
    assert error.reason is None
    assert str(error) == "Mastodon answered 422"


def test_an_error_without_json_gives_no_reason_and_no_body() -> None:
    client, _ = make(lambda request: httpx.Response(502, content=b"<html>Bad gateway</html>"))
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    assert caught.value.reason is None
    assert "Bad gateway" not in str(caught.value)
    assert caught.value.retryable is True


def test_an_error_body_that_is_a_list_gives_no_reason() -> None:
    client, _ = make(answering(500, ["error"]))
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    assert caught.value.reason is None


def test_the_reason_loses_control_characters_and_the_token() -> None:
    error = failing_reason(f"bad\n{TOKEN}\tend")
    assert error.reason is not None
    assert TOKEN not in error.reason
    assert "\n" not in error.reason
    assert "\t" not in error.reason


# network errors


@pytest.mark.parametrize(
    "raised",
    [
        httpx.ConnectError("boom"),
        httpx.ConnectTimeout("slow"),
        httpx.ReadTimeout("slow"),
        httpx.ReadError("cut"),
        httpx.RemoteProtocolError("bad"),
    ],
)
def test_a_network_error_is_retryable_and_tells_only_its_type(raised: Exception) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise raised

    client, _ = make(handler)
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    error = caught.value
    assert error.status is None
    assert error.retryable is True
    assert error.retry_after is None
    assert error.reason == type(raised).__name__
    assert str(error) == f"could not reach Mastodon: {type(raised).__name__}"
    assert error.__cause__ is None
    assert error.__context__ is None


def test_a_network_error_message_with_the_token_does_not_leak() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed for {TOKEN}")

    client, _ = make(handler)
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    assert TOKEN not in everything_about(caught.value)


# waiting


def test_retry_after_in_seconds() -> None:
    error = failing(429, {"Retry-After": "30"})
    assert error.retry_after == 30.0


def test_retry_after_zero_is_zero() -> None:
    assert failing(429, {"Retry-After": "0"}).retry_after == 0.0


def test_retry_after_as_an_http_date() -> None:
    error = failing(429, {"Retry-After": "Thu, 10 Dec 2026 12:01:30 GMT"})
    assert error.retry_after == 90.0


def test_retry_after_in_the_past_is_zero() -> None:
    assert failing(429, {"Retry-After": "Thu, 10 Dec 2026 11:00:00 GMT"}).retry_after == 0.0


def test_ratelimit_reset_as_a_timestamp() -> None:
    error = failing(429, {"X-RateLimit-Reset": "2026-12-10T12:05:00.123456Z"})
    assert error.retry_after == pytest.approx(300.123456)


def test_ratelimit_reset_in_the_past_is_zero() -> None:
    assert failing(429, {"X-RateLimit-Reset": "2026-12-10T11:00:00Z"}).retry_after == 0.0


def test_ratelimit_reset_with_an_offset() -> None:
    assert failing(429, {"X-RateLimit-Reset": "2026-12-10T13:05:00+01:00"}).retry_after == 300.0


def test_ratelimit_reset_without_a_zone_counts_as_utc() -> None:
    assert failing(429, {"X-RateLimit-Reset": "2026-12-10T12:00:10"}).retry_after == 10.0


def test_retry_after_wins_over_ratelimit_reset() -> None:
    error = failing(429, {"Retry-After": "7", "X-RateLimit-Reset": "2026-12-10T12:05:00Z"})
    assert error.retry_after == 7.0


def test_an_unreadable_retry_after_falls_back_to_ratelimit_reset() -> None:
    error = failing(429, {"Retry-After": "soon", "X-RateLimit-Reset": "2026-12-10T12:00:20Z"})
    assert error.retry_after == 20.0


@pytest.mark.parametrize("value", ["soon", "", "-5", "1.5", "nan", "inf"])
def test_unreadable_waits_give_none(value: str) -> None:
    assert failing(429, {"Retry-After": value}).retry_after is None
    assert failing(429, {"X-RateLimit-Reset": value}).retry_after is None


def test_a_wait_is_also_read_from_a_503() -> None:
    error = failing(503, {"Retry-After": "12"})
    assert error.retryable is True
    assert error.retry_after == 12.0


def test_a_wait_on_a_refusal_is_not_kept() -> None:
    error = failing(403, {"Retry-After": "12"})
    assert error.retryable is False
    assert error.retry_after is None


def test_the_clock_is_the_real_one_by_default() -> None:
    http = httpx.Client(
        transport=httpx.MockTransport(
            answering(429, {"error": "x"}, {"X-RateLimit-Reset": "2999-01-01T00:00:00Z"})
        )
    )
    client = MastodonClient(http, BASE, TOKEN)
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    assert caught.value.retry_after is not None
    assert caught.value.retry_after > 1_000_000


# max_characters


def test_max_characters_reads_the_instance_configuration() -> None:
    body = {"configuration": {"statuses": {"max_characters": 5000}}}
    client, seen = make(answering(200, body))
    assert client.max_characters() == 5000
    (request,) = seen
    assert request.method == "GET"
    assert str(request.url) == f"{BASE}/api/v2/instance"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.extensions["timeout"] == {
        "connect": 30.0,
        "read": 30.0,
        "write": 30.0,
        "pool": 30.0,
    }


@pytest.mark.parametrize(
    "body",
    [
        {},
        [],
        {"configuration": None},
        {"configuration": {}},
        {"configuration": {"statuses": None}},
        {"configuration": {"statuses": {}}},
        {"configuration": {"statuses": {"max_characters": None}}},
        {"configuration": {"statuses": {"max_characters": "5000"}}},
        {"configuration": {"statuses": {"max_characters": 0}}},
        {"configuration": {"statuses": {"max_characters": -3}}},
        {"configuration": {"statuses": {"max_characters": 12.5}}},
        {"configuration": {"statuses": {"max_characters": True}}},
    ],
)
def test_max_characters_is_500_when_missing_or_not_a_positive_int(body: object) -> None:
    client, _ = make(answering(200, body))
    assert client.max_characters() == 500


def test_max_characters_of_one_is_kept() -> None:
    client, _ = make(answering(200, {"configuration": {"statuses": {"max_characters": 1}}}))
    assert client.max_characters() == 1


def test_max_characters_is_500_when_the_body_is_not_json() -> None:
    client, _ = make(lambda request: httpx.Response(200, content=b"nope"))
    assert client.max_characters() == 500


@pytest.mark.parametrize("status", [404, 500, 429])
def test_max_characters_raises_on_an_error_status(status: int) -> None:
    client, _ = make(answering(status, {"error": "x"}))
    with pytest.raises(MastodonError) as caught:
        client.max_characters()
    assert caught.value.status == status
    assert caught.value.retryable is (status != 404)


def test_max_characters_raises_on_a_network_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(TOKEN)

    client, _ = make(handler)
    with pytest.raises(MastodonError) as caught:
        client.max_characters()
    assert caught.value.retryable is True
    assert TOKEN not in everything_about(caught.value)


# the token


def everything_about(error: BaseException) -> str:
    """Every string an exception can show: str, repr, args, attributes, the chain."""
    parts = [str(error), repr(error), repr(error.args), repr(vars(error))]
    if error.__cause__ is not None:
        parts.append(everything_about(error.__cause__))
    if error.__context__ is not None:
        parts.append(everything_about(error.__context__))
    return "\n".join(parts)


def test_the_token_is_in_no_str_or_repr_of_the_client() -> None:
    client, _ = make(answering(200, {"id": "1"}))
    assert TOKEN not in str(client)
    assert TOKEN not in repr(client)
    assert repr(client) == "MastodonClient(...)"
    assert TOKEN not in repr(vars(client).get("_http"))


@pytest.mark.parametrize("status", [401, 403, 404, 422, 429, 500, 503])
def test_the_token_is_in_no_error(status: int) -> None:
    client, _ = make(answering(status, {"error": f"token {TOKEN} is bad"}))
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    assert TOKEN not in everything_about(caught.value)


def test_the_token_is_in_no_malformed_answer_error() -> None:
    error = failing_with_body({"echo": TOKEN})
    assert TOKEN not in everything_about(error)


def test_a_failing_transport_that_names_the_token_leaves_no_chain() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise RuntimeError(f"Authorization: Bearer {TOKEN}")

    client, _ = make(handler)
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    assert TOKEN not in everything_about(caught.value)


# survivors of the mutation run


def test_only_slashes_are_cut_from_the_end_of_the_base_url() -> None:
    client, seen = make(answering(200, {"id": "1"}), base_url="https://server.example/mX//")
    client.post("x", None, "k")
    assert str(seen[0].url) == "https://server.example/mX/api/v1/statuses"


@pytest.mark.parametrize("status", [400, 401, 429, 500])
def test_every_status_from_400_up_is_a_refusal_with_the_servers_reason(status: int) -> None:
    error = failing(status)
    assert error.reason == "nope"
    assert str(error) == f"Mastodon answered {status}: nope"


def test_a_status_below_400_is_an_answer() -> None:
    client, _ = make(answering(399, {"id": "7"}))
    assert client.post("x", None, "k") == "7"


def test_the_token_in_a_reason_is_replaced_by_a_marker() -> None:
    client, _ = make(answering(422, {"error": f"bad {TOKEN} here"}))
    with pytest.raises(MastodonError) as caught:
        client.post("hi", None, "k")
    assert caught.value.reason == "bad [token] here"


def test_the_header_names_go_out_as_the_api_documents_them() -> None:
    client, seen = make(answering(200, {"id": "1"}))
    client.post("x", None, "k")
    names = [name for name, _ in seen[0].headers.raw]
    assert b"Authorization" in names
    assert b"Idempotency-Key" in names


def test_without_a_token_no_authorization_header_is_sent() -> None:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    http = httpx.Client(transport=httpx.MockTransport(record))
    assert MastodonClient(http, BASE, "").max_characters() == 500
    (request,) = seen
    assert "Authorization" not in request.headers


def test_without_a_token_an_error_text_is_kept_as_it_is() -> None:
    http = httpx.Client(transport=httpx.MockTransport(answering(404, {"error": "gone"})))
    client = MastodonClient(http, BASE, "")
    with pytest.raises(MastodonError) as caught:
        client.max_characters()
    assert str(caught.value) == "Mastodon answered 404: gone"
