"""`triage` command line (shared file; owner: lane:agent). Other lanes add subcommands here; they never redefine it.

Bootstrap stub: prints the subcommands that exist. Stories add `demo`, `trace`, `review` and others.
"""

from __future__ import annotations

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="triage", description="Denials triage demo (synthetic data only).")
    parser.add_subparsers(dest="command")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command is None:
        build_parser().print_help()
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
