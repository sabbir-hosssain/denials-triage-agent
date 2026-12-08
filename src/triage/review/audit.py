"""The hash-chained log of human decisions (docs/SPEC.md §9; `schema.AuditEntry`).

One file, one `AuditEntry` per line, each line the entry's canonical JSON. The rule is the schema's:
`entry_sha256 = sha256(prev_sha256 + canonical JSON of the decision)`, with 64 zeros before the first entry. The log
is only ever appended to, and only with a `schema.HumanDecision`: no proposal, no tool call and nothing the agent
produced is written here, only the hash of the proposal the human decided on.

What `verify` can and cannot show. Any change to an entry, and any entry removed, added, repeated or moved, breaks
the chain at that point. A chain cannot show by itself that entries were cut from its end, or that the whole file
was rebuilt from scratch: both leave a shorter or different chain that is still a chain. For that, keep the head
hash `verify` prints somewhere else and pass it back as `expect_head`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from triage.schema import AuditEntry, HumanDecision

GENESIS = "0".zfill(64)  # prev_sha256 of the first entry


class AuditError(RuntimeError):
    """The log cannot be appended to as it stands."""


class Verification(BaseModel):
    """What `verify` found. `head` is the last entry's hash as recomputed, or 64 zeros for an empty log."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ok: bool
    entries: int
    head: str
    problems: tuple[str, ...] = ()


def canonical(record: BaseModel) -> str:
    """Canonical JSON: sorted keys, no spaces, ASCII. The same text for the same record, always."""
    return json.dumps(record.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_of(record: BaseModel) -> str:
    """SHA-256 of a record's canonical JSON; how a `HumanDecision` names the proposal it is about."""
    return hashlib.sha256(canonical(record).encode("utf-8")).hexdigest()


def entry_sha256(prev_sha256: str, decision: HumanDecision) -> str:
    return hashlib.sha256((prev_sha256 + canonical(decision)).encode("utf-8")).hexdigest()


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines(keepends=True)


def _check_line(number: int, line: str, prev: str) -> tuple[AuditEntry | None, str | None]:
    """The entry on one line, or what is wrong with it. `number` is the line's place in the file, from 1."""
    try:
        entry = AuditEntry.model_validate(json.loads(line))
    except (ValueError, ValidationError):
        return None, f"entry {number}: not an audit entry"
    if line != canonical(entry) + "\n":
        return entry, f"entry {number}: the line is not the canonical form of its entry"
    if entry.seq != number:
        return entry, f"entry {number}: numbered {entry.seq}; an entry was removed, added or moved"
    if entry.prev_sha256 != prev:
        return entry, f"entry {number}: does not follow the entry before it; the chain is broken here"
    if entry.entry_sha256 != entry_sha256(prev, entry.decision):
        return entry, f"entry {number}: the decision does not match its hash; it was changed after it was written"
    return entry, None


def verify(path: Path, expect_head: str | None = None) -> Verification:
    """Walk the chain from the start. Reads only. A log that does not exist does not verify."""
    if not path.is_file():
        return Verification(ok=False, entries=0, head=GENESIS, problems=(f"no audit log at {path.name}",))
    problems: list[str] = []
    prev = GENESIS
    lines = _lines(path)
    for number, line in enumerate(lines, start=1):
        entry, problem = _check_line(number, line, prev)
        if problem:
            problems.append(problem)
        # Carry on from the stored hash so one changed entry is reported once, not once per later entry.
        prev = entry.entry_sha256 if entry is not None else prev
    if expect_head is not None and prev != expect_head:
        problems.append("the head of the chain is not the expected one; entries were cut from the end or rewritten")
    return Verification(ok=not problems, entries=len(lines), head=prev, problems=tuple(problems))


def read(path: Path) -> tuple[AuditEntry, ...]:
    """The entries of the log, oldest first; none when there is no log. Raises `AuditError` on a broken log."""
    if not path.is_file():
        return ()
    found = verify(path)
    if not found.ok:
        raise AuditError(f"the audit log does not verify: {'; '.join(found.problems)}")
    return tuple(AuditEntry.model_validate(json.loads(line)) for line in _lines(path))


def append(path: Path, decision: HumanDecision) -> AuditEntry:
    """Add one human decision to the end of the chain. Refuses, and writes nothing, when the log does not verify."""
    if not isinstance(decision, HumanDecision):
        raise AuditError("only a HumanDecision is written to the audit log")
    entries = read(path)
    prev = entries[-1].entry_sha256 if entries else GENESIS
    entry = AuditEntry(seq=len(entries) + 1, prev_sha256=prev, decision=decision,
                       entry_sha256=entry_sha256(prev, decision))  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as log:
        log.write(canonical(entry) + "\n")
    return entry
