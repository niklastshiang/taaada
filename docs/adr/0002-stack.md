# ADR 0002: Stack

- Status: accepted
- Date: 2026-12-10
- Decided by: owner

## Context

Taaada is a service without a user interface ([ADR 0001](0001-what-it-is-and-where-it-runs.md)),
so the principle *More than one OS* (Flutter) does not apply. The relay runs unattended on the
owner's server (Rocky Linux 10.3, hardened, nightly `dnf-automatic`) and holds credentials. It
talks to three HTTP APIs, a few calls each, and has to count graphemes, because Bluesky limits a
post to 300 of them. The owner's other projects (Stickler, `infra`) use Python with uv, ruff and
pytest, and have a floor guard and mutation tests for it.

## Options

**Language and where its runtime comes from**

- **A: Python 3.14 from Rocky's package `python3.14`.** The nightly update patches the runtime
  without anyone acting. Red Hat supports the stream until May 2029. Counting graphemes needs
  the package `regex`. The tools are the ones the owner's projects already use.
- **B: Python 3.15, brought to the server by uv.** The newest Python (3.15.3), supported until
  October 2031, and it counts graphemes itself (`unicodedata.iter_graphemes`, new in 3.15). But
  the runtime on the server is patched only when Taaada is rolled out again.
- **C: Go 1.27.** One binary and no runtime on the server. It is patched only by building and
  rolling out again. Counting graphemes needs `uniseg`, whose last release is from February
  2024. The scaffold (check tiers, floor guard) would start from nothing.

**Talking to Telegram, Mastodon and Bluesky**

- Direct HTTP calls with `httpx`: three to four calls per service.
- One library per service: three more dependencies to check before every release.
  `python-telegram-bot` 22.8 covers Bot API 10.0 while the current one is 10.5; `atproto`
  0.0.75 is a community project; `Mastodon.py` 2.4.0 is current.
- Python's own `urllib`: no dependency at all, more code of our own for file uploads.

Claude recommended A with direct HTTP calls through `httpx`.

## Decision

"ja" to option A as Claude put it:

- Python 3.14 from Rocky Linux's package `python3.14`, with uv, ruff and pytest.
- Direct HTTP calls with `httpx`; no library for Telegram, Mastodon or Bluesky.
- `regex` for counting graphemes.
- One Python package for both halves: the announcing workflow calls the same package the relay
  is made of.
- An Ansible role in the repository `infra` installs one named version of Taaada, checked by its
  hash, and sets up the systemd service.

## Consequences

- 3.14 is the newest Python Rocky Linux 10 packages, so the principle *Runtime versions* holds:
  the server's system is a core dependency. No ADR for a deviation.
- The dependencies inside Taaada's virtual environment (`httpx`, `regex` and what they pull in)
  are not patched by the nightly update. They are checked before every release, as the
  principle says, and a security fix in one of them is a release of its own.
- `httpx` 0.29.0 is classified "4 - Beta" on PyPI; its previous stable release is from December
  2024. If it turns out to be a problem, `urllib` is the way back, and the HTTP calls sit behind
  one module so that only this module changes.
- The requests and responses of the three APIs are written by hand. Each call gets a test
  against a recorded or documented response, and the Bot API, Mastodon and Bluesky versions the
  code was written against are named in ADR 0003.
- The relay's code must not use anything newer than Python 3.14. When Rocky packages a newer
  Python, `regex` can give way to `unicodedata.iter_graphemes`.
- Rolling out changes the repository `infra`: a new role, a service user, a place for the three
  credentials. That is a task in `infra` with its own rules, not part of this repository. Taaada
  publishes what the role installs (a wheel on a GitHub release, with its hash).
- The announcing workflow needs Python 3.14 on the runner and installs the same package.

## Sources

All read on 2026-12-10.

- https://dl.rockylinux.org/pub/rocky/10/AppStream/x86_64/os/Packages/p/
  (`python3.14-3.14.10-1.el10_3`)
- https://access.redhat.com/support/policy/updates/rhel-app-streams-life-cycle
  (Python 3.14 on RHEL 10: May 2026 to May 2029)
- https://devguide.python.org/versions/
- https://www.python.org/downloads/ (3.15.3 and 3.14.11, both 2026-12-08)
- https://docs.python.org/3.15/library/unicodedata.html (`iter_graphemes`, added in 3.15)
- https://go.dev/doc/devel/release (go1.27.5, 2026-12-08)
- https://pkg.go.dev/github.com/rivo/uniseg (v0.4.7, 2024-02-08)
- https://pypi.org/project/httpx/ (0.29.0, 2026-11-26)
- https://pypi.org/project/regex/ (2026.12.8)
- https://pypi.org/project/python-telegram-bot/ (22.8, 2026-06-12)
- https://pypi.org/project/atproto/ (0.0.75, 2026-11-14)
- https://pypi.org/project/Mastodon.py/ (2.4.0, 2026-11-23)
- https://core.telegram.org/bots/api-changelog (Bot API 10.5, 2026-11-22)
