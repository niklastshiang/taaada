"""Tests for scripts/floor_guard.py: every floor violation is detected, clean diffs are not."""

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from scripts import floor_guard

ROOT = Path(__file__).resolve().parents[1]


def diff_for(
    path: str, added: Sequence[str] = (), removed: Sequence[str] = (), *, new: bool = False
) -> str:
    old = "/dev/null" if new else f"a/{path}"
    lines = [f"diff --git a/{path} b/{path}", f"--- {old}", f"+++ b/{path}", "@@ -1 +1 @@"]
    lines += [f"-{t}" for t in removed] + [f"+{t}" for t in added]
    return "\n".join(lines)


def rules(diff: str) -> set[str]:
    return {rule for rule, _, _ in floor_guard.check(diff)}


def test_clean_diff_passes() -> None:
    assert floor_guard.check(diff_for("scripts/x.py", ["def f() -> int:", "    return 1"])) == []


@pytest.mark.parametrize(
    ("line", "rule"),
    [
        ("x = 1  # noqa: E501", "silenced-checker"),
        ("y = f()  # type: ignore", "silenced-checker"),
        ("if debug:  # pragma: no cover", "silenced-checker"),
        ("    raise NotImplementedError", "unfinished-work"),
        ("except Exception: pass", "unfinished-work"),
        ("# TODO later", "unfinished-work"),
        ("@pytest.mark.skipif(True, reason='red')", "test-made-easier"),
        ("@pytest.mark.xfail", "test-made-easier"),
        ("def f() -> None: ...", "unfinished-work"),
        ("class A(Protocol): ...", "unfinished-work"),
        ("    ...", "unfinished-work"),
        ("x = 1  # pragma: no branch", "silenced-checker"),
        ("x = 1  # pragma: no mutate", "silenced-checker"),
        ("@pytest.mark.skip(reason='red')", "test-made-easier"),
        ("    pytest.skip('later')", "test-made-easier"),
    ],
)
def test_added_python_violations_are_flagged(line: str, rule: str) -> None:
    assert rule in rules(diff_for("scripts/x.py", [line]))


@pytest.mark.parametrize(
    "value",
    [
        "ghp_" + "A" * 36,
        "github_pat_" + "A" * 40,
        "-----BEGIN OPENSSH " + "PRIVATE KEY-----",
        "123456789:" + "A" * 35,
    ],
)
def test_secret_is_flagged_but_redacted(value: str) -> None:
    findings = floor_guard.check(diff_for("config/settings.toml", [f"token = {value}"]))
    assert [(r, t) for r, _, t in findings] == [("secret", "<redacted>")]
    assert value not in str(findings)


@pytest.mark.parametrize("path", ["images/disk.qcow2", "dist/taaada.whl", "keys/deploy.pem"])
def test_binary_file_added_is_flagged(path: str) -> None:
    assert "binary-in-git" in rules(diff_for(path, ["x"], new=True))


def test_deleted_test_file_is_flagged() -> None:
    diff = "\n".join(
        ["diff --git a/tests/test_a.py b/tests/test_a.py", "--- a/tests/test_a.py", "+++ /dev/null"]
    )
    assert "test-deleted" in rules(diff)


def test_removed_assertion_is_flagged() -> None:
    assert "assertion-removed" in rules(diff_for("tests/test_a.py", [], ["    assert f() == 1"]))


def test_constraints_threshold_loosened_is_flagged() -> None:
    old = "| Coverage | line coverage >= 95% | pytest | task |"
    new = "| Coverage | line coverage >= 70% | pytest | task |"
    assert "threshold-loosened" in rules(diff_for("CONSTRAINTS.md", [new], [old]))


def test_constraints_threshold_tightened_is_silent() -> None:
    old = "| Coverage | line coverage >= 95% | pytest | task |"
    new = "| Coverage | line coverage >= 97% | pytest | task |"
    assert rules(diff_for("CONSTRAINTS.md", [new], [old])) == set()


@pytest.mark.parametrize(
    ("before", "after", "found"), [("80", "95", set()), ("95", "70", {"threshold-loosened"})]
)
def test_fail_under_is_a_minimum(before: str, after: str, found: set[str]) -> None:
    row = "| Coverage | >= {0}% | `pytest --cov --cov-fail-under={0}` | task |"
    diff = diff_for("CONSTRAINTS.md", [row.format(after)], [row.format(before)])
    assert rules(diff) == found


def test_a_maximum_raised_is_flagged() -> None:
    old = "- Time budget: `fast` under 20 s"
    new = "- Time budget: `fast` under 60 s"
    assert "threshold-loosened" in rules(diff_for("CONSTRAINTS.md", [new], [old]))


def test_a_number_without_direction_is_reported_when_it_changes() -> None:
    old = "| Version | 1 place | a test | task |"
    new = "| Version | 2 place | a test | task |"
    assert "threshold-changed" in rules(diff_for("CONSTRAINTS.md", [new], [old]))


def test_a_threshold_dropped_from_a_rule_is_flagged() -> None:
    old = "| Coverage | line coverage >= 95% | pytest | task |"
    new = "| Coverage | line coverage | pytest | task |"
    assert "threshold-removed" in rules(diff_for("CONSTRAINTS.md", [new], [old]))


def test_constraints_rule_removed_is_flagged() -> None:
    assert "rule-removed" in rules(
        diff_for("CONSTRAINTS.md", [], ["| Lint | Zero errors | ruff | fast |"])
    )


def test_a_removed_exception_is_silent() -> None:
    row = "| E1 | coverage | scripts/x.py | reason | owner | 2027-01-01 |"
    assert rules(diff_for("CONSTRAINTS.md", [], [row])) == set()


def test_new_exception_is_flagged() -> None:
    row = "| W1 | coverage | scripts/x.py | reason | owner | 2027-01-01 |"
    assert "new-exception" in rules(diff_for("CONSTRAINTS.md", [row]))


def test_docs_may_name_patterns() -> None:
    line = "- No new suppression comments: `# noqa`, `pytest.skip(`, `ignore_errors: true`"
    assert rules(diff_for("CONSTRAINTS.md", [line])) == set()


def test_changed_assertion_is_not_a_removal() -> None:
    diff = diff_for("tests/test_a.py", ["    assert f() == {1, 2}"], ["    assert f() == {1}"])
    assert rules(diff) == set()


def test_net_loss_of_assertions_is_flagged() -> None:
    diff = diff_for(
        "tests/test_a.py", ["    assert f() == 1"], ["    assert f() == 1", "    assert g() == 2"]
    )
    assert "assertion-removed" in rules(diff)


def test_the_guard_and_its_tests_may_hold_the_patterns() -> None:
    assert rules(diff_for("scripts/floor_guard.py", ["# noqa and TODO are patterns here"])) == set()


def test_a_line_that_looks_like_a_header_inside_a_hunk_is_content() -> None:
    diff = diff_for("scripts/x.py", ["++ TODO"])  # shown as "+++ TODO" in the diff
    assert "unfinished-work" in rules(diff)


# The command itself, against real git repositories


@pytest.fixture(autouse=True)
def no_git_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # A pre-commit hook runs with GIT_DIR and GIT_INDEX_FILE set. Inherited, they point every git
    # call of these tests at the repository being committed: in a worktree the test repositories'
    # commits landed on its branch (seen on 2026-11-28).
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)


def run_git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    run_git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("one\n")
    run_git(tmp_path, "add", "a.txt")
    run_git(tmp_path, "commit", "-q", "-m", "first")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run_main(monkeypatch: pytest.MonkeyPatch, *args: str) -> object:
    monkeypatch.setattr(sys, "argv", ["floor_guard.py", *args])
    with pytest.raises(SystemExit) as exit_info:
        floor_guard.main()
    return exit_info.value.code


def test_a_clean_work_tree_exits_with_zero(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_main(monkeypatch) == 0
    assert "clean" in capsys.readouterr().out


def test_a_violation_in_a_changed_file_exits_with_one(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "a.txt").write_text("one\nTODO two\n")
    assert run_main(monkeypatch) == 1
    assert "[unfinished-work] a.txt" in capsys.readouterr().err


def test_a_violation_in_a_new_file_is_seen(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "sub").mkdir()
    (repo / "sub" / "new.py").write_text("x = 1  # noqa\n")
    assert run_main(monkeypatch) == 1
    assert "[silenced-checker] sub/new.py" in capsys.readouterr().err


def test_the_guard_runs_from_a_subfolder(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "sub").mkdir()
    (repo / "new.py").write_text("x = 1  # noqa\n")
    monkeypatch.chdir(repo / "sub")
    assert run_main(monkeypatch) == 1
    assert "new.py" in capsys.readouterr().err


def test_a_base_compares_against_an_earlier_commit(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / "b.py").write_text("x = 1  # noqa\n")
    run_git(repo, "add", "b.py")
    run_git(repo, "commit", "-q", "-m", "second")
    assert run_main(monkeypatch) == 0  # nothing uncommitted
    assert run_main(monkeypatch, "--base", "HEAD~1") == 1


def test_a_repository_without_a_commit_is_checked_in_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "staged.py").write_text("x = 1  # noqa\n")
    run_git(tmp_path, "add", "staged.py")
    (tmp_path / "untracked.py").write_text("x = 1  # noqa\n")
    monkeypatch.chdir(tmp_path)
    assert run_main(monkeypatch) == 1
    err = capsys.readouterr().err
    assert "staged.py" in err
    assert "untracked.py" in err


def test_an_empty_repository_without_a_commit_is_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_git(tmp_path, "init", "-q", "-b", "main")
    monkeypatch.chdir(tmp_path)
    assert run_main(monkeypatch) == 0


def test_an_unknown_base_exits_with_two(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_main(monkeypatch, "--base", "no-such-ref") == 2
    assert "no merge base" in capsys.readouterr().err


def test_outside_a_git_work_tree_exits_with_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert run_main(monkeypatch) == 2
    assert "not inside a git work tree" in capsys.readouterr().err


def test_the_script_runs_as_a_command(tmp_path: Path) -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "floor_guard.py")],
        cwd=tmp_path,
        env={"GIT_CEILING_DIRECTORIES": str(tmp_path.parent), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 2


# Sharper checks: boundaries, file paths in findings, and the git wrapper


def multi_diff(*diffs: str) -> str:
    return "\n".join(diffs)


def test_git_decodes_invalid_bytes_instead_of_failing(repo: Path) -> None:
    (repo / "latin.txt").write_bytes(b"caf\xe9\n")
    run_git(repo, "add", "latin.txt")
    out = floor_guard.git(["diff", "--cached", "--unified=0"])
    assert isinstance(out, str)
    assert "caf�" in out


def test_git_asks_subprocess_for_decoded_captured_output(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.update(kwargs, cmd=cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="out", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert floor_guard.git(["status"]) == "out"
    assert seen["cmd"] == ["git", "status"]
    assert seen["capture_output"] is True
    assert seen["text"] is True
    assert seen["encoding"] == "utf-8"
    assert seen["errors"] == "replace"


def test_the_guards_own_test_file_may_hold_the_patterns() -> None:
    assert rules(diff_for("tests/test_floor_guard.py", ["# TODO and the like"])) == set()


def test_a_guard_file_does_not_hide_the_files_after_it() -> None:
    diff = multi_diff(
        diff_for("scripts/floor_guard.py", ["# TODO pattern"]),
        diff_for("scripts/other.py", ["# TODO real"]),
    )
    assert [(r, p) for r, p, _ in floor_guard.check(diff)] == [
        ("unfinished-work", "scripts/other.py")
    ]


@pytest.mark.parametrize(
    ("path", "line", "rule"),
    [
        ("scripts/x.py", "x = 1  # noqa", "silenced-checker"),
        ("scripts/x.py", "# FIXME", "unfinished-work"),
        ("tests/test_x.py", "pytest.skip('x')", "test-made-easier"),
        ("tests/test_x.py", "@pytest.mark.skipif(True, reason='x')", "test-made-easier"),
        ("src/x.py", "def f() -> None: ...", "unfinished-work"),
        ("src/x.py", "    ...", "unfinished-work"),
        ("src/x.py", "x = 1  # pragma: no branch", "silenced-checker"),
        ("src/x.py", "x = 1  # pragma: no mutate", "silenced-checker"),
        ("a/b.toml", "token = ghp_" + "A" * 36, "secret"),
        ("CONSTRAINTS.md", "| E7 | coverage | x | y | z | 2027-01-01 |", "new-exception"),
    ],
)
def test_a_finding_names_the_file_it_is_in(path: str, line: str, rule: str) -> None:
    findings = floor_guard.check(diff_for(path, [line]))
    assert [(r, p) for r, p, _ in findings] == [(rule, path)]


def test_a_finding_names_the_file_for_binaries_and_deleted_tests() -> None:
    created = diff_for("img/x.qcow2", ["x"], new=True)
    deleted = "\n".join(["diff --git a/tests/test_a.py b/tests/test_a.py"]) + (
        "\n--- a/tests/test_a.py\n+++ /dev/null"
    )
    findings = floor_guard.check(multi_diff(created, deleted))
    assert [(r, p) for r, p, _ in findings] == [
        ("binary-in-git", "img/x.qcow2"),
        ("test-deleted", "tests/test_a.py"),
    ]


def test_a_long_line_is_cut_to_120_characters() -> None:
    findings = floor_guard.check(diff_for("scripts/x.py", ["# TODO " + "x" * 200]))
    assert len(findings[0][2]) == 120


def test_a_removed_assertion_is_named_with_its_file_and_text() -> None:
    findings = floor_guard.check(diff_for("tests/test_a.py", [], ["    assert f() == 1"]))
    assert findings == [("assertion-removed", "tests/test_a.py", "assert f() == 1")]


def test_a_removed_assertion_outside_a_test_file_is_silent() -> None:
    assert rules(diff_for("scripts/x.py", [], ["    assert f() == 1"])) == set()


def test_a_removed_ordinary_line_in_a_test_file_is_silent() -> None:
    assert rules(diff_for("tests/test_a.py", [], ["    x = 1"])) == set()


def test_a_deleted_test_file_is_not_also_an_assertion_removal() -> None:
    diff = "\n".join(
        [
            "diff --git a/tests/test_a.py b/tests/test_a.py",
            "--- a/tests/test_a.py",
            "+++ /dev/null",
            "@@ -1 +0,0 @@",
            "-    assert f() == 1",
        ]
    )
    assert rules(diff) == {"test-deleted"}


def test_an_added_ordinary_line_does_not_make_up_for_a_removed_assertion() -> None:
    diff = diff_for("tests/test_a.py", ["    x = 1"], ["    assert f() == 1"])
    assert "assertion-removed" in rules(diff)


def test_an_assertion_added_in_another_file_does_not_make_up_for_a_removed_one() -> None:
    diff = multi_diff(
        diff_for("tests/test_a.py", [], ["    assert f() == 1"]),
        diff_for("tests/test_b.py", ["    assert g() == 1"]),
    )
    assert [(r, p) for r, p, _ in floor_guard.check(diff)] == [
        ("assertion-removed", "tests/test_a.py")
    ]


def test_a_removed_list_item_outside_constraints_is_silent() -> None:
    assert rules(diff_for("README.txt", [], ["- Coverage: 95"])) == set()


def test_a_rule_moved_to_another_file_counts_as_removed() -> None:
    old = "| Coverage | >= 95% | pytest | task |"
    new = "| Coverage | >= 10% | pytest | task |"
    diff = multi_diff(diff_for("CONSTRAINTS.md", [], [old]), diff_for("docs/other.txt", [new]))
    assert rules(diff) == {"rule-removed"}


def test_a_removed_exception_does_not_hide_a_rule_removed_after_it() -> None:
    diff = diff_for(
        "CONSTRAINTS.md",
        [],
        ["| E1 | coverage | x | y | z | 2027-01-01 |", "| Lint | Zero errors | ruff | fast |"],
    )
    findings = floor_guard.check(diff)
    assert [(r, p) for r, p, _ in findings] == [("rule-removed", "CONSTRAINTS.md")]


def test_a_rule_removed_names_its_file_and_row() -> None:
    row = "| Lint | Zero errors | ruff | fast |"
    assert floor_guard.check(diff_for("CONSTRAINTS.md", [], [row])) == [
        ("rule-removed", "CONSTRAINTS.md", row)
    ]


def test_a_later_threshold_is_compared_after_an_unchanged_one() -> None:
    old = "| Cov | >= 90 and >= 80 | x |"
    new = "| Cov | >= 90 and >= 50 | x |"
    assert rules(diff_for("CONSTRAINTS.md", [new], [old])) == {"threshold-loosened"}


def test_a_loosened_threshold_names_file_and_both_rows() -> None:
    old = "| Cov | >= 95 | x |"
    new = "| Cov | >= 70 | x |"
    assert floor_guard.check(diff_for("CONSTRAINTS.md", [new], [old])) == [
        ("threshold-loosened", "CONSTRAINTS.md", f"{old}  ->  {new}")
    ]


def test_an_unchanged_rule_row_is_silent() -> None:
    row = "| Cov | >= 95 | x |"
    assert rules(diff_for("CONSTRAINTS.md", [row], [row])) == set()


def test_a_removed_maximum_is_flagged_as_removed() -> None:
    old = "- Time budget: `fast` under 20 s"
    new = "- Time budget: `fast` is quick"
    assert rules(diff_for("CONSTRAINTS.md", [new], [old])) == {"threshold-removed"}


def test_a_maximum_lowered_is_silent() -> None:
    old = "- Time budget: `fast` under 60 s"
    new = "- Time budget: `fast` under 20 s"
    assert rules(diff_for("CONSTRAINTS.md", [new], [old])) == set()


# rule_key


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("| Coverage | >= 95 | pytest |", "Coverage"),
        ("  |  Lint  | zero |", "Lint"),
        ("|  |", ""),
        ("||", ""),
        ("- Time budget: fast", "Time budget"),
        ("* Style : x", "Style"),
        ("- plain", "plain"),
        ("plain text: here", None),
        ("-no space", None),
        ("", None),
    ],
)
def test_rule_key_names_the_rule_of_a_row_or_list_item(text: str, key: str | None) -> None:
    assert floor_guard.rule_key(text) == key


# thresholds


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("min 5", [(5.0, "min")]),
        ("at least 5", [(5.0, "min")]),
        ("no less than " + " " * 11 + "5", [(5.0, "min")]),
        ("no less than" + " " * 13 + "5", [(5.0, None)]),
        ("x" * 30 + "no less than" + " " * 12 + "5", [(5.0, "min")]),
        ("x" * 30 + "no less than" + " " * 13 + "5", [(5.0, None)]),
        ("5 or more", [(5.0, "min")]),
        ("5 Or More", [(5.0, "min")]),
        ("5 OR LESS", [(5.0, "max")]),
        ("5" + " " * 33 + "or more", [(5.0, "min")]),
        ("5" + " " * 34 + "or more", [(5.0, None)]),
        ("5" + " " * 33 + "or less", [(5.0, "max")]),
        ("5" + " " * 34 + "or less", [(5.0, None)]),
        ("under 2.5 and at most 3", [(2.5, "max"), (3.0, "max")]),
        ("version 3", [(3.0, None)]),
        ("", []),
    ],
)
def test_thresholds_reads_number_and_direction(
    text: str, expected: list[tuple[float, str | None]]
) -> None:
    assert floor_guard.thresholds(text) == expected


# parse_diff


def test_parse_diff_keeps_lines_before_any_header_without_a_file() -> None:
    added, removed, deleted, created = floor_guard.parse_diff("+x\n-y")
    assert added == [floor_guard.Line("", "x")]
    assert removed == [floor_guard.Line("", "y")]
    assert deleted == []
    assert created == []


def test_parse_diff_reports_new_and_deleted_files() -> None:
    new = diff_for("n.txt", ["a"], new=True)
    gone = "diff --git a/g.txt b/g.txt\n--- a/g.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-b"
    added, removed, deleted, created = floor_guard.parse_diff(multi_diff(new, gone))
    assert added == [floor_guard.Line("n.txt", "a")]
    assert removed == [floor_guard.Line("g.txt", "b")]
    assert deleted == ["g.txt"]
    assert created == ["n.txt"]


# The command: output and untracked files


def test_a_clean_run_says_so_on_stdout_only(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_main(monkeypatch) == 0
    captured = capsys.readouterr()
    assert captured.out == "floor-guard: clean\n"
    assert captured.err == ""


def test_a_violation_report_goes_to_stderr_only(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "a.txt").write_text("one\nTODO two\nTODO three\n")
    assert run_main(monkeypatch) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "floor-guard: 2 floor violation(s):\n"
        "  [unfinished-work] a.txt: TODO two\n"
        "  [unfinished-work] a.txt: TODO three\n"
        "\nEvery finding lowers the bar. Fix the code or use a registered exception.\n"
    )


def test_an_untracked_file_with_a_space_in_its_name_is_seen(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "has space.py").write_text("x = 1  # noqa\n")
    assert run_main(monkeypatch) == 1
    assert "[silenced-checker] has space.py" in capsys.readouterr().err


def test_outside_a_work_tree_the_message_is_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert run_main(monkeypatch) == 2
    assert capsys.readouterr().err == "floor-guard: not inside a git work tree\n"


@pytest.mark.parametrize(
    ("failing", "message"),
    [
        ("diff", "could not diff"),
        ("ls-files", "could not list untracked files"),
    ],
)
def test_a_failing_git_step_exits_with_two_and_says_which(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failing: str,
    message: str,
) -> None:
    real_git = floor_guard.git

    def fake_git(args: list[str], **kwargs: Any) -> str | None:
        return None if args[0] == failing else real_git(args, **kwargs)

    monkeypatch.setattr(floor_guard, "git", fake_git)
    assert run_main(monkeypatch) == 2
    assert capsys.readouterr().err == f"floor-guard: {message}\n"


def test_a_failing_diff_of_an_untracked_file_names_the_file(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "new.txt").write_text("x\n")
    real_git = floor_guard.git

    def fake_git(args: list[str], **kwargs: Any) -> str | None:
        if args[:2] == ["diff", "--no-index"]:
            return None
        return real_git(args, **kwargs)

    monkeypatch.setattr(floor_guard, "git", fake_git)
    assert run_main(monkeypatch) == 2
    assert capsys.readouterr().err == "floor-guard: could not diff untracked file new.txt\n"


# Numbers in configs and scripts: coverage's fail_under, --cov-fail-under and the gate's --min


@pytest.mark.parametrize(
    ("path", "old", "new"),
    [
        ("pyproject.toml", "fail_under = 85", "fail_under = 80"),
        ("scripts/check.sh", "pytest --cov --cov-fail-under=85", "pytest --cov --cov-fail-under=1"),
        ("scripts/check.sh", "mutation_gate.py --min 95", "mutation_gate.py --min 60"),
    ],
)
def test_a_lowered_number_in_a_config_or_script_is_flagged(path: str, old: str, new: str) -> None:
    findings = floor_guard.check(diff_for(path, [new], [old]))
    assert [(r, p) for r, p, _ in findings] == [("threshold-loosened", path)]
    assert findings[0][2].count("->") == 1


def test_a_raised_or_unchanged_number_in_a_config_is_silent() -> None:
    assert rules(diff_for("pyproject.toml", ["fail_under = 90"], ["fail_under = 85"])) == set()
    assert rules(diff_for("pyproject.toml", ["fail_under = 85"], ["fail_under = 85"])) == set()


def test_a_number_removed_from_a_config_is_flagged() -> None:
    findings = floor_guard.check(diff_for("pyproject.toml", ["x = 1"], ["fail_under = 85"]))
    assert findings == [("threshold-removed", "pyproject.toml", "85")]


def test_a_number_in_a_document_is_not_a_setting() -> None:
    assert rules(diff_for("README.md", ["--min 10"], ["--min 95"])) == set()


def test_the_guard_may_change_its_own_numbers() -> None:
    assert rules(diff_for("scripts/floor_guard.py", ["--min 10"], ["--min 95"])) == set()


def test_a_later_number_is_compared_with_the_later_one() -> None:
    old = ["--min 95", "--min 90"]
    new = ["--min 95", "--min 50"]
    findings = floor_guard.check(diff_for("scripts/check.sh", new, old))
    assert [t for _, _, t in findings] == ["90  ->  50"]
