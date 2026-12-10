# Lessons

Read through: 8f0dd1f (2026-12-10)

<!-- Before every release, read the commits since the one named above and look for work that
was done twice: a fix of a fix, a check that was red for a reason seen before, a correction by
the owner. Write one entry per finding, then move the line above to the newest commit read.
A lesson seen a second time becomes a rule in CLAUDE.md, and its entry says so. A lesson that
names nothing of this project is proposed to the owner for `house-rules`. -->

## A fact the spec lists as open is tried before the code that depends on it

- **Seen:** 2026-12-10, one hand test after `abe99d9` and `078bd5b` found both limits; reworked in `564bb9a`, `eba2533`
- **What happened:** The split spec counted UTF-16 units and said nothing of a limit on formatted stretches. Telegram counts code points and keeps only 100 stretches. A hand test on the test channel showed both after split-3 and telegram-1 were built, so split-5 and telegram-4 had to rework `split` and `render`.
- **Next time:** Put every platform limit that the code counts into a task of its own, tried by hand on the test channel before the module that counts it is briefed.
- **Became a rule:** not yet.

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
- **Became a rule:** not yet.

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
