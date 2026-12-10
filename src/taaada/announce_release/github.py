"""A small client for the two calls to GitHub that announcing a release needs."""

import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx

API = "https://api.github.com"
API_VERSION = "2026-03-10"
"""The REST API version, from https://docs.github.com/en/rest/about-the-rest-api/api-versions
(the latest, read on 2026-12-10)."""
USER_AGENT = "taaada"
TIMEOUT = 30.0
"""Seconds every request may take, for each of connecting, writing, reading and the pool."""

REPOSITORY = re.compile(r"(?!\.{1,2}/)[A-Za-z0-9_.-]+/(?!\.{1,2}$)[A-Za-z0-9_.-]+")
"""`owner/name`: the characters GitHub allows in both, nothing else, and neither part is `.`
or `..`."""


class GitHubError(Exception):
    """What GitHub answered, or why it could not be asked. It holds no token and no raw body."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Release:
    """The fields of a release that an announcement needs."""

    tag: str
    name: str | None
    body: str
    """The release notes in Markdown; empty if the release has none."""
    url: str
    """The address of the release's page (`html_url`)."""
    prerelease: bool


def _check_repository(repository: str) -> None:
    if not REPOSITORY.fullmatch(repository):
        raise ValueError(f"the repository must be owner/name, not {repository!r}")


def _check_tag(tag: str) -> None:
    if not tag or {"", ".", ".."} & set(tag.split("/")):
        raise ValueError(f"the tag must be a name or a path of names, not {tag!r}")


class GitHubClient:
    """Reads releases and renders Markdown through GitHub's REST API, with an `httpx.Client`
    and, optionally, a token. Without a token only public data can be read, at a lower rate."""

    def __init__(self, http: httpx.Client, token: str | None) -> None:
        self._http = http
        self._token = token or None

    def __repr__(self) -> str:
        return "GitHubClient(...)"

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": USER_AGENT,
        }
        if self._token is not None:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _send(self, method: str, path: str, body: dict[str, str] | None) -> httpx.Response:
        """One request. No `httpx` error gets out: the failure is told by its type only, and it
        is raised outside the `except`, so that nothing is chained."""
        reason: str
        try:
            return self._http.request(
                method, f"{API}{path}", headers=self._headers(), json=body, timeout=TIMEOUT
            )
        except Exception as error:
            reason = type(error).__name__
        raise GitHubError(f"could not reach GitHub: {reason}")

    def _refusal(self, response: httpx.Response) -> GitHubError:
        """The error for an answer that is not a success: its status and GitHub's own message."""
        data = _json_object(response)
        message = data.get("message") if data is not None else None
        said = f"GitHub answered {response.status_code}"
        if isinstance(message, str):
            said = f"{said}: {self._without_token(message)}"
        return GitHubError(said, status=response.status_code)

    def _without_token(self, text: str) -> str:
        return text if self._token is None else text.replace(self._token, "[token]")

    def release_by_tag(self, repository: str, tag: str) -> Release:
        """The published release with this tag in `owner/name`.

        Raises `ValueError` for a repository or tag that is not well formed (before any
        request), and `GitHubError` for everything GitHub says or does not say.
        """
        _check_repository(repository)
        _check_tag(tag)
        path = f"/repos/{repository}/releases/tags/{quote(tag)}"
        response = self._send("GET", path, None)
        if response.status_code == 404:
            raise GitHubError(
                f"GitHub has no release with the tag {tag} in {repository}", status=404
            )
        if response.status_code != 200:
            raise self._refusal(response)
        release = _read_release(response)
        if release is None:
            raise GitHubError("unexpected answer from GitHub (HTTP 200)", status=200)
        return release

    def render_markdown(self, text: str, repository: str) -> str:
        """The HTML GitHub's release page shows for `text`: mode `gfm`, with the repository as
        context, so that `#12` and `@name` become links."""
        _check_repository(repository)
        body = {"text": text, "mode": "gfm", "context": repository}
        response = self._send("POST", "/markdown", body)
        if response.status_code != 200:
            raise self._refusal(response)
        return response.text


def _json_object(response: httpx.Response) -> dict[str, object] | None:
    """The JSON object in the answer, or None if the body is not one."""
    try:
        data = response.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _read_release(response: httpx.Response) -> Release | None:
    """The release in the answer, or None if the answer does not have the expected shape."""
    data = _json_object(response)
    if data is None:
        return None
    tag, name, body = data.get("tag_name"), data.get("name"), data.get("body")
    url, prerelease = data.get("html_url"), data.get("prerelease")
    if not (isinstance(tag, str) and isinstance(url, str) and isinstance(prerelease, bool)):
        return None
    if not isinstance(name, str | None) or not isinstance(body, str | None):
        return None
    return Release(tag, name, body or "", url, prerelease)
