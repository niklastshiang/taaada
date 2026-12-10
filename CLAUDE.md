# Taaada

Relays what the owner writes in his Telegram channel to his Mastodon and Bluesky accounts, and announces releases of his projects in that channel. It is at Day 1: only the skeleton exists.

Read CONSTRAINTS.md before writing code. Do not weaken it to make a change pass.

- Intent: docs/intent/0001-taaada.md (confirmed by the owner on 2026-12-10). Where the kickoff stands: docs/kickoff-notes.md.
- Specification: SPEC.md is the index with the capability map and the build order; each module has its own `SPEC-<module>.md`, written and approved before its code (living documents; when a decision changes, update the spec first)
- Plan and tasks: tasks/plan.md, tasks/todo.md, not written yet. A task is named by its module and a number within it (`<module>-3`), a checkpoint by its module; there is no counter for the whole project.
- Decisions: docs/adr/ (Day 1 decisions: ADR 0001 to 0006, 2026-12-10). 0001 what it is and where it runs, 0002 stack, 0003 versions, 0004 licence (MIT), 0005 repository (public), 0006 checks.
- Working rules: the `house-rules` skill of the `kickoff` plugin; this file and the ADRs win over it.
- Who codes (owner, 2026-12-10): Claude writes no code itself. It hands the coding to cheaper subagents and reviews what they return. Claude briefs, reviews and decides nothing the owner should decide.
- Languages: code, comments, docs and commit messages in English. Talk to the owner in German.
- Stack: Python 3.14 (one package, `src/taaada/`), uv, httpx, regex, ruff, mypy, pytest, hypothesis, mutmut (ADR 0002, ADR 0006). Versions: see ADR 0003 (Python 3.14, uv 0.13.13, httpx 0.29.0, regex 2026.12.8, ruff 0.17.6, mypy 2.4.1, pytest 9.2.0, pytest-cov 7.1.0, coverage 7.18.0, mutmut 3.10.0, hypothesis 6.170.40, gitleaks 8.30.1), checked on 2026-12-10; checked again before every release, an update is its own commit (ADR 0003).
- Toolchain: uv 0.13.13 is the only tool the computer needs (on the owner's Fedora Atomic it comes from Homebrew; nothing is layered onto the host). `uv sync --locked` installs Python 3.14 (`.python-version`) and the pinned packages into `.venv/`. Start every tool with `uv run --locked`. `required-version` in `pyproject.toml` stops a different uv. gitleaks 8.30.1 must be on the PATH for the tier `task` (here: `~/.local/bin/gitleaks`); CI fetches it by checksum.
- Checks: `scripts/check.sh fast` after every change (< 10 s; measured 0.3 s warm), `scripts/check.sh task` before every commit (< 90 s; also the pre-commit hook; measured 2.5 s), `scripts/check.sh full` in CI (adds the mutation run; measured 26 s). Enable the hook in every clone: `git config core.hooksPath .githooks`.
- Start of a session: `git fetch`, then see how far the checkout is behind its remote branch and `main`, and whether `main` is green (`gh run list --branch main --limit 1`). Write specs, plans and task lists only on a current checkout.
- Run the real program: `uv run taaada --version` (prints the version) and `uv run taaada --help` (says what it will be). Nothing else runs yet.
- Large features: an interview first (`interview-me`), its result in `docs/intent/<feature>.md` from `docs/intent/0000-template.md`, confirmed by the owner before the spec.
- Lessons: before every release, read the commits since the one named in `docs/lessons.md` for work that was done twice, and write one entry per finding. A lesson seen a second time becomes a rule in this file.
- Usage per device: at the end of every session that commits and before every release, `python3 scripts/ai_usage.py --record <device>` (a short name of one's own, never the host's); `docs/usage/<device>.json` goes into that commit. `--summary` adds up every device for the README.
- Badges: `uv run --locked python scripts/badges.py` renders the README badges from shieldcn.dev into `docs/badges/*.svg` (needs the network; runs the tests for the coverage figure). Run it after changes that move the numbers (coverage, AI cost, tokens) and before every release; the SVGs are committed.
- Releases are numbered 1, 2, 3 … (+1 per release, every release counts, fixes included). The version is in `pyproject.toml` and `src/taaada/__init__.py`; CI fails when a tag and the version differ. Each release publishes how the project was made (who wrote the code, who decided, which guardrails held, what the AI cost).
- Every commit is public (ADR 0005): the repository will be public from its first push. No secret, no private address, no private name goes in.
- Facts about outside projects (maintenance, licence, versions, platform rules) come from the web on the day they are written down, with that date.
- Secrets: this repository holds none. The Telegram bot token is a secret of a GitHub environment in each announcing repository (ADR 0001), never in this one. The Mastodon token and the Bluesky app password exist only on the owner's server; their exact file paths are decided with the role in `infra` and named here then. Never `source`, `cat` or print a secret, never print raw API responses, never put one into a subagent's brief. Check them only by metadata or a silent pattern match.
