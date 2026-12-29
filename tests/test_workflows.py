"""The workflow other repositories call (CONSTRAINTS.md, "Workflow"). It is read as text: the
file is small and its layout is fixed, so indentation is enough and no YAML library is needed."""

import os
import re
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github" / "workflows" / "announce-release.yml").read_text(encoding="utf-8")
EXPORT = [
    "uv",
    "export",
    "--locked",
    "--no-dev",
    "--no-emit-project",
    "--no-editable",
    "--format",
    "requirements-txt",
    "--no-header",
]


def jobs() -> dict[str, str]:
    """The text of each job, by name: the blocks under `jobs:` that start at two spaces."""
    _, _, body = WORKFLOW.partition("\njobs:\n")
    parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", body, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def top_level_permissions() -> list[str]:
    """The lines under the `permissions:` that stands at the left edge."""
    match = re.search(r"^permissions:\n((?:  .*\n)+)", WORKFLOW, flags=re.MULTILINE)
    assert match, "no top-level permissions"
    return [line.strip() for line in match.group(1).splitlines()]


def test_requirements_are_what_uv_exports_from_the_lock_now() -> None:
    exported = subprocess.run(EXPORT, cwd=ROOT, check=True, capture_output=True, text=True).stdout

    assert (ROOT / "requirements.txt").read_text(encoding="utf-8") == exported


def test_the_workflow_has_the_two_jobs() -> None:
    assert list(jobs()) == ["prepare", "send"]


def test_every_action_is_a_github_action_pinned_by_a_full_sha() -> None:
    uses = re.findall(r"^\s*(?:- )?uses:\s*(\S+)", WORKFLOW, flags=re.MULTILINE)

    assert uses
    for reference in uses:
        assert re.fullmatch(r"actions/[a-z-]+@[0-9a-f]{40}", reference), reference


def test_only_send_has_the_environment_and_the_secrets() -> None:
    for name, text in jobs().items():
        has_environment = re.search(r"^    environment: announce$", text, flags=re.MULTILINE)
        assert bool(has_environment) == (name == "send"), name
        for secret in ("secrets.TELEGRAM_BOT_TOKEN", "secrets.TELEGRAM_CHANNEL"):
            assert (secret in text) == (name == "send"), (name, secret)
    assert "environment:" not in WORKFLOW.partition("\njobs:\n")[0]


def test_the_secrets_are_declared_by_the_call_and_used_only_in_send() -> None:
    header = WORKFLOW.partition("\njobs:\n")[0]

    assert "TELEGRAM_BOT_TOKEN:" in header
    assert "TELEGRAM_CHANNEL:" in header
    assert "secrets.TELEGRAM" not in header


def test_the_permissions_are_exactly_contents_and_actions_read() -> None:
    assert sorted(top_level_permissions()) == ["actions: read", "contents: read"]
    assert not re.search(r"^    permissions:", WORKFLOW, flags=re.MULTILINE)


def test_no_script_interpolates_an_expression() -> None:
    """A `run:` block (the lines indented deeper than the key) reads everything from `env:`."""
    lines = WORKFLOW.splitlines()
    for index, line in enumerate(lines):
        match = re.match(r"^(\s*)(?:- )?run:", line)
        if not match:
            continue
        assert "${{" not in line, line
        indent = len(match.group(1))
        for following in lines[index + 1 :]:
            if following.strip() and len(following) - len(following.lstrip()) <= indent + 1:
                break
            assert "${{" not in following, following


RELEASE = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")


def run_texts(text: str) -> list[str]:
    """Every `run:` (its line and the block under it) of a workflow text."""
    lines = text.splitlines()
    found: list[str] = []
    for index, line in enumerate(lines):
        match = re.match(r"^(\s*)(?:- )?run:", line)
        if not match:
            continue
        indent = len(match.group(1))
        block = [line]
        for following in lines[index + 1 :]:
            if following.strip() and len(following) - len(following.lstrip()) <= indent + 1:
                break
            block.append(following)
        found.append("\n".join(block))
    return found


def test_release_runs_only_when_a_release_is_published() -> None:
    assert re.search(r"^on:\n  release:\n    types: \[published\]\n(?!  )", RELEASE, flags=re.M)
    assert "pull_request_target" not in RELEASE


def test_release_has_no_permissions_but_contents_write_on_its_one_job() -> None:
    assert re.search(r"^permissions: \{\}$", RELEASE, flags=re.MULTILINE)
    _, _, body = RELEASE.partition("\njobs:\n")
    assert re.findall(r"^  ([A-Za-z0-9_-]+):$", body, flags=re.MULTILINE) == ["release"]
    assert re.findall(r"^\s+permissions:\n((?:      .*\n)+)", body, flags=re.MULTILINE) == [
        "      contents: write\n"
    ]


def test_release_uses_no_secret_but_the_automatic_token() -> None:
    assert "secrets." not in RELEASE
    assert RELEASE.count("github.token") == 1


def test_release_pins_every_action_by_a_full_sha_and_runs_on_the_checks_runner() -> None:
    uses = re.findall(r"^\s*(?:- )?uses:\s*(\S+)", RELEASE, flags=re.MULTILINE)
    assert uses
    for reference in uses:
        assert re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9-]+@[0-9a-f]{40}", reference), reference
    check = (ROOT / ".github" / "workflows" / "check.yml").read_text(encoding="utf-8")
    runner = re.search(r"^    runs-on: (\S+)$", check, flags=re.MULTILINE)
    assert runner
    assert f"    runs-on: {runner.group(1)}\n" in RELEASE


def test_release_uploads_the_wheel_requirements_and_sums() -> None:
    uploads = [text for text in run_texts(RELEASE) if "gh release upload" in text]
    assert len(uploads) == 1
    upload = uploads[0]
    assert '"$TAG"' in upload
    assert "dist/*.whl" in upload
    assert "requirements.txt" in upload
    assert "SHA256SUMS" in upload
    assert "--clobber" in upload


def test_release_writes_sums_of_the_wheel_and_requirements_with_relative_names() -> None:
    sums = [text for text in run_texts(RELEASE) if "sha256sum" in text]
    assert len(sums) == 1
    assert "cd dist" in sums[0]
    assert "*.whl" in sums[0]
    assert "requirements.txt" in sums[0]
    assert "> SHA256SUMS" in sums[0]


def test_release_checks_out_the_tag_without_keeping_credentials() -> None:
    assert "ref: ${{ github.event.release.tag_name }}" in RELEASE
    assert "persist-credentials: false" in RELEASE


def test_release_passes_the_tag_through_env_and_no_script_interpolates() -> None:
    assert "TAG: ${{ github.event.release.tag_name }}" in RELEASE
    assert "GH_TOKEN: ${{ github.token }}" in RELEASE
    assert run_texts(RELEASE)
    for text in run_texts(RELEASE):
        assert "${{" not in text, text


def test_release_installs_the_uv_that_pyproject_requires() -> None:
    required = re.search(
        r'required-version = ">=([0-9]+\.[0-9]+\.[0-9]+)"', (ROOT / "pyproject.toml").read_text()
    )
    assert required, "required-version in pyproject.toml must be a minimum of the form >=X.Y.Z"
    check = (ROOT / ".github" / "workflows" / "check.yml").read_text(encoding="utf-8")
    for text in (check, RELEASE):
        installed = re.findall(r'setup-uv@[^\n]*\n(?:[^\n]*\n)*?\s*version: "([^"]+)"', text)
        assert installed, "every workflow must install uv with setup-uv"
        assert installed == [required.group(1)] * len(installed)
    assert "uv build --wheel" in RELEASE


@pytest.mark.parametrize("workflow", ["check.yml", "release.yml"])
@pytest.mark.parametrize(
    ("tag", "passes"), [("v3.1", True), ("3.1", False), ("v3", False), ("v3.1.0", False)]
)
def test_a_tag_has_to_be_v_and_the_version(
    workflow: str, tag: str, passes: bool, tmp_path: Path
) -> None:
    text = (ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
    (block,) = [run for run in run_texts(text) if "$TAG" in run and "$version" in run]
    script = textwrap.dedent(block.partition("\n")[2])
    uv = tmp_path / "uv"  # stands in for the command that reads the version from the code
    uv.write_text("#!/bin/sh\necho 3.1\n", encoding="utf-8")
    uv.chmod(0o755)
    environment = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "TAG": tag}

    # GitHub runs a `run:` block with `bash -e`.
    done = subprocess.run(["bash", "-ec", script], env=environment, capture_output=True, text=True)

    assert (done.returncode == 0) == passes, done.stderr


@pytest.mark.parametrize(("document", "minor"), [("", "true"), ("{}", "false")])
def test_prepare_tells_send_whether_the_release_is_minor(
    document: str, minor: str, tmp_path: Path
) -> None:
    (block,) = [run for run in run_texts(jobs()["prepare"]) if "announce-release prepare" in run]
    script = textwrap.dedent(block.partition("\n")[2])
    python = tmp_path / ".venv" / "bin" / "python"  # stands in for the command
    python.parent.mkdir(parents=True)
    python.write_text(f"#!/bin/sh\nprintf '%s' '{document}'\n", encoding="utf-8")
    python.chmod(0o755)
    output = tmp_path / "output"
    environment = {
        "PATH": os.environ["PATH"],
        "GITHUB_OUTPUT": str(output),
        "REPOSITORY": "o/r",
        "TAG": "v7.1",
        "PROJECT": "P",
    }

    subprocess.run(["bash", "-ec", script], cwd=tmp_path, env=environment, check=True)

    written = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert written["minor"] == minor
    assert bool(written["parts"]) == bool(document)
    assert "      minor: ${{ steps.prepare.outputs.minor }}\n" in jobs()["prepare"]


def test_send_is_skipped_for_a_minor_release_and_only_then() -> None:
    """An output that got lost leaves `send` running, which then fails on the missing parts."""
    conditions = re.findall(r"^    if: (.*)$", jobs()["send"], flags=re.MULTILINE)

    assert conditions == ["needs.prepare.outputs.minor != 'true'"]
