# Tasks: Taaada version 3 (`pictures`)

Spec: [SPEC-pictures.md](../SPEC-pictures.md), approved by the owner on 2026-12-15. Same rules
as [todo.md](todo.md) and [todo-v2.md](todo-v2.md): `scripts/check.sh task` green before each
commit, CI on `main` watched after every push. Sizes: S is one or two files, M three to five, L
more. The code lives in `src/taaada/pictures/` and, where `relay` and `telegram` change, in
their files; tests in `tests/test_pictures_*.py` and the tests of the files that change.

Every task is test-first. The subagent reports the failing test run from before the code
existed (test names and error); a report without it goes back. It also runs
`scripts/check.sh full` and keeps the mutation score at least where it was. One coding
subagent at a time works in this checkout; a second one at the same time gets its own worktree.
A task is not briefed before its dependencies are done and reviewed.

## Phase 1: from a channel post to a picture, offline

- [x] **pictures-1: The picture and the alternative text from a channel post** (M): done
  2026-12-15; `taaada.pictures` (`find_picture`, `cut_alt`) and `read`, whose `Post` has
  `picture`, `alt` and `album`; the loop and the dry run skip a post without blocks as *no text*
  until pictures-7 and 8; mutation score 97.6 %.
  - Acceptance: SPEC-pictures.md, rules 1 to 8. `read` gives a post with its picture (kind,
    `file_id`, width, height, size) and its alternative text, and the blocks of the caption
    without the `Alt:` line; a photo is its last size, a GIF is recognised by `animation` even
    with a `document` beside it, a `document` alone, a `video`, a `sticker` and a `video_note`
    are no picture; an album message with a caption keeps its picture and is marked as an album
    (the report is pictures-7), one without a caption is skipped as before; a picture without
    text is a post with no blocks (today `read` skips it as *no text*). Tests have the owner's
    two posts of 2026-12-15 as recorded JSON, with ids and file names made up. Properties
    (hypothesis): cutting the line never leaves an entity outside the text, and the rest of the
    caption is unchanged; nothing raises on odd input.
  - Verify: `uv run --locked pytest -q tests/test_pictures_read.py
    tests/test_pictures_read_properties.py tests/test_relay_read.py`
  - Files: `src/taaada/pictures/__init__.py` and its module for the alternative text and the
    picture, `src/taaada/relay/read.py` (calls it; `Post` gets the picture and the album mark),
    their test files.
  - Note: the cut happens on the caption's text and entities before `read` builds blocks;
    UTF-16 offsets of the entities are already turned into code points there.
- [x] **pictures-2: `telegram` loads a file** (S): done 2026-12-15; `TelegramClient.load_file`
  with `FileTooLargeError`, `FileRefusedError` and a plain `TelegramError`, at most 20 MiB,
  no redirect on any request, a `file_path` that stays under `/file/bot<token>/`.
  - Acceptance: rule 9 and *Behaviour that keeps it safe*, 2. `getFile` with the `file_id`,
    then the bytes from `/file/bot<token>/<file_path>`, held in memory; a file Telegram refuses
    (over 20 MB, unknown id) is an error the caller can tell from a network failure. The token
    is in no `str`, `repr` or error, and no log line or exception chain; a redirect to another
    host is not followed (a stand-in answers 302 and the test sees no second request); a
    timeout, a connect failure and a 5xx follow the repeats of the existing client.
  - Verify: `uv run --locked pytest -q tests/test_telegram.py tests/test_telegram_properties.py`
  - Files: `src/taaada/telegram.py`, its two test files.
  - Note: the client's `_post` is a JSON `POST`; loading is a `GET` of another shape. The
    safety lives in the module, not in the `httpx.Client` the caller gives (httpx follows no
    redirect by default, but a client built with `follow_redirects=True` must not change that).
    A refused `getFile` counts as "too large for both networks" (rules 9 and 14), which
    pictures-7 uses.
- [x] **pictures-3: A picture on Mastodon** (M): done 2026-12-15; `MastodonClient.upload_picture`
  (with `PictureRefusedError` for a refusal for good), `post(..., media_id=)` and
  `media_limits()` (`MediaLimits`, a missing limit is `None`); the loop does not use them yet.
  - Depends on: pictures-1. Open 5 (`media_ids` without `status`) is settled: tried
    2026-12-15 on a scheduled post, 200 (SPEC-pictures.md, *Settled*, 3); a test stands in for
    it, and the first real picture without text confirms it.
  - Acceptance: rule 10 and rule 14's limits. `POST /api/v2/media` with the file and the
    `description`; 200 at once, or 202 and then `GET /api/v1/media/:id` every 2 seconds while it
    answers 206, until 200, at most 2 minutes (a clock the test controls); `media_ids` on the
    first part's status only, and no `status` when the post has no text; `image_size_limit` and
    `video_size_limit` read from `GET /api/v2/instance` besides the character limit; errors
    keep the token out and tell a refusal for good (4xx other than 429) from a failure to retry.
    Against `httpx.MockTransport`, fed as Mastodon's documentation shows and as tried on
    2026-12-11 (a photo 200 as `image`, the MP4 202 as `gifv`).
  - Verify: `uv run --locked pytest -q tests/test_relay_mastodon_api.py`
  - Files: `src/taaada/relay/mastodon_api.py` (the upload too, no separate module), its tests.
- [x] **pictures-4: A photo on Bluesky** (M): done 2026-12-15; `BlueskyClient.upload_photo`
  (a validated `Blob`; `PictureRefusedError` for a refusal for good), `images_embed` and
  `post(..., embed=)` for any embed (pictures-5 passes its video embed the same way),
  `IMAGE_LIMIT`; the loop does not use them yet. No request of the client follows a redirect now.
  - Depends on: pictures-1.
  - Acceptance: rule 11. `com.atproto.repo.uploadBlob` with `Content-Type: image/jpeg` through
    the existing session (renewed as today); the first part's record gets the
    `app.bsky.embed.images` embed with `alt` (empty string without alternative text) and
    `aspectRatio` from Telegram's size; the record key and the `getRecord` look-up for repeats
    are unchanged (SPEC-relay.md, rule 6).
  - Verify: `uv run --locked pytest -q tests/test_relay_bluesky_api.py`
  - Files: `src/taaada/relay/bluesky_api.py`, `tests/test_relay_bluesky_api.py`.
- [x] **pictures-5: A GIF on Bluesky through the video service** (M): done 2026-12-15;
  `BlueskyClient.upload_video` (service token, `uploadVideo`, job followed every 2 s for at most
  5 minutes; the same `PictureRefusedError` / retryable `BlueskyError` split as the photo; a 4xx
  that names a job is followed), `video_embed`, `VIDEO_LIMIT`; the client takes a `sleep`; the
  loop does not use them yet.
  - Depends on: pictures-4.
  - Acceptance: rule 12 and *Behaviour that keeps it safe*, 4. `getServiceAuth` (audience the
    PDS's `did:web`, method `com.atproto.repo.uploadBlob`), `uploadVideo` at
    `video.bsky.app`, `getJobStatus` every 2 seconds until `JOB_STATE_COMPLETED` (the blob) or
    `JOB_STATE_FAILED` (a refusal for good), at most 5 minutes; the embed is
    `app.bsky.embed.video` with `presentation: "gif"`. The video service gets the service token
    only: a test checks that neither the app password nor the session token is in any request
    to it. Open 3 (a video the service has seen before) is settled here by a stand-in built
    from what the lexicon says, and the real answer is looked at in the checkpoint.
  - Verify: `uv run --locked pytest -q tests/test_relay_bluesky_video.py`
  - Files: `src/taaada/relay/bluesky_api.py`, `tests/test_relay_bluesky_video.py`.
- [x] **pictures-6: State version 3** (S): done 2026-12-15; `Post` has `picture`, `alt` and
  `album` (stored, so a restart knows an album post); `VERSION` is 3; versions 1 and 2 are read as
  before, picture fields in them are ignored; the loop does not use them yet.
  - Depends on: pictures-1.
  - Acceptance: rule 18. A post keeps its picture (`file_id`, kind, width, height, size) and its
    alternative text; `VERSION` is 3; a version-2 file is read as before (its posts have no
    picture), and a version-3 file round-trips (property). A malformed picture entry is a
    `StateError`, nothing is reset.
  - Verify: `uv run --locked pytest -q tests/test_relay_state.py tests/test_relay_state_properties.py`
  - Files: `src/taaada/relay/state.py`, its two test files.

## Phase 2: the loop and the dry run

- [x] **pictures-7: The loop with pictures** (L): done 2026-12-16; the loop sends a picture on the
  first part of a post, each network on its own (size check, `load_file`, upload, post; Bluesky
  asks `find` first), a picture alone as one part with empty text; `pictures.too_large` is the
  pure size check (the dry run reuses it); too large and refused: the post goes without the
  picture with a report, and with no text it is given up on that network with one report; the
  album report per network where the picture went out; a failed load or upload is a failure of
  the part like any other; the state keeps the kinds of report already sent (`Progress.reports`,
  a list in the file, still version 3). Shared stand-ins in `tests/loop_rig.py`. Mutation score
  97.7 %.
  - Depends on: pictures-2, 3, 4, 5, 6.
  - Acceptance: rules 4 and 13 to 17. The first part of a post with a picture loads the file
    from Telegram, uploads it and posts with it, on each network on its own; a post without
    text is one part with the picture alone; a repeat loads and uploads again and posts once
    (Bluesky's record key; Mastodon's idempotency key); too large (the pure size check against
    each network's limit, which the dry run uses too) and refused for good: the post goes
    without the picture, one report per post, network and kind, naming the network, the start
    of the post and the reason, never a token, a file path or a raw answer; not yet possible:
    the part is retried on the schedule of SPEC-relay.md, rule 10, and given up after 24 hours;
    an album: one report that only the first picture went out. A restart between the upload
    and the post loads and uploads again and posts once.
  - Verify: `uv run --locked pytest -q tests/test_relay_loop.py tests/test_pictures_loop.py`
  - Files: `src/taaada/relay/loop.py`, `src/taaada/relay/command.py` (the real clients are
    wired in), `src/taaada/pictures/` (size check, report texts), their tests.
  - Note: the loop's protocols `Mastodon.post` and `Bluesky.post` change; `_parted` today
    gives no part for a post with no blocks. The spec's *What changes in `relay`* also asks for
    SPEC-relay.md, rule 12 and the sentence about pictures to be updated: first, in this task.
  - Found while building 1 to 6 (2026-12-15): `without_picture_support` in `read.py` goes, in the
    loop here and in the dry run with pictures-8. The state keeps only the last report per
    network (`last_report`), so an album report followed by another one could be sent again after
    a restart. An album report needs `album` and a picture. A limit Mastodon does not name is
    `None`, not checked here. Both clients have their own `PictureRefusedError`. Whether
    `bluesky_parts` can give a part with an empty text is not checked yet.
- [x] **pictures-8: The dry run** (S): done 2026-12-16; each network's section of a post with a
  picture ends with one indented line (kind, width x height, size or "size unknown", alt text as a
  quoted string or "no alt text", too large with the limit named or within the limit, and what
  would follow); a picture without text is one part shown as `(no text)`; Mastodon's character
  limit and media limits are each asked for once, only when needed; a size over
  `MAX_FILE_BYTES` is too large for both; `without_picture_support` is gone. Mutation score 97.7 %.
  - Depends on: pictures-7 (the size check).
  - Acceptance: rule 19. After the parts, one line per network for a post with a picture:
    the kind, width × height, size, the alternative text, and whether it is too large for that
    network; nothing is loaded from Telegram, no new variable is needed, Mastodon's limits come
    from the instance without a token.
  - Verify: `uv run --locked pytest -q tests/test_relay_command.py`
  - Files: `src/taaada/relay/command.py`, its test file.
  - Note: `without_picture_support` in `read.py` goes here (the loop stopped using it in
    pictures-7); the dry run's two tests that expect a picture without text to be skipped change
    with it. The size check is `taaada.pictures.too_large(size, limit)`; Mastodon's limits come from
    `MastodonClient.media_limits()`, Bluesky's are `IMAGE_LIMIT` and `VIDEO_LIMIT`.

### Checkpoint: the dry run with pictures

- [x] `scripts/check.sh full` green. By hand, on the test channel with the test bot and
  `taaada relay --dry-run`: a photo with an `Alt:` line, a GIF, an album and a picture
  without text, all posted by the owner from the Telegram app; the owner looks at the printed
  lines. Also looked at here: how `uploadVideo` answers a video it has seen before (Open 3) and
  whether `createRecord` refuses an image over 2,000,000 bytes (Open 4), as far as that can be
  done without a post to the owner's account; anything that needs one needs his word.
  - Looked at on 2026-12-16, on the test channel with the test bot and `taaada relay --dry-run`,
    posts by the owner from the Telegram app: a photo with text and an `Alt:` line (the text
    without the line, the alternative text right); a GIF with text; a picture without text; an
    album without any text (skipped, no report, as rule 4 says); an album with text (its text
    and the picture that carries it; the follow-up skipped). All sizes were far below the
    limits. Open 3 and Open 4 were not tried live, because that needs the owner's account: the
    code follows a job that a refusal names, and the relay checks the size itself.
    Done 2026-12-16: CI on `main` is green for `2ab253d` (run of 2026-12-16, 17 minutes), and the
    owner agreed to go on to the release after seeing the results.

## Phase 3: release

- [ ] **pictures-9: Release 3 and its rollout** (M)
  - Depends on: the checkpoint.
  - Acceptance: `docs/release-checklist.md` done; the catcher and the first paragraph settled
    with the owner; the release published; a copy of the state file kept on the server (release
    2 cannot read version 3, rule 18); the pin in `infra` changed and the service restarted; then one real post with a photo and one with a GIF, through the
    service, appear on both networks with the picture and the alternative text (SPEC-pictures.md,
    *Success criteria*, by hand).
  - Verify: the two posts on [Mastodon](https://mastodon.social/@niklastshiang) and Bluesky,
    looked at by the owner; `journalctl` on the server shows no token or address.
  - Files: `pyproject.toml`, `src/taaada/__init__.py`, `docs/`, and in `infra` the role
    `taaada`.
  - Note: publishing the release, the change in `infra` and every post to the real accounts
    need the owner's word.
