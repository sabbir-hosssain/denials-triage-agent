"""The `triage` subcommands of the review queue: `review`, `audit`, `demo` and `trace`.

    triage review list                      every recorded proposal and whether it is decided
    triage review show S-008                one proposal with its evidence
    triage review accept S-008 --reviewer REV-01
    triage review override S-008 --reviewer REV-01 --route appeal --reason "..."
    triage review escalate S-008 --reviewer REV-01
    triage audit verify [--expect-head SHA]
    triage demo [S-008 ...]                 make demo
    triage trace [S-008 ...]                make traces

The audit log is `var/triage/audit.jsonl` under the repo root (git ignores `var/`), or the path in `--log` or in
the environment variable TRIAGE_AUDIT_LOG. Every command replays; none can call a model.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import get_args

from triage.agent import loop
from triage.review import audit, demo, queue
from triage.schema import Route

LOG_ENV = "TRIAGE_AUDIT_LOG"
ERRORS = (loop.LoopError, audit.AuditError, ValueError, FileNotFoundError)


def default_log() -> Path:
    """Where decisions are logged unless `--log` says otherwise. Never a committed, protected or generated path."""
    return Path(os.environ.get(LOG_ENV) or loop.ROOT.joinpath("var", "triage", "audit.jsonl"))


def _log(args: argparse.Namespace) -> Path:
    return args.log or default_log()


def _dirs(args: argparse.Namespace) -> dict[str, Path]:
    return {"recordings_dir": args.recordings_dir, "prompts_dir": args.prompts_dir}


def _fail(message: object) -> int:
    print(f"triage: {message}", file=sys.stderr)
    return 1


# ---------------------------------------------------------------- handlers


def _list(args: argparse.Namespace) -> int:
    scenario_ids = queue.recorded_scenarios(args.prompt, args.recordings_dir)
    if not scenario_ids:
        return _fail(f"no recording for prompt {args.prompt}; the queue is filled from replay, never from a model")
    entries = audit.read(_log(args))
    failed = False
    for scenario_id in scenario_ids:
        try:
            item = queue.load_item(scenario_id, args.prompt, **_dirs(args))
        except ERRORS as exc:
            _fail(f"{scenario_id}: {exc}")
            failed = True
            continue
        print(queue.summary(item, queue.decision_for(item, entries)))
    return 1 if failed else 0


def _show(args: argparse.Namespace) -> int:
    item = queue.load_item(args.scenario_id, args.prompt, **_dirs(args))
    print(queue.render(item, queue.decision_for(item, audit.read(_log(args)))))
    return 0


def _decide(args: argparse.Namespace) -> int:
    item = queue.load_item(args.scenario_id, args.prompt, **_dirs(args))
    entry = queue.decide(item, args.action, args.reviewer, _log(args), route=getattr(args, "route", None),
                         reason=args.reason)  # fmt: skip
    print(queue.summary(item, entry))
    print(f"Logged as entry {entry.seq}, sha256 {entry.entry_sha256}")
    return 0


def _verify(args: argparse.Namespace) -> int:
    found = audit.verify(_log(args), expect_head=args.expect_head)
    for problem in found.problems:
        _fail(problem)
    if not found.ok:
        return _fail("the audit log does NOT verify")
    print(f"Audit log verified: {found.entries} entries, chain intact, head {found.head}")
    return 0


def _demo(args: argparse.Namespace) -> int:
    return demo.demo(args.prompt, args.scenario_ids, **_dirs(args))


def _trace(args: argparse.Namespace) -> int:
    return demo.trace(args.prompt, args.scenario_ids, **_dirs(args))


Handler = Callable[[argparse.Namespace], int]


def _guarded(handler: Handler) -> Handler:
    """The handler, with an expected failure turned into one line on stderr and exit code 1."""

    def run(args: argparse.Namespace) -> int:
        try:
            return handler(args)
        except ERRORS as exc:
            return _fail(exc)

    return run


# ---------------------------------------------------------------- parsers


def _replay_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--prompt", default=loop.DEFAULT_PROMPT_ID, help="a file name under prompts/, without .md")
    parser.add_argument("--prompts-dir", type=Path, default=loop.PROMPTS_DIR)
    parser.add_argument("--recordings-dir", type=Path, default=loop.RECORDINGS_DIR)


def _log_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--log", type=Path, default=None, help=f"the audit log (default: ${LOG_ENV}, then var/)")


def _add(subparsers: argparse._SubParsersAction, name: str, handler: Handler, help_text: str,
         replay: bool = True, log: bool = True) -> argparse.ArgumentParser:  # fmt: skip
    parser = subparsers.add_parser(name, help=help_text, description=help_text)
    parser.set_defaults(handler=_guarded(handler))
    if replay:
        _replay_options(parser)
    if log:
        _log_option(parser)
    return parser


def _register_review(subparsers: argparse._SubParsersAction) -> None:
    review = subparsers.add_parser("review", help="the human decision queue: list, show, accept, override, escalate")
    review.set_defaults(handler=lambda args: review.print_help() or 0)
    actions = review.add_subparsers(dest="action")
    _add(actions, "list", _list, "every recorded proposal and whether it is decided")
    _add(actions, "show", _show, "one proposal with its evidence").add_argument("scenario_id")
    texts = {"accept": "agree with the proposed route", "override": "choose another route, with a reason",
             "escalate": "pass the proposal to a senior specialist"}  # fmt: skip
    for name in queue.DECISIONS:
        parser = _add(actions, name, _decide, texts[name])
        parser.add_argument("scenario_id")
        parser.add_argument("--reviewer", required=True, help="a synthetic reviewer ID, like REV-01")
        parser.add_argument("--reason", default=None, required=name == "override")
        if name == "override":
            parser.add_argument("--route", required=True, choices=get_args(Route))


def register(subparsers: argparse._SubParsersAction) -> None:
    """Add this package's subcommands to the `triage` parser. Each sets `handler`, which returns the exit code."""
    _register_review(subparsers)
    audit_parser = subparsers.add_parser("audit", help="the hash-chained log of human decisions: verify")
    audit_parser.set_defaults(handler=lambda args: audit_parser.print_help() or 0)
    verify = _add(audit_parser.add_subparsers(dest="action"), "verify", _verify,
                  "check the chain; exit code 1 when an entry was changed, removed, added or moved", replay=False)  # fmt: skip
    verify.add_argument("--expect-head", default=None, help="the head hash an earlier verify printed")
    for name, handler, text in (("demo", _demo, "replay the recorded proposals, decide them by script, verify"),
                                ("trace", _trace, "print each recorded run as one line of JSON")):  # fmt: skip
        _add(subparsers, name, handler, text, log=False).add_argument("scenario_ids", nargs="*", metavar="S-nnn")
