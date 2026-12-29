# Tasks: Taaada version 1

Plan: [plan.md](plan.md). A task is named by its module and a number. Every task: tests first,
`scripts/check.sh task` green before its commit, `scripts/check.sh full` green before the next
checkpoint. Sizes: S is one or two files, M three to five.

## Phase 0: trials on GitHub

- [x] **announce-release-1: Trial, a called workflow and the caller's environment** (S): done 2026-12-10; the answers are in ADR 0001, *Confirmed by trial*, and in SPEC-announce-release.md, *Open*.
  - Does: a trial workflow in Taaada (`on: workflow_call`, one job with `environment: announce`
    that reports only whether a secret is set, never its value) and a caller in the scratch
    repository with the environment `announce`, a dummy secret and a tag rule.
  - Acceptance: it is known and written into SPEC-announce-release.md (open points 3 and 4) and
    ADR 0001 (a) whose environment the called job uses, (b) that a run on a matching tag gets
    the secret, (c) what happens to a run from a branch, (d) how the called workflow can learn
    its own commit.
  - Verify: the run logs of the scratch repository, linked in the spec.
  - Files: `.github/workflows/trial.yml`, the scratch repository's workflow, the spec, ADR 0001.
  - Depends on: the owner's yes to the scratch repository.
- [x] **announce-release-2: Trial, Python and Taaada in the job that holds the token** (S): done 2026-12-10; run 48575551009 printed `taaada 0` from a job with no third-party action.
  - Does: in the same trial workflow, a job without any third-party action gets Python 3.14 and
    installs Taaada with its dependencies, each pinned by a hash or a commit SHA.
  - Acceptance: one way works and is written into the spec (open point 2), with the Python
    version the runner really gave; or the fallback of the plan is chosen, with the reason.
  - Verify: the run log shows `taaada --version` from that job.
  - Files: `.github/workflows/trial.yml`, the spec.
  - Depends on: announce-release-1.

### Checkpoint: trials

- [x] The four answers are in the spec; none overturns the workflow's design (2026-12-10).

## Phase 1: `split` and `telegram`

- [x] **split-1: The model and its length** (S): done 2026-12-10, `2bad1aa`.
  - Acceptance: `Style`, `Run`, `Block` as frozen dataclasses; `length(blocks, measure)` counts
    text and separators, not formatting; `utf16_units("a") == 1`, `utf16_units("😀") == 2`.
  - Verify: `uv run --locked pytest -q tests/test_split.py`
  - Files: `src/taaada/split.py`, `tests/test_split.py`.
- [x] **split-2: Whole blocks into parts** (S): done 2026-12-10, `8392d37`.
  - Acceptance: rules 1, 2, 6 and 7 of the spec: one part when it fits, parts filled in order,
    a reserve for the header, an error for a limit below 1 or a reserve that leaves no room.
  - Verify: the examples "exactly the limit", "one unit more" and "reserve" pass.
  - Files: `src/taaada/split.py`, `tests/test_split.py`.
  - Depends on: split-1.
- [x] **split-3: Cutting a block that is too long** (M): done 2026-12-10, `abe99d9`; the review found split-4.
  - Acceptance: rules 3, 4 and 5: the order of preferred cuts, styles and links kept on both
    sides, no grapheme cut, no empty part; the five properties of the spec hold under
    hypothesis for a character measure and a UTF-16 measure.
  - Verify: `uv run --locked pytest -q tests/test_split.py tests/test_split_properties.py`
  - Files: `src/taaada/split.py`, `tests/test_split.py`, `tests/test_split_properties.py`.
  - Depends on: split-2.
- [x] **split-4: A cut code block keeps its indentation** (S): done 2026-12-10, `b6d6301`.
  - Found in the review of split-3: a cut drops all white space on both sides, so the second
    piece of a cut preformatted block loses the indentation of its first line.
  - Acceptance: rule 5 of the spec as it reads now: a preformatted block is cut after a line
    break where one fits and only that line break is dropped; indentation and blank lines stay;
    the property "joined text equals the input except at the cuts" holds for it exactly up to
    one line break per cut.
  - Verify: `uv run --locked pytest -q tests/test_split.py tests/test_split_properties.py`
  - Files: `src/taaada/split.py`, its two test files.
  - Depends on: split-3.
- [x] **telegram-1: Rendering blocks as Telegram's HTML** (S): done 2026-12-10, `078bd5b`.
  - Acceptance: rules 1 to 4 of the spec; the properties: every `<` belongs to an allowed tag,
    tags are balanced and correctly nested, unescaping gives back the text.
  - Verify: `uv run --locked pytest -q tests/test_telegram.py tests/test_telegram_properties.py`
  - Files: `src/taaada/telegram.py`, its two test files.
  - Depends on: split-1.
- [x] **telegram-2: Sending a message** (S): done 2026-12-10, `a461540`.
  - Acceptance: against `httpx.MockTransport` the request is exactly what the Bot API documents
    (path, method, JSON body, 30 s timeout); the message id comes back; `ok: false` raises
    `TelegramError` with code and description; the token is in no `str`, `repr` or traceback.
  - Verify: `uv run --locked pytest -q tests/test_telegram.py`
  - Files: `src/taaada/telegram.py`, `tests/test_telegram.py`.
  - Depends on: telegram-1.
- [x] **telegram-3: Trying again** (S): done 2026-12-10, `45cf24f`.
  - Acceptance: rules 6 and 7: `retry_after` honoured, at most 3 times and 60 s; 2, 4, 8 s after
    a network error or 5xx; no repeat after a timeout once the request was sent. The waits are
    checked with a clock the test controls; no test sleeps.
  - Verify: `uv run --locked pytest -q tests/test_telegram.py`
  - Files: `src/taaada/telegram.py`, `tests/test_telegram.py`.
  - Depends on: telegram-2.

### Checkpoint: the first message

- [x] `scripts/check.sh full` green, mutation score 96.5 % (2026-12-10).
- [x] By hand on the private test channel (2026-12-10): the message with every style was
  accepted; Telegram counts code points, not UTF-16 units; it keeps only 100 formatted
  stretches per message; a wrong chat name gives a readable error. All of it is in the two
  specs, and it brought split-5 and telegram-4.
- [x] The owner has seen the message: "ja, sieht richtig aus" (2026-12-10).

- [x] **split-5: At most 100 formatted stretches in a part** (S): done 2026-12-10, `564bb9a`.
  - Acceptance: rule 10 of SPEC-split.md: `split` takes the largest number of formatted
    stretches and a function that counts them; no part holds more; whole blocks where they
    fit, otherwise a cut between two runs. The properties hold with the second limit as well.
    `regex` is imported directly, with the stubs of `types-regex`; the roundabout import is
    gone.
  - Verify: `uv run --locked pytest -q tests/test_split.py tests/test_split_properties.py`
  - Files: `src/taaada/split.py`, its two test files.
- [x] **telegram-4: Counting and saving formatted stretches** (S): done 2026-12-10, `eba2533`.
  - Acceptance: `formatted_stretches(blocks)` is the number of tags `render` writes;
    neighbouring runs with the same styles and link are written as one tag; a property ties
    the two together (parse the rendered text, count the tags).
  - Verify: `uv run --locked pytest -q tests/test_telegram.py tests/test_telegram_properties.py`
  - Files: `src/taaada/telegram.py`, its two test files.
  - Depends on: split-5.

## Phase 2: from a release to the channel, on the laptop

- [x] **announce-release-3: GitHub's HTML to blocks, the text** (M): done 2026-12-10, `0b39b73`.
  - Acceptance: headings, bold, italic, strikethrough, inline code, links, paragraphs, bulleted,
    numbered and task lists, nested lists: one test per row of the spec's table. The spec index
    says "one file or package per module id".
  - Verify: `uv run --locked pytest -q tests/test_announce_release_notes.py`
  - Files: `src/taaada/announce_release/__init__.py`, `notes.py`, its test, `SPEC.md`.
  - Depends on: split-1.
- [x] **announce-release-4: GitHub's HTML to blocks, the rest** (M): done 2026-12-10, `57ab99a`.
  - Acceptance: code blocks with a language, quotes, pictures, tables, rules, folded sections;
    an unknown tag keeps its text; `<script>`, a `javascript:` link and Telegram's tags as text
    come out as plain text; no input makes it raise (hypothesis over arbitrary HTML).
  - Verify: the same test file and `tests/test_announce_release_notes_properties.py`
  - Files: `notes.py`, its two test files.
  - Depends on: announce-release-3.
- [x] **announce-release-5: Asking GitHub** (S): done 2026-12-10, `a3a581d`; the size limit was tried by hand (SPEC-announce-release.md, point 5).
  - Acceptance: "get a release by tag" and "render Markdown" (mode `gfm`, the repository as
    context) against `httpx.MockTransport`, as the REST documentation shows them; a missing
    release and a refused request give readable errors without the token; the answers for
    release 17 of Stickler are recorded under `tests/data/`.
  - Verify: `uv run --locked pytest -q tests/test_announce_release_github.py`; by hand: notes of
    200,000 characters are rendered or refused (spec, open point 5), and the answer is written
    down.
  - Files: `src/taaada/announce_release/github.py`, its test, `tests/data/`.
- [x] **announce-release-6: `prepare`** (M): done 2026-12-10, `51c73ae`, and `9e3b85d` for the limit of three parts (owner, 2026-12-10), which replaces "three or more" below.
  - Acceptance: the first line as specified (name or tag, pre-release, link); the notes below;
    split with the header reserved; every part checked against the limit and rendered before
    anything is written; the parts as JSON. The recorded release 17 gives exactly the message
    of the spec, in one part; notes of 10,000 characters give three or more.
  - Verify: `uv run --locked pytest -q tests/test_announce_release_prepare.py`;
    `uv run --locked taaada announce-release prepare --repository niklastshiang/stickler --tag v17 --project Stickler`
    prints the parts.
  - Files: `prepare.py`, `src/taaada/cli.py`, their tests.
  - Depends on: split-3, telegram-1, announce-release-4, announce-release-5.
- [x] **announce-release-7: `send`** (S): done 2026-12-10, `2800a71`.
  - Acceptance: parts in order, the first loud and the rest silent, one second apart on a clock
    the test controls; a failure at part 2 of 3 stops, exits non-zero and names part 2; the
    token comes only from `TELEGRAM_BOT_TOKEN` and appears in nothing that is printed.
  - Verify: `uv run --locked pytest -q tests/test_announce_release_send.py`
  - Files: `send.py`, `src/taaada/cli.py`, their tests.
  - Depends on: telegram-3, announce-release-6.

### Checkpoint: release 17 on the test channel, from the laptop

- [x] Before it: the description in `src/taaada/cli.py` still says "Nothing of this exists yet";
  a subagent brings it in line with what exists (found in review, 2026-12-10). Done 2026-12-10.

- [x] `scripts/check.sh full` green, mutation score at least 95 % (96.5 %, 2026-12-10).
- [x] By hand, with the owner: `prepare` and `send` for release 17 of Stickler; the message on
  the test channel looks like the one in the spec (2026-12-10, one part).
- [x] The owner has seen it and says whether anything in the layout should change: "Sieht gut
  aus alles" (2026-12-10).

## Phase 3: the workflow, and the two projects

- [x] **announce-release-8: The workflow other repositories call** (M): done 2026-12-10, `e420899`.
  In `niklastshiang/taaada-trial`, pinned to that commit: publishing release `v5` posted it to the
  test channel ([48621939712](https://github.com/niklastshiang/taaada-trial/actions/runs/48621939712)),
  and so did a start by hand for `v5` ([48622100000](https://github.com/niklastshiang/taaada-trial/actions/runs/48622100000));
  neither log holds the token or the channel. A release on an older tag starts nothing: GitHub
  reads the calling workflow from the tag's commit. The trial workflow exists only on the branch
  `trial`, never on `main`; the branch goes when the owner says (with the scratch repository).
  - Acceptance: `.github/workflows/announce-release.yml` with the jobs `prepare` (no secret) and
    `send` (environment `announce`), built the way the trials showed; `contents: read` only; no
    third-party action in `send`; the trial workflow is removed. Started by hand in the scratch
    repository for a tag, it posts a release of that repository to the test channel.
  - Verify: the run in the scratch repository is green and the message is in the test channel;
    a test in the suite reads the workflow file and fails if `send` uses an action outside
    `actions/` or anything not pinned by a full SHA.
  - Files: the workflow, `tests/test_workflows.py`, `CONSTRAINTS.md` (the new rule).
  - Depends on: the trials, announce-release-7, the owner's secret in the scratch repository.
- [x] **announce-release-9: The tests ADR 0001 asks for** (S): done 2026-12-10; a run from a
  branch was refused the environment, the bot posts with the right to post alone (and stories,
  by the owner's choice), and `getUpdates` had been answered in phase 0; all of it in ADR 0001.
  - Acceptance, by hand: a run from a branch gets no token and posts nothing; posting is the
    bot's only right and is enough; `getUpdates`, once, shows what the bot is told about its
    own posts. Each answer is written into ADR 0001, and the last one into the spec index under
    `relay`.
  - Verify: the run logs, linked.
  - Depends on: announce-release-8.
- [x] **announce-release-10: Release 1 of Taaada** (S): done 2026-12-10, tag `1` on `d10cd9c`,
  [the release](https://github.com/niklastshiang/taaada/releases/tag/1); CI green on the tag
  ([48630068492](https://github.com/niklastshiang/taaada/actions/runs/48630068492)), with the
  step that compares tag and version running for the first time.
  - Acceptance: the steps of `house-rules`, *Release*: the lessons pass, the usage records, the
    README's status and badges, version `1` in the code, the tag `1`; the release's title is
    `Release 1: <catcher>`, its notes open with the catcher, and the README shows it near its
    top, linked to the release (owner, 2026-12-10); CI green on the tag,
    including the step that compares tag and version, which has not run before.
  - Verify: the release page; `gh run list`.
  - Depends on: announce-release-9.
- [x] **announce-release-11: Stickler announces** (S): done 2026-12-11. Stickler 18 (`v18`,
  2026-12-11 13:54 UTC) and 19 (`v19`, 2026-12-15 17:14 UTC) appeared in `@tshia_ng` on their
  own, one message each; `deps-ffmpeg-9.1` (2026-12-11, no `v` tag) was skipped as decided.
  In place 2026-12-10. Stickler `b210ea9`: `announce.yml` pinned to `d10cd9c` (release 1), the
  rules for release notes in its `CLAUDE.md` and ADR 0006; `house-rules` in claude-obscure
  `076f7cc`. Stickler's environment `announce` allows tags `v*`, no admin bypass, and holds the
  public bot's token and `@tshia_ng`; the bot's only right there is posting (checked with
  `getChatMember`). Release 17 was published before the workflow existed and was not announced.
  Stickler's README carries the catcher line of release 19.
  - Acceptance: Stickler has the calling workflow, pinned to the commit of release 1, and the
    environment `announce` with the tag rule for `v*`; started by hand for `v17` it posts to the
    test channel; then its channel setting is the public channel.
  - Verify: the next real release of Stickler appears in the public channel without the owner
    doing anything.
  - Files: in Stickler, `.github/workflows/announce.yml`.
  - Also (owner's yes, 2026-12-10): Stickler's `CLAUDE.md` gets the rule for release notes, at
    its release steps: they fit one Telegram message, at most 3,500 characters of Markdown.
    The same rule goes into `house-rules` of the kickoff plugin, for every later project.
  - Also (owner, 2026-12-10): the catcher, in Stickler's `CLAUDE.md` and in `house-rules`: the
    release's title is `Release <n>: <catcher>`, the first paragraph of the notes says the
    catcher in one or two sentences, and the README shows the latest release's catcher near its
    top, linked to the release.
  - Decided (owner, 2026-12-10): only tags that begin with `v` are announced (the job's `if`), so
    a release like `beat-this-final0` is not announced and gives no red run. The public channel
    is `@tshia_ng`; it does not exist yet, the owner creates it and gives the bot the right to post.
  - Changed (owner, 2026-12-10): no start by hand for `v17`, because GitHub reads the calling
    workflow from the tag's commit and `v17` has none. `TELEGRAM_CHANNEL` names the public
    channel from the start; the next real release of Stickler is the test.
  - Order: the owner creates the channel, the environment and its two secrets first; the
    workflow file is pushed after, so no release reaches an environment GitHub made on its own.
  - Depends on: announce-release-10; the owner's yes for Stickler, his public channel and his
    secret there.
- [x] **announce-release-12: saeksiboii announces** (S): done 2026-12-10: release 5 (`v5.0.0`)
  appeared in `@tshia_ng` on its own, one message
  ([48642500729](https://github.com/niklastshiang/saeksiboii/actions/runs/48642500729)); the token
  is not in the log. saeksiboii `7c37822`: `announce.yml` pinned to `d10cd9c`, announced under
  the name "Säksiboii" (owner, 2026-12-10); it has no `CLAUDE.md`, so the rules for release
  notes went into the introduction of its `CHANGELOG.md`, its only written release process.
  Its workflow check asks for top-level `permissions`, which the file has. Environment
  `announce` as in Stickler, with the same bot and channel.
  - Acceptance: as for Stickler, with saeksiboii's tag form (`v3.0.0`), and the same rules for
    release notes and the catcher in its `CLAUDE.md`.
  - Verify: the next real release of saeksiboii appears in the public channel.
  - Depends on: announce-release-11; the owner's yes for saeksiboii.
- [x] **announce-release-13: Tiggidy Taggidy announces** (S): done 2026-12-15: release 6
  (`v6`, 2026-12-15 16:37 UTC) appeared in `@tshia_ng` on its own. Asked for by the owner on
  2026-12-11, from release 6 on. Its tags begin with `v` from release 6 (`v6`; releases 1 to 5
  were tagged `1` to `5` and are not announced), and it is announced under the name "Tiggidy
  Taggidy" (owner). Environment `announce` made on 2026-12-11 as in Stickler: tags `v*`, no
  admin bypass, the public bot's token and `@tshia_ng`. In place 2026-12-11: Tiggidy Taggidy
  `a480dac` on `main` (`announce.yml` pinned to `5091e98`, the rules in its `CLAUDE.md` and
  release checklist); it waited for release 6. Its branch `release-6` takes `main` before `v6`.
  - Acceptance: `announce.yml` pinned to release 2 (`5091e98`) on Tiggidy Taggidy's `main`
    before release 6 is tagged; the rules for release notes and the catcher in its `CLAUDE.md`
    and its release checklist.
  - Verify: release 6 appears in the public channel on its own.
  - Depends on: release 2 of Taaada; the owner's yes (2026-12-11).

### Checkpoint: version 1

- [x] A release of Stickler and one of saeksiboii appeared in the public channel on their own
  (saeksiboii 5 on 2026-12-10, Stickler 18 on 2026-12-11).
- [x] The README's status shows version 1 as done; the scratch repository is archived or
  deleted, as the owner says: deleted, with the branch `trial`, on 2026-12-10 (owner).
- [x] The specs describe what exists; what was learned is in `docs/lessons.md`.
  Specs checked against the code on 2026-12-15.

## After version 1

- [x] **announce-release-14: `check_part` counts every stretch** (S): found 2026-12-15, done
  2026-12-15: `_Inspector` notices `</pre>`. After a
  `<pre>` without a language, the next `<code>` is not counted, however far behind it, because
  `_Inspector` does not notice `</pre>`: a part with a code block and 100 times `<code>` passes
  with 101 stretches. No announcement reaches it today (a part holds one paragraph, never a code
  block), and `split` counts correctly.
  - Acceptance: that part is refused; `<pre><code class="language-…">` still counts as one.
  - Verify: `uv run --locked pytest -q tests/test_announce_release_prepare.py`
  - Files: `src/taaada/announce_release/prepare.py`, its test file.

## Only major releases are announced (2026-12-29)

- [x] **announce-release-15: minor releases are not announced** (S): done 2026-12-29. The owner:
  "außer minor-Releases in Telegram – die nicht" (ADR 0007, addition). `prepare` writes no parts
  for `v<N>.<M>` and `v<N>.<M>.0` with M above 0, and `send` is skipped.
- [ ] **announce-release-16: the announcing projects take the new workflow** (S): each pins
  `announce-release.yml` by full commit SHA, so it keeps announcing minor releases until its
  `announce.yml` is moved. After this branch is merged, move the `uses:` line of Stickler,
  Tiggidy Taggidy and saeksiboii to the commit on `main` that holds this change. Until then they
  should not publish a minor release they do not want announced.
  - Acceptance: the three `announce.yml` pin that commit.
  - Verify: the next minor release of a project gives a green run with `send` skipped and no
    message in the channel.
  - Files: in each project, `.github/workflows/announce.yml`.
  - Depends on: the merge of this branch; the owner's yes for each project.
