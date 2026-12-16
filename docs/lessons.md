# Lessons

Read through: 2ab253d (2026-12-16)

<!-- Before every release, read the commits since the one named above and look for work that
was done twice: a fix of a fix, a check that was red for a reason seen before, a correction by
the owner. Write one entry per finding, then move the line above to the newest commit read.
A lesson seen a second time becomes a rule in CLAUDE.md, and its entry says so. A lesson that
names nothing of this project is proposed to the owner for `house-rules`. -->

## A fact the spec lists as open is tried before the code that depends on it

- **Seen:** 2026-12-10, one hand test after `abe99d9` and `078bd5b` found both limits; reworked in `564bb9a`, `eba2533`
- **What happened:** The split spec counted UTF-16 units and said nothing of a limit on formatted stretches. Telegram counts code points and keeps only 100 stretches. A hand test on the test channel showed both after split-3 and telegram-1 were built, so split-5 and telegram-4 had to rework `split` and `render`.
- **Next time:** Put every platform limit that the code counts into a task of its own, tried by hand on the test channel before the module that counts it is briefed.
- **Seen again:** 2026-12-11, `2447d93`: the dry run on the test channel showed that `getUpdates` without waiting does not always hand over every waiting update (six posts, then one, then one); relay-9 had to poll until nothing new came.
- **Became a rule:** 2026-12-11, CLAUDE.md ("Platform facts").

## The review of a cutting rule found the case the spec left out

- **Seen:** 2026-12-10, `abe99d9`, `a02c7a2`, `b6d6301`
- **What happened:** split-3 cut every block as if white space at the cut were noise. The review found that in a code block white space is content, so indentation was lost. The spec got a rule and split-4 was added, and the spec also gained rules 7 to 9 (errors, separators, a measure that adds up).
- **Next time:** When a spec says what to do with white space, quotes or code, list the block kinds one by one and give each its own rule before the first task.
- **Became a rule:** not yet.

## The owner's limit on parts came after `prepare` was built

- **Seen:** 2026-12-10, `51c73ae`, `9e3b85d`, `4faf682`
- **What happened:** The spec let an announcement run to many parts ("three or more"). The owner then decided on one message, three at most, and notes needing more are not announced. announce-release-6 was changed again: a new failure in `prepare`, a refusal when reading the parts, help pinned by tests, and the spec rewritten.
- **Next time:** Before briefing a task that decides what is posted, put the largest size the owner will accept to him as a question, with the case of a long release.
- **Became a rule:** not yet.

## Text that describes the program was left stale until a review

- **Seen:** 2026-12-10, `df6482b`
- **What happened:** The command-line description still said "Nothing of this exists yet" after `prepare` and `send` were built and reviewed. A review at the checkpoint found it and a subagent fixed it, with a changed test.
- **Next time:** Each task that adds a command lists the help and the description text among its files.
- **Seen again:** 2026-12-15, `6ba5078`: the specs of version 1 were checked against the code at the end of the version and corrected where the text was outdated or imprecise; `ae35f11` (announce-release-14, a miscount in `check_part`) was found on the way.
- **Became a rule:** 2026-12-16, CLAUDE.md ("Briefs list the texts").

## A value that must stay private was first written as a workflow input

- **Seen:** 2026-12-10, `5f8ee27`, before the workflow was built
- **What happened:** The spec of the workflow took the channel as an input, with a branch of "another channel" for tests. The private test channel has only a numeric id, which cannot sit in a public repository, so the spec was rewritten to make the channel a secret of the environment.
- **Next time:** In a public repository, ask of every value a workflow takes whether it may appear in a file or a log before it becomes an input.
- **Became a rule:** not yet.

## A push is not done until CI on `main` is green

- **Seen:** 2026-12-10, `e420899` to `8f0dd1f`; fixed in `c48056f`
- **What happened:** `tests/test_workflows.py` read files that mutmut does not copy into
  `mutants/`, so the mutation run of `check.sh full` failed. The hook runs only the tier `task`,
  so four commits were pushed while CI on `main` was red, and the owner was told CI was green.
- **Next time:** After every push, wait for the run on `main` (`gh run watch`) before saying it
  is green; a test that reads a file outside `src/` and `tests/` adds it to mutmut's `also_copy`.
- **Became a rule:** not yet.

## A subagent writes the code before the tests unless the brief makes it show the red run

- **Seen:** 2026-12-10, relay-7 (`b393cdf`); and again 2026-12-10, relay-6
- **What happened:** Both briefs said "tests first (see them fail)". Two subagents wrote the
  module first and said so in their reports; the tests then only confirmed what the code
  already did, and the mutation score fell from 96.7 % to 95.5 %.
- **Next time:** A brief for code asks for the failing test run in the report (the test names
  and the error), before the code exists; a report without it goes back.
- **Became a rule:** 2026-12-10, CLAUDE.md ("Who codes").

## Coding subagents share one work tree badly

- **Seen:** 2026-12-10, relay-7 (its first full check crashed: another agent's mutmut was using `mutants/`); 2026-12-11, rollout-1 (`c8c39cb` could only be committed after relay-10 was done: the commit hook checks the whole tree, and relay-10's half-written code failed ruff)
- **What happened:** Two subagents worked in the same checkout at once. The mutation run and the commit hook look at the whole tree, so each agent's work in progress broke the other's checks.
- **Next time:** One coding subagent at a time in this checkout; a second one at the same time gets its own worktree.
- **Became a rule:** 2026-12-11, CLAUDE.md ("Who codes").

## A brief that skips the mutation gate leaves the tests to be written twice

- **Seen:** 2026-12-10, relay-5 and relay-7 (`b393cdf`, the score fell from 96.7 % to 95.5 %, tests added in `a2d20a0`); 2026-12-11, relay-6, relay-8 and the first paragraph (the score fell to 94.96 %, under the gate, tests added in `371e3cf`)
- **What happened:** Briefs asked for `scripts/check.sh task` only, so new modules arrived without their mutants killed. Each time a second subagent had to read the code again and write the tests the first one should have written.
- **Next time:** Every brief for code asks for `scripts/check.sh full` and keeps the mutation score at least where it was.
- **Became a rule:** 2026-12-11, CLAUDE.md ("Who codes").

## An exact pin on a tool the computer updates by itself blocks every command

- **Seen:** 2026-12-11, `2094807` (Taaada) and `infra` (`6dc7f63`, the second time there after 2026-12-02)
- **What happened:** Homebrew updated uv to 0.13.14 overnight and the exact `required-version` stopped every `uv run`, including a subagent at work.
- **Next time:** Settled by the owner on 2026-12-11: uv is a minimum on the computer and exact only in CI (`bac97c0`, ADR 0003). Proposed for `house-rules`: a tool that the computer updates by itself is pinned as a minimum locally.

## The state's format for reports was built for one report and changed in the next task

- **Seen:** 2026-12-15 and 2026-12-16, `ce406da` (pictures-6), `b1f4f4a` (pictures-7)
- **What happened:** pictures-6 gave the state one `last_report` per network. pictures-7, which sends the reports, showed that this is not enough: after a restart an album report followed by another report could be sent again. The state now keeps the kinds of report already sent (`Progress.reports`, a list in the file, still version 3), so the format of pictures-6 was reworked one task later.
- **Next time:** When a task builds a state that a later task fills, list the cases of the later task (here: more than one kind of report per post and network, and a restart between them) in the acceptance of the state task.
- **Became a rule:** not yet.

## The time limit of the CI job was set before the mutation run had grown

- **Seen:** 2026-12-16, `b1f4f4a`, fixed in `e585134`
- **What happened:** The check job had a limit of 20 minutes from the scaffold (`7859e87`). The runs before took 11 to 17 minutes; the run of pictures-7 was cut off at 20. The tests take 13 seconds; the number of mutants grows with the code. The limit went to 40 minutes, no threshold changed.
- **Next time:** Look at the duration of the last CI run of `full` at the start of each version, and raise the limit before a task that adds a module of the size of the relay's loop.
- **Became a rule:** not yet.
