# Kickoff notes: where Taaada stands

Last updated: 2026-12-10. Whoever continues (a person or Claude) reads this file first, then
`docs/intent/0001-taaada.md`.

## State

- The kickoff (`kickoff:lets-a-go`) is at step 5. The decisions are made and the scaffold is
  built; no product code, no channel and no bot exists.
- **Step 1, done:** new project, folder `2026-12-10_Taaada`. The owner chose the name
  "Taaada" on 2026-12-10 (his own word from the tools page of tshia.ng).
- **Step 2, done:** the owner saw the principles and said nothing is different for this
  project (2026-12-10). No deviation, so no ADR for it.
- **Intent, confirmed** by the owner on 2026-12-10: `docs/intent/0001-taaada.md`. He also
  agreed that a spec gets written.
- **Step 3, done:** the project decisions, one at a time, each with options, one
  recommendation and an ADR before the next question.
  Order: 1 what it is and where it runs, 2 stack, 3 versions, 4 licence, 5 repository,
  6 whatever the stack adds.
  - Decision 1, done (2026-12-10): option B, announcing in GitHub Actions, relaying on the
    owner's server with long polling. `docs/adr/0001-what-it-is-and-where-it-runs.md`.
  - Decision 2, done (2026-12-10): Python 3.14 from Rocky's package, uv, ruff, pytest, direct
    HTTP calls with `httpx`, `regex` for graphemes, rolled out by a role in `infra`.
    `docs/adr/0002-stack.md`.
  - Decision 3, done (2026-12-10): the version table, mypy, `uv_build`, tests with
    `httpx.MockTransport`. Rust and `urllib` were asked about and not chosen.
    `docs/adr/0003-versions.md`.
  - Decision 4, done (2026-12-10): MIT, because `regex` carries a licence the FSF calls
    incompatible with the GPL. `docs/adr/0004-licence.md`.
  - Decision 5, done (2026-12-10): public from the first push, `niklastshiang/taaada`.
    `docs/adr/0005-repository.md`.
  - Decision 6, done (2026-12-10): 85 % line coverage, mutation testing blocks below 95 %,
    hypothesis, mypy strict, CI on Linux only. `docs/adr/0006-checks.md`.
- **Step 4 (scaffold), done 2026-12-10:** `src/taaada/` with only `--version` and `--help`,
  `pyproject.toml` and `uv.lock`, `scripts/check.sh` with the three tiers, the floor guard and the
  mutation gate, the hook, CI, `CLAUDE.md`, `CONSTRAINTS.md`, `README.md`, `LICENSE`.
  Step 5 items 1 to 4 (git init, no placeholders left, the checks green, the ADR list) were run.
- **Step 5:** the usage record (`docs/usage/bluefin.json`) and the first commit "Day 1:
  decisions and scaffold" are made (2026-12-10; the hook ran the tier `task`). The owner said
  yes to the GitHub repository: https://github.com/niklastshiang/taaada is public since
  2026-12-10, after a gitleaks scan of the whole history found nothing. The first CI run was
  green (check 55 s, secrets 6 s, on `ubuntu-26.04`); the tag step has not run yet, as no tag
  exists.
- **The kickoff is complete.**
- **After the kickoff:** the spec (`spec-driven-development`). It has to settle what the intent
  lists as open: what the first version covers, pictures (no alternative text in Telegram;
  Bluesky takes at most 2,000,000 bytes), the channel's address and language, and the test
  whether the bot is told about its own channel posts.

## Research for decision 1 (read 2026-12-10)

A Sonnet subagent read the sources below. It read pages through a summarising fetch tool, so
a quote can be the tool's wording, and of the Telegram Bot API page it read only the first
part. Check a fact again at its source before an ADR relies on it.

### Telegram Bot API

- A bot that is admin of a channel gets `channel_post` for a new post and
  `edited_channel_post` for an edit. There is no update for a deleted channel post.
  https://core.telegram.org/bots/api
- Whether a bot gets `channel_post` for its own messages is **not documented**. Only a test
  settles it. The plan to keep release messages off the networks depends on the answer; if
  the bot does get them, it must filter them itself.
- `getUpdates` keeps updates at most 24 hours and returns up to 100 per call, so polling
  every few minutes loses nothing. It does not work while a webhook is set. A webhook needs
  HTTPS on port 443, 80, 88 or 8443 and a valid certificate.
  https://core.telegram.org/bots/api, https://core.telegram.org/bots/faq
- Limits: text 4096 characters, caption 1024. Photos arrive as a `photo` array; download with
  `getFile`, up to 20 MB. No field for alternative text was found.
- Channel posts carry the channel's name; without admin signatures readers cannot tell who
  posted. How a bot's post is signed was not found. https://telegram.org/faq_channels
- Bot API 10.5, 2026-11-22. https://core.telegram.org/bots/api-changelog

### Mastodon

- Post with `POST /api/v1/statuses` and a user token with `write:statuses`; a thread is a
  reply to one's own post (`in_reply_to_id`); the header `Idempotency-Key` guards against
  double posts for up to an hour. Media: `POST /api/v2/media` with `description` for the
  alternative text. https://docs.joinmastodon.org/methods/statuses/,
  https://docs.joinmastodon.org/methods/media/
- A status carries `application` (name, website), the `client_name` given when the app was
  registered. Who sees it, and where, the docs do not say. The bot badge is the account's own
  `bot` flag, "a visual indication only". https://docs.joinmastodon.org/entities/Status/,
  https://docs.joinmastodon.org/user/profile/
- mastodon.social: 500 characters, 4 attachments, images up to 16 MB; its rules name neither
  bots nor cross-posting. One rule says "use of generative AI must be disclosed": it matters
  only if a post's text were ever written by AI, which the intent rules out.
  https://mastodon.social/api/v2/instance
- Default rate limits: 300 calls per 5 minutes, 30 media uploads per 30 minutes.
  https://docs.joinmastodon.org/api/rate-limits/
- Mastodon 5.0.0, released on 2 December (the page shows no year), and mastodon.social runs
  it. https://github.com/mastodon/mastodon/releases

### Bluesky

- Log in with `com.atproto.server.createSession` and an app password, create a post with
  `com.atproto.repo.createRecord` in `app.bsky.feed.post`. Links must be facets with UTF-8
  byte offsets. A thread reply needs `root` (first post) and `parent` (previous post), each
  with uri and cid. Images: `uploadBlob` first; `alt` is a required field, up to 4 images.
  https://atproto.com/blog/create-post, https://atproto.com/specs/xrpc
- 300 graphemes per post: **not confirmed from an official page** (only a search summary).
  Image size limit: sources disagree, 1,000,000 bytes or 2 MB.
- Nothing on a post shows that an API created it. The `bot` self-label on a profile is "a
  best practice", not mandatory. https://atproto.com/guides/bot-tutorial
- App passwords are still supported and "acceptable for bots and command line tools"; OAuth
  "is not currently recommended" for headless clients. https://atproto.com/guides/sdk-auth
- Rate limits: about 1,666 new records per hour; `createSession` 30 per 5 minutes and 300 per
  day, so keep the session instead of logging in for every post.
  https://bsky.network/docs/rate-limits/

### GitHub Actions

- `release` with type `published` fires for releases, for pre-releases, and when a draft is
  published; saving a draft does not fire it. The payload's fields (`body`, `name`,
  `html_url`, `prerelease`) were not confirmed from the docs.
  https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
- Schedules: at most every 5 minutes, can be delayed or dropped under load, and are switched
  off in a public repository after 60 days without activity. Same page.
- Reusable workflows work across repositories; a public caller needs a public called
  workflow. `secrets: inherit` is described only for one organization or enterprise, and
  shared secrets only for organizations. For a personal account, expect one secret per
  repository, passed by name.
  https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows
- Hosted runners are free in public repositories. `ubuntu-latest` is moving to Ubuntu 26.04.
  https://github.com/actions/runner-images
- The terms forbid, on hosted runners, "any other activity unrelated to the production,
  testing, deployment, or publication of the software project".
  https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features

### Terms on cross-posting one's own posts

Telegram's bot developer terms, mastodon.social's rules and Bluesky's terms and guidelines
name no rule against it. Telegram forbids "scraping public group or channel contents"; whether
a bot copying its own channel's posts falls under that is not addressed. mastodon.social's
Terms of Service page could not be read. https://telegram.org/tos/bot-developers,
https://bsky.social/about/support/community-guidelines

## Claude's reading, not decided

The project has two halves with different needs.

- **Announcing** (releases, blog posts) starts from an event in GitHub, fits GitHub Actions
  and is plainly "publication of the software project".
- **Relaying** the owner's channel posts to Mastodon and Bluesky has no GitHub event. On
  Actions it would need a schedule: minutes of delay, possible drops, switched off after 60
  days without activity, and a personal relay is hard to call part of publishing a software
  project. The owner's server (repository `infra`) could take a webhook and relay at once.

So Claude leans towards: announcing in GitHub Actions, relaying on the owner's server. The
owner has not seen or confirmed this; it is the recommendation to put to him in decision 1.

## Open, for the owner

- Decision 1 and everything after it.
- What the first version covers (the interview did not ask).
- Pictures: Telegram has no alternative text, Mastodon and Bluesky both take one.
- The channel's address (`t.me/taaada` is not checked) and language.
- By hand, before anything can be tested: a private test channel, a bot from @BotFather as
  its admin, an app password for Bluesky, an access token for Mastodon. Tokens go into
  secrets, never into a chat.

## Rules that came up in the session

- The owner wants Claude to code nothing itself: hand the work to cheaper subagents and
  review it (2026-12-10).
- On Mastodon and Bluesky only hand-written posts appear. Long texts are split into a thread.
