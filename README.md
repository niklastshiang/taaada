<h1 align="center">
  <code>TAAADA://CHANNEL</code>
</h1>

<p align="center">
  <strong>Write once in a Telegram channel. It appears on Mastodon and Bluesky.</strong><br/>
  <em>Taaada: here is the result.</em>
</p>

<p align="center">
  Latest: <a href="https://github.com/niklastshiang/taaada/releases/tag/3">Release 3: Worth a thousand characters</a>
</p>

<p align="center">
  <a href="LICENSE"><img src="docs/badges/facts-license.svg" alt="license: MIT" /></a>
  <img src="docs/badges/facts-python.svg" alt="python 3.14" />
  <img src="docs/badges/facts-coverage.svg" alt="coverage" />
</p>

<p align="center">
  <img src="docs/badges/fun-burgers.svg" alt="burgers" />
</p>

<p align="center"><sub>Badges: <a href="scripts/badges.py">scripts/badges.py</a>, rendered with <a href="https://shieldcn.dev">shieldcn</a>.</sub></p>

<p align="center">
  <a href="#-what-is-this"><strong>What is this</strong></a> ·
  <a href="#-how-it-works">How it works</a> ·
  <a href="#-status">Status</a> ·
  <a href="#-build-it-yourself">Build it yourself</a> ·
  <a href="SPEC.md">Spec</a> ·
  <a href="docs/adr/">Decisions</a>
</p>

---

## `> WHAT IS THIS`

**Taaada** is for one person: its owner. A public Telegram channel is to be the only place where
he writes. Taaada has two jobs. Announcing works, and relaying has run on his server since
2026-12-11.

- **Relaying.** What he writes by hand in the channel also appears on his Mastodon and Bluesky
  accounts. A long text becomes a thread, not a cut-off post with a link.
- **Announcing.** A new major release of one of his projects, or a new blog post on
  [tshia.ng](https://tshia.ng), appears in the channel on its own, and only there.

People who want everything read the channel. People who follow him on Mastodon or Bluesky get
only what he wrote himself. Readers install nothing.

It is one person's setup, not a product. It is public to show how it is made.

---

## `> HOW IT WORKS`

Both jobs are one Python package, and they run in two places
([ADR 0001](docs/adr/0001-what-it-is-and-where-it-runs.md)):

| Job | Runs | Starts when |
|---|---|---|
| Announcing | in GitHub Actions, in the repository of the project that has the release | a release is published |
| Relaying | as a small service on the owner's server | he posts in the channel |

The relay asks Telegram for new posts itself, so the server opens no port for it. The channel's
bot token is a secret of a GitHub environment that only a release tag can reach. The Mastodon
and Bluesky credentials exist only on the server.

Taaada talks to the three services with plain HTTP calls and no library per service
([ADR 0002](docs/adr/0002-stack.md)).

---

## `> STATUS`

**Release 3: pictures are built.** A photo or a GIF in the channel now appears on Mastodon and
Bluesky too, under its text, with the alternative text from an `Alt:` line at the end of the
caption (one picture per post; of an album only the first). A post whose picture is too large
or refused goes out without it, and the bot tells the owner. The state file becomes
version 3, which release 2 cannot read. `taaada relay --dry-run` shows the picture for each
network; on a test channel the owner's own photo, GIF and albums were looked at on 2026-12-16.
The server still runs release 2 until the rollout, so no picture has gone to the real accounts
yet.

**Release 2: relaying.** `taaada relay` reads the channel by long polling and posts
each new post to Mastodon and Bluesky: a long post becomes a thread with `(1/3)` at the end of
each part, a hidden link stays hidden on Bluesky and is written out on Mastodon, hashtags work
on both. Forwards, edits and the bot's own posts are not relayed. When a network fails, it tries
again for a day and tells the owner in a private message. `taaada relay --dry-run` shows what it
would post and posts nothing; on a test channel its parts were approved by the owner. It runs
on the owner's server since 2026-12-11, installed by the role in `infra` (`SPEC-rollout.md`) from
the wheel each release carries. Until release 3 a picture was relayed as its caption only.

**Since release 1, announcing works.** A project of the owner calls Taaada's reusable workflow
when it publishes a release. Only major releases are announced; a minor one (`v3.1`) is skipped
(2026-12-29, [ADR 0007](docs/adr/0007-release-numbering.md)). Since release 2 only the release's title and the first paragraph
of its notes appear in the channel, linked to the release; the rest stays on the release page.
Säksiboii's release 5 was the first announced on its own.

The two steps are also commands. `prepare` posts nothing; `send` posts to the channel it is given.

```console
uv run taaada --help
uv run taaada announce-release prepare --repository niklastshiang/stickler --tag v17 --project Stickler
uv run taaada announce-release send --channel <id or @name>   # reads TELEGRAM_BOT_TOKEN from the environment
uv run taaada relay --dry-run   # reads TELEGRAM_BOT_TOKEN, TELEGRAM_CHANNEL and MASTODON_URL
```

A project calls the workflow like this
([`SPEC-announce-release.md`](SPEC-announce-release.md) has the details). The caller's
environment `announce` holds the two secrets:

```yaml
# .github/workflows/announce.yml in the announcing project
on:
  release:
    types: [published]
jobs:
  announce:
    permissions:
      contents: read
      actions: read
    uses: niklastshiang/taaada/.github/workflows/announce-release.yml@<full commit sha>
    with:
      project: Stickler
    secrets:
      TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}
      TELEGRAM_CHANNEL: ${{ secrets.TELEGRAM_CHANNEL }}
```

Next: the rollout of release 3 on the server, then one real post with a photo and one with a GIF
([`SPEC-pictures.md`](SPEC-pictures.md)). Version 1 is done: releases of saeksiboii, Stickler
and Tiggidy Taggidy (from `v6`) appeared in the channel on their own, the last one on
2026-12-15.

The plan, in four versions ([`SPEC.md`](SPEC.md)):

- [x] **Version 1:** a release appears in the channel on its own
- [x] **Version 2:** what the owner writes in the channel appears on Mastodon and Bluesky
- [ ] **Version 3:** pictures are relayed too (built and in release 3; open until the server runs it)
- [ ] **Version 4:** a new blog post appears in the channel on its own

---

## `> BUILD IT YOURSELF`

You need [uv](https://docs.astral.sh/uv/) 0.13.14 and
[gitleaks](https://github.com/gitleaks/gitleaks) 8.30.1. uv installs Python 3.14 and every
package at the pinned version.

```console
git clone https://github.com/niklastshiang/taaada.git
cd taaada
git config core.hooksPath .githooks   # the pre-commit hook; every clone needs it
uv sync --locked
uv run taaada --version
scripts/check.sh fast                 # after every change
scripts/check.sh task                 # before every commit
scripts/check.sh full                 # what CI runs, with mutation testing
```

---

## `> ORIGIN`

<p align="center">
  <img src="docs/badges/origin-built-with.svg" alt="built with Claude Code" />
  <img src="docs/badges/origin-code.svg" alt="code: 100% AI" />
  <img src="docs/badges/origin-decisions.svg" alt="decisions: 100% human" />
  <img src="docs/badges/origin-ai-cost.svg" alt="AI cost at API prices" />
  <img src="docs/badges/origin-tokens.svg" alt="tokens used" />
</p>

Claude (Anthropic) writes all the code, tests and documentation, in Claude Code. Claude hands
the coding to smaller, cheaper AI models, briefs them and reviews their work. The owner makes
every decision: what Taaada does, where it runs, which tools it uses, what a check allows.

<details>
<summary><b>How the code is kept honest</b>: four rules the repository enforces</summary>

- **Specification first, then code.** What gets built is in [`SPEC.md`](SPEC.md), every decision
  in [`docs/adr/`](docs/adr/), written before the code that depends on it.
- **Tests first** and a minimum coverage of 85%. Mutation testing changes the code in small
  ways, and the tests have to catch 95% of those changes.
- **A floor guard checks every diff.** It triggers when checks are silenced, tests are skipped or
  limits are lowered. Such a commit is blocked, see [`CONSTRAINTS.md`](CONSTRAINTS.md).
- **Types are checked strictly** (`mypy --strict`), because the requests to the three services
  are written by hand.

A pre-commit hook and CI run the same checks, and a secrets scan covers every commit.

</details>

<details>
<summary><b>What the AI cost</b>: recorded per computer, from the first commit</summary>

Claude Code logs the tokens of every response; [`scripts/ai_usage.py`](scripts/ai_usage.py) sums
them and prices them with Anthropic's
[API prices](https://platform.claude.com/docs/en/about-claude/pricing). Every computer that
works on Taaada records its days in [`docs/usage/`](docs/usage/). The two badges above show the
total at the last record; `python3 scripts/ai_usage.py --summary` prints the table. On a
subscription the real cost differs; this is what the same work would cost on the API.

</details>

---

## `> LICENSE`

[**MIT**](LICENSE), see [ADR 0004](docs/adr/0004-licence.md). You may use, study, change and
share it, also commercially and in closed software, as long as the copyright notice stays.
Copyright © 2026 Niklas Tshiang Tshiananga.

`scripts/ai_usage.py` is copied unchanged from the owner's
[kickoff plugin](https://github.com/niklastshiang/claude-obscure), which is under MIT as well.

---

## `> SUPPORT MY WORK`

Nobody reads this anyway. But if you ever run into me in real life, feel free to buy me a
burger. 🍔

---

<p align="center">
  <a href="SPEC.md">Spec</a> ·
  <a href="docs/adr/">Decisions</a> ·
  <a href="CONSTRAINTS.md">Constraints</a> ·
  <a href="https://github.com/niklastshiang/taaada/issues">Report a bug</a>
</p>

<p align="center">
  <strong><code>> WRITE ONCE. TAAADA._</code></strong>
</p>
