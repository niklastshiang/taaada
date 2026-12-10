"""The workflow other repositories call (CONSTRAINTS.md, "Workflow"). It is read as text: the
file is small and its layout is fixed, so indentation is enough and no YAML library is needed."""

import re
import subprocess
from pathlib import Path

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
