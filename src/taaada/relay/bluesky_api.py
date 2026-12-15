"""A small client for Bluesky (AT Protocol): a session, one post per call, and a lookup by key.

The client makes one attempt per call (except that it logs in or refreshes the session once
when it has to, and then repeats the call once). Whether and when to try again is for the
caller; the error says whether waiting can help and for how long the server asked to wait.

The relay chooses the record key of every post itself (a TID, see `record_key`), because the
server answers a second `createRecord` with the same key by a 500 and not by a clear conflict.
So before a part is sent again, the relay asks `find` for it.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx

from taaada.relay.bluesky import BlueskyPart

TIMEOUT = 30.0
"""Seconds every request may take, for each of connecting, writing, reading and the pool."""

REASON_LIMIT = 200
"""Characters of the server's `error` name that an exception keeps."""

LOGIN_HOST = "https://bsky.social"
"""Where `createSession` is asked, and the server for accounts whose DID document names none."""

VIDEO_SERVICE = "https://video.bsky.app"
"""Bluesky's video service. A fixed address, never taken from an answer."""

COLLECTION = "app.bsky.feed.post"
UPLOAD_BLOB = "com.atproto.repo.uploadBlob"
GET_SERVICE_AUTH = "com.atproto.server.getServiceAuth"
UPLOAD_VIDEO = "app.bsky.video.uploadVideo"
GET_JOB_STATUS = "app.bsky.video.getJobStatus"

IMAGE_LIMIT = 2_000_000
"""Bytes an image of `app.bsky.embed.images` may hold. The PDS takes a larger blob at upload
(tried 2026-12-11), so the caller checks this; `upload_photo` does not."""

VIDEO_LIMIT = 300_000_000
"""Bytes a video of `app.bsky.embed.video` may hold (the lexicon); `upload_video` does not check
it, the caller does."""

SERVICE_TOKEN_SECONDS = 1800
"""How long the service token asked for is valid."""

POLL_EVERY = 2.0
"""Seconds between two questions about a video job that is still in process."""

POLL_FOR = 300.0
"""Seconds a video job may be in process before the caller is told it is not yet possible."""

VIDEO_NAME = "video.mp4"
"""The neutral file name a video is uploaded under."""

_CID = re.compile(r"b[a-z2-7]{20,120}")
_IMAGE_TYPE = re.compile(r"image/[A-Za-z0-9.+-]{1,100}")
_VIDEO_TYPE = re.compile(r"video/mp4")
_HOST = re.compile(r"[a-z0-9.-]{1,253}")
_TOKEN = re.compile(r"[\x21-\x7e]{1,4096}")
"""A service token: printable ASCII without white space, of a bounded length."""
_JOB_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_COMPLETED = "JOB_STATE_COMPLETED"
_FAILED = "JOB_STATE_FAILED"
_SESSION_ERRORS = frozenset(
    {"ExpiredToken", "InvalidToken", "AuthenticationRequired", "AuthMissing"}
)
"""Names of errors that are about the session and not about what was sent."""

_ALPHABET = "234567abcdefghijklmnopqrstuvwxyz"
_CLOCK_BITS = 10
_MICROS_BITS = 53
_MICROS_PER_SECOND = 1_000_000


def tid(micros: int, clock: int) -> str:
    """The TID of a time in microseconds and a 10-bit clock id: 13 characters of
    base32-sortable text of `(micros << 10) | clock`, whose top bit of 64 is 0. TIDs sort in the
    order of their numbers."""
    if not 0 <= micros < 1 << _MICROS_BITS:
        raise ValueError("micros out of range")
    if not 0 <= clock < 1 << _CLOCK_BITS:
        raise ValueError("clock out of range")
    value = (micros << _CLOCK_BITS) | clock
    return "".join(_ALPHABET[(value >> shift) & 31] for shift in range(60, -1, -5))


def record_key(date: int, message_id: int, part: int) -> str:
    """The record key of one part of one channel post, the same every time.

    The time is the channel post's `date` (seconds) in microseconds, plus the part's number
    (from 0) in the low microseconds; the clock id is `message_id % 1024`. A channel's posts have
    distinct `(date, message_id)`. Two posts in the same second get the same time, but their
    message ids differ by far less than 1024 (a channel does not post a thousand messages in a
    second), so their clock ids differ; one post's parts differ in the microseconds. The key
    therefore differs for every part of every post of one channel, which is what the relay serves.
    """
    if date < 0 or message_id < 0 or not 0 <= part < _MICROS_PER_SECOND:
        raise ValueError("date, message id or part out of range")
    return tid(date * _MICROS_PER_SECOND + part, message_id % (1 << _CLOCK_BITS))


@dataclass(frozen=True)
class Ref:
    """A strong reference to a record: its `uri` and its `cid`."""

    uri: str
    cid: str


class BlueskyError(Exception):
    """Why a call failed. It holds no password, no token and no raw answer, and no `httpx` error
    is chained to it, because those carry request details.

    `status` is the HTTP status, or None when there was no answer. `reason` is the server's
    `error` name (such as `RecordNotFound`), cut short, or the type of a network failure.
    `retryable` is True when waiting can help (no answer, 5xx, 429). `retry_after` is the seconds
    the server asked to wait, if it said so on a retryable failure.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        reason: str | None = None,
        retryable: bool = False,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.retryable = retryable
        self.retry_after = retry_after


class PictureRefusedError(BlueskyError):
    """The server refuses the picture for good (a 4xx other than 429 on the upload that is not
    about the session). Repeating it changes nothing; the post can go without the picture. Any
    other `BlueskyError` from an upload is "not yet possible", and one about the session (an
    expired or invalid token that the renewal did not help) is a plain `BlueskyError` as for a
    post."""


@dataclass(frozen=True)
class Blob:
    """An uploaded blob, as far as a record needs it: the CID, the type and the size in bytes.
    Only these values are kept from the server's answer."""

    cid: str
    mime_type: str
    size: int

    def record(self) -> dict[str, object]:
        """The blob as a record holds it."""
        return {
            "$type": "blob",
            "ref": {"$link": self.cid},
            "mimeType": self.mime_type,
            "size": self.size,
        }


def images_embed(blob: Blob, alt: str | None, width: int, height: int) -> dict[str, object]:
    """The `app.bsky.embed.images` embed of one image, to give to `BlueskyClient.post`. `alt`
    is always there, an empty string without an alternative text; width and height are the
    aspect ratio as given."""
    return {
        "$type": "app.bsky.embed.images",
        "images": [
            {
                "image": blob.record(),
                "alt": alt or "",
                "aspectRatio": {"width": width, "height": height},
            }
        ],
    }


def video_embed(blob: Blob, alt: str | None, width: int, height: int) -> dict[str, object]:
    """The `app.bsky.embed.video` embed of one GIF (a video shown as a GIF), to give to
    `BlueskyClient.post`. `alt` is there only when there is an alternative text; width and
    height are the aspect ratio as given."""
    embed: dict[str, object] = {
        "$type": "app.bsky.embed.video",
        "video": blob.record(),
        "aspectRatio": {"width": width, "height": height},
        "presentation": "gif",
    }
    if alt:
        embed["alt"] = alt
    return embed


def _blob(blob: object, mime_type: re.Pattern[str]) -> Blob | None:
    """The blob in an answer (the value of its `blob`) if it is usable and of the given type,
    built from four values only."""
    if not isinstance(blob, dict) or blob.get("$type") != "blob":
        return None
    ref = blob.get("ref")
    cid = ref.get("$link") if isinstance(ref, dict) else None
    mime = blob.get("mimeType")
    size = blob.get("size")
    if not (isinstance(cid, str) and _CID.fullmatch(cid)):
        return None
    if not (isinstance(mime, str) and mime_type.fullmatch(mime)):
        return None
    if not isinstance(size, int) or isinstance(size, bool) or size < 1:
        return None
    return Blob(cid, mime, size)


def _json_object(response: httpx.Response) -> dict[str, object] | None:
    try:
        data = response.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _job(data: dict[str, object] | None) -> dict[str, object] | None:
    """The job in an answer of the video service. The lexicon wraps it as `{"jobStatus": {...}}`;
    the trial of 2026-12-11 did not record which shape `uploadVideo` really sends, so an object
    with and without the wrapper is accepted."""
    if data is None or "jobStatus" not in data:
        return data
    wrapped = data["jobStatus"]
    return wrapped if isinstance(wrapped, dict) else None


def _job_id(job: dict[str, object] | None) -> str | None:
    """The job's id if it is of a plausible form; it only goes into a query parameter."""
    job_id = _text(job, "jobId")
    return job_id if job_id is not None and _JOB_ID.fullmatch(job_id) else None


def _audience(pds: str) -> str | None:
    """The `did:web` of a PDS from the host (and port) of its address, never from its path or
    credentials; None when the host cannot be one. A port is written `%3A` after the host."""
    try:
        parts = urlsplit(pds)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if host is None or _HOST.fullmatch(host) is None:
        return None
    return f"did:web:{host}" + (f"%3A{port}" if port is not None else "")


def _text(data: dict[str, object] | None, key: str) -> str | None:
    value = data.get(key) if data is not None else None
    return value if isinstance(value, str) and value else None


def _in_utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _pds(data: dict[str, object] | None) -> str:
    """The `#atproto_pds` endpoint of a DID document in the answer; the login host if none."""
    document = data.get("didDoc") if data is not None else None
    services = document.get("service") if isinstance(document, dict) else None
    if isinstance(services, list):
        for service in services:
            if not isinstance(service, dict):
                continue
            identifier = service.get("id")
            endpoint = service.get("serviceEndpoint")
            if (
                isinstance(identifier, str)
                and identifier.endswith("#atproto_pds")
                and isinstance(endpoint, str)
                and endpoint.startswith("https://")
            ):
                return endpoint.rstrip("/")
    return LOGIN_HOST


class BlueskyClient:
    """Posts to Bluesky with an `httpx.Client`, a handle and an app password."""

    def __init__(
        self,
        http: httpx.Client,
        handle: str,
        app_password: str,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sleep = sleep
        self._http = http
        self._handle = handle
        self._app_password = app_password
        self._now = now
        self._did: str | None = None
        self._access: str | None = None
        self._refresh: str | None = None
        self._pds = LOGIN_HOST

    def __repr__(self) -> str:
        return "BlueskyClient(...)"

    def _clean(self, text: str, *more: str | None) -> str:
        for secret in (self._app_password, self._access, self._refresh, *more):
            if secret:
                text = text.replace(secret, "[secret]")
        return " ".join(text.split())[:REASON_LIMIT]

    def _send(
        self,
        method: str,
        url: str,
        *,
        bearer: str | None = None,
        body: dict[str, object] | None = None,
        params: dict[str, str] | None = None,
        content: bytes | None = None,
        content_type: str | None = None,
        picture: bool = False,
        keep_refusal: bool = False,
        mask: str | None = None,
    ) -> httpx.Response:
        """One request; the answer when its status is below 400. Everything else is raised
        outside the `except`, so nothing is chained. No redirect is followed, because the
        request carries a credential. `picture` marks the upload of a file, whose refusal for
        good is a `PictureRefusedError`. `keep_refusal`
        hands a refusal for good (4xx other than 429) back as an answer, for a caller that wants
        to read it. `mask` is a secret of the caller that is not the bearer (the service token on a
        call without one); no error holds it."""
        headers = {"Authorization": f"Bearer {bearer}"} if bearer is not None else {}
        if content_type is not None:
            headers["Content-Type"] = content_type
        failure: str
        try:
            response = self._http.request(
                method,
                url,
                headers=headers,
                json=body,
                params=params,
                content=content,
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except Exception as error:
            failure = type(error).__name__
        else:
            if response.status_code < 400:
                return response
            if keep_refusal and response.status_code != 429 and response.status_code < 500:
                return response
            raise self._refusal(response, picture, True, bearer, mask)
        raise BlueskyError(f"could not reach Bluesky: {failure}", reason=failure, retryable=True)

    def _refusal(
        self,
        response: httpx.Response,
        picture: bool,
        own_session: bool,
        bearer: str | None,
        mask: str | None = None,
    ) -> BlueskyError:
        status = response.status_code
        said = _text(_json_object(response), "error")
        reason = (self._clean(said, bearer, mask) or None) if said is not None else None
        retryable = status == 429 or status >= 500
        about_session = own_session and (status == 401 or reason in _SESSION_ERRORS)
        kind = (
            PictureRefusedError if picture and not retryable and not about_session else BlueskyError
        )
        return kind(
            f"Bluesky answered {status}" + (f": {reason}" if reason else ""),
            status=status,
            reason=reason,
            retryable=retryable,
            retry_after=self._wait(response) if retryable else None,
        )

    def _wait(self, response: httpx.Response) -> float | None:
        """Seconds to wait: `Retry-After` (seconds or a date); None when it cannot be read."""
        after = response.headers.get("Retry-After")
        if after is None:
            return None
        if re.fullmatch(r"[0-9]+", after.strip()):
            return float(after)
        try:
            moment = _in_utc(parsedate_to_datetime(after))
        except ValueError, TypeError:
            return None
        return max(0.0, (moment - self._now()).total_seconds())

    def _session(self, response: httpx.Response) -> dict[str, object]:
        data = _json_object(response)
        if _text(data, "accessJwt") is None or _text(data, "refreshJwt") is None or data is None:
            raise BlueskyError(
                f"unexpected answer from Bluesky (HTTP {response.status_code})",
                status=response.status_code,
            )
        return data

    def login(self) -> None:
        """Start a session with the handle and the app password, and find the account's server.

        Raises `BlueskyError`, which holds no password and no token.
        """
        response = self._send(
            "POST",
            f"{LOGIN_HOST}/xrpc/com.atproto.server.createSession",
            body={"identifier": self._handle, "password": self._app_password},
        )
        data = self._session(response)
        did = _text(data, "did")
        if did is None:
            raise BlueskyError(
                f"unexpected answer from Bluesky (HTTP {response.status_code})",
                status=response.status_code,
            )
        self._did = did
        self._access = _text(data, "accessJwt")
        self._refresh = _text(data, "refreshJwt")
        self._pds = _pds(data)

    def _renew(self) -> None:
        """A new session from the refresh token; a new login if the server refuses it."""
        try:
            response = self._send(
                "POST",
                f"{self._pds}/xrpc/com.atproto.server.refreshSession",
                bearer=self._refresh,
            )
            data = self._session(response)
        except BlueskyError as error:
            if error.retryable:
                raise
            self.login()
            return
        self._access = _text(data, "accessJwt")
        self._refresh = _text(data, "refreshJwt")

    def _xrpc(
        self,
        method: str,
        name: str,
        *,
        body: dict[str, object] | None = None,
        params: dict[str, str] | None = None,
        content: bytes | None = None,
        content_type: str | None = None,
        picture: bool = False,
    ) -> httpx.Response:
        """A call to the account's server with the access token. When the token has expired,
        the session is renewed and the call is repeated once, with the same body."""
        if self._access is None:
            self.login()
        try:
            return self._authorised(method, name, body, params, content, content_type, picture)
        except BlueskyError as error:
            if error.reason != "ExpiredToken" or error.status not in (400, 401):
                raise
        self._renew()
        return self._authorised(method, name, body, params, content, content_type, picture)

    def _authorised(
        self,
        method: str,
        name: str,
        body: dict[str, object] | None,
        params: dict[str, str] | None,
        content: bytes | None,
        content_type: str | None,
        picture: bool,
    ) -> httpx.Response:
        return self._send(
            method,
            f"{self._pds}/xrpc/{name}",
            bearer=self._access,
            body=body,
            params=params,
            content=content,
            content_type=content_type,
            picture=picture,
        )

    def post(
        self,
        part: BlueskyPart,
        created_at: str,
        rkey: str,
        root: Ref | None,
        parent: Ref | None,
        embed: dict[str, object] | None = None,
    ) -> Ref:
        """Create the post of `part` under the record key `rkey`, a reply when `root` and
        `parent` are given; a reference to the new record.

        `embed` is put into the record as it is (`images_embed` builds the one for a photo); a
        post with a picture and no text has `part.text == ""`. The record key and `created_at`
        do not depend on it.

        One attempt. The relay calls `find` first when it sends a part again, because the same
        key twice is answered by a 500. Raises `BlueskyError`.
        """
        record: dict[str, object] = {
            "$type": COLLECTION,
            "text": part.text,
            "createdAt": created_at,
        }
        if part.facets:
            record["facets"] = part.facets
        if embed is not None:
            record["embed"] = embed
        if root is not None and parent is not None:
            record["reply"] = {
                "root": {"uri": root.uri, "cid": root.cid},
                "parent": {"uri": parent.uri, "cid": parent.cid},
            }
        if self._access is None:
            self.login()
        response = self._xrpc(
            "POST",
            "com.atproto.repo.createRecord",
            body={
                "repo": self._did,
                "collection": COLLECTION,
                "rkey": rkey,
                "record": record,
            },
        )
        return self._ref(response)

    def upload_photo(self, data: bytes) -> Blob:
        """Upload a photo (JPEG, as Telegram gives it) to the account's server; its blob, to
        build the embed with. The size is not checked here (`IMAGE_LIMIT`).

        One attempt (apart from the renewal of an expired session, which sends the file again).
        Raises `PictureRefusedError` when the server refuses the picture for good (a 4xx other
        than 429 that is not about the session). Any other `BlueskyError` means not yet possible
        or a problem of the session: no answer, 5xx, 429, an answer that cannot be used, or a
        token that is still expired after the renewal. No error holds a token, the file or a
        raw answer.
        """
        response = self._xrpc(
            "POST", UPLOAD_BLOB, content=data, content_type="image/jpeg", picture=True
        )
        data_in = _json_object(response)
        blob = _blob(data_in.get("blob") if data_in is not None else None, _IMAGE_TYPE)
        if blob is None:
            raise self._unexpected(response)
        return blob

    @staticmethod
    def _unexpected(response: httpx.Response) -> BlueskyError:
        """An answer that cannot be used: not yet possible, try again."""
        return BlueskyError(
            f"unexpected answer from Bluesky (HTTP {response.status_code})",
            status=response.status_code,
            retryable=True,
        )

    def upload_video(self, data: bytes) -> Blob:
        """Upload a GIF (Telegram's MP4, as bytes) through Bluesky's video service and wait for
        its job; the blob, to build the embed with (`video_embed`). The size is not checked here
        (`VIDEO_LIMIT`).

        A service token for one method comes from the account's server (through the session, which
        is renewed as for any call); only that token goes to the video service, and only with the
        upload. The job is asked about every `POLL_EVERY` seconds for at most `POLL_FOR`.

        One attempt (apart from the renewal of an expired session). Raises `PictureRefusedError`
        when the picture is refused for good: a job that failed, or a 4xx other than 429 from the
        service or from `getServiceAuth` that is not about the session. A 401 of the video
        service is one of them: a fresh service token is made for every call, so a 401 says the
        service rejects what it was given and repeating the call would change nothing. Any other
        `BlueskyError` means not yet possible (`retryable`: no answer, 5xx, 429, an answer that
        cannot be used, a job not finished in time, one failed question about the job) or a
        problem of the session. No error holds a token, the file or a raw answer.
        """
        token = self._service_token()
        response = self._video_service(
            "POST",
            UPLOAD_VIDEO,
            token,
            bearer=token,
            params={"did": self._did or "", "name": VIDEO_NAME},
            content=data,
            content_type="video/mp4",
        )
        job = _job(_json_object(response))
        job_id = _job_id(job)
        if response.status_code >= 400:
            # Reported by others, not tried (SPEC-pictures.md, Open 3): a video the service has
            # seen before is answered by a 409 that still names the job. Follow it like a new one.
            if job_id is None:
                raise self._video_refusal(response, token)
            return self._follow(job_id, token)
        if job is None or job_id is None:
            raise self._unexpected(response)
        blob = self._finished(job, response, token)
        return blob if blob is not None else self._follow(job_id, token)

    def _video_service(
        self,
        method: str,
        name: str,
        token: str,
        *,
        bearer: str | None = None,
        params: dict[str, str],
        content: bytes | None = None,
        content_type: str | None = None,
    ) -> httpx.Response:
        """A call to the video service, at its fixed address. Its refusals for good (4xx other
        than 429) come back as answers, because a job may be named in one (see `upload_video`);
        the caller turns the others into errors with `_video_refusal`. `token` is the service
        token, which no error may hold."""
        return self._send(
            method,
            f"{VIDEO_SERVICE}/xrpc/{name}",
            bearer=bearer,
            params=params,
            content=content,
            content_type=content_type,
            keep_refusal=True,
            mask=token,
        )

    def _video_refusal(self, response: httpx.Response, token: str) -> BlueskyError:
        """The error for a 4xx of the video service. A 401 is about the service token and not
        about the account's session, so it is a refusal of the picture like any 4xx."""
        return self._refusal(response, True, False, token)

    def _service_token(self) -> str:
        """A token of the account's server for `uploadBlob` at the video service, valid for half
        an hour."""
        if self._access is None:
            self.login()
        audience = _audience(self._pds)
        if audience is None:
            raise PictureRefusedError(
                "the address of the account's server has no usable host",
                reason="no usable host",
            )
        expires = int(self._now().timestamp()) + SERVICE_TOKEN_SECONDS
        response = self._xrpc(
            "GET",
            GET_SERVICE_AUTH,
            params={"aud": audience, "lxm": UPLOAD_BLOB, "exp": str(expires)},
            picture=True,
        )
        token = _text(_json_object(response), "token")
        if token is None or _TOKEN.fullmatch(token) is None:
            raise self._unexpected(response)
        return token

    def _follow(self, job_id: str, token: str) -> Blob:
        """Ask the video service about a job every `POLL_EVERY` seconds until it is finished. A
        failed question ends the call: the caller tries again, with a new job."""
        started = self._now()
        while True:
            self._sleep(POLL_EVERY)
            # No Authorization: the service answers without one (tried 2026-12-11), and the
            # session or the service token has no business with a job's status.
            response = self._video_service("GET", GET_JOB_STATUS, token, params={"jobId": job_id})
            if response.status_code >= 400:
                raise self._video_refusal(response, token)
            job = _job(_json_object(response))
            if job is None:
                raise self._unexpected(response)
            blob = self._finished(job, response, token)
            if blob is not None:
                return blob
            if (self._now() - started).total_seconds() >= POLL_FOR:
                raise BlueskyError(
                    "Bluesky was still processing the video after 5 minutes",
                    reason="processing took longer than 5 minutes",
                    retryable=True,
                )

    def _finished(
        self, job: dict[str, object], response: httpx.Response, token: str
    ) -> Blob | None:
        """The blob of a job that is completed; None while it is in process (any state but the
        two below, unknown ones too). Raises for a failed job and for an answer without a state or
        a usable blob."""
        state = job.get("state")
        if not isinstance(state, str):
            raise self._unexpected(response)
        if state == _FAILED:
            parts = (_text(job, "failureCode"), _text(job, "error"))
            said = ": ".join(part for part in parts if part)
            reason = self._clean(said or _FAILED, token)
            raise PictureRefusedError(
                f"Bluesky could not process the video: {reason}", reason=reason
            )
        if state != _COMPLETED:
            return None
        blob = _blob(job.get("blob"), _VIDEO_TYPE)
        if blob is None:
            raise self._unexpected(response)
        return blob

    def find(self, rkey: str) -> Ref | None:
        """The post under the record key `rkey`, or None when there is none.

        Raises `BlueskyError` for every other failure.
        """
        if self._access is None:
            self.login()
        try:
            response = self._xrpc(
                "GET",
                "com.atproto.repo.getRecord",
                params={"repo": self._did or "", "collection": COLLECTION, "rkey": rkey},
            )
        except BlueskyError as error:
            if error.reason == "RecordNotFound":
                return None
            raise
        return self._ref(response)

    @staticmethod
    def _ref(response: httpx.Response) -> Ref:
        data = _json_object(response)
        uri = _text(data, "uri")
        cid = _text(data, "cid")
        if uri is None or cid is None:
            raise BlueskyError(
                f"unexpected answer from Bluesky (HTTP {response.status_code})",
                status=response.status_code,
            )
        return Ref(uri, cid)
