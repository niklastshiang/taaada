"""The command line of Taaada: `relay` relays the owner's Telegram channel posts to Mastodon and
Bluesky; `announce-release` prepares and sends the announcement of a release; without a command it
prints the description of Taaada."""

import argparse
from collections.abc import Sequence

from taaada import __version__
from taaada.announce_release import prepare, send
from taaada.relay import command as relay_command

DESCRIPTION = (
    "Taaada will relay posts from the owner's Telegram channel to Mastodon and Bluesky, "
    "and announce releases of his projects in that channel. `relay` does the first, "
    "`announce-release` the second."
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taaada", description=DESCRIPTION)
    parser.add_argument("--version", action="version", version=f"taaada {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="command")
    relay = commands.add_parser(
        "relay", help="relay the channel's posts to Mastodon and Bluesky until stopped"
    )
    relay_command.add_arguments(relay)
    relay.set_defaults(handler=lambda args: relay_command.run(args))
    announce = commands.add_parser("announce-release", help="announce a release of a project")
    steps = announce.add_subparsers(dest="step", metavar="step", required=True)
    prepare_parser = steps.add_parser(
        "prepare", help="read a release from GitHub and write the parts of its announcement as JSON"
    )
    prepare.add_arguments(prepare_parser)
    prepare_parser.set_defaults(handler=prepare.run)
    send_parser = steps.add_parser(
        "send", help="send the parts that prepare wrote to a Telegram channel"
    )
    send.add_arguments(send_parser)
    send_parser.set_defaults(handler=send.run)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command is None:
        print(DESCRIPTION)
        return 0
    exit_code: int = args.handler(args)
    return exit_code
