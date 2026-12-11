# Spec: `rollout`, version 2 (approved by the owner, 2026-12-11)

`taaada relay` runs as a service on the owner's server, installed and kept up to date by the
same command that sets up the server (`infra`). The decisions it rests on: ADR 0001 (the relay
is a small service on the owner's server, long polling, no open port), ADR 0002 (Python 3.14
from Rocky Linux's package), and the owner's word on Claude's proposal (2026-12-11).

## Objective

The owner writes in `@tshia_ng`; the service on his server relays it. He installs it, updates
it and rolls it back with the command he already runs for the server, and nothing else. The
service holds the credentials for Mastodon and Bluesky and nothing on the server can read them
but root and the service. When it stops, he hears it from the watcher that already exists.

## The parts

1. **The wheel on the release (this repository).** When a release is published, a workflow
   builds Taaada's wheel with `uv build` and attaches it to the release together with
   `requirements.txt` (the hash-pinned dependencies, as `announce-release` already uses) and
   `SHA256SUMS` for both. The workflow holds no secret and writes nothing but the release's
   files (`contents: write` on that job only).
2. **The role `taaada` (repository `infra`).** It installs one named release:
   - the package `python3.14` from Rocky Linux; the nightly update patches it;
   - a system user `taaada` without a login shell and without a home;
   - the release's `requirements.txt` and wheel, downloaded and checked against the SHA-256
     sums written in `infra` (not against the release's `SHA256SUMS`, which only helps write
     them down), into a virtual environment `/opt/taaada/<release>`, with
     `pip install --require-hashes --no-deps`; `/opt/taaada/current` points to it;
   - the settings and secrets in `/etc/taaada/env` (root, `0600`), read by systemd;
   - the units `taaada.service` and `taaada-dry-run.service`.
   A new release is a change of three values in `infra` (the release and two sums) and a run of
   the command; the state stays. Going back is the same with the earlier values.
3. **The service.** `taaada.service` runs `/opt/taaada/current/bin/taaada relay` as `taaada`,
   with `TAAADA_STATE=/var/lib/taaada/state.json` in a state directory only it can read. It
   starts after the network, restarts 30 s after a failure, and on stop gets 90 s to finish the
   step it is in (a long poll lasts up to 60 s). Its log goes to the journal.

## The service's limits

The service opens no port and needs nothing but outbound HTTPS. systemd keeps it to that:
`ProtectSystem=strict` (it writes only its state directory), `ProtectHome`, `PrivateTmp`,
`PrivateDevices`, `NoNewPrivileges`, no capabilities, the kernel and control groups protected,
`RestrictAddressFamilies` to IPv4, IPv6 and Unix sockets, `SystemCallFilter=@system-service`,
`MemoryMax=256M`. `systemd-analyze security taaada.service` rates it "OK" or better; the
machine test fails otherwise. The role passes the server's CIS checks like every other role
(infra, ADR 0006).

## Settings and secrets

| Value | Where it comes from |
|---|---|
| `TELEGRAM_CHANNEL` `@tshia_ng`, `MASTODON_URL` `https://mastodon.social`, `BLUESKY_HANDLE` `niklastshiang.bsky.social` | the role's defaults in `infra`; public |
| `TELEGRAM_BOT_TOKEN` (the bot `@taaada_bot` that announces releases in the channel: one bot, so it never sees its own posts), `TELEGRAM_OWNER_ID`, `MASTODON_TOKEN`, `BLUESKY_APP_PASSWORD` | the owner's `~/.config/infra/secrets.yml` (mode `0600`), which the watcher already uses, as `taaada_*` keys |

As with the watcher: without these keys the role installs everything and leaves the service
off, and the run says so; a secrets file others can read stops the run. Each task that handles
a secret logs nothing (`no_log`). The repository `infra` holds none of them.

## Turning it on

The role has a switch, `taaada_enabled`, off by default.

1. With the secrets in place and the switch off, the owner runs the command, then
   `systemctl start taaada-dry-run` and `journalctl -u taaada-dry-run`: the dry run on the
   server, against `@tshia_ng`, with the real credentials loaded. It posts nothing and confirms
   nothing; it shows that the bot reaches the channel and Mastodon's limit can be read.
2. The owner turns the switch on and runs the command again; the service starts.
3. He writes one real post. It appears on Mastodon and Bluesky as the dry run showed.

## Before the first start (in `relay`)

A post that waits on a network lives in memory and in Telegram, which keeps an update for 24
hours; the loop gives up after 24 hours. A restart late in a long outage could then find the
post gone and drop it without a report. So the state keeps the blocks of every post until both
networks are done with it (owner, 2026-12-11; a task in `relay` before the release that the
role installs first).

## Success criteria

Automatic (in `infra`'s machine test, against its Rocky Linux test machine):

- Without the `taaada_*` secrets the role installs the release and the service stays off; the
  run says so.
- With dummy secrets and the switch on, `taaada.service` is active, runs as `taaada`, can
  write only `/var/lib/taaada`, and `/etc/taaada/env` is `0600 root`.
- A wheel whose sum does not match stops the run before anything is installed.
- `systemd-analyze security` rates the service "OK" or better; the CIS scan is as green as
  before.

Automatic (here): the workflow attaches the wheel, `requirements.txt` and `SHA256SUMS` to a
release, and the sums match the files (a test of the workflow file, as for
`announce-release.yml`).

By hand: the three steps of *Turning it on*, on the real server.

## Out of scope

- A container, or uv on the server: the system's Python and a virtual environment suffice.
- Updating itself: the owner rolls out each release with the command, as everything else on
  the server.
- A second server, or running the relay anywhere else.

## Open

None for now. The owner's Telegram id is still to be read from his first message to
`@taaada_bot`.
