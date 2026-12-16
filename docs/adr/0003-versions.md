# ADR 0003: Versions

- Status: accepted
- Date: 2026-12-10
- Decided by: owner

## Context

The owner's principle: the newest stable release that every core dependency supports, checked on
the web on Day 1. The stack is Python 3.14 from Rocky Linux's package, uv, ruff, pytest, `httpx`
and `regex` ([ADR 0002](0002-stack.md)). Every package below declares support for Python 3.14.

## Options

Most components have one newest stable release. Three points were a choice, and the owner asked
two questions that reopened ADR 0002 for a moment.

- **Standing in for the three services in tests:** `pytest-httpx` 0.36.2 requires
  `httpx==0.28.*` and cannot be installed with 0.29. `respx` 0.23.1 allows 0.29 by its metadata;
  nobody has confirmed that it works. `httpx` has its own `MockTransport`.
- **Type checking:** mypy 2.4.1; `ty` 1.3.0, stable only since 2026-12-01 and with breaking
  changes in 1.3.0; or none, as in Stickler and `infra`.
- **Build backend:** `uv_build`, which comes with uv and shares its version, or `hatchling`
  1.33.0, which Stickler uses.
- **Rust instead of Python,** asked by the owner to save resources: an estimated 5 to 10 MB of
  memory instead of 40 to 60 MB and no measurable difference in processor time, against a
  runtime the nightly update does not patch, minutes of compiling in every CI run, and a
  scaffold from nothing. Not chosen.
- **`urllib` instead of `httpx`,** offered by Claude to save memory (an estimated 20 to 30 MB)
  and four dependencies. `urllib` has no timeout unless every call sets one, and the form upload
  Mastodon wants for pictures would be written by hand. The owner asked which is less
  error-prone and chose `httpx`.

## Decision

"dann httpx, der Rest passt so"

| Component | Version | Released |
|---|---|---|
| Python on the server | 3.14.10 (Rocky Linux package `python3.14-3.14.10-1.el10_3`) | – |
| Python for development and CI | 3.14.10, the server's version (see the note below) | 2026-10-25 |
| uv | 0.13.14 | 2026-12-10 |
| Build backend `uv_build` | 0.13.14 | 2026-12-10 |
| httpx | 0.29.0 | 2026-11-26 |
| regex | 2026.12.10 | 2026-12-10 |
| ruff | 0.17.7 | 2026-12-10 |
| mypy | 2.4.1 | 2026-10-28 |
| pytest | 9.2.0 | 2026-10-27 |
| pytest-cov | 7.1.0 | 2026-03-21 |
| coverage | 7.18.0 | 2026-11-29 |
| mutmut | 3.10.0 | 2026-12-02 |
| types-regex (added 2026-12-10, see below) | 2026.12.8.20261209 | 2026-12-09 |
| gitleaks | 8.30.1 | 2026-03-21 |
| `actions/checkout` | v7.0.1, `3d3c42e5aac5ba805825da76410c181273ba90b1` | 2026-07-20 |
| `astral-sh/setup-uv` | v10.4.2, `36300bab3f61b84e19f32b6bd26b7897f3c7e951` | 2026-12-03 |
| CI runner | `ubuntu-26.04` | – |

The release dates of the Python packages are the first upload times on PyPI.

Note on Python, found while building the scaffold on 2026-12-10: the owner agreed to 3.14.11 for
development and CI. uv 0.13.13 (2026-12-04) is older than 3.14.11 (2026-12-08) and cannot install
it ("No interpreter found for Python 3.14.11"). `.python-version` therefore pins 3.14.10, the
newest 3.14 this uv offers and the version the server runs. It moves on with the next uv update.

The tests stand in for the three services with `httpx.MockTransport`; no mock package.

Added on 2026-12-10, the owner's word "aufnehmen": `types-regex`, the type stubs for `regex`
from typeshed (Apache-2.0, a development dependency only, written for `regex==2026.12.8`).
`regex` ships no types, and without the stubs `mypy --strict` could only be kept quiet by
loading the package in a roundabout way. Source: https://pypi.org/pypi/types-regex/json.

The code is written against these API versions:

- Telegram Bot API 10.5 (2026-11-22)
- Mastodon 5.0.0 (2026-12-02), which mastodon.social runs
- Bluesky: the lexicons `app.bsky.feed.post` (text: 300 graphemes and 3000 bytes) and
  `app.bsky.embed.images` (up to 4 images, 2,000,000 bytes each), read from
  `bluesky-social/bsky`

## Consequences

- uv pins Python and every package in the repository (`pyproject.toml` with exact versions,
  `uv.lock`, `.python-version`, `required-version` for uv itself).
- `httpx` 0.29.0 needs `anyio`, `certifi`, `httpcore` 1.x and `idna`; the lockfile pins them
  (on 2026-12-10: anyio 4.16.0, certifi 2026.11.20, httpcore 1.0.9 with h11 0.16.0, idna 3.21).
- The server runs the Python that Rocky Linux ships, today 3.14.10; development and CI run
  the same 3.14.10 until uv offers a newer one. The nightly update moves the server on its own.
  The code uses nothing that needs a particular 3.14.x.
- If `MockTransport` turns out not to be enough for the tests, that is a question for the owner,
  not a reason to add `respx` silently.
- mypy runs in the fast tier. It is new for the owner's projects; its strictness is set in the
  scaffold and written into `CONSTRAINTS.md`.
- The relay's service gets fixed limits for memory and processor in its systemd unit. The real
  use is measured at the first roll-out and written down; the estimate is 40 to 60 MB of memory
  and next to no processor time.
- Bluesky's limit of 2,000,000 bytes per image is below what Telegram delivers (up to 20 MB).
  What happens to a picture that is too large belongs to the spec.
- The versions are checked again before every release; an update is its own commit.

## Sources

All read on 2026-12-10.

- https://pypi.org/pypi/httpx/json, and the same address for httpcore, h11, certifi, idna, anyio,
  regex, pytest, pytest-cov, coverage, pytest-httpx, respx, mutmut, mypy, ty, ruff, uv, uv-build,
  hatchling
- https://github.com/encode/httpx/blob/master/CHANGELOG.md (0.29.0, 26 November 2026)
- https://www.python.org/downloads/ (3.14.11, 2026-12-08)
- https://dl.rockylinux.org/pub/rocky/10/AppStream/x86_64/os/Packages/p/
- https://api.github.com/repos/actions/checkout/releases/latest
- https://api.github.com/repos/astral-sh/setup-uv/releases/latest
- https://api.github.com/repos/gitleaks/gitleaks/releases/latest
- https://github.com/actions/runner-images (`ubuntu-latest` is Ubuntu 26.04)
- https://api.github.com/repos/mastodon/mastodon/releases and
  https://mastodon.social/api/v2/instance
- https://core.telegram.org/bots/api-changelog
- https://raw.githubusercontent.com/bluesky-social/bsky/main/lexicons/app/bsky/feed/post.json and
  `.../app/bsky/embed/images.json` (read through a summarising tool; read the raw files before
  the code relies on the numbers)

Update on 2026-12-11: uv and `uv_build` 0.13.13 → 0.13.14 (released 2026-12-10; the owner's
Homebrew updated uv, and `required-version` stopped every command). A patch release: fixes and
small enhancements, nothing that changes how this project builds or locks. Python stays at
3.14.10, the version the server runs. Source: https://github.com/astral-sh/uv/releases/tag/0.13.14
(read 2026-12-11).

Update on 2026-12-11, the owner: an update of uv must not block. Homebrew updates uv on his
computer on its own, and the exact `required-version` stopped every command (here once, in
`infra` twice). `required-version` is now a minimum (`>=0.13.14`); a newer uv just runs. CI and
the release workflow keep one exact version, raised in a commit of its own.

Checked again before release 2, on 2026-12-11 (PyPI and the projects' pages, read that day):
`regex` 2026.12.8 → 2026.12.10 (released 2026-12-10; fixes a crash in `Match.span()` and two
hangs), `ruff` 0.17.6 → 0.17.7 (2026-12-10), `hypothesis` 6.170.40 → 6.171.0 (2026-12-11).
`types-regex` stays at 2026.12.8.20261209, still the newest. Everything else was the newest
already: httpx 0.29.0, mypy 2.4.1, pytest 9.2.0, pytest-cov 7.1.0, coverage 7.18.0, mutmut
3.10.0, uv 0.13.14, gitleaks 8.30.1, actions/checkout v7.0.1, astral-sh/setup-uv v10.4.2.

Checked again before release 3, on 2026-12-16 (PyPI and GitHub releases, read that day), no pin
changed: uv and `uv_build` 0.13.14 → 0.13.16 (0.13.15 on 2026-12-12, 0.13.16 on 2026-12-16;
bug fixes, enhancements and new Python builds, no security fix named in the notes) and
`hypothesis` 6.171.0 → 6.177.0 (2026-12-16; features and bug fixes in 6.172.0 to 6.177.0, no
security fix in the changelog). Everything else was the newest already: httpx 0.29.0, regex 2026.12.10,
ruff 0.17.7, mypy 2.4.1, pytest 9.2.0, pytest-cov 7.1.0, coverage 7.18.0, mutmut 3.10.0,
types-regex 2026.12.8.20261209, gitleaks 8.30.1, actions/checkout v7.0.1, astral-sh/setup-uv
v10.4.2. Python 3.14.11 (2026-12-08) is out; the pin stays at 3.14.10, the version the server
runs.
