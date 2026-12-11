"""Tests for the command `taaada`: `--version`, `--help` and the description."""

import runpy

import pytest

import taaada
from taaada import cli


def test_version_prints_the_name_and_the_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out == f"taaada {taaada.__version__}\n"


def test_help_says_what_taaada_will_be_and_what_it_can_do_so_far(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--help"])
    assert exit_info.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    assert text.startswith("usage: taaada [-h] [--version]")
    assert (
        "Taaada will relay posts from the owner's Telegram channel to Mastodon and Bluesky, "
        "and announce releases of his projects in that channel. `relay` does the first, "
        "`announce-release` the second."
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


def test_announce_release_without_a_step_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["announce-release"])
    assert exit_info.value.code == 2
    assert "the following arguments are required: step" in capsys.readouterr().err


def test_an_unknown_command_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["nope"])
    assert exit_info.value.code == 2
    assert "invalid choice: 'nope'" in capsys.readouterr().err


@pytest.mark.parametrize(
    "missing", [["--tag", "v1", "--project", "P"], ["--repository", "o/r", "--project", "P"]]
)
def test_prepare_without_a_required_option_is_a_usage_error(
    missing: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["announce-release", "prepare", *missing])
    assert exit_info.value.code == 2
    assert "are required" in capsys.readouterr().err


def test_prepare_without_a_project_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["announce-release", "prepare", "--repository", "o/r", "--tag", "v1"])
    assert exit_info.value.code == 2
    assert "--project" in capsys.readouterr().err


@pytest.mark.parametrize("option", ["--tag", "--project"])
def test_prepare_refuses_a_blank_tag_or_project_before_any_request(
    option: str, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = {"--repository": "o/r", "--tag": "v1", "--project": "P", option: "  "}
    argv = ["announce-release", "prepare"] + [x for pair in arguments.items() for x in pair]
    with pytest.raises(SystemExit) as exit_info:
        cli.main(argv)
    assert exit_info.value.code == 2
    assert "must not be blank" in capsys.readouterr().err


def test_help_lists_the_command_and_its_step(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["announce-release", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert out.startswith("usage: taaada announce-release [-h] step ...")
    assert "prepare" in out


def help_of(argv: list[str], capsys: pytest.CaptureFixture[str]) -> str:
    with pytest.raises(SystemExit) as exit_info:
        cli.main([*argv, "--help"])
    assert exit_info.value.code == 0
    return " ".join(capsys.readouterr().out.split())


def test_the_top_help_lists_the_command_with_its_description(
    capsys: pytest.CaptureFixture[str],
) -> None:
    text = help_of([], capsys)
    assert text.startswith("usage: taaada [-h] [--version] command ... Taaada will relay")
    assert text.endswith(
        "positional arguments: command relay relay the channel's posts to Mastodon and Bluesky "
        "until stopped announce-release announce a release of a project "
        "options: -h, --help show this help message and exit --version show program's "
        "version number and exit"
    )


def test_the_help_of_announce_release_lists_its_two_steps(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert help_of(["announce-release"], capsys) == (
        "usage: taaada announce-release [-h] step ... positional arguments: step "
        "prepare read a release from GitHub and write the parts of its announcement as JSON "
        "send send the parts that prepare wrote to a Telegram channel "
        "options: -h, --help show this help message and exit"
    )


def test_the_help_of_prepare_names_every_option(capsys: pytest.CaptureFixture[str]) -> None:
    assert help_of(["announce-release", "prepare"], capsys) == (
        "usage: taaada announce-release prepare [-h] --repository REPOSITORY --tag TAG "
        "--project PROJECT [--output OUTPUT] options: -h, --help show this help message and "
        "exit --repository REPOSITORY owner/name of the repository --tag TAG the tag of the "
        "release --project PROJECT the project's name, for the first line --output OUTPUT "
        "write the parts here (default: standard output)"
    )


def test_the_help_of_send_names_every_option(capsys: pytest.CaptureFixture[str]) -> None:
    assert help_of(["announce-release", "send"], capsys) == (
        "usage: taaada announce-release send [-h] --channel CHANNEL [--parts PARTS] "
        "options: -h, --help show this help message and exit --channel CHANNEL the channel: "
        "a negative integer id (--channel=-100...) or @name --parts PARTS the file `prepare` "
        "wrote (default: standard input)"
    )
