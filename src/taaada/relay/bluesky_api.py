"""A small client for Bluesky (AT Protocol): a session, one post per call, and a lookup by key.

The client makes one attempt per call (except that it logs in or refreshes the session once
when it has to, and then repeats the call once). Whether and when to try again is for the
caller; the error says whether waiting can help and for how long the server asked to wait.

The relay chooses the record key of every post itself (a TID, see `record_key`), because the
server answers a second `createRecord` with the same key by a 500 and not by a clear conflict.
So before a part is sent again, the relay asks `find` for it.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from taaada.relay.bluesky import BlueskyPart

TIMEOUT = 30.0
"""Seconds every request may take, for each of connecting, writing, reading and the pool."""

REASON_LIMIT = 200
"""Characters of the server's `error` name that an exception keeps."""

LOGIN_HOST = "https://bsky.social"
"""Where `createSession` is asked, and the server for accounts whose DID document names none."""

COLLECTION = "app.bsky.feed.post"
UPLOAD_BLOB = "com.atproto.repo.uploadBlob"

IMAGE_LIMIT = 2_000_000
"""Bytes an image of `app.bsky.embed.images` may hold. The PDS takes a larger blob at upload
(tried 2026-12-11), so the caller checks this; `upload_photo` does not."""

_CID = re.compile(r"b[a-z2-7]{20,120}")
_IMAGE_TYPE = re.compile(r"image/[A-Za-z0-9.+-]{1,100}")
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


def _blob(response: httpx.Response) -> Blob | None:
    """The blob in an `uploadBlob` answer if it is usable, built from four values only."""
    data = _json_object(response)
    blob = data.get("blob") if data is not None else None
    if not isinstance(blob, dict) or blob.get("$type") != "blob":
        return None
    ref = blob.get("ref")
    cid = ref.get("$link") if isinstance(ref, dict) else None
    mime = blob.get("mimeType")
    size = blob.get("size")
    if not (isinstance(cid, str) and _CID.fullmatch(cid)):
        return None
    if not (isinstance(mime, str) and _IMAGE_TYPE.fullmatch(mime)):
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
    ) -> None:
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

    def _clean(self, text: str) -> str:
        for secret in (self._app_password, self._access, self._refresh):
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
    ) -> httpx.Response:
        """One request; the answer when its status is below 400. Everything else is raised
        outside the `except`, so nothing is chained. No redirect is followed, because the
        request carries a credential. `picture` marks the upload of a file, whose refusal for
        good is a `PictureRefusedError`."""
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
            raise self._refusal(response, picture)
        raise BlueskyError(f"could not reach Bluesky: {failure}", reason=failure, retryable=True)

    def _refusal(self, response: httpx.Response, picture: bool) -> BlueskyError:
        status = response.status_code
        said = _text(_json_object(response), "error")
        reason = (self._clean(said) or None) if said is not None else None
        retryable = status == 429 or status >= 500
        about_session = status == 401 or reason in _SESSION_ERRORS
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
        blob = _blob(response)
        if blob is None:
            raise BlueskyError(
                f"unexpected answer from Bluesky (HTTP {response.status_code})",
                status=response.status_code,
                retryable=True,
            )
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
