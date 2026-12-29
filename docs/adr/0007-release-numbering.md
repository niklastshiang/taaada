# ADR 0007: Release numbers are major and minor

- Status: accepted
- Date: 2026-12-29
- Decided by: owner

## Context

Releases 1 to 3 were numbered with plain integers, +1 per release, after the owner's principle
*Release numbering* of that time. No earlier ADR of this repository recorded it; it stood in
`CLAUDE.md`, `CONSTRAINTS.md` and the release checklist. A release that changed nothing for an
installed program counted like one with a new feature.

## Decision

The owner, on 2026-12-29; it replaces the plain integers in all his projects:

- A release number is `<major>.<minor>`, two numbers and no third.
- A major release is one with a catcher worth announcing; a minor one is everything between two
  of them (fixes, a new package, a small change). The owner says which it is when the catcher is
  settled.
- Not SemVer: the number promises nothing about compatibility. The count goes on and never
  starts again.
- The tag is `v<major>.<minor>`, the title on GitHub `Release <major>.<minor>: <catcher>`. Where
  a tool asks for three parts, `.0` is appended.
- CI fails when the tag and the version in the code differ.

## Consequences

- The version in the code goes from `3` to `3.0`. The tags `1`, `2` and `3` stay as they are.
- Taaada's own tags gain the `v` from the next release, which is `4.0` or `3.1`.
- `check.yml` and `release.yml` compare the tag with `v` plus the version.
- Whatever uses a release's number as both tag and version has to tell them apart: the role
  `taaada` in `infra` does, and has to change when the next release is installed.
- Which releases are announced is unchanged; whether minor ones shall be is an open question
  (`tasks/todo.md`).

## Sources

The row *Release numbering* of the owner's kickoff principles (read on 2026-12-29).
