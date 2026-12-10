"""Tests for the command `taaada`: only `--version` and `--help` exist so far."""

import runpy

import pytest

import taaada
from taaada import cli


def test_version_prints_the_name_and_the_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out == f"taaada {taaada.__version__}\n"


def test_help_says_what_taaada_will_be(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--help"])
    assert exit_info.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    assert text.startswith("usage: taaada [-h] [--version]")
    assert (
        "Taaada will relay posts from the owner's Telegram channel to Mastodon and Bluesky, "
        "and announce releases of his projects in that channel. Nothing of this exists yet."
    ) in text
    assert text.endswith(
        "-h, --help show this help message and exit --version show program's "
        "version number and exit"
    )


def test_without_arguments_it_says_what_it_is_and_succeeds(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main([]) == 0
    assert capsys.readouterr().out == cli.DESCRIPTION + "\n"


def test_an_unknown_option_is_an_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--nope"])
    assert exit_info.value.code == 2
    assert "unrecognized arguments: --nope" in capsys.readouterr().err


def test_main_reads_the_command_line_when_given_no_arguments(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["taaada", "--version"])
    with pytest.raises(SystemExit):
        cli.main()
    assert capsys.readouterr().out == f"taaada {taaada.__version__}\n"


def test_python_dash_m_taaada_does_the_same(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["taaada"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("taaada", run_name="__main__")
    assert exit_info.value.code == 0
    assert capsys.readouterr().out == cli.DESCRIPTION + "\n"


def test_importing_the_module_runs_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    runpy.run_module("taaada.__main__", run_name="not_main")
    assert capsys.readouterr().out == ""
