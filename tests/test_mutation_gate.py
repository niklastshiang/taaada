"""Tests for scripts/mutation_gate.py: the share of caught mutants against the minimum."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts import mutation_gate


def stats(**changed: object) -> dict[str, Any]:
    counts: dict[str, Any] = {"killed": 90, "timeout": 5, "survived": 5, "total": 100}
    return {**counts, "check_was_interrupted_by_user": 0, **changed}


class Run:
    """Runs `mutation_gate.main` with the numbers in `stats.json` and returns the exit code."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.path = tmp_path / "stats.json"
        self.monkeypatch = monkeypatch

    def __call__(self, content: object, *arguments: str, minimum: str = "95") -> object:
        if content is not None:
            self.path.write_text(content if isinstance(content, str) else json.dumps(content))
        argv = ["mutation_gate.py", "--min", minimum, "--stats", str(self.path), *arguments]
        self.monkeypatch.setattr(sys, "argv", argv)
        with pytest.raises(SystemExit) as exit_info:
            mutation_gate.main()
            sys.exit(0)
        return exit_info.value.code


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    return Run(tmp_path, monkeypatch)


def test_killed_and_timed_out_mutants_count_as_caught() -> None:
    assert mutation_gate.score(stats()) == 95.0
    assert mutation_gate.score(stats(killed=1, timeout=0, total=3)) == pytest.approx(33.3333333)
    assert mutation_gate.score(stats(killed=0, timeout=0)) == 0.0


def test_at_the_minimum_is_exit_0_and_says_the_share(
    run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(stats()) == 0
    out, err = capsys.readouterr()
    assert out == "mutation-gate: the tests catch 95.0 % of the mutants\n"
    assert err == ""


def test_below_the_minimum_is_exit_1_and_names_both_numbers(
    run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(stats(killed=89)) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err == (
        "mutation-gate: the tests catch 94.0 % of the mutants, the minimum is 95 %. "
        "`uv run --locked mutmut results` lists the rest.\n"
    )


def test_the_minimum_may_have_a_fraction(run: Run, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(stats(), minimum="95.5") == 1
    assert "the minimum is 95.5 %" in capsys.readouterr().err
    assert run(stats(), minimum="94.5") == 0


@pytest.mark.parametrize(
    ("content", "why"),
    [
        (None, "mutation-gate: could not read {path}: FileNotFoundError\n"),
        ("not json", "mutation-gate: could not read {path}: JSONDecodeError\n"),
        ([1], "mutation-gate: the numbers are not a JSON object\n"),
        (stats(killed="90"), "mutation-gate: killed is not a count\n"),
        (stats(killed=True), "mutation-gate: killed is not a count\n"),
        (stats(timeout=None), "mutation-gate: timeout is not a count\n"),
        (stats(timeout=-1), "mutation-gate: timeout is not a count\n"),
        (stats(total=1.5), "mutation-gate: total is not a count\n"),
        (
            {"killed": 1, "timeout": 0, "total": 1},
            "mutation-gate: check_was_interrupted_by_user is not a count\n",
        ),
        (
            stats(check_was_interrupted_by_user=1),
            "mutation-gate: the mutation run was interrupted\n",
        ),
        (stats(killed=0, timeout=0, total=0), "mutation-gate: the mutation run made no mutants\n"),
    ],
)
def test_numbers_that_cannot_be_trusted_are_exit_2(
    run: Run, capsys: pytest.CaptureFixture[str], content: object, why: str
) -> None:
    assert run(content) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err == why.format(path=run.path)


def test_a_count_of_zero_is_a_count(run: Run) -> None:
    assert run(stats(killed=95, timeout=0)) == 0


def test_the_minimum_is_required(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["mutation_gate.py"])
    with pytest.raises(SystemExit) as exit_info:
        mutation_gate.main()
    assert exit_info.value.code == 2
    assert "--min" in capsys.readouterr().err


def test_the_numbers_are_read_where_mutmut_writes_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert Path("mutants/mutmut-cicd-stats.json") == mutation_gate.STATS
    (tmp_path / "mutants").mkdir()
    (tmp_path / mutation_gate.STATS).write_text(json.dumps(stats()))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["mutation_gate.py", "--min", "95"])
    mutation_gate.main()
    assert capsys.readouterr().out == "mutation-gate: the tests catch 95.0 % of the mutants\n"


def test_help_explains_the_command_and_both_options(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["mutation_gate.py", "--help"])
    with pytest.raises(SystemExit) as exit_info:
        mutation_gate.main()
    assert exit_info.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    assert (
        " Fails when the tests catch fewer mutants than the minimum in CONSTRAINTS.md. options: "
    ) in text
    assert text.endswith(" --min MIN the minimum in percent --stats STATS what mutmut exported")
