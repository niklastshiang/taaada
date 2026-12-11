# Tasks: Taaada version 2 (`relay`, then `rollout`)

Spec: [SPEC-relay.md](../SPEC-relay.md), approved by the owner on 2026-12-10. Same rules as
[todo.md](todo.md): tests first, `scripts/check.sh task` green before each commit, `full` green
before a checkpoint, CI on `main` watched after every push. Sizes: S is one or two files, M
three to five. The code lives in `src/taaada/relay/`, tests in `tests/test_relay_*.py`.

## Phase 1: from a channel post to the parts, offline

- [x] **split-6: A reserve in every part** (S): done 2026-12-10; also the tag flag on `Run`,
  kept across cuts like a link, for the hashtags of `relay`.
  - Acceptance: `split` takes a reserve for every part besides the one for the first; no part is
    longer than the limit minus its reserves; with both zero nothing changes (all existing tests
    pass unchanged). The properties of SPEC-split.md hold with the new reserve. SPEC-split.md
    gets rule 11 first.
  - Verify: `uv run --locked pytest -q tests/test_split.py tests/test_split_properties.py`
  - Files: `SPEC-split.md`, `src/taaada/split.py`, its two test files.
- [x] **relay-1: A channel post becomes blocks** (M): done 2026-12-10; `read(update, channel)`
  gives a `Post` or a `Skip` with its reason; mutation score 96.6 %.
  - Acceptance: *How a post becomes parts*, 1, and *What is not relayed*, 12: every entity type
    has a test; offsets in UTF-16 with emoji before an entity; text or caption; the result keeps
    links (with their address) and tags (hashtags) as such. A post that is not relayed says why
    (another chat, forward, no text, album follow-up). Telegram's JSON is data; nothing in it
    raises on odd input (hypothesis over arbitrary entities and offsets).
  - Verify: `uv run --locked pytest -q tests/test_relay_read.py tests/test_relay_read_properties.py`
  - Files: `src/taaada/relay/__init__.py`, `read.py`, its two test files.
  - Note: `split`'s `Run` has a link; a tag is new. Where a tag lives (a run attribute or a style)
    is decided in this task, without changing what `split` does with links.
- [x] **relay-2: Mastodon's measure and text** (S): done 2026-12-10, with relay-3 (one agent,
  shared `thread.py` for the numbers).
  - Acceptance: *Measuring* (Mastodon) and *Writing* (Mastodon): plain text, `text (URL)`,
    `> ` for quotes, the number line; the measure never counts less than Mastodon (property).
  - Verify: `uv run --locked pytest -q tests/test_relay_mastodon_text.py`
  - Depends on: split-6, relay-1.
- [x] **relay-3: Bluesky's measure, text and facets** (M): done 2026-12-10; mutation score 96.7 %.
  Noticed, not changed: a quote cut in the middle of a line loses `> ` on the second piece;
  very many short addresses can leave no room and `split` raises `ValueError`, which the loop
  (relay-8) has to turn into a report instead of a crash.
  - Acceptance: *Measuring* (Bluesky) and *Writing* (Bluesky): link and tag facets with UTF-8
    byte offsets that point at exactly their words, after emoji and umlauts (property); both
    limits hold for every part (property).
  - Verify: `uv run --locked pytest -q tests/test_relay_bluesky_text.py`
  - Depends on: split-6, relay-1.

### Checkpoint: parts

- [x] `scripts/check.sh full` green; a long post from the test channel (recorded JSON) gives
  parts the owner has looked at (2026-12-10: 3 parts for Mastodon, 4 for Bluesky; the owner
  asked for the number in brackets, "(1/3)", and got it).

## Phase 2: posting, state and the loop

- [x] **relay-4: Trial, Bluesky with a record key the client chose** (S): done 2026-12-10, with
  the owner's word, on his account, the post deleted at once. A chosen TID works; a repeat is a
  500, so the relay looks the key up with `getRecord` before sending a part again (SPEC-relay.md,
  rule 6 and *Open*, 8).
- [x] **relay-5: Posting to Mastodon** (M): done 2026-12-10, `MastodonClient`, one attempt per
  call; retries belong to the loop.: instance limit, `POST /api/v1/statuses`,
  `Idempotency-Key`, thread replies, errors without tokens; against `httpx.MockTransport`.
- [x] **relay-6: Posting to Bluesky** (M): done 2026-12-10 (`BlueskyClient`, `record_key`; the
  subagent again wrote the code first, which made the lesson a rule).
  Was: session, refresh, the PDS from the DID document,
  `createRecord` with the record key, `root` and `parent`; against `httpx.MockTransport`.
  Depends on: relay-4.
- [x] **relay-7: The state file** (S): done 2026-12-10, pure functions over a frozen `State`,
  atomic save. Noticed: the subagent wrote the code before the tests (against the house rule);
  together with relay-5 the mutation score fell from 96.7 % to 95.5 %, so the tests of both
  are strengthened next.: atomic writes, resume after part 2 of 3 on each network.
- [x] **relay-8: The loop** (M): done 2026-12-10, test-first with the red run reported. Open:
  Telegram keeps an update 24 h and the loop gives up after 24 h, so a restart late in a long
  outage may find the post gone from Telegram and drop it without a report; decide in rollout
  whether to keep the post's blocks in the state.
  Was: long polling with `allowed_updates: ["channel_post"]`, offsets
  confirmed only when a post is done or given up, the networks independent, the retry schedule
  and the reports on a clock the test controls.
- [x] **relay-9: The command** (S): done 2026-12-11; the dry run polls until nothing new comes
  (Telegram does not hand over every waiting update at once). Found on the way: the Mastodon
  client with an empty token replaced every empty string in an error text; fixed test-first.
  Was: `taaada relay` and `--dry-run`, configuration from the
  environment, help text and the description in `cli.py`.

### Checkpoint: the dry run

- [x] By hand, on the test channel with the test bot: `taaada relay --dry-run` for the posts
  named in the spec's *Success criteria*; the owner looks at the parts. Run 2026-12-11: a long
  post, a hidden link, a quote with code, a picture with a caption, an edit (the original is
  shown) and a forward from another channel (skipped) came out as the spec says. A forward of
  the owner's own message carries no forward origin in Telegram and is relayed as his post.
  The owner looked at the parts: "ja, passt" (2026-12-11).
- [x] A post by the bot itself does not reach the relay with its settings: 2026-12-11, the
  test bot posted message 10 in the test channel; five polls with `allowed_updates
  ["channel_post"]` did not bring it.

## Phase 3: `rollout`

- [x] A spec for `rollout` (the wheel on a release, the role in `infra`, the service), approved
  by the owner, before any of it is built; then its tasks here. SPEC-rollout.md, approved
  2026-12-11.
- [x] **relay-10: Posts and the last poll in the state** (S): done 2026-12-11, test-first;
  state version 2, a version-1 post gets its blocks when Telegram delivers it again.
  Was: the blocks and date of every
  unfinished post, so a restart works without Telegram's copy; the time of the last answered
  poll, and one report when it is more than 24 hours old (SPEC-relay 8, 9). The state's
  version goes to 2; a version-1 file is read as before (no blocks: such posts come from
  Telegram as today).
- [x] **rollout-1: The wheel on the release** (S): done 2026-12-11 (`release.yml`; the wheel
  installs from the hashed requirements into a fresh Python 3.14 venv).
  Was: a workflow on `release: published` that
  builds the wheel and attaches it, `requirements.txt` and `SHA256SUMS`; a test of the
  workflow file.
- [x] **Release 2** of Taaada (2026-12-11, `5091e98`, "Write once, post thrice"; the wheel,
  `requirements.txt` and `SHA256SUMS` are attached and match; Stickler `b8d5c7f` and saeksiboii
  `786780e` pin it): the first that carries the wheel; also the announcement of only
  the title and the first paragraph. Catcher and first paragraph settled with the owner; then
  Stickler and saeksiboii pin it.
- [x] **rollout-2: The role `taaada` in `infra`** (M): its spec there first (a section that
  points here), then the role with the machine test of SPEC-rollout's *Success criteria*.
  - Done 2026-12-11: infra 9400f87 (spec) and 0055c38 (role, machine test green;
    `systemd-analyze security` 1.7 OK). How to turn it on: infra `docs/runbook.md`, section 12.
- [x] **rollout-3: Turning it on** (by hand, the owner): the secrets, the dry run on the
  server, the switch, one real post. Done 2026-12-11: the dry run on the server showed the
  owner's post (message 4) as one part for each network, Bluesky with 7 tag facets and 1 link
  facet; with `taaada_enabled: true` the relay posted it to
  [Mastodon](https://mastodon.social/@niklastshiang/117767929944379430) and
  [Bluesky](https://bsky.app/profile/niklastshiang.bsky.social/post/3n4fiefn74226), 8 facets.
