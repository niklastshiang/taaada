"""A small client for the Mastodon API: the limits of a server, a picture upload and one status
per call.

The client makes one attempt per call (an upload that is still processed is asked after every
2 seconds, for at most 2 minutes, inside that one call). Whether and when to try again is for
the caller; the error says whether waiting can help and for how long the server asked to wait,
and an upload error says by its type whether the picture was refused for good.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from taaada.pictures import PictureKind

TIMEOUT = 30.0
"""Seconds every request may take, for each of connecting, writing, reading and the pool."""

DEFAULT_MAX_CHARACTERS = 500
"""What Mastodon allows when a server does not say otherwise."""

REASON_LIMIT = 200
"""Characters of the server's `error` text that an exception keeps."""

POLL_EVERY = 2.0
"""Seconds between two questions about an upload that is still processed."""

POLL_FOR = 120.0
"""Seconds an upload may be processed before the caller is told it is not yet possible."""

MEDIA_ID = re.compile(r"[A-Za-z0-9]{1,64}")
"""What an upload id may look like, because it goes into an address: letters and digits only
(Mastodon's are digits; other servers' are letters and digits)."""

FILES = {
    PictureKind.PHOTO: ("picture.jpg", "image/jpeg"),
    PictureKind.GIF: ("picture.mp4", "video/mp4"),
}
"""The neutral file name and the type each kind of picture is sent under."""


def idempotency_key(channel: int | str, message_id: int, part: int) -> str:
    """The `Idempotency-Key` of one part of one channel post; the same every time."""
    return f"taaada-{channel}-{message_id}-{part}"


class MastodonError(Exception):
    """Why a call failed. It holds no token and no raw answer, and no `httpx` error is chained
    to it, because those carry request details.

    `status` is the HTTP status, or None when there was no answer. `reason` is the server's
    `error` text, cut short, or the type of a network failure. `retryable` is True when waiting
    can help (no answer, 5xx, 429). `retry_after` is the seconds the server asked to wait, if it
    said so on a retryable failure.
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


@dataclass(frozen=True)
class MediaLimits:
    """The largest file in bytes the server takes as a photo and as a video (a GIF); None when
    the server did not say, which means "not checked here"."""

    image: int | None = None
    video: int | None = None


class PictureRefusedError(MastodonError):
    """The server refuses the picture for good (a 4xx other than 429 on the upload or while it
    is processed). Repeating it changes nothing; the post can go without the picture. Any other
    `MastodonError` from an upload is "not yet possible"."""


def _positive_int(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _json_object(response: httpx.Response) -> dict[str, object] | None:
    try:
        data = response.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _in_utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


class MastodonClient:
    """Asks a Mastodon server for its limit and posts statuses, with an `httpx.Client`, the
    server's address (`https://host`) and a token that may write statuses."""

    def __init__(
        self,
        http: httpx.Client,
        base_url: str,
        token: str,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = http
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._now = now
        self._sleep = sleep

    def __repr__(self) -> str:
        return "MastodonClient(...)"

    def _send(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        body: dict[str, object] | None,
        *,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        form: dict[str, str] | None = None,
        picture: bool = False,
    ) -> httpx.Response:
        """One request; the answer when its status is below 400. Everything else is raised
        outside the `except`, so nothing is chained. No redirect is followed, because the
        request carries the token. `picture` marks a request about an upload, whose refusal is
        a `PictureRefusedError`."""
        all_headers = dict(headers)
        if self._token:
            all_headers = {"Authorization": f"Bearer {self._token}", **headers}
        failure: str
        try:
            response = self._http.request(
                method,
                f"{self._base_url}{path}",
                headers=all_headers,
                json=body,
                files=files,
                data=form,
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except Exception as error:
            failure = type(error).__name__
        else:
            if response.status_code < 400:
                return response
            raise self._refusal(response, picture)
        raise MastodonError(f"could not reach Mastodon: {failure}", reason=failure, retryable=True)

    def _clean(self, text: str) -> str:
        hidden = text.replace(self._token, "[token]") if self._token else text
        return " ".join(hidden.split())[:REASON_LIMIT]

    def _refusal(self, response: httpx.Response, picture: bool) -> MastodonError:
        status = response.status_code
        data = _json_object(response)
        said = data.get("error") if data is not None else None
        reason = (self._clean(said) or None) if isinstance(said, str) else None
        retryable = status == 429 or status >= 500
        kind = PictureRefusedError if picture and not retryable else MastodonError
        return kind(
            f"Mastodon answered {status}" + (f": {reason}" if reason else ""),
            status=status,
            reason=reason,
            retryable=retryable,
            retry_after=self._wait(response) if retryable else None,
        )

    def _wait(self, response: httpx.Response) -> float | None:
        """Seconds to wait: `Retry-After` (seconds or a date), else `X-RateLimit-Reset` (a
        timestamp); None when neither can be read."""
        after = response.headers.get("Retry-After")
        if after is not None:
            if re.fullmatch(r"[0-9]+", after.strip()):
                return float(after)
            try:
                return self._until(_in_utc(parsedate_to_datetime(after)))
            except ValueError, TypeError:
                pass
        reset = response.headers.get("X-RateLimit-Reset")
        if reset is not None:
            try:
                return self._until(_in_utc(datetime.fromisoformat(reset.strip())))
            except ValueError:
                pass
        return None

    def _until(self, moment: datetime) -> float:
        return max(0.0, (moment - self._now()).total_seconds())

    def max_characters(self) -> int:
        """The characters one status may hold on this server; 500 when it does not say.

        Raises `MastodonError` when the server cannot be asked.
        """
        response = self._send("GET", "/api/v2/instance", {}, None)
        data = _json_object(response)
        configuration = data.get("configuration") if data is not None else None
        statuses = configuration.get("statuses") if isinstance(configuration, dict) else None
        limit = statuses.get("max_characters") if isinstance(statuses, dict) else None
        if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0:
            return limit
        return DEFAULT_MAX_CHARACTERS

    def media_limits(self) -> MediaLimits:
        """The file sizes this server takes, each None when the server does not say.

        Raises `MastodonError` when the server cannot be asked.
        """
        response = self._send("GET", "/api/v2/instance", {}, None)
        data = _json_object(response)
        configuration = data.get("configuration") if data is not None else None
        media = configuration.get("media_attachments") if isinstance(configuration, dict) else None
        if not isinstance(media, dict):
            return MediaLimits()
        return MediaLimits(
            image=_positive_int(media.get("image_size_limit")),
            video=_positive_int(media.get("video_size_limit")),
        )

    def _unexpected(self, response: httpx.Response) -> MastodonError:
        return MastodonError(
            f"unexpected answer from Mastodon (HTTP {response.status_code})",
            status=response.status_code,
            retryable=True,
        )

    def upload_picture(self, data: bytes, kind: PictureKind, description: str | None = None) -> str:
        """Upload a photo or a GIF (its MP4) with its alternative text, if any; the id to give
        to `post`, once the server has the file ready.

        Raises `PictureRefusedError` when the server refuses the picture for good, and a plain
        `MastodonError` (`retryable`) when it is not possible yet: no answer, 5xx, 429, an answer
        that cannot be used, or processing for more than 2 minutes. No error holds the token,
        the file or a raw answer.
        """
        name, content_type = FILES[kind]
        response = self._send(
            "POST",
            "/api/v2/media",
            {},
            None,
            files={"file": (name, data, content_type)},
            form={"description": description} if description else None,
            picture=True,
        )
        media_id = (_json_object(response) or {}).get("id")
        if response.status_code not in (200, 202):
            raise self._unexpected(response)
        if not isinstance(media_id, str) or MEDIA_ID.fullmatch(media_id) is None:
            raise self._unexpected(response)
        if response.status_code == 202:
            self._await_processing(media_id)
        return media_id

    def _await_processing(self, media_id: str) -> None:
        started = self._now()
        while True:
            self._sleep(POLL_EVERY)
            response = self._send("GET", f"/api/v1/media/{media_id}", {}, None, picture=True)
            if response.status_code == 200:
                return
            if response.status_code != 206:
                raise self._unexpected(response)
            if (self._now() - started).total_seconds() >= POLL_FOR:
                raise MastodonError(
                    "Mastodon was still processing the picture after 2 minutes",
                    reason="processing took longer than 2 minutes",
                    retryable=True,
                )

    def post(
        self,
        text: str,
        in_reply_to: str | None,
        idempotency_key: str,
        media_id: str | None = None,
    ) -> str:
        """Post `text` as a public status, a reply to `in_reply_to` if given; the new status's id.

        With `media_id` (from `upload_picture`) the status carries that picture, and when `text`
        is empty it has no `status` field at all. The key is made of the post alone, so a repeat
        within the hour returns the first status instead of posting again, whatever upload it
        names. Raises `MastodonError`, which holds no token.
        """
        body: dict[str, object] = {"status": text, "visibility": "public"}
        if media_id is not None:
            body["media_ids"] = [media_id]
            if not text:
                del body["status"]
        if in_reply_to is not None:
            body["in_reply_to_id"] = in_reply_to
        response = self._send(
            "POST", "/api/v1/statuses", {"Idempotency-Key": idempotency_key}, body
        )
        data = _json_object(response)
        status_id = data.get("id") if data is not None else None
        if isinstance(status_id, str) and status_id:
            return status_id
        raise MastodonError(
            f"unexpected answer from Mastodon (HTTP {response.status_code})",
            status=response.status_code,
        )
