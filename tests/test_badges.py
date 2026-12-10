"""Tests for scripts/badges.py: no network, no real test run, files go to tmp_path."""

from __future__ import annotations

import io
import re
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts import ai_usage, badges

SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><path fill="#fff" d="M0"/></svg>'


class Response(io.BytesIO):
    def __enter__(self) -> Response:
        return self


def stub_usage(monkeypatch: pytest.MonkeyPatch, cost: float, tokens: int) -> None:
    monkeypatch.setattr(ai_usage, "summary", lambda: ([], {"cost": cost, "tokens": tokens}))


def stub_run(monkeypatch: pytest.MonkeyPatch, stdout: str) -> list[Any]:
    calls: list[Any] = []

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, stdout, "")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def stub_service(
    monkeypatch: pytest.MonkeyPatch, body: bytes, urls: list[str] | None = None
) -> None:
    def urlopen(request: Any, timeout: float) -> Response:
        assert timeout == 30
        assert request.get_header("User-agent") == badges.USER_AGENT
        if urls is not None:
            urls.append(request.full_url)
        return Response(body)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)


def test_ai_figures_keep_small_numbers_readable(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_usage(monkeypatch, 9.4, 12_400_000)
    assert badges.ai_figures() == {"ai_cost": "≈ 9 USD", "ai_tokens": "12 M"}


def test_ai_figures_group_thousands(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_usage(monkeypatch, 1234.6, 2_500_000_000)
    assert badges.ai_figures() == {"ai_cost": "≈ 1,235 USD", "ai_tokens": "2,500 M"}


def test_facts_reads_coverage_from_the_test_run(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_usage(monkeypatch, 9.0, 12_000_000)
    calls = stub_run(monkeypatch, "Name  Stmts\nTOTAL   100   5   96%\n")
    assert badges.facts() == {"coverage": "96", "ai_cost": "≈ 9 USD", "ai_tokens": "12 M"}
    assert calls[0][:4] == ["uv", "run", "--locked", "pytest"]


def test_facts_exits_without_a_coverage_figure(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_run(monkeypatch, "no table here\n")
    with pytest.raises(SystemExit, match="could not read the coverage"):
        badges.facts()


def test_rows_hold_the_nine_badges() -> None:
    all_rows = badges.rows({"coverage": "93", "ai_cost": "≈ 9 USD", "ai_tokens": "12 M"})
    flat = [
        (f"{name}-{file}", label, message)
        for name, r in all_rows.items()
        for file, label, message in r
    ]
    assert flat == [
        ("facts-license", "license", "MIT"),
        ("facts-python", "python", "3.14"),
        ("facts-coverage", "coverage", "93%"),
        ("fun-burgers", "burgers received", "0"),
        ("origin-built-with", "built with", "Claude Code"),
        ("origin-code", "code", "100% AI"),
        ("origin-decisions", "decisions", "100% human"),
        ("origin-ai-cost", "AI cost", "≈ 9 USD"),
        ("origin-tokens", "tokens", "12 M"),
    ]


def test_hex_at_known_values() -> None:
    assert badges.hex_at(0) == badges.hex_at(360)
    assert badges.hex_at(-170) == badges.hex_at(190)


@given(st.floats(min_value=-10_000, max_value=10_000))
def test_hex_at_is_always_six_hex_digits(hue: float) -> None:
    assert re.fullmatch(r"[0-9a-f]{6}", badges.hex_at(hue))


def test_url_escapes_and_styles() -> None:
    link = badges.url("a-b_c", "x y", 30, -30, shimmer=False)
    assert link.startswith("https://shieldcn.dev/badge/a--b__c-x%20y-")
    query = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
    assert query["font"] == ["jetbrains-mono"]
    assert query["split"] == ["false"]
    assert query["gradient"] == [f"{badges.hex_at(30)},{badges.hex_at(-30)},90"]
    assert "animate" not in query


def test_url_shimmer() -> None:
    link = badges.url("l", "m", 0, 10, shimmer=True)
    assert urllib.parse.parse_qs(urllib.parse.urlparse(link).query)["animate"] == ["shimmer"]


@given(st.text(alphabet="ab-_ 1%"), st.text(alphabet="ab-_ 1%"))
def test_url_doubles_every_dash_and_underscore(label: str, message: str) -> None:
    path = urllib.parse.urlparse(badges.url(label, message, 0, 1, shimmer=False)).path
    text = label + message
    assert path.count("-") == 2 + 2 * text.count("-")
    assert path.count("_") == 2 * text.count("_")


def test_bold_value_outlines_the_value_path() -> None:
    out = badges.bold_value(SVG, "x").decode()
    assert f'<path fill="#fff" {badges.BOLD}d="M0"/>' in out


@pytest.mark.parametrize("svg", [b"<svg/>", SVG + SVG])
def test_bold_value_exits_unless_the_path_is_found_once(svg: bytes) -> None:
    with pytest.raises(SystemExit, match="not found exactly once"):
        badges.bold_value(svg, "x")


def prepare(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(badges, "OUT", tmp_path / "badges")
    monkeypatch.setattr(
        badges, "facts", lambda: {"coverage": "93", "ai_cost": "≈ 9 USD", "ai_tokens": "12 M"}
    )


def test_main_writes_nine_svgs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    prepare(monkeypatch, tmp_path)
    urls: list[str] = []
    stub_service(monkeypatch, SVG, urls)
    badges.main()
    written = sorted(p.name for p in (tmp_path / "badges").iterdir())
    assert written == sorted(
        [
            "facts-license.svg",
            "facts-python.svg",
            "facts-coverage.svg",
            "fun-burgers.svg",
            "origin-built-with.svg",
            "origin-code.svg",
            "origin-decisions.svg",
            "origin-ai-cost.svg",
            "origin-tokens.svg",
        ]
    )
    assert badges.BOLD in (tmp_path / "badges" / "origin-code.svg").read_text()
    assert [("animate=shimmer" in u) for u in urls] == [False] * 3 + [True] + [False] * 5
    # the top two rows share one rainbow, the origin row starts again
    assert f"{badges.hex_at(30)}.svg" in urls[0]
    assert f"{badges.hex_at(30)}.svg" in urls[4]
    assert f"{badges.hex_at(30 + 3 * (badges.HUE_END - 30) / 4)}.svg" in urls[3]
    assert "origin-tokens.svg  tokens: 12 M" in capsys.readouterr().out


def test_main_exits_when_no_svg_is_returned(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prepare(monkeypatch, tmp_path)
    stub_service(monkeypatch, b"<html>down</html>")
    with pytest.raises(SystemExit, match="license: no SVG returned"):
        badges.main()
    assert not list((tmp_path / "badges").iterdir())


def test_main_exits_when_the_svg_format_changed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prepare(monkeypatch, tmp_path)
    stub_service(monkeypatch, b"<svg></svg>")
    with pytest.raises(SystemExit, match="not found exactly once"):
        badges.main()
