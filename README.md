<h1 align="center">Taaada</h1>

<p align="center">
  <strong>Write once in a Telegram channel. It appears on Mastodon and Bluesky.</strong>
</p>

<p align="center">
  <a href="LICENSE">MIT licence</a> ·
  <a href="docs/adr/">Decisions</a> ·
  <a href="docs/intent/0001-taaada.md">Intent</a>
</p>

---

## What is this

Taaada is for one person: its owner. It will have two jobs. Neither exists yet.

- **Relaying.** What he writes by hand in his public Telegram channel also appears on his
  Mastodon and Bluesky accounts. A long text becomes several posts. This part will run as a
  small service on his server.
- **Announcing.** A new release of one of his projects, or a new blog post on
  [tshia.ng](https://tshia.ng), appears in the channel on its own. This part will run in
  GitHub Actions.

Both are one Python package. Readers install nothing; they subscribe to the channel.

## Status

**Day 1. Nothing runs yet.** The decisions are written down and the checks are in place. There is
no Telegram, Mastodon or Bluesky code. The only command is the skeleton:

```console
uv run taaada --version
uv run taaada --help
```

## How it is being made

The owner decides everything: what Taaada does, which tools it uses, what a check allows. Claude
(Anthropic's AI) writes the code, through smaller, cheaper AI models that Claude briefs and whose work it
reviews. The owner does not write the code himself.

Guardrails that hold from the first commit (details: [CONSTRAINTS.md](CONSTRAINTS.md)):

- Every decision is an [ADR](docs/adr/), written before the code that depends on it.
- Tests come with the code. Line coverage must stay at 85 % or more. Mutation testing changes
  the code in small ways; the tests must catch 95 % or more of those changes.
- `mypy --strict`, ruff, and a floor guard that fails when a change adds a suppression, a skipped
  test, a stub or a lowered number.
- A pre-commit hook and CI run the same checks. A secrets scan runs on every commit and on the
  whole history in CI.
- Every commit is public. The repository holds no secret.

What the AI cost is recorded per computer from the first commit on, in `docs/usage/`, and will be
shown here at the first release. No figure is shown before it is measured.

## Build it yourself

You need [uv](https://docs.astral.sh/uv/) 0.13.13 and [gitleaks](https://github.com/gitleaks/gitleaks)
8.30.1. uv installs Python 3.14 and every package at the pinned version.

```console
git clone https://github.com/niklastshiang/taaada.git
cd taaada
git config core.hooksPath .githooks   # the pre-commit hook; every clone needs it
uv sync --locked
uv run taaada --version
scripts/check.sh fast                 # after every change
scripts/check.sh task                 # before every commit
scripts/check.sh full                 # what CI runs, with mutation testing
```

## Repository layout

```text
src/taaada/     the package (only the command line so far)
tests/          the tests
scripts/        check.sh, the floor guard, the mutation gate, ai_usage.py
docs/adr/       the decisions of Day 1
docs/intent/    what the owner wants, confirmed by him
.github/        CI
```

## Licence

MIT, see [LICENSE](LICENSE). `scripts/ai_usage.py` is copied unchanged from the owner's
[kickoff plugin](https://github.com/niklastshiang/claude-obscure), which is under MIT as well.
