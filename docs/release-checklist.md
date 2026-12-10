# Release checklist

Releases are numbered 1, 2, 3 and so on, one more for every release, fixes included
(`house-rules`, *Release*). The title is `Release <n>: <catcher>`.

## Steps, in order

1. Versions: check the pinned versions against ADR 0003; an update is its own commit.
2. Lessons: read the commits since the one named in `docs/lessons.md`, write one entry per
   finding.
3. `python3 scripts/ai_usage.py --record <device>`; the file in `docs/usage/` goes into the
   release commit.
4. `uv run --locked python scripts/badges.py` (needs the network); the SVGs are committed.
5. Bump the version in `pyproject.toml` and `src/taaada/__init__.py`, then `uv lock`.
6. `scripts/check.sh full`.
7. README: the latest release's catcher near the top, linked to its page; the status is true.
8. Release commit, then the tag, which equals the version (CI fails when it does not).
9. The release: title `Release <n>: <catcher>`, notes of at most 3,500 characters of Markdown
   that open with the catcher, with the AI figures filled in.
10. CI is green on the tag.

## Try by hand before the tag

- `taaada announce-release prepare` for a real release prints one part.
- `taaada announce-release send` posts that part to the private test channel
  (`TELEGRAM_BOT_TOKEN` and the channel id from the files in `~/.config/taaada/`, read by the
  shell, never printed).
- When `announce-release.yml` changed: the calling workflow, started by hand in a scratch
  repository made for the purpose, posts to the private test channel. The first one,
  `niklastshiang/taaada-trial`, was deleted on 2026-12-10 (owner); a tag needs the calling
  workflow in its own commit.
