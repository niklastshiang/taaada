# Implementation plan: Taaada version 1

Source specs: [SPEC.md](../SPEC.md), [SPEC-split.md](../SPEC-split.md),
[SPEC-telegram.md](../SPEC-telegram.md), [SPEC-announce-release.md](../SPEC-announce-release.md),
approved by the owner on 2026-12-10. The tasks are in [todo.md](todo.md).

Status: proposed, 2026-12-10. Not approved yet; no task has started.

## Overview

Version 1 makes a published release of Stickler, then of saeksiboii, appear in the owner's
Telegram channel on its own. It needs three modules: `split` cuts a formatted text into parts,
`telegram` renders and sends them, `announce-release` turns a GitHub release into that text and
runs as a workflow other repositories call.

## Order

```text
trials on GitHub (announce-release-1, -2)        no product code; they decide how the workflow is built
        │
split-1 → split-2 → split-3
        │
telegram-1 → telegram-2 → telegram-3             first message on the test channel
        │
announce-release-3 … -7                          notes → blocks → parts → sent, from the laptop
        │
announce-release-8, -9                           the workflow, and the tests ADR 0001 asks for
        │
announce-release-10 … -12                        release 1, Stickler, saeksiboii
```

The trials come first because they carry the most doubt: three of the spec's open points are
about what GitHub does, and the documentation does not say. If a trial fails, the workflow's
design changes before any code depends on it. `split` and `telegram` do not depend on the
trials, so they can be built while a trial waits for the owner.

## Decisions for the build

- **Who writes the code.** Subagents on a cheaper model write the tests and the code of each
  task from a brief; Claude reviews every diff against the spec and runs the checks itself
  (owner, 2026-12-10). Tests come first in every task.
- **`announce-release` is a package, not one file.** `src/taaada/announce_release/` with
  `notes.py` (GitHub's HTML to blocks), `github.py` (the two calls to GitHub), `prepare.py` and
  `send.py`. The spec index says "one file per module id"; it is changed to "one file or
  package" with task announce-release-3.
- **A scratch repository for the trials.** The trials and the workflow's tests need a second
  repository that calls Taaada's workflow, with an environment and a secret. Using Stickler for
  that would put trial runs and trial tags into a real project. The plan proposes a public
  scratch repository, `niklastshiang/taaada-trial`, with a dummy secret; it never holds the real
  token and is deleted or archived after version 1. Creating it needs the owner's yes.
- **Recorded answers as test data.** What GitHub answers for release 17 of Stickler (the release
  and its rendered HTML) is saved once under `tests/data/` and is what the tests run against.
  Both are public.
- **The mutation gate covers the new code** (`src/taaada/` is in its set). A task is not done
  below 95 %.

## Risks

| Risk | Impact | What the plan does |
|---|---|---|
| A job in a called workflow cannot use the calling repository's environment | The token would have to be a repository secret, against ADR 0001 | Trial announce-release-1, first; if it fails, the owner decides between a workflow file per repository and another design |
| The `send` job cannot get Python 3.14 and Taaada, pinned, without a third-party action | The job that holds the token would run code that is not pinned | Trial announce-release-2; fallback: `send` uses only Python's standard library, from a checkout pinned by SHA |
| Telegram counts message length differently from UTF-16 units, or limits formatted stretches | A part is refused although `prepare` passed it | The first hand check on the test channel (after telegram-3) sends the edge cases |
| GitHub's rendered HTML holds tags the table in the spec does not name | Formatting lost, never text | Unknown tags keep their text (spec); the recorded release and a made-up torture document are test data |
| `POST /markdown` refuses long notes or is rate-limited | A long release is not announced | Hand check in announce-release-5; the run fails loudly and nothing is posted |
| The mutation gate at 95 % is hard for HTML conversion code | Tasks take longer | Small pure functions, one row of the spec's table per test; the number is the owner's to change, not Claude's |

## What the owner has to do, and when

| When | What |
|---|---|
| Before announce-release-1 | Say yes or no to the scratch repository |
| Before the hand check after telegram-3 | Create the private test channel; create the bot at @BotFather; make it an admin of the test channel with the right to post only; put its token into a file on the laptop that Claude never reads (the plan names the path with the owner) |
| Before announce-release-8 | Put the token into the environment `announce` of the scratch repository (`gh secret set`, typed by the owner) |
| Before announce-release-11 | Create the public channel and add the bot; say yes to a workflow file and an environment in Stickler, and set the secret there |
| Before announce-release-12 | The same for saeksiboii |

## Open questions

- The scratch repository: yes, or trials in Stickler instead?
- The channel's address (`taaada_ng` and `tshia_ng` looked free on 2026-12-10); needed only for
  announce-release-11.
