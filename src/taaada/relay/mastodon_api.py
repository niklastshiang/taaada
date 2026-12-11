"""A small client for the Mastodon API: the length limit of a server and one status per call.

The client makes one attempt per call. Whether and when to try again is for the caller; the
error says whether waiting can help and for how long the server asked to wait.
"""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

TIMEOUT = 30.0
"""Seconds every request may take, for each of connecting, writing, reading and the pool."""

DEFAULT_MAX_CHARACTERS = 500
"""What Mastodon allows when a server does not say otherwise."""

REASON_LIMIT = 200
"""Characters of the server's `error` text that an exception keeps."""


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
    ) -> None:
        self._http = http
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._now = now

    def __repr__(self) -> str:
        return "MastodonClient(...)"

    def _send(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        body: dict[str, object] | None,
    ) -> httpx.Response:
        """One request; the answer when its status is below 400. Everything else is raised
        outside the `except`, so nothing is chained."""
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
                timeout=TIMEOUT,
            )
        except Exception as error:
            failure = type(error).__name__
        else:
            if response.status_code < 400:
                return response
            raise self._refusal(response)
        raise MastodonError(f"could not reach Mastodon: {failure}", reason=failure, retryable=True)

    def _clean(self, text: str) -> str:
        hidden = text.replace(self._token, "[token]") if self._token else text
        return " ".join(hidden.split())[:REASON_LIMIT]

    def _refusal(self, response: httpx.Response) -> MastodonError:
        status = response.status_code
        data = _json_object(response)
        said = data.get("error") if data is not None else None
        reason = (self._clean(said) or None) if isinstance(said, str) else None
        retryable = status == 429 or status >= 500
        return MastodonError(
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

    def post(self, text: str, in_reply_to: str | None, idempotency_key: str) -> str:
        """Post `text` as a public status, a reply to `in_reply_to` if given; the new status's id.

        The key makes a repeat within the hour return the first status instead of posting again.
        Raises `MastodonError`, which holds no token.
        """
        body: dict[str, object] = {"status": text, "visibility": "public"}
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
