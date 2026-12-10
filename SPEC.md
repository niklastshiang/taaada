# Spec: Taaada

This file is the index. Taaada is built module by module; each module has its own spec,
`SPEC-<module>.md`, written and approved before its code. What Taaada is for:
[docs/intent/0001-taaada.md](docs/intent/0001-taaada.md). The Day 1 decisions:
[docs/adr/](docs/adr/).

## Capability map

Approved by the owner on 2026-12-10 ("passt").

| Module id | Responsibility | Depends on | Spec |
|---|---|---|---|
| `split` | Split a text into parts under a network's limit, count graphemes, find links. Pure logic, no network. | – | not written yet |
| `telegram` | Calls to the Bot API: send a message, fetch updates, load a file. | – | not written yet |
| `announce-release` | A release becomes a message in the channel. Runs in GitHub Actions in the project's repository. | `split`, `telegram` | not written yet |
| `relay` | The owner's channel posts go to Mastodon and Bluesky as text, long ones as a thread. A service with long polling. | `split`, `telegram` | not written yet |
| `rollout` | The wheel on a GitHub release, the role in `infra`, the systemd service with its limits. | `relay` | not written yet |
| `pictures` | Relay the pictures of channel posts; settles alternative text and Bluesky's limit of 2,000,000 bytes. | `relay` | not written yet |
| `announce-blog` | A new blog post on tshia.ng becomes a message in the channel. | `telegram` | not written yet |

Module ids are stable; a task is named by its module and a number within it (`relay-3`).

## Build order and versions

`split`, `telegram` → `announce-release` → `relay` → `rollout` → `pictures` → `announce-blog`

| Version | Modules | What the owner gets |
|---|---|---|
| 1 | `split`, `telegram`, `announce-release` | A release of Stickler appears in the channel on its own. |
| 2 | `relay`, `rollout` | What he writes in the channel appears on Mastodon and Bluesky. |
| 3 | `pictures` | Pictures are relayed too. |
| 4 | `announce-blog` | A new blog post appears in the channel on its own. |

Announcing comes first because it is the smallest part with a real result: it needs no server
and no change to `infra`. It also settles what relaying depends on, on a real channel: whether
the bot is told about its own posts, and whether the environment secret is out of reach for
anything but a release tag (ADR 0001). The price, which the owner accepted: his main aim, to
write once and copy nothing, arrives with version 2.

## Open, per module

- `announce-release`: the channel's address; what a message holds and what happens to release
  notes longer than Telegram's 4096 characters; which repositories announce in version 1.
  Settled (owner, 2026-12-10): a message is in the language of its source and nothing is
  translated; the release notes are usually English, "das passt so".
- `relay`: how the relay tells the bot's posts from the owner's; edits (the intent rules out
  following deletions and says nothing about edits).
- `pictures`: alternative text, which Telegram does not have; a picture over Bluesky's limit.
- `announce-blog`: how Taaada learns of a new post.
