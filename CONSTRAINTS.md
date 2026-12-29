# Constraints

Last reviewed: 2026-12-10 by the project owner (Day 1).

Applies to everything in this repository: the Python in `src/`, `scripts/` and `tests/`, and the workflow. `scripts/ai_usage.py` is an unchanged copy from the kickoff plugin and keeps that plugin's terms: the floor applies to it; lint, types, format, coverage and mutation testing do not.

## Floor (always enforced, no setup required)

- No new suppression comments: `# noqa`, `# type: ignore`, `# pragma: no cover`, `# pragma: no branch`, `# pragma: no mutate`
- No unimplemented stubs: `raise NotImplementedError`, a body that is only `...`, an `except` that only passes, work marked as still to do
- No skipped or deleted tests without a reason in the commit message: `@pytest.mark.skip`, `@pytest.mark.skipif`, `@pytest.mark.xfail`, `pytest.skip(`, a deleted test file, an assertion removed
- No lowered numbers: a threshold in this file, in `pyproject.toml` or in `scripts/check.sh` (`fail_under`, `--cov-fail-under`, `--min`) that is gone or lower than before
- No secrets in source: tokens and keys only come from the environment or the platform's credential store. This repository holds none at all
- No build output or large binaries in git: archives, wheels and key files (`.tar`, `.tgz`, `.gz`, `.xz`, `.zst`, `.zip`, `.whl`, `.pem`, `.key`) and `mutants/`, `dist/`, `.venv/` are in `.gitignore`
- This file does not get weakened to make a change pass

Checked by `uv run --locked python scripts/floor_guard.py` (diff-based, exit 0 clean / 1 violation / 2 guard could not run), ported from the reference in `agent-skills/constraint-driven-development/references/floor-guard.md`.

## Enforced with numbers

| Dimension | Rule | Checked by | Runs at |
|-----------|------|-----------|---------|
| Lint | Zero errors; rules E, F, W, I, B, UP, SIM; line length 100; target py314 | `uv run --locked ruff check .` | fast, task, full |
| Format | Zero files needing reformat | `uv run --locked ruff format --check .` | fast, task, full |
| Types | `mypy --strict` over `src`, `scripts` and `tests`, zero errors | `uv run --locked mypy` | fast, task, full |
| Floor | Zero floor violations in the diff | `uv run --locked python scripts/floor_guard.py` (CI: `--base` = the state before the push) | task, full |
| Tests | All tests pass; a hanging test prints its stack after 60 s | `uv run --locked pytest -q` | task, full |
| Coverage | Line coverage >= 85 % of `src/taaada` and `scripts` (branch coverage is measured as well) | `uv run --locked pytest -q --cov --cov-fail-under=85` | task, full |
| Mutation | The tests catch >= 95 % of the mutants of `src/taaada` and the two scripts `floor_guard.py` and `mutation_gate.py` (a failing test or the time limit) | `uv run --locked mutmut run`, then `scripts/mutation_gate.py --min 95` | full |
| Version | The version is `<major>.<minor>` (two numbers, no leading zeros, ADR 0007) and the same everywhere it appears (`pyproject.toml`, `uv.lock`, `taaada.__version__`); in CI a tag equals `v` plus the version | tests in the suite; a step in `.github/workflows/check.yml` and one in `release.yml` | task, full |
| Secrets | No secrets in the files of the work tree; none anywhere in the git history | `gitleaks dir` over the files git knows about (task, local only); `gitleaks git . --redact --no-banner` (CI) | task (local), full (CI) |
| Workflow | In the job of `announce-release.yml` that holds the token, only `actions/*` pinned by a full SHA, and runtime packages only with hashes from `uv.lock` | `tests/test_workflows.py` | task, full |

Reasons:
- **Coverage 85 %** (2026-12-10, ADR 0006): the owner's number, as in `infra`; mutation testing carries the weight.
- **Mutation 95 %** (2026-12-10, ADR 0006): the owner's number, as in `infra`. If the first real code cannot reach it without tests that check nothing, the number is the owner's to change.
- **mypy strict** (2026-12-10, ADR 0006): costs little on new code and much when switched on later.
- **Violations block:** `.githooks/pre-commit` runs `scripts/check.sh task`; a red check prevents the commit. CI runs `scripts/check.sh full` on every push and pull request.
- **Time budget:** `fast` < 10 s, `task` < 90 s (ADR 0006 sets "seconds" and "at most 90 seconds"; the 10 s is a reading of "seconds").

Property-based tests (hypothesis 6.170.40) go where the code has a real invariant (ADR 0006).

## Measured, not yet enforced

| Metric | Today | Direction |
|--------|-------|-----------|
| – | – | – |

## Exceptions

| ID | Rule | Path | Reason | Owner | Expires |
|----|------|------|--------|-------|---------|
