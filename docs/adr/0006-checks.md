# ADR 0006: Checks, coverage and mutation testing

- Status: accepted
- Date: 2026-12-10
- Decided by: owner

## Context

The owner's principles ask for a quality bar from the first commit, in three tiers with time
budgets. The stack ([ADR 0002](0002-stack.md), [ADR 0003](0003-versions.md)) needs numbers for
it. On 2026-12-04 the owner set the numbers for `infra` (its ADR 0012) and asked for mutation
testing and property-based testing in every project. Type checking is new for his projects.

## Options

Put to the owner as one table, with the points where another choice was possible:

- **Line coverage:** 80 % (the default of `constraint-driven-development`), 85 % (`infra` since
  2026-12-04, because mutation testing carries the weight) or 95 % (`infra` before that).
- **Mutation score that blocks:** 60 % (the template's start for code never mutated before) or
  95 % (`infra`). The code is new and its tests are written for it from the start; the risk of
  95 % is a red CI in the first days, when help texts and messages bring many mutants.
- **mypy:** `strict` or its defaults. Strict costs little on new code and much when switched on
  later.
- **Operating systems in CI:** Linux only. The server and the runners are Linux; Taaada runs
  nowhere else.

## Decision

"ja" to the proposal:

| What | Value | Tier |
|---|---|---|
| Line coverage | at least 85 %; branch coverage is measured as well | task, full |
| Mutation testing (mutmut 3.10.0) | blocks below 95 % | full |
| Property-based tests (hypothesis 6.170.40) | where the code has a real invariant | task, full |
| Type checking (mypy 2.4.1) | `strict` | fast, task, full |
| ruff | the rules of Stickler and `infra`: `E`, `F`, `W`, `I`, `B`, `UP`, `SIM`, line length 100 | fast, task, full |
| CI | one job on Linux (`ubuntu-26.04`) | full |
| Time budget | fast: seconds; task: at most 90 seconds | – |

## Consequences

- `CONSTRAINTS.md` states these numbers, and `scripts/check.sh` enforces them from the first
  commit. The floor guard reports a lowered number, a new suppression (`# type: ignore`,
  `# noqa`, `# pragma: no cover`), a skipped test and a stub.
- hypothesis 6.170.40 (2026-12-10, MPL-2.0, a development dependency only) joins the versions of
  ADR 0003.
- The mutation gate counts a mutant as caught when a test fails on it or the tests run into the
  time limit, as in `infra`. A help text is caught by one test of the `--help` output.
- Invariants that get a property-based test: the parts of a split text give back the whole
  text; no part is over its network's limit; the byte offsets of a Bluesky link point at the
  link's characters.
- Calls to Telegram, Mastodon and Bluesky never leave the machine in a test; the real services
  are checked by hand on a private channel and test accounts before a release.
- If the first real code cannot reach 95 % mutation score without tests that check nothing, the
  number is the owner's to change, not Claude's.

## Sources

Read on 2026-12-10.

- https://pypi.org/pypi/hypothesis/json
- https://mypy.readthedocs.io/en/stable/command_line.html (`--strict`)
- `infra`, `docs/adr/0007-checks.md` and `docs/adr/0012-coverage-and-mutation.md`
- `constraint-driven-development`, *Sane Defaults* (agent-skills plugin)
