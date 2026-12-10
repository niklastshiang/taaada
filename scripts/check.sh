#!/usr/bin/env bash
# Mirrors the "Checked by" column in CONSTRAINTS.md. On any deviation, CONSTRAINTS.md wins.
#   fast: after every change (< 10 s)
#   task: before every commit, also the pre-commit hook (< 90 s)
#   full: CI; everything in task, the floor guard over the whole push (BASE), and slow checks
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

stage="${1:-task}"
case "$stage" in
  fast | task | full) ;;
  *) echo "check.sh: unknown tier '$stage' (use fast, task or full)" >&2; exit 2 ;;
esac

# A scaffold with unfilled placeholders is not a project yet.
if unfilled=$(git ls-files -co --exclude-standard -z | xargs -0 grep -IlE '\{\{[A-Z0-9_]+\}\}' --); then
  echo "check.sh: unfilled placeholders in:" >&2
  printf '  %s\n' "${unfilled//$'\n'/$'\n'  }" >&2
  exit 2
fi

# The hook must be on in every clone (principle *Hook in every clone*); CI sets CI and needs none.
if [[ "$stage" != fast && -z "${CI:-}" && "$(git config --get core.hooksPath || true)" != .githooks ]]; then
  echo "check.sh: the pre-commit hook is not enabled in this clone. Run:" >&2
  echo "  git config core.hooksPath .githooks" >&2
  exit 2
fi

floor_guard=(uv run --locked python scripts/floor_guard.py) # the floor guard command, one array element per word

# gitleaks over every file git knows about (tracked, staged, untracked, not ignored), values
# redacted. CI has its own job that scans the whole history.
secrets_in_work_tree() {
  if [[ -n "${CI:-}" ]]; then return; fi
  if ! command -v gitleaks > /dev/null; then
    echo "check.sh: gitleaks is not installed (version 8.30.1, see CLAUDE.md, Toolchain)." >&2
    exit 2
  fi
  local copy
  copy=$(mktemp -d)
  git ls-files -co --exclude-standard -z | xargs -0 cp --parents -t "$copy"
  gitleaks dir "$copy" --redact --no-banner --log-level error
  rm -rf "$copy"
}

fast() {
  uv run --locked ruff check .
  uv run --locked ruff format --check .
  uv run --locked mypy
}

task() {
  "${floor_guard[@]}"
  uv run --locked pytest -q --cov --cov-fail-under=85
  secrets_in_work_tree
}

full() {
  # The mutation run: the tests have to catch the changed code, not only run it (ADR 0006).
  rm -rf mutants
  uv run --locked mutmut run > /dev/null
  uv run --locked mutmut export-cicd-stats > /dev/null
  uv run --locked python scripts/mutation_gate.py --min 95
  if [[ -n "${BASE:-}" && "$BASE" != 0000000000000000000000000000000000000000 ]]; then
    "${floor_guard[@]}" --base "$BASE"
  fi
}

fast
if [[ "$stage" != fast ]]; then task; fi
if [[ "$stage" == full ]]; then full; fi
