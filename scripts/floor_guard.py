#!/usr/bin/env python3
"""Floor guard: diff-based check of the floor from CONSTRAINTS.md.

Python port of the reference from agent-skills/constraint-driven-development
(references/floor-guard.md). Contract: exit 0 = clean, 1 = violation, 2 = guard could not
run. Reports the rule and location, never the value of a secret.

Usage: uv run python scripts/floor_guard.py [--base <ref>]   (default: HEAD = uncommitted work)
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import NoReturn


def git(args: list[str], *, diff_exit: bool = False) -> str | None:
    """Call git; None on error. `diff --no-index` exits with 1 when there are differences."""
    proc = subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if proc.returncode == 0 or (diff_exit and proc.returncode == 1):
        return proc.stdout
    return None


def bail(msg: str) -> NoReturn:
    print(f"floor-guard: {msg}", file=sys.stderr)
    sys.exit(2)


@dataclass
class Line:
    file: str
    text: str


SUPPRESSIONS = re.compile(
    r"#\s*noqa|#\s*type:\s*ignore|#\s*pragma:\s*no\s*(cover|branch|mutate)|#\s*ruff:\s*noqa"
    r"|#\s*pyright:\s*ignore|#\s*mypy:\s*ignore|gitleaks:allow"
)
STUBS = re.compile(
    r"raise\s+NotImplementedError|except\b[^:]*:\s*pass\b|\bTODO\b|\bFIXME\b|\bpass\s*#\s*stub"
    # a body that is only `...` (a line of its own, or after the colon of a def or class)
    r"|^\s*\.\.\.\s*$|^\s*(async\s+)?(def|class)\b.*:\s*\.\.\.\s*$"
)
SKIPS = re.compile(
    r"@pytest\.mark\.(skip|skipif|xfail)\b|\bpytest\.(skip|xfail|importorskip)\("
    r"|\bunittest\.(skip|skipIf|skipUnless|expectedFailure)\b"
)
# Patterns only; the value is never printed. The repository holds no secrets at all (CLAUDE.md).
SECRETS = re.compile(
    r"\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{30,}\b"
    r"|BEGIN [A-Z ]*PRIVATE KEY"
    r"|\b\d{8,10}:[A-Za-z0-9_-]{35}\b"  # a Telegram bot token
)
BINARIES = re.compile(
    r"\.(qcow2|iso|img|raw|rpm|tar|tgz|gz|xz|zst|zip|whl|pem|key)$", re.IGNORECASE
)
# A number the checks read from a config or a script (not from a document): coverage's
# `fail_under`, pytest-cov's `--cov-fail-under`, the mutation gate's `--min`.
SETTING = re.compile(r"(?:fail[_-]under|--min)\s*[= ]\s*(\d+(?:\.\d+)?)")
EXCEPTION_ROW = re.compile(r"^\| *(W|E)\d+ *\|")

MIN_BEFORE = re.compile(
    r"(>=|>|≥|at least|minimum|\bmin\b|no less than|not fall|not drop|fail[-_]under=?)\s*$"
)
MAX_BEFORE = re.compile(
    r"(<=|<|≤|at most|maximum|\bmax\b|no more than|under|below|not grow|not exceed)\s*$"
)
MIN_AFTER = re.compile(r"^\s*\S*\s*(?:\|\s*)?(or more|or higher|must not fall|must not drop)")
MAX_AFTER = re.compile(r"^\s*\S*\s*(?:\|\s*)?(or less|or lower|must not grow|must not exceed)")


def is_test(path: str) -> bool:
    return bool(re.search(r"(^|/)test_[^/]*\.py$|_test\.py$|(^|/)conftest\.py$", path))


def is_constraints(path: str) -> bool:
    return path.endswith("CONSTRAINTS.md")


def is_guard(path: str) -> bool:
    """The guard itself and its tests contain the patterns on purpose."""
    return path.endswith("scripts/floor_guard.py") or path.endswith("tests/test_floor_guard.py")


def rule_key(text: str) -> str | None:
    s = text.strip()
    if s.startswith("|"):
        cells = [c.strip() for c in s.split("|") if c.strip()]
        return cells[0] if cells else ""
    if re.match(r"^[-*] ", s):
        return s[2:].split(":")[0].strip()
    return None


def thresholds(text: str) -> list[tuple[float, str | None]]:
    out: list[tuple[float, str | None]] = []
    for m in re.finditer(r"\d+(?:\.\d+)?", text):
        before = text[max(0, m.start() - 24) : m.start()].lower()
        after = text[m.end() : m.end() + 40].lower()
        if MIN_BEFORE.search(before) or MIN_AFTER.search(after):
            direction: str | None = "min"
        elif MAX_BEFORE.search(before) or MAX_AFTER.search(after):
            direction = "max"
        else:
            direction = None
        out.append((float(m.group()), direction))
    return out


def parse_diff(diff: str) -> tuple[list[Line], list[Line], list[str], list[str]]:
    """Unified diff → added/removed lines, deleted and new files."""
    added: list[Line] = []
    removed: list[Line] = []
    deleted: list[str] = []
    created: list[str] = []
    file = old_file = ""
    in_header = False

    def path_of(s: str) -> str:
        return re.sub(r"^[ab]/", "", s)

    for line in diff.split("\n"):
        if line.startswith("diff "):
            in_header = True
        elif line.startswith("@@"):
            in_header = False
        elif in_header:
            if line.startswith("--- "):
                old_file = path_of(line[4:])
            elif line.startswith("+++ "):
                new_file = path_of(line[4:])
                file = old_file if new_file == "/dev/null" else new_file
                if new_file == "/dev/null":
                    deleted.append(file)
                elif old_file == "/dev/null":
                    created.append(file)
        elif line.startswith("+"):
            added.append(Line(file, line[1:]))
        elif line.startswith("-"):
            removed.append(Line(file, line[1:]))
    return added, removed, deleted, created


def check(diff: str) -> list[tuple[str, str, str]]:
    added, removed, deleted, created = parse_diff(diff)
    findings: list[tuple[str, str, str]] = []

    def flag(rule: str, path: str, text: str) -> None:
        findings.append((rule, path, text.strip()[:120]))

    for f in created:
        if BINARIES.search(f):
            flag(
                "binary-in-git",
                f,
                "images, packages, archives and key files do not belong in the repo",
            )

    for ln in added:
        if is_guard(ln.file):
            continue
        is_doc = ln.file.endswith(".md")  # docs name the patterns without applying them
        if SUPPRESSIONS.search(ln.text) and not is_doc:
            flag("silenced-checker", ln.file, ln.text)
        if STUBS.search(ln.text) and not is_doc:
            flag("unfinished-work", ln.file, ln.text)
        if SKIPS.search(ln.text) and not is_doc:
            flag("test-made-easier", ln.file, ln.text)
        if SECRETS.search(ln.text):
            flag("secret", ln.file, "<redacted>")
        if is_constraints(ln.file) and EXCEPTION_ROW.match(ln.text.strip()):
            flag("new-exception", ln.file, ln.text)

    for f in deleted:
        if is_test(f):
            flag("test-deleted", f, "file deleted")
    # A changed assertion (removed + new in the same file) is not a weakening;
    # it is reported when a test file loses assertions on balance.
    assertion = re.compile(r"\bassert\b|pytest\.raises|approx\(")
    lost: dict[str, list[str]] = {}
    for ln in removed:
        if is_test(ln.file) and ln.file not in deleted and assertion.search(ln.text):
            lost.setdefault(ln.file, []).append(ln.text)
    for path, texts in lost.items():
        gained = sum(1 for a in added if a.file == path and assertion.search(a.text))
        if len(texts) > gained:
            for text in texts:
                flag("assertion-removed", path, text)

    removed_rules = [r for r in removed if is_constraints(r.file) and rule_key(r.text) is not None]
    added_rules = [a for a in added if is_constraints(a.file) and rule_key(a.text) is not None]
    for r in removed_rules:
        a = next((x for x in added_rules if rule_key(x.text) == rule_key(r.text)), None)
        if a is None:
            if not EXCEPTION_ROW.match(r.text.strip()):
                flag("rule-removed", r.file, r.text)
            continue
        before, after = thresholds(r.text), thresholds(a.text)
        verdict = None
        for direction in ("min", "max", None):
            was = [n for n, d in before if d == direction]
            now = [n for n, d in after if d == direction]
            for i, b in enumerate(was):
                if verdict:
                    break
                if i >= len(now):
                    verdict = "threshold-removed"
                elif now[i] == b:
                    continue
                elif (
                    (direction == "min" and now[i] < b)
                    or (direction == "max" and now[i] > b)
                    or direction is None
                ):
                    verdict = "threshold-loosened" if direction else "threshold-changed"
        if verdict:
            flag(verdict, r.file, f"{r.text}  ->  {a.text}")
    findings += lowered_settings(added, removed)
    return findings


def setting_values(lines: list[Line], path: str) -> list[float]:
    return [float(m.group(1)) for ln in lines if ln.file == path for m in SETTING.finditer(ln.text)]


def lowered_settings(added: list[Line], removed: list[Line]) -> list[tuple[str, str, str]]:
    """A threshold in a config file or script that is gone or lower than before."""
    findings: list[tuple[str, str, str]] = []
    for path in dict.fromkeys(r.file for r in removed):
        if path.endswith(".md") or is_guard(path):
            continue
        was, now = setting_values(removed, path), setting_values(added, path)
        for i, before in enumerate(was):
            if i >= len(now):
                findings.append(("threshold-removed", path, f"{before:g}"))
            elif now[i] < before:
                findings.append(("threshold-loosened", path, f"{before:g}  ->  {now[i]:g}"))
    return findings


def collect_diff(base: str) -> str:
    top = git(["rev-parse", "--show-toplevel"])
    if not top:
        bail("not inside a git work tree")
    os.chdir(top.strip())
    if base == "HEAD" and git(["rev-parse", "--verify", "--quiet", "HEAD"]) is None:
        # A repository without a commit yet: everything in it is new, so compare with git's
        # empty tree instead of failing before the first commit can be made.
        merge_base = git(["hash-object", "-t", "tree", "/dev/null"])
    else:
        merge_base = git(["merge-base", base, "HEAD"])
    if not merge_base:
        bail(f"no merge base against {base}")
    tracked = git(["diff", "--unified=0", merge_base.strip(), "--"])
    if tracked is None:
        bail("could not diff")
    untracked_list = git(["ls-files", "--others", "--exclude-standard"])
    if untracked_list is None:
        bail("could not list untracked files")
    parts = [tracked]
    for f in filter(None, untracked_list.split("\n")):
        d = git(["diff", "--no-index", "--unified=0", "/dev/null", f], diff_exit=True)
        if d is None:
            bail(f"could not diff untracked file {f}")
        parts.append(d)
    return "\n".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="HEAD")
    args = parser.parse_args()
    findings = check(collect_diff(args.base))
    if not findings:
        print("floor-guard: clean")
        sys.exit(0)
    print(f"floor-guard: {len(findings)} floor violation(s):", file=sys.stderr)
    for rule, path, text in findings:
        print(f"  [{rule}] {path}: {text}", file=sys.stderr)
    print(
        "\nEvery finding lowers the bar. Fix the code or use a registered exception.",
        file=sys.stderr,
    )
    sys.exit(1)


if __name__ == "__main__":
    main()
