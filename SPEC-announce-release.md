# Spec: `announce-release`, version 1

Status: approved by the owner on 2026-12-10 ("ja"). Module of [SPEC.md](SPEC.md). Depends on `split` and `telegram`.

## Objective

When the owner publishes a release of one of his projects, it appears in his Telegram channel
without him doing anything, and the message is detailed enough that the new features are clear
([intent](docs/intent/0001-taaada.md)). Version 1 is done when Stickler and saeksiboii both
announce, Stickler first.

It runs in GitHub Actions, in the repository of the project that has the release
([ADR 0001](docs/adr/0001-what-it-is-and-where-it-runs.md)). Every published release is
announced, pre-releases included, except a minor release.

**Only major releases are announced** (owner, 2026-12-29: "außer minor-Releases in Telegram – die
nicht"; [ADR 0007](docs/adr/0007-release-numbering.md)). A tag `v<N>`, `v<N>.0` or `v<N>.0.0` is a
major release. A tag `v<N>.<M>` or `v<N>.<M>.0` with M above 0 is a minor one: `prepare` says so
in the log, writes no parts and asks GitHub for nothing, `send` is skipped and the run is green.
Numbers have no leading zeros. Every other tag is announced as before.

## What a reader sees

```text
Stickler · Release 17                      ← bold, a link to the release page

Stickler is ready for FlatPark, a Flatpak remote that installs the official .deb and
keeps it up to date (how to install). Nothing changes for an installed Stickler.
```

The rest of the notes ("Changed", "Fixed", the changelog link) stays on the release page,
which the first line links (owner, 2026-12-10).

1. The first line is the project's name, a middle dot and the release's name, in bold, linking
   to the release page. If the release has no name, its tag stands in. A pre-release adds
   " (pre-release)". The projects name a release `Release <major>.<minor>: <catcher>`, the catcher being
   the one thing the release is about, and say it again in the first paragraph of the notes
   (owner, 2026-12-10). So the first line already carries the catcher in bold; Taaada takes the
   name as it is and does not look for a catcher or set the first paragraph apart.
2. Below it comes the first paragraph of the release notes, and nothing else (owner,
   2026-12-10: "nur die Überschrift, den Catch und den ersten Absatz"). The first paragraph is
   the first block of the notes that is a paragraph and not a heading (a heading is a paragraph
   whose text is all bold). A list, a quote, a code block, a table, a rule and a picture
   without alternative text are not paragraphs; a picture with alternative text is one (its
   text as a link, as in the table below) and can be the first. Lists, rules and pictures
   without text are recognised by what Taaada made of them: a text that starts with a list
   marker, or is only `———` or `picture`. It is taken as it is, in its language, with its formatting and links;
   nothing is translated, shortened or added. Superseded: until 2026-12-10 the whole notes were
   posted.
3. A release is meant to be one message (owner, 2026-12-10: "das Ziel sollte eine sein, nur
   im Notfall mehr"). On that day all 23 releases of Stickler, saeksiboii and `infra` fitted
   one; the longest notes had 2,811 characters. Notes that do not fit one message become two
   or three, in order. Only the first one notifies with sound; the others are silent, so a
   release is one ping. Parts are not numbered. A first paragraph that would need more than
   three messages is not announced: `prepare` fails, nothing reaches the channel, and the owner
   shortens it. With the first paragraph alone this is a safety net, not a rule for writing;
   the projects' former rule of at most 3,500 characters of notes is dropped (owner,
   2026-12-10).
4. A release without notes, or whose notes have no paragraph, is announced with the first line
   alone.
5. No link preview is shown (owner, 2026-12-10).

## How the notes become a Telegram message

GitHub's notes are Markdown; Telegram shows only a few kinds of formatting. Taaada does not read
Markdown itself. It asks GitHub to render the notes (`POST /markdown`, mode `gfm`, with the
repository as context), which gives exactly the HTML of the release page, and turns that HTML
into the blocks of `split` with Python's own `html.parser`:

| In the notes | In the channel |
|---|---|
| Heading, any level | a bold line |
| Bold, italic, strikethrough, inline code | the same |
| Link, also `#12` and `@name` as GitHub links them | a link |
| Bulleted list | lines starting with `•`, nested ones indented |
| Numbered list | lines starting with `1.`, `2.`, … |
| Task list | lines starting with `☐` or `☑` |
| Code block | a code block, with its language |
| Quote | a quote |
| Picture | its alternative text as a link to the picture's own address; without one, "picture" |
| Table | a code block, one row per line, cells separated by ` | ` |
| Horizontal rule | a line of `———` |
| Folded section (`<details>`) | its summary in bold, then its content |
| Anything else | its text, without formatting |

Text is never dropped: a tag Taaada does not know loses its formatting and keeps its words.
The one exception is what no reader sees on the release page: the content of `<script>` and
`<style>`.

Readings the build pinned by tests (2026-12-10): a list is one paragraph with a line per item,
nested items indented by four spaces; a task item's box stands in place of its bullet or
number; a numbered list honours `start`; paragraphs inside a quote are a blank line apart, a
quote inside a quote is flattened into it, and a code block inside a quote becomes inline
code; a code block takes its language from `lang`, from a `language-…` class or from GitHub's
`highlight-source-…`, and loses its syntax colours; a link is written only for `http` and
`https` addresses, so a relative one keeps its text and gets none; elements nested deeper than
32 levels keep their text and lose their structure.

## Interface

**The command.** `taaada announce-release` has two steps, because only one of them needs the
bot's token:

- `taaada announce-release prepare --repository <owner/name> --tag <tag> --project <name>
  [--output <file>]` reads the release from GitHub, renders and splits it, and writes the parts
  as JSON (to the file, or to standard output). It needs no secret beyond the workflow's own
  read-only `GITHUB_TOKEN`.
- `taaada announce-release send --channel <id or @name> [--parts <file>]` reads that JSON (the
  file, or standard input) and sends the parts, at least one second apart. It reads the token
  from the environment variable `TELEGRAM_BOT_TOKEN` and takes it from nowhere else.

**The workflow.** `.github/workflows/announce-release.yml` in Taaada's repository is called from
a project's repository:

```yaml
# .github/workflows/announce.yml in Stickler
on:
  release:
    types: [published]
jobs:
  announce:
    permissions:
      contents: read
      actions: read   # the called workflow reads its own commit from the run
    uses: niklastshiang/taaada/.github/workflows/announce-release.yml@<full commit sha>
    with:
      project: Stickler
    secrets:
      TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}
      TELEGRAM_CHANNEL: ${{ secrets.TELEGRAM_CHANNEL }}
```

It has two jobs. `prepare` has no secret. `send` declares the environment `announce`, which
holds the token and allows release tags only, and it is the only place the token exists. For a
minor release `prepare` sets the output `minor` to `true` and `send` is skipped; if that output
were lost, `send` would run and fail on the missing parts, so nothing is skipped by accident.
A project gets a change of the workflow only when it moves its pinned commit.

Only tags that begin with `v` are announced (the job's `if`; owner, 2026-12-10), so a release
like `beat-this-final0` gives no run. The release announced is the caller's tag (`github.ref_name`): the release's own tag, or the tag
chosen when the run is started by hand. `prepare` hands its parts to `send` as a job output.

The channel is a secret of the environment `announce` as well, `TELEGRAM_CHANNEL`, not an input
(2026-12-10): the private test channel has only a numeric id, which stays out of every public
repository and every log, and GitHub masks a secret in the logs. Moving a project from the test
channel to the public one is changing that secret.

**By hand, for tests.** The calling workflow can also be started by hand for an existing tag
(`workflow_dispatch`). With `TELEGRAM_CHANNEL` naming the private test channel, a release is
announced there without publishing anything.

## Behaviour that keeps it safe

1. In the job that holds the token, every piece of code is pinned by a commit SHA or a hash,
   and no third-party action runs (ADR 0001). GitHub's own actions are pinned by SHA.
2. Release notes are data. Nothing in them is run, and a link is written only for `http` and
   `https` addresses.
3. The token is in no log line, no error and no output of a job. Neither are raw answers of
   Telegram or GitHub.
4. `prepare` checks everything before anything is sent: there are at most three parts, and
   every part is within both limits of a message (4096 characters, 100 formatted stretches,
   counted on the finished HTML) and not empty. That the HTML is valid is not checked by
   parsing: `render` escapes everything and writes only the tags Telegram knows, and a test
   pins it for any blocks. If a part is over a limit, the run fails and nothing reaches the
   channel. `send` trusts nothing in the file it reads and checks all of it again.

   Readings the build pinned by tests (2026-12-10): the parts are a JSON document
   `{"version": 1, "parts": [...]}`, each part the finished Telegram HTML; the first line is
   reserved in the first part, so it never stands alone; its two tags are taken off the limit
   of every part, which therefore holds at most 98 formatted stretches from the notes; a
   release without notes makes no call to `POST /markdown`; `--channel` takes a negative id or
   `@name` of 5 to 32 characters; `prepare` exits 1 for anything GitHub or the notes do not
   allow; `send` exits 2 without a token, before anything is read, and 1 for a file it cannot
   trust or a part that fails.
5. If sending fails part-way, the run is red and names the part it failed at. Starting the run
   again sends all parts again; the owner deletes the doubles in the channel by hand.
6. The workflow asks for `contents: read` and `actions: read` and no other permission.
7. An edited or deleted release changes nothing in the channel.

## Success criteria

Automatic:

- Release 17 of Stickler, as GitHub renders it today (a recorded answer), gives exactly the
  message shown above, in one part.
- Each row of the table above has a test from HTML to blocks.
- Only the first paragraph follows the first line: notes that start with a heading, a list or a
  picture without alternative text give the first real paragraph after them; notes without a paragraph give the first
  line alone; nothing after the first paragraph appears (2026-12-10).
- A first paragraph of 10,000 characters gives three parts, each within the limit, with nothing
  lost (the properties of `split`, through the whole path).
- Notes that contain `<script>`, a `javascript:` link and Telegram's own tags as text come out
  as plain text.
- A release without notes, one without a name, and a pre-release each give the first line as
  specified.
- `v22`, `v22.0`, `v7.0.0` and `v1` are announced; `v21.1`, `v22.10` and `v7.1.0` are not, and
  the run says so and stays green (2026-12-29).
- `send` with a stand-in for Telegram: parts in order, the first loud and the rest silent, one
  second apart on a clock the test controls; a failure at part 2 of 3 stops, exits non-zero and
  names part 2.
- A test fails if the token appears in anything `send` prints.

By hand, on the private test channel:

- Release 17 of Stickler, started by hand, looks like the message above in Telegram.
- A run started from a branch does not get the token and fails without posting. This is the
  test ADR 0001 asks for.
- The bot's only right in the channel is posting, and that is enough.
- What Telegram tells the bot about its own posts (`getUpdates` once, by hand): the answer is
  written into the spec of `relay`.

For real, done: releases appeared in the public channel on their own, and the owner did
nothing for any of them. Times are UTC. saeksiboii 5 (2026-12-10 20:40), Stickler 18
(2026-12-11 13:54), Tiggidy Taggidy 6 (2026-12-15 16:37), Stickler 19 (2026-12-15 17:14) and
saeksiboii 6 (2026-12-15 19:53).

## Out of scope (deferred)

- Following an edited or deleted release: the intent rules out following deletions.
- A filter for small releases: the intent rules it out.
- Translating: the intent rules it out.
- Pictures from the notes shown as pictures: version 3 decides how Taaada treats pictures.
- (Tiggidy Taggidy was listed here, as its repository was private. Its repository is public,
  and on the owner's word of 2026-12-11 it announces from release 6 on: announce-release-13.)
- Resuming after a failure without doubles: only if it ever happens.
- Blog posts: version 4.

## Open

For the owner:

1. **The channel's address.** Settled: `@tshia_ng` (owner, 2026-12-10). `taaada` and
   `taaadaaa` belong to users; `taaada_ng` and `tshia_ng` looked free on 2026-12-10. The address is the secret `TELEGRAM_CHANNEL` of each
   calling repository, not part of the code.

Settled by the trials of 2026-12-10 (tasks announce-release-1 and -2; the runs are linked in
[ADR 0001](docs/adr/0001-what-it-is-and-where-it-runs.md), *Confirmed by trial*; the trial
workflow was on the branch `trial`. The scratch repository `niklastshiang/taaada-trial` and the branch `trial` were deleted on 2026-12-10 (owner); the links to their runs no longer resolve, and the run ids stay as the record.):

2. *How the `send` job gets Python and Taaada, pinned, without a third-party action.* The runner
   `ubuntu-26.04` has Python 3.14.4 on board. The job checks Taaada out at one commit
   (`actions/checkout`, pinned), installs the runtime packages with
   `pip install --require-hashes --only-binary :all:` from a requirements file with hashes that
   `uv export` writes from `uv.lock`, and runs Taaada from the checkout (`PYTHONPATH=src`),
   without building it. Run
   [48575551009](https://github.com/niklastshiang/taaada-trial/actions/runs/48575551009).
   The requirements file is in the repository, and a test fails when it differs from `uv.lock`.
3. *How the called workflow learns its own commit.* GitHub's contexts name only the caller
   (`github.job_workflow_sha` is empty). The run itself knows: `GET
   /repos/{caller}/actions/runs/{run_id}` lists `referenced_workflows` with the commit the
   caller pinned. That needs `actions: read`, which the caller grants. The other way, the
   caller repeating the commit as an input, was not chosen: two copies of one number can drift.
4. *Whose environment a called job uses.* The calling repository's.

5. *The size limit of `POST /markdown`.* Tried by hand on 2026-12-10: notes of 200,000 and
   400,000 characters were rendered; 450,000 were refused with HTTP 403, "This API renders
   Markdown text up to 400 KB in size." Such a release fails in `prepare`, loudly, and nothing
   is posted. The call counts against the ordinary rate limit (5,000 an hour with a token).

## Sources

Read on 2026-12-10.

- https://core.telegram.org/bots/api and https://core.telegram.org/bots/faq
- https://docs.github.com/en/rest/markdown/markdown
- https://docs.github.com/en/rest/releases/releases
- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
- https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows
- https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations
- https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments
- https://docs.github.com/en/rest/deployments/environments and
  https://docs.github.com/en/rest/deployments/branch-policies
- Release 17 of Stickler, https://github.com/niklastshiang/stickler/releases/tag/v17
