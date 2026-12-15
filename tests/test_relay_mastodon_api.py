"""Tests for `relay.mastodon_api`: the Mastodon client, against a mock transport."""

import json
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from taaada.pictures import PictureKind
from taaada.relay.mastodon_api import (
    MastodonClient,
    MastodonError,
    MediaLimits,
    PictureRefusedError,
    idempotency_key,
)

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


# pictures: the clock and the file

PIXELS = b"PIXELS-SECRET-\x00\x01\xff-bytes"  # stands for a file; must be in no error


class Clock:
    """A clock that only moves when the client sleeps; step is how far one sleep moves it."""

    def __init__(self, step: float | None = None) -> None:
        self.elapsed = 0.0
        self.sleeps: list[float] = []
        self.step = step

    def now(self) -> datetime:
        return NOW + timedelta(seconds=self.elapsed)

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.elapsed += seconds if self.step is None else self.step


def timed(
    handler: Handler, clock: Clock, http: httpx.Client | None = None
) -> tuple[MastodonClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    http = http or httpx.Client(transport=httpx.MockTransport(record))
    return MastodonClient(http, BASE, TOKEN, now=clock.now, sleep=clock.sleep), seen


def upload_failing(
    status: int, headers: dict[str, str] | None = None, body: object = None
) -> MastodonError:
    client, _ = make(answering(status, {"error": "nope"} if body is None else body, headers))
    with pytest.raises(MastodonError) as caught:
        client.upload_picture(PIXELS, PictureKind.PHOTO)
    return caught.value


def poll_failing(status: int, headers: dict[str, str] | None = None) -> MastodonError:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"id": "22", "type": "gifv"})
        return httpx.Response(status, json={"error": "nope"}, headers=headers)

    client, _ = timed(handler, Clock())
    with pytest.raises(MastodonError) as caught:
        client.upload_picture(PIXELS, PictureKind.GIF)
    return caught.value


# upload_picture: the request


def test_a_photo_is_sent_as_a_multipart_file_with_its_description() -> None:
    client, seen = make(answering(200, {"id": "109", "type": "image"}))
    assert client.upload_picture(PIXELS, PictureKind.PHOTO, "A drum score") == "109"
    (request,) = seen
    assert request.method == "POST"
    assert str(request.url) == f"{BASE}/api/v2/media"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["Content-Type"].startswith("multipart/form-data; boundary=")
    assert 'name="file"; filename="picture.jpg"' in request.content.decode("latin-1")
    assert "Content-Type: image/jpeg" in request.content.decode("latin-1")
    assert PIXELS in request.content
    assert 'name="description"' in request.content.decode("latin-1")
    assert b"A drum score" in request.content
    assert request.extensions["timeout"] == {
        "connect": 30.0,
        "read": 30.0,
        "write": 30.0,
        "pool": 30.0,
    }


def test_a_gif_is_sent_as_an_mp4_file_under_a_neutral_name() -> None:
    client, seen = make(answering(200, {"id": "7"}))
    assert client.upload_picture(PIXELS, PictureKind.GIF, "loop") == "7"
    text = seen[0].content.decode("latin-1")
    assert 'name="file"; filename="picture.mp4"' in text
    assert "Content-Type: video/mp4" in text
    assert PIXELS in seen[0].content


@pytest.mark.parametrize("description", [None, ""])
def test_without_an_alternative_text_there_is_no_description_field(
    description: str | None,
) -> None:
    client, seen = make(answering(200, {"id": "7"}))
    client.upload_picture(PIXELS, PictureKind.PHOTO, description)
    assert b"description" not in seen[0].content


def test_the_description_defaults_to_none_and_keeps_the_text_as_it_is() -> None:
    client, seen = make(answering(200, {"id": "7"}))
    client.upload_picture(PIXELS, PictureKind.PHOTO)
    assert b"description" not in seen[0].content
    text = '  Alt "q"\n\nüñí 🙂 <b>  '
    client.upload_picture(PIXELS, PictureKind.PHOTO, text)
    assert text.encode() in seen[1].content


def test_the_upload_sends_no_json_and_no_idempotency_key() -> None:
    client, seen = make(answering(200, {"id": "7"}))
    client.upload_picture(PIXELS, PictureKind.PHOTO)
    assert "Idempotency-Key" not in seen[0].headers
    assert "application/json" not in seen[0].headers["Content-Type"]


# upload_picture: processing


def test_a_200_is_ready_and_makes_no_second_request() -> None:
    clock = Clock()
    client, seen = timed(answering(200, {"id": "22", "type": "image"}), clock)
    assert client.upload_picture(PIXELS, PictureKind.PHOTO) == "22"
    assert len(seen) == 1
    assert clock.sleeps == []


def processing(statuses: list[int]) -> Handler:
    """202 for the upload, then one status per question about the file."""
    queue = iter(statuses)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"id": "22", "type": "gifv", "url": None})
        status = next(queue)
        body = {"id": "22", "type": "gifv", "url": None if status == 206 else "https://x/y.mp4"}
        return httpx.Response(status, json=body)

    return handler


def test_a_202_is_followed_every_two_seconds_while_it_answers_206_until_200() -> None:
    clock = Clock()
    client, seen = timed(processing([206, 206, 200]), clock)
    assert client.upload_picture(PIXELS, PictureKind.GIF) == "22"
    assert clock.sleeps == [2.0, 2.0, 2.0]
    assert [request.method for request in seen] == ["POST", "GET", "GET", "GET"]
    for request in seen[1:]:
        assert str(request.url) == f"{BASE}/api/v1/media/22"
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert request.content == b""
        assert request.extensions["timeout"]["read"] == 30.0


def test_a_202_that_is_ready_at_the_first_question_asks_once() -> None:
    clock = Clock()
    client, seen = timed(processing([200]), clock)
    assert client.upload_picture(PIXELS, PictureKind.GIF) == "22"
    assert len(seen) == 2
    assert clock.sleeps == [2.0]


def test_processing_that_is_ready_at_two_minutes_is_taken() -> None:
    clock = Clock()
    client, seen = timed(processing([206] * 59 + [200]), clock)
    assert client.upload_picture(PIXELS, PictureKind.GIF) == "22"
    assert clock.elapsed == 120.0
    assert len(seen) == 61


def test_processing_still_going_at_two_minutes_is_given_up_as_not_yet_possible() -> None:
    clock = Clock()
    client, seen = timed(processing([206] * 100), clock)
    with pytest.raises(MastodonError) as caught:
        client.upload_picture(PIXELS, PictureKind.GIF)
    error = caught.value
    assert type(error) is MastodonError
    assert error.retryable is True
    assert error.status is None
    assert error.retry_after is None
    assert error.reason == "processing took longer than 2 minutes"
    assert str(error) == "Mastodon was still processing the picture after 2 minutes"
    assert len(seen) == 61
    assert clock.elapsed == 120.0


@pytest.mark.parametrize("step", [59.9, 60.0])
def test_the_two_minutes_are_measured_by_the_clock_not_by_counting(step: float) -> None:
    clock = Clock(step=step)
    client, seen = timed(processing([206] * 100), clock)
    with pytest.raises(MastodonError):
        client.upload_picture(PIXELS, PictureKind.GIF)
    assert len(seen) == (4 if step < 60 else 3)  # the POST, then a GET after each sleep
    assert clock.elapsed >= 120.0


def test_the_wait_is_measured_from_the_upload_answer() -> None:
    clock = Clock()
    clock.elapsed = 1000.0
    client, seen = timed(processing([206] * 10 + [200]), clock)
    assert client.upload_picture(PIXELS, PictureKind.GIF) == "22"
    assert len(seen) == 12


# upload_picture: the id


@pytest.mark.parametrize("media_id", ["1", "109", "AbC123", "9" * 64])
@pytest.mark.parametrize("status", [200, 202])
def test_a_safe_id_is_taken(media_id: str, status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(status, json={"id": media_id})
        return httpx.Response(200, json={"id": media_id})

    client, seen = timed(handler, Clock())
    assert client.upload_picture(PIXELS, PictureKind.PHOTO) == media_id
    if status == 202:
        assert str(seen[1].url) == f"{BASE}/api/v1/media/{media_id}"


@pytest.mark.parametrize(
    "media_id",
    [
        "",
        "1/2",
        "../1",
        "..",
        "1?x=2",
        "1#f",
        "a b",
        "1\n",
        "\n1",
        "1%2f",
        "a_b",
        "a-b",
        "1.5",
        "é1",
        "https://evil.example/1",
        "9" * 65,
        5,
        None,
        True,
        ["1"],
    ],
)
@pytest.mark.parametrize("status", [200, 202])
def test_an_unsafe_id_is_an_unexpected_answer_and_nothing_more_is_asked(
    media_id: object, status: int
) -> None:
    clock = Clock()
    client, seen = timed(answering(status, {"id": media_id}), clock)
    with pytest.raises(MastodonError) as caught:
        client.upload_picture(PIXELS, PictureKind.PHOTO)
    error = caught.value
    assert type(error) is MastodonError
    assert error.retryable is True
    assert error.status == status
    assert str(error) == f"unexpected answer from Mastodon (HTTP {status})"
    assert len(seen) == 1
    assert clock.sleeps == []


@pytest.mark.parametrize("body", [{}, [], "x", {"identifier": "1"}])
def test_an_answer_without_an_id_is_unexpected_and_retryable(body: object) -> None:
    error = upload_failing(200, body=body)
    assert type(error) is MastodonError
    assert error.retryable is True
    assert error.status == 200


def test_an_answer_that_is_not_json_is_unexpected_and_holds_no_raw_body() -> None:
    client, _ = make(lambda request: httpx.Response(200, content=b"<html>raw body</html>"))
    with pytest.raises(MastodonError) as caught:
        client.upload_picture(PIXELS, PictureKind.PHOTO)
    assert caught.value.retryable is True
    assert "raw body" not in everything_about(caught.value)


@pytest.mark.parametrize("status", [204, 205, 207, 302, 399])
def test_another_status_below_400_on_the_upload_is_unexpected_and_not_followed(
    status: int,
) -> None:
    clock = Clock()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, headers={"Location": "https://evil.example/x"})

    http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    client, _ = timed(handler, clock, http)
    with pytest.raises(MastodonError) as caught:
        client.upload_picture(PIXELS, PictureKind.PHOTO)
    assert caught.value.retryable is True
    assert caught.value.status == status
    assert len(seen) == 1
    assert clock.sleeps == []


@pytest.mark.parametrize("status", [204, 205, 302, 399])
def test_a_poll_that_answers_neither_206_nor_200_is_unexpected_and_not_followed(
    status: int,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "POST":
            return httpx.Response(202, json={"id": "22"})
        return httpx.Response(status, headers={"Location": "https://evil.example/x"})

    http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    client, _ = timed(handler, Clock(), http)
    with pytest.raises(MastodonError) as caught:
        client.upload_picture(PIXELS, PictureKind.GIF)
    assert type(caught.value) is MastodonError
    assert caught.value.retryable is True
    assert caught.value.status == status
    assert len(seen) == 2


def test_no_request_with_the_token_follows_a_redirect() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(302, headers={"Location": "https://evil.example/x"})

    http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    client = MastodonClient(http, BASE, TOKEN)
    with pytest.raises(MastodonError):
        client.post("x", None, "k")
    assert client.media_limits() == MediaLimits()
    assert [str(request.url) for request in seen] == [
        f"{BASE}/api/v1/statuses",
        f"{BASE}/api/v2/instance",
    ]


# upload_picture: refused for good, or not yet possible


@pytest.mark.parametrize("status", [400, 401, 403, 404, 410, 413, 422, 499])
def test_a_4xx_other_than_429_on_the_upload_is_a_refusal_of_the_picture(status: int) -> None:
    error = upload_failing(status)
    assert isinstance(error, PictureRefusedError)
    assert isinstance(error, MastodonError)
    assert error.status == status
    assert error.retryable is False
    assert error.retry_after is None
    assert error.reason == "nope"
    assert str(error) == f"Mastodon answered {status}: nope"


@pytest.mark.parametrize("status", [429, 500, 502, 503, 599])
def test_429_and_5xx_on_the_upload_are_not_yet_possible(status: int) -> None:
    error = upload_failing(status)
    assert type(error) is MastodonError
    assert error.status == status
    assert error.retryable is True


def test_a_wait_the_server_asks_for_on_the_upload_is_kept() -> None:
    assert upload_failing(429, {"Retry-After": "30"}).retry_after == 30.0
    assert upload_failing(503, {"Retry-After": "12"}).retry_after == 12.0
    assert upload_failing(422, {"Retry-After": "12"}).retry_after is None


@pytest.mark.parametrize("status", [400, 401, 403, 404, 410, 413, 422, 499])
def test_a_4xx_other_than_429_while_processing_is_a_refusal_of_the_picture(status: int) -> None:
    error = poll_failing(status)
    assert isinstance(error, PictureRefusedError)
    assert error.status == status
    assert error.retryable is False
    assert str(error) == f"Mastodon answered {status}: nope"


@pytest.mark.parametrize("status", [429, 500, 503])
def test_429_and_5xx_while_processing_are_not_yet_possible(status: int) -> None:
    error = poll_failing(status, {"Retry-After": "9"})
    assert type(error) is MastodonError
    assert error.retryable is True
    assert error.retry_after == 9.0


@pytest.mark.parametrize(
    "raised",
    [httpx.ConnectError("boom"), httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("bad")],
)
def test_a_network_error_on_the_upload_is_not_yet_possible(raised: Exception) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise raised

    client, _ = make(handler)
    with pytest.raises(MastodonError) as caught:
        client.upload_picture(PIXELS, PictureKind.PHOTO)
    error = caught.value
    assert type(error) is MastodonError
    assert error.status is None
    assert error.retryable is True
    assert error.reason == type(raised).__name__
    assert error.__cause__ is None
    assert error.__context__ is None


def test_a_network_error_while_processing_is_not_yet_possible() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"id": "22"})
        raise httpx.ReadTimeout("slow")

    client, _ = timed(handler, Clock())
    with pytest.raises(MastodonError) as caught:
        client.upload_picture(PIXELS, PictureKind.GIF)
    assert type(caught.value) is MastodonError
    assert caught.value.retryable is True
    assert caught.value.status is None


def test_there_is_one_attempt_per_call() -> None:
    clock = Clock()
    client, seen = timed(answering(503, {"error": "busy"}), clock)
    with pytest.raises(MastodonError):
        client.upload_picture(PIXELS, PictureKind.PHOTO)
    assert len(seen) == 1
    assert clock.sleeps == []


# upload_picture: the token and the file stay out of errors


def leaking_handlers() -> list[Handler]:
    def echo(request: httpx.Request) -> httpx.Response:
        raise RuntimeError(f"Bearer {TOKEN} body {request.content!r}")

    def poll_echo(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"id": "22"})
        raise RuntimeError(f"Bearer {request.headers['Authorization']}")

    return [
        echo,
        poll_echo,
        answering(422, {"error": f"bad {TOKEN}", "raw": "RAW-SECRET"}),
        answering(200, {"id": "../x", "echo": TOKEN, "raw": "RAW-SECRET"}),
        lambda request: httpx.Response(200, content=PIXELS + TOKEN.encode()),
        lambda request: httpx.Response(502, content=PIXELS + TOKEN.encode()),
    ]


@pytest.mark.parametrize("index", range(6))
def test_the_token_and_the_file_are_in_no_part_of_an_upload_error(index: int) -> None:
    client, _ = timed(leaking_handlers()[index], Clock())
    with pytest.raises(MastodonError) as caught:
        client.upload_picture(PIXELS, PictureKind.GIF)
    shown = everything_about(caught.value)
    assert TOKEN not in shown
    assert "PIXELS-SECRET" not in shown
    assert "RAW-SECRET" not in shown
    assert repr(PIXELS) not in shown
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_a_processing_error_shows_neither_the_token_nor_the_id_of_an_attacker() -> None:
    error = poll_failing(500)
    assert TOKEN not in everything_about(error)


def test_the_client_with_pictures_still_shows_nothing_in_repr() -> None:
    client, _ = make(answering(200, {"id": "1"}))
    assert repr(client) == "MastodonClient(...)"


def test_the_sleep_is_the_real_one_by_default() -> None:
    client, _ = make(answering(200, {"id": "1"}))
    assert vars(client)["_sleep"] is time.sleep


# post with a picture


def test_post_with_a_picture_sends_media_ids_besides_the_text() -> None:
    client, seen = make(answering(200, {"id": "300"}))
    assert client.post("hello", None, "key-1", media_id="22") == "300"
    assert json.loads(seen[0].content) == {
        "status": "hello",
        "visibility": "public",
        "media_ids": ["22"],
    }
    assert seen[0].headers["Idempotency-Key"] == "key-1"
    assert str(seen[0].url) == f"{BASE}/api/v1/statuses"
    assert seen[0].headers["Content-Type"] == "application/json"


def test_post_with_a_picture_and_no_text_leaves_the_status_out() -> None:
    client, seen = make(answering(200, {"id": "300"}))
    client.post("", None, "key-1", media_id="22")
    assert json.loads(seen[0].content) == {"visibility": "public", "media_ids": ["22"]}
    assert b"status" not in seen[0].content.replace(b"visibility", b"")


def test_post_with_a_picture_keeps_the_reply_target() -> None:
    client, seen = make(answering(200, {"id": "300"}))
    client.post("two", "299", "key-2", media_id="22")
    assert json.loads(seen[0].content) == {
        "status": "two",
        "visibility": "public",
        "in_reply_to_id": "299",
        "media_ids": ["22"],
    }


def test_post_without_text_and_without_a_picture_is_sent_as_before() -> None:
    client, seen = make(answering(200, {"id": "300"}))
    client.post("", None, "key-1")
    assert json.loads(seen[0].content) == {"status": "", "visibility": "public"}


def test_post_without_a_picture_has_no_media_ids() -> None:
    client, seen = make(answering(200, {"id": "300"}))
    client.post("hello", None, "key-1", media_id=None)
    assert "media_ids" not in json.loads(seen[0].content)


def test_a_repeat_with_a_new_upload_id_keeps_the_key_and_so_posts_once() -> None:
    key = idempotency_key(-1001, 77, 0)
    client, seen = make(answering(200, {"id": "300"}))
    client.post("hello", None, key, media_id="22")
    client.post("hello", None, key, media_id="23")
    assert [request.headers["Idempotency-Key"] for request in seen] == [key, key]
    assert key == "taaada--1001-77-0"
    assert idempotency_key(-1001, 77, 0) == key


def test_post_with_a_picture_reads_the_answer_and_errors_as_before() -> None:
    client, _ = make(answering(422, {"error": "Validation failed"}))
    with pytest.raises(MastodonError) as caught:
        client.post("", None, "k", media_id="22")
    assert type(caught.value) is MastodonError
    assert caught.value.retryable is False
    assert str(caught.value) == "Mastodon answered 422: Validation failed"
    client, _ = make(answering(200, {}))
    with pytest.raises(MastodonError) as unexpected:
        client.post("", None, "k", media_id="22")
    assert "unexpected answer" in str(unexpected.value)


# media_limits


def instance(attachments: object) -> dict[str, object]:
    return {"configuration": {"media_attachments": attachments}}


def test_media_limits_read_the_instance_configuration() -> None:
    body = instance({"image_size_limit": 16777216, "video_size_limit": 103809024})
    client, seen = make(answering(200, body))
    assert client.media_limits() == MediaLimits(image=16777216, video=103809024)
    (request,) = seen
    assert request.method == "GET"
    assert str(request.url) == f"{BASE}/api/v2/instance"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.extensions["timeout"]["read"] == 30.0


def test_the_limits_of_a_real_looking_answer_are_found_next_to_other_fields() -> None:
    body = {
        "domain": "social.example",
        "configuration": {
            "statuses": {"max_characters": 500, "max_media_attachments": 4},
            "media_attachments": {
                "supported_mime_types": ["image/jpeg", "video/mp4"],
                "description_limit": 1500,
                "image_size_limit": 16777216,
                "image_matrix_limit": 33177600,
                "video_size_limit": 103809024,
                "video_matrix_limit": 8294400,
            },
        },
    }
    client, _ = make(answering(200, body))
    assert client.media_limits() == MediaLimits(16777216, 103809024)
    assert client.max_characters() == 500


@pytest.mark.parametrize("value", [None, "100", 0, -1, 1.5, True, False, [1], {"a": 1}], ids=repr)
def test_a_limit_that_is_not_a_positive_whole_number_is_none(value: object) -> None:
    client, _ = make(answering(200, instance({"image_size_limit": value, "video_size_limit": 9})))
    assert client.media_limits() == MediaLimits(image=None, video=9)
    client, _ = make(answering(200, instance({"image_size_limit": 9, "video_size_limit": value})))
    assert client.media_limits() == MediaLimits(image=9, video=None)


def test_a_limit_of_one_is_kept() -> None:
    client, _ = make(answering(200, instance({"image_size_limit": 1, "video_size_limit": 1})))
    assert client.media_limits() == MediaLimits(1, 1)


@pytest.mark.parametrize(
    "body",
    [
        {},
        [],
        "x",
        {"configuration": None},
        {"configuration": {}},
        {"configuration": []},
        {"configuration": {"media_attachments": None}},
        {"configuration": {"media_attachments": []}},
        {"configuration": {"media_attachments": {}}},
        {"image_size_limit": 5, "video_size_limit": 5},
        {"configuration": {"image_size_limit": 5, "video_size_limit": 5}},
    ],
)
def test_limits_missing_from_the_answer_are_none_and_nothing_is_raised(body: object) -> None:
    client, _ = make(answering(200, body))
    assert client.media_limits() == MediaLimits(image=None, video=None)
    assert client.max_characters() == 500


def test_limits_of_an_answer_that_is_not_json_are_none() -> None:
    client, _ = make(lambda request: httpx.Response(200, content=b"nope"))
    assert client.media_limits() == MediaLimits(None, None)


def test_the_limits_default_to_none_for_both() -> None:
    assert MediaLimits() == MediaLimits(image=None, video=None)


@pytest.mark.parametrize("status", [404, 500, 429])
def test_media_limits_raise_on_an_error_status(status: int) -> None:
    client, _ = make(answering(status, {"error": "x"}))
    with pytest.raises(MastodonError) as caught:
        client.media_limits()
    assert type(caught.value) is MastodonError
    assert caught.value.status == status
    assert caught.value.retryable is (status != 404)


def test_media_limits_raise_on_a_network_error_without_the_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(TOKEN)

    client, _ = make(handler)
    with pytest.raises(MastodonError) as caught:
        client.media_limits()
    assert caught.value.retryable is True
    assert TOKEN not in everything_about(caught.value)


def test_without_a_token_the_limits_are_asked_without_authorization() -> None:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=instance({"image_size_limit": 3}))

    client = MastodonClient(httpx.Client(transport=httpx.MockTransport(record)), BASE, "")
    assert client.media_limits() == MediaLimits(image=3, video=None)
    assert "Authorization" not in seen[0].headers
