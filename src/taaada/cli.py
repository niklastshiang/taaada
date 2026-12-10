"""The command line of Taaada. Only the skeleton exists: nothing is relayed or announced yet."""

import argparse
from collections.abc import Sequence

from taaada import __version__

DESCRIPTION = (
    "Taaada will relay posts from the owner's Telegram channel to Mastodon and Bluesky, "
    "and announce releases of his projects in that channel. Nothing of this exists yet."
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taaada", description=DESCRIPTION)
    parser.add_argument("--version", action="version", version=f"taaada {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    build_parser().parse_args(argv)
    print(DESCRIPTION)
    return 0
