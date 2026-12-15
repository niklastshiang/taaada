"""Tests for the GIF path of `relay.bluesky_api`: the video service, its jobs, the embed."""

import itertools
import json
import traceback
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from taaada.relay.bluesky import BlueskyPart
from taaada.relay.bluesky_api import (
    VIDEO_LIMIT,
    Blob,
    BlueskyClient,
    BlueskyError,
    PictureRefusedError,
    video_embed,
)

PASSWORD = "TEST-app-password-not-real"  # obviously fake; no test reaches the network
ACCESS = "TEST-access-jwt-1"
REFRESH = "TEST-refresh-jwt-1"
ACCESS2 = "TEST-access-jwt-2"
REFRESH2 = "TEST-refresh-jwt-2"
SERVICE = "TEST-service-token.abc_DEF-1"
SECRETS = (PASSWORD, ACCESS, REFRESH, ACCESS2, REFRESH2)
HANDLE = "someone.example"
DID = "did:plc:abc123"
PDS = "https://pds.bsky.network"
NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)
CID = "bafkreibme22gw2h7y2h7tg2fhqotaqjucnbc24deqo72b6mkl2egezxhvy"
JOB = "3lbxyz-JOB_id.1:a"
VIDEO = b"MP4-BYTES-\x00\x01\xff-not-for-logs"
AUTH = "com.atproto.server.getServiceAuth"
UPLOAD_VIDEO = "app.bsky.video.uploadVideo"
JOB_STATUS = "app.bsky.video.getJobStatus"
HOST = "video.bsky.app"
CREATE = "com.atproto.server.createSession"
REFRESH_SESSION = "com.atproto.server.refreshSession"
TIMEOUTS = dict.fromkeys(("connect", "read", "write", "pool"), 30.0)
Handler = Callable[[httpx.Request], httpx.Response]
Item = dict[str, object] | Handler

COMPLETED = "JOB_STATE_COMPLETED"
FAILED = "JOB_STATE_FAILED"
PROGRESS = "JOB_STATE_CREATED"


def did_doc(endpoint: str = PDS) -> dict[str, object]:
    return {"service": [{"id": "#atproto_pds", "serviceEndpoint": endpoint}]}


def session(access: str = ACCESS, refresh: str = REFRESH) -> dict[str, object]:
    return {
        "did": DID,
        "handle": HANDLE,
        "accessJwt": access,
        "refreshJwt": refresh,
        "didDoc": did_doc(),
    }


def video_blob(**changes: object) -> dict[str, object]:
    blob: dict[str, object] = {
        "$type": "blob",
        "ref": {"$link": CID},
        "mimeType": "video/mp4",
        "size": 68941,
    }
    blob.update(changes)
    return blob


BLOB = Blob(CID, "video/mp4", 68941)


def job(state: object = PROGRESS, wrapped: bool = True, /, **extra: object) -> dict[str, object]:
    body: dict[str, object] = {"jobId": JOB, "did": DID, "state": state, **extra}
    return {"jobStatus": body} if wrapped else body


def done(wrapped: bool = True) -> dict[str, object]:
    return job(COMPLETED, wrapped, blob=video_blob(), progress=100)


class Clock:
    """A clock that only moves when the client sleeps; step is how far one sleep moves it.
    `log` holds the names of the requests and the sleeps in the order they happened."""

    def __init__(self, step: float | None = None) -> None:
        self.elapsed = 0.0
        self.sleeps: list[float] = []
        self.log: list[str] = []
        self.step = step

    def now(self) -> datetime:
        return NOW + timedelta(seconds=self.elapsed)

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.log.append("sleep")
        self.elapsed += seconds if self.step is None else self.step


def respond(item: Item, request: httpx.Request) -> httpx.Response:
    if isinstance(item, dict):
        return httpx.Response(200, json=item)
    return item(request)


def auth_ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"token": SERVICE})


def status(code: int, body: object = None, headers: dict[str, str] | None = None) -> Handler:
    payload = {"error": "Nope"} if body is None else body
    return lambda request: httpx.Response(code, json=payload, headers=headers)


def text_answer(code: int, text: str) -> Handler:
    return lambda request: httpx.Response(code, text=text)


def json_answer(body: object) -> Handler:
    return lambda request: httpx.Response(200, json=body)


def raising(error: Exception) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    return handler


def world(
    upload: Item | None = None,
    statuses: Iterable[Item] = (),
    auth: Item = auth_ok,
    clock: Clock | None = None,
    endpoint: str = PDS,
    extra: Handler | None = None,
) -> tuple[BlueskyClient, list[httpx.Request], Clock]:
    """A client against a PDS and a video service made of the given answers. `statuses` are the
    answers of getJobStatus in turn; `extra` answers refreshSession."""
    clock = clock or Clock()
    seen: list[httpx.Request] = []
    polls: Iterator[Item] = iter(statuses)
    first = job() if upload is None else upload

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        name = request.url.path.rsplit("/", 1)[-1]
        clock.log.append(name)
        if name == CREATE:
            body = session()
            body["didDoc"] = did_doc(endpoint)
            return httpx.Response(200, json=body)
        if extra is not None and name == REFRESH_SESSION:
            return extra(request)
        if name == AUTH:
            return respond(auth, request)
        if name == UPLOAD_VIDEO:
            return respond(first, request)
        if name == JOB_STATUS:
            answer = next(polls, None)
            assert answer is not None, "an unexpected poll"
            return respond(answer, request)
        raise AssertionError(f"unexpected request {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    return BlueskyClient(http, HANDLE, PASSWORD, now=clock.now, sleep=clock.sleep), seen, clock


def named(seen: list[httpx.Request], name: str) -> list[httpx.Request]:
    return [r for r in seen if r.url.path.rsplit("/", 1)[-1] == name]


def failure(client: BlueskyClient) -> BlueskyError:
    with pytest.raises(BlueskyError) as caught:
        client.upload_video(VIDEO)
    return caught.value


def everything_about(error: BaseException) -> str:
    return " ".join([str(error), repr(error), repr(error.args), repr(vars(error))])


# constants


def test_the_video_limit_is_three_hundred_million_bytes() -> None:
    assert VIDEO_LIMIT == 300_000_000


# the service token


def test_the_service_token_is_asked_of_the_pds_with_the_session() -> None:
    client, seen, _ = world(upload=done())
    client.upload_video(VIDEO)
    (request,) = named(seen, AUTH)
    assert request.method == "GET"
    assert (request.url.scheme, request.url.host) == ("https", "pds.bsky.network")
    assert request.url.path == f"/xrpc/{AUTH}"
    assert dict(request.url.params) == {
        "aud": "did:web:pds.bsky.network",
        "lxm": "com.atproto.repo.uploadBlob",
        "exp": str(int(NOW.timestamp()) + 1800),
    }
    assert request.headers["Authorization"] == f"Bearer {ACCESS}"
    assert request.content == b""
    assert request.extensions["timeout"] == TIMEOUTS
    assert [r.url.path.rsplit("/", 1)[-1] for r in seen] == [CREATE, AUTH, UPLOAD_VIDEO]


def test_the_expiry_is_a_whole_number_of_seconds_half_an_hour_ahead() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("createSession"):
            return httpx.Response(200, json=session())
        if request.url.path.endswith(AUTH):
            return httpx.Response(200, json={"token": SERVICE})
        return httpx.Response(200, json=done())

    late = NOW.replace(microsecond=999_999)
    http = httpx.Client(transport=httpx.MockTransport(handler))
    BlueskyClient(http, HANDLE, PASSWORD, now=lambda: late).upload_video(VIDEO)
    assert named(seen, AUTH)[0].url.params["exp"] == str(int(NOW.timestamp()) + 1800)


@pytest.mark.parametrize(
    ("endpoint", "audience"),
    [
        ("https://pds.example", "did:web:pds.example"),
        ("https://pds.example/", "did:web:pds.example"),
        ("https://PDS.Example", "did:web:pds.example"),
        ("https://pds.example:8443", "did:web:pds.example%3A8443"),
        ("https://pds.example/some/path", "did:web:pds.example"),
        ("https://pds.example:8443/some/path/", "did:web:pds.example%3A8443"),
        ("https://user:secret@pds.example", "did:web:pds.example"),
        ("https://morel.us-east.host.bsky.network", "did:web:morel.us-east.host.bsky.network"),
    ],
)
def test_the_audience_is_built_from_the_host_of_the_pds_address(
    endpoint: str, audience: str
) -> None:
    client, seen, _ = world(upload=done(), endpoint=endpoint)
    client.upload_video(VIDEO)
    assert named(seen, AUTH)[0].url.params["aud"] == audience


def test_a_pds_address_with_a_path_keeps_the_path_in_the_request() -> None:
    client, seen, _ = world(upload=done(), endpoint="https://pds.example/some/path")
    client.upload_video(VIDEO)
    assert named(seen, AUTH)[0].url.path == f"/some/path/xrpc/{AUTH}"


def test_an_account_without_a_pds_in_its_document_uses_the_login_host() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("createSession"):
            body = session()
            del body["didDoc"]
            return httpx.Response(200, json=body)
        if request.url.path.endswith(AUTH):
            return httpx.Response(200, json={"token": SERVICE})
        return httpx.Response(200, json=done())

    http = httpx.Client(transport=httpx.MockTransport(handler))
    BlueskyClient(http, HANDLE, PASSWORD, now=lambda: NOW).upload_video(VIDEO)
    assert named(seen, AUTH)[0].url.params["aud"] == "did:web:bsky.social"


@pytest.mark.parametrize(
    "endpoint",
    ["https://exa%41mple", "https://[::1]", "https://pds.example:99999", "https://pds exam.ple"],
)
def test_a_pds_address_without_a_usable_host_refuses_the_picture_and_asks_nothing(
    endpoint: str,
) -> None:
    client, seen, _ = world(upload=done(), endpoint=endpoint)
    error = failure(client)
    assert type(error) is PictureRefusedError
    assert error.retryable is False
    assert str(error) == "the address of the account's server has no usable host"
    assert (error.status, error.reason, error.retry_after) == (None, "no usable host", None)
    assert named(seen, AUTH) == []
    assert named(seen, UPLOAD_VIDEO) == []
    assert all(secret not in everything_about(error) for secret in SECRETS)


# the upload


def test_the_upload_goes_to_the_video_service_with_the_service_token_only() -> None:
    client, seen, _ = world(upload=done())
    assert client.upload_video(VIDEO) == BLOB
    (request,) = named(seen, UPLOAD_VIDEO)
    assert request.method == "POST"
    assert (request.url.scheme, request.url.host, request.url.port) == ("https", HOST, None)
    assert request.url.path == f"/xrpc/{UPLOAD_VIDEO}"
    assert dict(request.url.params) == {"did": DID, "name": "video.mp4"}
    assert request.content == VIDEO
    assert request.headers["Authorization"] == f"Bearer {SERVICE}"
    assert request.headers["Content-Type"] == "video/mp4"
    assert request.extensions["timeout"] == TIMEOUTS


@pytest.mark.parametrize("wrapped", [True, False])
def test_a_job_already_completed_needs_no_poll(wrapped: bool) -> None:
    client, seen, clock = world(upload=done(wrapped))
    assert client.upload_video(VIDEO) == BLOB
    assert named(seen, JOB_STATUS) == []
    assert clock.sleeps == []


@pytest.mark.parametrize("wrapped", [True, False])
def test_a_job_in_process_is_followed_every_two_seconds_until_it_is_completed(
    wrapped: bool,
) -> None:
    unknown = job("JOB_STATE_SOMETHING_NEW", wrapped)
    client, seen, clock = world(
        upload=job(PROGRESS, wrapped),
        statuses=[job("JOB_STATE_ENCODING", wrapped, progress=40), unknown, done(wrapped)],
    )
    assert client.upload_video(VIDEO) == BLOB
    assert clock.sleeps == [2.0, 2.0, 2.0]
    assert len(named(seen, JOB_STATUS)) == 3
    assert len(named(seen, UPLOAD_VIDEO)) == 1


def test_every_question_comes_after_a_wait() -> None:
    client, _, clock = world(upload=job(), statuses=[job(), done()])
    client.upload_video(VIDEO)
    assert clock.log[-5:] == [UPLOAD_VIDEO, "sleep", JOB_STATUS, "sleep", JOB_STATUS]


def test_a_poll_names_the_job_and_carries_no_authorization_at_all() -> None:
    client, seen, _ = world(upload=job(), statuses=[done()])
    client.upload_video(VIDEO)
    (request,) = named(seen, JOB_STATUS)
    assert request.method == "GET"
    assert (request.url.scheme, request.url.host) == ("https", HOST)
    assert request.url.path == f"/xrpc/{JOB_STATUS}"
    assert dict(request.url.params) == {"jobId": JOB}
    assert "Authorization" not in request.headers
    assert request.content == b""
    assert request.extensions["timeout"] == TIMEOUTS


# time


def test_a_job_that_is_done_at_the_last_question_still_counts() -> None:
    client, seen, clock = world(upload=job(), statuses=[*[job()] * 149, done()])
    assert client.upload_video(VIDEO) == BLOB
    assert len(named(seen, JOB_STATUS)) == 150
    assert clock.sleeps == [2.0] * 150


def test_a_job_not_finished_after_five_minutes_is_not_yet_possible() -> None:
    client, seen, clock = world(upload=job(), statuses=itertools.repeat(job()))
    error = failure(client)
    assert type(error) is BlueskyError
    assert error.retryable is True
    assert error.status is None
    assert error.retry_after is None
    assert error.reason == "processing took longer than 5 minutes"
    assert str(error) == "Bluesky was still processing the video after 5 minutes"
    assert len(named(seen, JOB_STATUS)) == 150
    assert clock.sleeps == [2.0] * 150


@pytest.mark.parametrize(("step", "questions"), [(400.0, 1), (299.0, 2), (150.0, 2), (149.0, 3)])
def test_the_five_minutes_are_measured_by_the_clock_of_the_client(
    step: float, questions: int
) -> None:
    client, seen, clock = world(
        upload=job(), statuses=itertools.repeat(job()), clock=Clock(step=step)
    )
    assert type(failure(client)) is BlueskyError
    assert len(named(seen, JOB_STATUS)) == questions
    assert clock.sleeps == [2.0] * questions


# a job that failed


def test_a_failed_job_refuses_the_picture_and_says_why() -> None:
    client, seen, _ = world(
        upload=job(),
        statuses=[job(FAILED, error="Video too long", failureCode="TOO_LONG", progress=0)],
    )
    error = failure(client)
    assert type(error) is PictureRefusedError
    assert error.retryable is False
    assert error.status is None
    assert error.retry_after is None
    assert error.reason == "TOO_LONG: Video too long"
    assert str(error) == "Bluesky could not process the video: TOO_LONG: Video too long"
    assert len(named(seen, JOB_STATUS)) == 1


def test_a_job_that_failed_at_once_needs_no_poll() -> None:
    client, seen, clock = world(upload=job(FAILED, False, error="x"))
    assert type(failure(client)) is PictureRefusedError
    assert named(seen, JOB_STATUS) == []
    assert clock.sleeps == []


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ({"error": "Only this"}, "Only this"),
        ({"failureCode": "ONLY_CODE"}, "ONLY_CODE"),
        ({}, "JOB_STATE_FAILED"),
        ({"error": 5, "failureCode": ["x"], "message": "ignored"}, "JOB_STATE_FAILED"),
        ({"error": "", "failureCode": ""}, "JOB_STATE_FAILED"),
        ({"error": "  a \n b\t c  ", "failureCode": "X"}, "X: a b c"),
    ],
)
def test_the_reason_of_a_failed_job_is_what_the_service_named(
    extra: dict[str, object], reason: str
) -> None:
    client, _, _ = world(upload=job(FAILED, **extra))
    error = failure(client)
    assert type(error) is PictureRefusedError
    assert error.reason == reason


def test_the_reason_of_a_failed_job_is_cleaned_and_cut() -> None:
    echo = f"{SERVICE} {ACCESS} {PASSWORD} {REFRESH}"
    client, _, _ = world(upload=job(FAILED, error=echo + " " + "x" * 500, failureCode=SERVICE))
    error = failure(client)
    assert error.reason is not None
    assert len(error.reason) == 200
    for secret in (SERVICE, ACCESS, PASSWORD, REFRESH):
        assert secret not in everything_about(error)
    assert error.reason.startswith("[secret]: [secret] [secret] [secret] [secret] xxx")


# errors of the video service


@pytest.mark.parametrize("code", [400, 401, 403, 404, 413, 415, 422, 499])
@pytest.mark.parametrize("step", ["upload", "poll"])
def test_a_4xx_of_the_video_service_refuses_the_picture_for_good(code: int, step: str) -> None:
    refusal = status(code, headers={"Retry-After": "7"})
    if step == "upload":
        client, seen, _ = world(upload=refusal)
    else:
        client, seen, _ = world(upload=job(), statuses=[refusal])
    error = failure(client)
    assert type(error) is PictureRefusedError
    assert (error.status, error.reason, error.retryable) == (code, "Nope", False)
    assert error.retry_after is None
    assert str(error) == f"Bluesky answered {code}: Nope"
    assert len(named(seen, UPLOAD_VIDEO)) == 1
    assert len(named(seen, AUTH)) == 1
    assert named(seen, REFRESH_SESSION) == []


@pytest.mark.parametrize("name", ["ExpiredToken", "InvalidToken", "AuthMissing"])
def test_a_401_of_the_video_service_is_about_the_service_token_not_the_session(
    name: str,
) -> None:
    """A fresh service token is made for every call; a 401 means the service rejects what it
    was given, and repeating changes nothing, so it is a refusal and no renewal of the session."""
    client, seen, _ = world(upload=status(401, {"error": name}))
    error = failure(client)
    assert type(error) is PictureRefusedError
    assert error.reason == name
    assert named(seen, REFRESH_SESSION) == []
    assert len(named(seen, AUTH)) == 1


@pytest.mark.parametrize("code", [500, 502, 503, 599])
@pytest.mark.parametrize("step", ["upload", "poll"])
def test_a_5xx_of_the_video_service_is_not_yet_possible(code: int, step: str) -> None:
    answer = status(code)
    if step == "upload":
        client, seen, _ = world(upload=answer)
    else:
        client, seen, _ = world(upload=job(), statuses=[answer])
    error = failure(client)
    assert type(error) is BlueskyError
    assert (error.status, error.retryable) == (code, True)
    assert len(named(seen, UPLOAD_VIDEO)) == 1


@pytest.mark.parametrize("step", ["upload", "poll"])
def test_a_429_of_the_video_service_is_not_yet_possible_with_its_wait(step: str) -> None:
    answer = status(429, {"error": "Slow"}, {"Retry-After": "12"})
    if step == "upload":
        client, _, _ = world(upload=answer)
    else:
        client, _, _ = world(upload=job(), statuses=[answer])
    error = failure(client)
    assert type(error) is BlueskyError
    assert (error.status, error.retryable, error.retry_after) == (429, True, 12.0)


@pytest.mark.parametrize(
    "raised", [httpx.ConnectError("boom"), httpx.ReadTimeout("slow"), RuntimeError("odd")]
)
@pytest.mark.parametrize("step", ["upload", "poll"])
def test_a_network_failure_with_the_video_service_is_not_yet_possible_and_not_chained(
    raised: Exception, step: str
) -> None:
    if step == "upload":
        client, _, _ = world(upload=raising(raised))
    else:
        client, _, _ = world(upload=job(), statuses=[raising(raised)])
    error = failure(client)
    assert type(error) is BlueskyError
    assert (error.status, error.retryable, error.reason) == (None, True, type(raised).__name__)
    assert error.__cause__ is None
    assert error.__suppress_context__ or error.__context__ is None


def test_one_failed_poll_ends_the_call() -> None:
    client, seen, clock = world(upload=job(), statuses=[job(), status(503), done()])
    error = failure(client)
    assert (error.status, error.retryable) == (503, True)
    assert len(named(seen, JOB_STATUS)) == 2
    assert clock.sleeps == [2.0, 2.0]


# a video the service has seen before (reported by others, not tried)


@pytest.mark.parametrize("nested", [False, True])
def test_a_4xx_that_names_a_job_is_followed_like_a_new_job(nested: bool) -> None:
    body: dict[str, object] = {"error": "already_exists", "message": "seen", "jobId": JOB}
    if nested:
        body = {"error": "already_exists", "jobStatus": {"jobId": JOB, "state": COMPLETED}}
    client, seen, clock = world(upload=status(409, body), statuses=[done()])
    assert client.upload_video(VIDEO) == BLOB
    assert named(seen, JOB_STATUS)[0].url.params["jobId"] == JOB
    assert len(named(seen, UPLOAD_VIDEO)) == 1
    assert clock.sleeps == [2.0]


def test_a_job_of_a_4xx_is_followed_to_its_end_as_well() -> None:
    client, _, _ = world(
        upload=status(409, {"error": "already_exists", "jobId": JOB}),
        statuses=[job(FAILED, error="bad")],
    )
    assert type(failure(client)) is PictureRefusedError


@pytest.mark.parametrize(
    "body",
    [
        {"error": "already_exists"},
        {"error": "already_exists", "jobId": "a b"},
        {"error": "already_exists", "jobId": ""},
        {"error": "already_exists", "jobId": 7},
        {"error": "already_exists", "jobStatus": {"state": COMPLETED}},
        {"error": "already_exists", "jobStatus": "x"},
        ["not", "an", "object"],
    ],
)
def test_a_4xx_without_a_usable_job_is_a_refusal(body: object) -> None:
    client, seen, _ = world(upload=status(409, body))
    error = failure(client)
    assert type(error) is PictureRefusedError
    assert error.status == 409
    assert named(seen, JOB_STATUS) == []


def test_a_4xx_that_is_not_json_is_a_refusal() -> None:
    client, _, _ = world(upload=text_answer(409, "oops"))
    error = failure(client)
    assert type(error) is PictureRefusedError
    assert error.reason is None


@pytest.mark.parametrize("code", [429, 500, 503])
def test_a_retryable_answer_that_names_a_job_is_not_followed(code: int) -> None:
    client, seen, _ = world(upload=status(code, {"error": "Busy", "jobId": JOB}))
    error = failure(client)
    assert type(error) is BlueskyError
    assert error.retryable is True
    assert named(seen, JOB_STATUS) == []


# answers that cannot be used


def unusable(error: BlueskyError, code: int = 200) -> None:
    assert type(error) is BlueskyError
    assert error.retryable is True
    assert error.status == code
    assert str(error) == f"unexpected answer from Bluesky (HTTP {code})"


@pytest.mark.parametrize(
    "answer",
    [
        text_answer(200, "not json " + SERVICE),
        json_answer(["a"]),
        json_answer({}),
        json_answer({"jobStatus": "x"}),
        json_answer(job(jobId=None)),
        json_answer(job(jobId="")),
        json_answer(job(jobId="a b")),
        json_answer(job(jobId="a/b")),
        json_answer(job(jobId="a&b=c")),
        json_answer(job(jobId="a\nb")),
        json_answer(job(jobId="é")),
        json_answer(job(jobId="a" * 129)),
        json_answer(job(jobId=12)),
        json_answer(job(None)),
        json_answer(job(3)),
        json_answer(job(COMPLETED)),
        json_answer(job(COMPLETED, blob=video_blob(size=0))),
        json_answer(job(COMPLETED, blob="x")),
    ],
)
def test_an_upload_answer_that_cannot_be_used_is_not_yet_possible(answer: Handler) -> None:
    client, seen, _ = world(upload=answer)
    unusable(failure(client))
    assert named(seen, JOB_STATUS) == []


def test_a_job_id_of_the_greatest_length_is_taken() -> None:
    client, seen, _ = world(upload=job(jobId="a" * 128), statuses=[done()])
    assert client.upload_video(VIDEO) == BLOB
    assert named(seen, JOB_STATUS)[0].url.params["jobId"] == "a" * 128


@pytest.mark.parametrize(
    "answer",
    [
        text_answer(200, "not json"),
        json_answer(["a"]),
        json_answer({}),
        json_answer({"jobStatus": []}),
        json_answer(job(None)),
        json_answer(job(COMPLETED)),
        json_answer(job(COMPLETED, blob=None)),
    ],
)
def test_a_poll_answer_that_cannot_be_used_is_not_yet_possible(answer: Handler) -> None:
    client, seen, _ = world(upload=job(), statuses=[answer])
    unusable(failure(client))
    assert len(named(seen, JOB_STATUS)) == 1


@pytest.mark.parametrize(
    "blob",
    [
        video_blob(mimeType="image/jpeg"),
        video_blob(mimeType="video/webm"),
        video_blob(mimeType="video/mp4; codecs=x"),
        video_blob(mimeType="Video/MP4"),
        video_blob(mimeType=None),
        video_blob(**{"$type": "other"}),
        video_blob(ref={"$link": "not-a-cid"}),
        video_blob(ref="x"),
        video_blob(size=0),
        video_blob(size=True),
        video_blob(size="5"),
    ],
)
@pytest.mark.parametrize("step", ["upload", "poll"])
def test_a_blob_that_is_not_a_video_blob_is_an_unexpected_answer(
    blob: dict[str, object], step: str
) -> None:
    finished = job(COMPLETED, blob=blob)
    if step == "upload":
        client, _, _ = world(upload=finished)
    else:
        client, _, _ = world(upload=job(), statuses=[finished])
    unusable(failure(client))


@pytest.mark.parametrize("size", [1, 300_000_000, 2**40])
def test_the_size_of_a_video_blob_is_not_limited_here(size: int) -> None:
    client, _, _ = world(upload=job(COMPLETED, blob=video_blob(size=size)))
    assert client.upload_video(VIDEO) == Blob(CID, "video/mp4", size)


def test_the_blob_holds_four_values_only() -> None:
    blob = video_blob(extra="x", ref={"$link": CID, "more": "y"})
    client, _, _ = world(upload=job(COMPLETED, blob=blob))
    assert client.upload_video(VIDEO).record() == {
        "$type": "blob",
        "ref": {"$link": CID},
        "mimeType": "video/mp4",
        "size": 68941,
    }


# the answer to getServiceAuth


@pytest.mark.parametrize(
    "token",
    ["", "a b", " a", "a\tb", "a\nb", "tok\x00en", "tök", "a\x7fb", "t" * 4097, 5, None, ["x"]],
)
def test_a_service_token_that_is_not_a_printable_string_is_an_unexpected_answer(
    token: object,
) -> None:
    client, seen, _ = world(upload=done(), auth={"token": token})
    unusable(failure(client))
    assert named(seen, UPLOAD_VIDEO) == []


@pytest.mark.parametrize(
    "answer", [text_answer(200, "not json"), json_answer(["a"]), json_answer({})]
)
def test_an_answer_of_getserviceauth_without_a_token_is_an_unexpected_answer(
    answer: Handler,
) -> None:
    client, seen, _ = world(upload=done(), auth=answer)
    unusable(failure(client))
    assert named(seen, UPLOAD_VIDEO) == []


@pytest.mark.parametrize("token", ["t", "t" * 4096, "a.b-c_d~e+f/g=!"])
def test_a_printable_token_is_taken_as_it_is(token: str) -> None:
    client, seen, _ = world(upload=done(), auth={"token": token})
    client.upload_video(VIDEO)
    assert named(seen, UPLOAD_VIDEO)[0].headers["Authorization"] == f"Bearer {token}"


# the session on getServiceAuth


def test_a_4xx_of_getserviceauth_is_a_refusal_of_the_picture() -> None:
    client, seen, _ = world(auth=status(400, {"error": "InvalidRequest"}))
    error = failure(client)
    assert type(error) is PictureRefusedError
    assert (error.status, error.reason) == (400, "InvalidRequest")
    assert named(seen, UPLOAD_VIDEO) == []
    assert len(named(seen, AUTH)) == 1


@pytest.mark.parametrize("code", [429, 500, 503])
def test_a_retryable_answer_of_getserviceauth_is_not_yet_possible(code: int) -> None:
    client, seen, _ = world(auth=status(code))
    error = failure(client)
    assert type(error) is BlueskyError
    assert (error.status, error.retryable) == (code, True)
    assert named(seen, UPLOAD_VIDEO) == []


def test_a_network_failure_on_getserviceauth_is_not_yet_possible() -> None:
    client, seen, _ = world(auth=raising(httpx.ConnectError("boom")))
    error = failure(client)
    assert type(error) is BlueskyError
    assert error.retryable is True
    assert named(seen, UPLOAD_VIDEO) == []


@pytest.mark.parametrize(("code", "name"), [(401, "InvalidToken"), (401, ""), (400, "AuthMissing")])
def test_a_session_that_is_invalid_is_not_a_refusal_of_the_picture(code: int, name: str) -> None:
    client, seen, _ = world(auth=status(code, {"error": name} if name else {}))
    error = failure(client)
    assert type(error) is BlueskyError
    assert error.retryable is False
    assert named(seen, UPLOAD_VIDEO) == []


def renewing_auth() -> tuple[Handler, list[str]]:
    bearers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bearers.append(request.headers["Authorization"])
        if request.headers["Authorization"] == f"Bearer {ACCESS}":
            return httpx.Response(400, json={"error": "ExpiredToken"})
        return httpx.Response(200, json={"token": SERVICE})

    return handler, bearers


def refreshed(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=session(ACCESS2, REFRESH2))


def test_an_expired_session_is_renewed_and_the_service_token_asked_again_once() -> None:
    auth, bearers = renewing_auth()
    client, seen, _ = world(auth=auth, upload=done(), extra=refreshed)
    assert client.upload_video(VIDEO) == BLOB
    assert bearers == [f"Bearer {ACCESS}", f"Bearer {ACCESS2}"]
    assert len(named(seen, REFRESH_SESSION)) == 1
    assert len(named(seen, UPLOAD_VIDEO)) == 1


def test_a_session_that_is_still_expired_after_the_renewal_is_not_a_refusal() -> None:
    client, seen, _ = world(auth=status(400, {"error": "ExpiredToken"}), extra=refreshed)
    error = failure(client)
    assert type(error) is BlueskyError
    assert error.retryable is False
    assert len(named(seen, AUTH)) == 2
    assert named(seen, UPLOAD_VIDEO) == []


# what the video service gets


def everything_sent(request: httpx.Request) -> str:
    return " ".join(
        [str(request.url), repr(dict(request.headers.raw)), request.content.decode("latin-1")]
    )


def test_the_video_service_gets_the_service_token_on_the_upload_only() -> None:
    client, seen, _ = world(upload=job(), statuses=[job(), done()])
    client.upload_video(VIDEO)
    to_video = [r for r in seen if r.url.host == HOST]
    assert [r.url.path.rsplit("/", 1)[-1] for r in to_video] == [
        UPLOAD_VIDEO,
        JOB_STATUS,
        JOB_STATUS,
    ]
    for request in to_video:
        text = everything_sent(request)
        for secret in SECRETS:
            assert secret not in text
        is_upload = request.url.path.endswith(UPLOAD_VIDEO)
        assert ("Authorization" in request.headers) == is_upload
        assert (SERVICE in text) == is_upload


def test_nothing_of_the_session_reaches_the_video_service_after_a_renewal_either() -> None:
    auth, _ = renewing_auth()
    client, seen, _ = world(auth=auth, upload=job(), statuses=[done()], extra=refreshed)
    client.upload_video(VIDEO)
    assert len(named(seen, REFRESH_SESSION)) == 1
    to_video = [r for r in seen if r.url.host == HOST]
    assert len(to_video) == 2
    for request in to_video:
        for secret in SECRETS:
            assert secret not in everything_sent(request)


def test_the_video_service_is_a_fixed_host_whatever_the_answers_say() -> None:
    lure = {"url": "https://evil.example/x", "host": "evil.example", "serviceEndpoint": "https://e"}
    client, seen, _ = world(
        upload=job(**lure),
        statuses=[job(**lure), job(COMPLETED, blob=video_blob(), **lure)],
        auth=json_answer({"token": SERVICE, **lure}),
    )
    client.upload_video(VIDEO)
    assert {r.url.host for r in seen} == {"bsky.social", "pds.bsky.network", HOST}


@pytest.mark.parametrize("step", ["service-auth", "upload", "poll"])
def test_no_request_for_a_video_follows_a_redirect(step: str) -> None:
    seen: list[httpx.Request] = []
    redirect = httpx.Response(307, headers={"Location": "https://evil.example/x"})

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        name = request.url.path.rsplit("/", 1)[-1]
        if name == CREATE:
            return httpx.Response(200, json=session())
        if name == AUTH:
            ok = httpx.Response(200, json={"token": SERVICE})
            return redirect if step == "service-auth" else ok
        if name == UPLOAD_VIDEO:
            return redirect if step == "upload" else httpx.Response(200, json=job())
        if name == JOB_STATUS:
            return redirect
        raise AssertionError(f"followed to {request.url}")

    http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    client = BlueskyClient(http, HANDLE, PASSWORD, now=Clock().now, sleep=lambda seconds: None)
    with pytest.raises(BlueskyError):
        client.upload_video(VIDEO)
    assert all(request.url.host != "evil.example" for request in seen)
    assert not any(request.url.path == "/x" for request in seen)


# secrets and bytes


def test_no_error_holds_a_secret_the_file_or_the_raw_answer() -> None:
    marker = "RAW-ANSWER-MARKER"
    echo = f"{PASSWORD} {ACCESS} {REFRESH} {SERVICE}"
    bodies = {"error": f"bad {echo}", "message": f"{marker} {echo}"}
    named_job = {**bodies, "jobId": JOB}
    errors: list[BlueskyError] = []
    failed = job(FAILED, error=echo, failureCode=echo)  # its words are kept, cleaned
    cases: list[dict[str, Any]] = [
        {"upload": status(400, bodies)},
        {"upload": status(409, bodies)},
        {"upload": status(409, named_job), "statuses": [failed]},
        {"upload": status(500, bodies)},
        {"upload": status(429, bodies)},
        {"upload": text_answer(200, f"{marker} {echo}")},
        {"upload": job(), "statuses": [status(404, bodies)]},
        {"upload": job(), "statuses": [status(503, bodies)]},
        {"upload": job(), "statuses": [failed]},
        {"upload": job(), "statuses": [job(COMPLETED, blob={"x": echo})]},
        {"upload": job(), "statuses": itertools.repeat(job(note=echo))},
        {"upload": raising(httpx.ConnectError(f"boom {echo} {VIDEO[3:10].decode('latin-1')}"))},
        {"upload": job(), "statuses": [raising(httpx.ReadTimeout(f"slow {echo}"))]},
        {"auth": json_answer({"token": f"{SERVICE} {marker}"})},
        {"auth": status(400, {"error": f"bad {PASSWORD} {ACCESS} {REFRESH}", "message": marker})},
    ]
    for case in cases:
        client, _, _ = world(**case)
        errors.append(failure(client))
    assert any(isinstance(error, PictureRefusedError) for error in errors)
    for error in errors:
        text = everything_about(error) + "".join(traceback.format_exception(error))
        for secret in (*SECRETS, SERVICE, marker, VIDEO.decode("latin-1")[3:10], repr(VIDEO)[:30]):
            assert secret not in text
        assert error.__cause__ is None
        assert error.__suppress_context__ or error.__context__ is None


def test_the_client_shows_no_service_token() -> None:
    client, _, _ = world(upload=done())
    client.upload_video(VIDEO)
    assert SERVICE not in repr(client)


# one attempt


def test_a_failed_call_makes_one_attempt_and_waits_for_nothing() -> None:
    client, seen, clock = world(upload=status(503))
    failure(client)
    assert [r.url.path.rsplit("/", 1)[-1] for r in seen] == [CREATE, AUTH, UPLOAD_VIDEO]
    assert clock.sleeps == []


# the embed


def test_the_video_embed_is_the_structure_of_rule_12() -> None:
    assert video_embed(BLOB, "A looping drum score", 320, 138) == {
        "$type": "app.bsky.embed.video",
        "video": {
            "$type": "blob",
            "ref": {"$link": CID},
            "mimeType": "video/mp4",
            "size": 68941,
        },
        "alt": "A looping drum score",
        "aspectRatio": {"width": 320, "height": 138},
        "presentation": "gif",
    }


@pytest.mark.parametrize("alt", [None, ""])
def test_the_alt_is_left_out_when_there_is_no_alternative_text(alt: str | None) -> None:
    embed = video_embed(BLOB, alt, 320, 138)
    assert "alt" not in embed
    assert embed["presentation"] == "gif"
    assert embed["aspectRatio"] == {"width": 320, "height": 138}


def test_the_aspect_ratio_holds_width_and_height_as_given() -> None:
    embed = video_embed(BLOB, None, 7, 1080)
    assert embed["aspectRatio"] == {"width": 7, "height": 1080}


def test_the_alt_is_kept_as_it_is() -> None:
    text = '  <b>"x"</b>\n é  '
    assert video_embed(BLOB, text, 1, 1)["alt"] == text


def test_post_puts_the_video_embed_into_the_record() -> None:
    embed = video_embed(BLOB, None, 320, 138)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("createSession"):
            return httpx.Response(200, json=session())
        return httpx.Response(200, json={"uri": f"at://{DID}/app.bsky.feed.post/k", "cid": "bafy1"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = BlueskyClient(http, HANDLE, PASSWORD, now=lambda: NOW)
    client.post(BlueskyPart("", []), "t", "k", None, None, embed=embed)
    record = json.loads(seen[-1].content)["record"]
    assert record["embed"] == embed
    assert record["text"] == ""
