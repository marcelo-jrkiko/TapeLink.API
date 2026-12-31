"""CLI application: builds the parser from the registered commands and dispatches."""
from __future__ import annotations

import argparse
import logging
import sys
from typing import Sequence

from .base import CliContext, Command
from .commands import DriveCommand, LibrariesCommand, PowerCommand, StatusCommand, UsersCommand


class CliApp:
    def __init__(self, commands: Sequence[Command] | None = None):
        self.commands = list(commands or [UsersCommand(), LibrariesCommand(), PowerCommand(), DriveCommand(), StatusCommand()])

    def build_parser(self) -> argparse.ArgumentParser:
        # --json is accepted both before and after the command name.
        common = argparse.ArgumentParser(add_help=False)
        common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
        common.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS,
                            help="debug log on stderr, including HTTP response bodies (never passwords, cookies or request form values)")
        parser = argparse.ArgumentParser(
            prog="tapelib", description="TapeLink API: tape library administration", parents=[common],
            epilog="exit codes: 0 ok, 1 error, 2 invalid arguments, 3 authentication, 4 library unavailable, "
                   "5 drive busy, 6 power operation failed, 7 verification failed",
        )
        sub = parser.add_subparsers(dest="cmd", required=True, metavar="COMMAND")
        for command in self.commands:
            command.register(sub, common)
        return parser

    def run(self, argv: Sequence[str] | None = None, ctx: CliContext | None = None) -> int:
        ctx = ctx or CliContext()
        try:
            args = self.build_parser().parse_args(argv)
        except SystemExit as e:               # argparse: 2 for bad usage, 0 for --help
            return e.code if isinstance(e.code, int) else 2
        ctx.json_output = getattr(args, "json", False)
        if not getattr(args, "verbose", False):
            return args.command.run(args, ctx)
        handler = logging.StreamHandler(ctx.err)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger = logging.getLogger("tapelib")
        old_level, old_propagate = logger.level, logger.propagate
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        try:
            return args.command.run(args, ctx)
        finally:
            logger.removeHandler(handler)
            logger.setLevel(old_level)
            logger.propagate = old_propagate


def main(argv: Sequence[str] | None = None) -> int:
    return CliApp().run(argv)


if __name__ == "__main__":
    sys.exit(main())
