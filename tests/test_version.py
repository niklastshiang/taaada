"""The version is an integer and the same everywhere it appears (CONSTRAINTS.md, "Version")."""

import tomllib
from pathlib import Path

import taaada

ROOT = Path(__file__).resolve().parents[1]


def test_the_version_is_a_release_number_and_the_same_everywhere() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = [p["version"] for p in lock["package"] if p["name"] == project["name"]]

    assert project["version"].isdigit()
    assert taaada.__version__ == project["version"]
    assert locked == [project["version"]]
