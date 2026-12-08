"""`triage` command line (shared file; owner: lane:agent). Other lanes add subcommands here; they never redefine it.

A lane adds its subcommands with one line in `build_parser`: a `register(subparsers)` function of its own that
creates the parsers and sets `handler` on each (`parser.set_defaults(handler=...)`); `main` calls the handler with
the parsed arguments and returns its exit code.

Today: `review`, `audit`, `demo` and `trace` (story #33, `triage.review.commands`).
"""

from __future__ import annotations

import argparse
import sys

from triage.review import commands as review_commands


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="triage", description="Denials triage demo (synthetic data only).")
    subparsers = parser.add_subparsers(dest="command")
    review_commands.register(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
