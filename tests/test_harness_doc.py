"""docs/HARNESS.md: the counts, times, durations and amounts on the page are re-derived here, or pinned
with a reason (story #41). What the test cannot check is listed at the end of this docstring.

Three kinds of evidence, one list each:

* derived()        recomputed from results/harness-records.json (the snapshot of GitHub records that
                   scripts/harness_records.py writes), from results/*.json, from a decisions file, or
                   from several of them;
* stated_in_file() a statement a named file on main records: the test checks that the file still
                   holds it;
* NOT_REDERIVED    statements no committed record holds (session timings, hand-back reports, the prose
                   of a verdict comment, a CI job log). Pinned here with a reason each and with who
                   stated it: the test fails when the phrase changes or when its sentence or cell loses
                   that attribution, but it cannot check them against a record.

Attribution: the sentence (or table cell, or table row) around a NOT_REDERIVED phrase must carry what
its entry records (`Why.carries`), and around a stated_in_file() phrase the file's path and whatever
else the entry lists ("STATED by the architect", "records as FACT"). See `container`.

Evidence is a phrase tied to a scope (a table cell, or a `##` section): the phrase must occur in that
scope. Everything inside the phrase is bound by it: its numbers, its PR, issue and comment references,
its SHAs and its names (Gate 2, H4).

What must be inside an evidence phrase (see `tokenise` and `problems`):

* a measurement: every run of digits, every `HH:MM` time and every quantity word (`COUNT_WORDS`: one
  to ninety, hundred, dozen, once, twice, both, half, several, few, most and the rest of the range
  tests/test_readme.py refuses), unless it is an identifier (below);
* a commit SHA.

What is an identifier, and what is checked about it outside an evidence phrase:

* `#N`: it must be a PR or an issue of the snapshot; after "PR" or "PRs" it must be a PR, after "epic"
  an epic;
* a ten-digit comment ID: it must be a verdict comment of the snapshot, on the PR named last before it;
* a date: some record of the snapshot must carry it;
* a path, a version triple, a name with digits in it (M3, H4, E5.3, S-001, m1-carrier), an X12
  transaction name (837P, 835, 277CA), an ordinal (40th), the marker of a numbered list, and a number
  that names a thing (Gate 2, run 1, stop condition 4, hard gate 4, §9, demo 2): not checked.

Blind spots, by construction (each has a case in `BLIND_SPOTS`; decisions/41.md lists them):

* a PR or issue reference in free prose can be swapped for another of the same kind;
* a number that is part of a name (Gate 2, stop condition 4, hard gate 4, H4, §9) is not checked
  outside an evidence phrase, so a count written straight after a naming word ("run 3") is not seen;
* "first", "second" and "third" are read as an order (`ORDER_WORDS`), so one used as a count is not seen;
* a count of exactly 835 reads as the X12 name, and a number that opens a line as "N. " as a list marker;
* "a", "an", "no", "each", "every", "single" and "alone" are not quantities to this test;
* a statement with no number in it is not checked at all: who did, said or checked something, a
  STATED or FACT label on a sentence that holds no pinned or filed phrase, a new sentence with no
  number, and the name of a section, label or source;
* the readings in `CATCHES`, `ORCHESTRATOR_FILES` and `ORACLE_ISSUES` are held here, not derived.

A digit no rule recognises fails.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import statistics
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "HARNESS.md"
SNAPSHOT = ROOT / "results" / "harness-records.json"
SCRIPT = ROOT / "scripts" / "harness_records.py"

_spec = importlib.util.spec_from_file_location("harness_records", SCRIPT)
assert _spec and _spec.loader
records = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(records)

SNAP: dict[str, Any] = json.loads(SNAPSHOT.read_text())
PULLS: dict[int, dict[str, Any]] = {pull["number"]: pull for pull in SNAP["pulls"]}
ISSUES: dict[int, dict[str, Any]] = {issue["number"]: issue for issue in SNAP["issues"]}

# ====================================================================== time and format helpers

EARLIEST = datetime(1, 1, 1, tzinfo=UTC)
LATEST = datetime(9999, 1, 1, tzinfo=UTC)
ET = timedelta(hours=-5)  # Eastern Standard Time; every record is from November or December


def at(stamp: str) -> datetime:
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def clock(moment: datetime | str) -> str:
    moment = at(moment) if isinstance(moment, str) else moment
    return moment.strftime("%H:%MZ")


def minutes(start: datetime | str, end: datetime | str) -> int:
    """Minutes between two times as the page prints them (each cut to the minute)."""
    start = at(start) if isinstance(start, str) else start
    end = at(end) if isinstance(end, str) else end
    return int((end.replace(second=0) - start.replace(second=0)).total_seconds() // 60)


def span(total_minutes: int) -> str:
    hours, rest = divmod(total_minutes, 60)
    return f"{rest} min" if not hours else f"{hours} h {rest} min"


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def ids(numbers: list[int]) -> str:
    """#13, #16, #19–#25: runs of three or more consecutive numbers are written as a range."""
    numbers = sorted(numbers)
    parts: list[str] = []
    index = 0
    while index < len(numbers):
        stop = index
        while stop + 1 < len(numbers) and numbers[stop + 1] == numbers[stop] + 1:
            stop += 1
        if stop - index >= 2:
            parts.append(f"#{numbers[index]}–#{numbers[stop]}")
        else:
            parts.extend(f"#{number}" for number in numbers[index : stop + 1])
        index = stop + 1
    return ", ".join(parts)


def number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def dollars(amount: Decimal) -> str:
    return f"${amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}"


# ====================================================================== rows: windows of time


@dataclass(frozen=True)
class Row:
    name: str
    milestone: str
    last_pr: int | None  # the window ends at this PR's merge; None = still open


ROWS = (
    Row("M0 + Gate 1", "M0", 44),
    Row("M1 run 1", "M1", 57),
    Row("M1 run 2", "M1", 67),
    Row("M1 run 3", "M1", 75),
    Row("M2 label lock", "M2", 79),
    Row("M3 run 1", "M3", 86),
    Row("M3 run 2", "M3", 101),
    Row("M4", "M4", None),
)
BY_NAME = {row.name: row for row in ROWS}
BUILT = ROWS[:-1]  # M0 to M3: what the page's totals cover
RUNS = ROWS[1:-1]  # the dispatched runs
TOTALS = {"M1 total": ROWS[1:4], "M3 total": ROWS[5:7]}
BOOTSTRAP_PR = 42  # the five M0 stories have no PR of their own; they were delivered together in this one
M4_PLACEHOLDER = "row added by the orchestrator"


def window(row: Row) -> tuple[datetime, datetime]:
    index = ROWS.index(row)
    start = at(PULLS[ROWS[index - 1].last_pr]["merged_at"]) if index else EARLIEST
    end = at(PULLS[row.last_pr]["merged_at"]) if row.last_pr else LATEST
    return start, end


def inside(row: Row, stamp: str | None) -> bool:
    if stamp is None:
        return False
    start, end = window(row)
    return start < at(stamp) <= end


def is_story_pull(pull: dict[str, Any]) -> bool:
    return bool(pull["tag"] and re.fullmatch(r"E\d+\.\d+", pull["tag"]))


def all_stories() -> list[dict[str, Any]]:
    return [issue for issue in SNAP["issues"] if "type:story" in issue["labels"]]


def story_pull(issue: dict[str, Any]) -> dict[str, Any] | None:
    if issue["milestone"] == "M0":
        return PULLS[BOOTSTRAP_PR]
    found = [pull for pull in SNAP["pulls"] if is_story_pull(pull) and pull["tag"] == issue["tag"]]
    landed = [pull for pull in found if pull["merged_at"]]
    assert len(landed) <= 1, f"#{issue['number']}: more than one merged PR carries its story ID"
    return landed[0] if landed else (found[0] if found else None)


def stories(row: Row) -> list[dict[str, Any]]:
    """Closed stories of the row's milestone whose own PR merged inside the row's window."""
    chosen = []
    for issue in all_stories():
        pull = story_pull(issue)
        if issue["milestone"] == row.milestone and issue["closed_at"] and pull and inside(row, pull["merged_at"]):
            chosen.append(issue)
    return chosen


def planned(row: Row) -> int:
    """Stories of the row's milestone that existed when the window ended."""
    end = window(row)[1]
    return sum(1 for issue in all_stories() if issue["milestone"] == row.milestone and at(issue["created_at"]) <= end)


def story_pulls(row: Row) -> list[dict[str, Any]]:
    return [pull for pull in (story_pull(issue) for issue in stories(row)) if pull and is_story_pull(pull)]


def changes(pull: dict[str, Any], row: Row | None = None) -> list[dict[str, Any]]:
    return [v for v in pull["verdicts"] if v["verdict"] == "changes-requested" and (row is None or inside(row, v["at"]))]


def verdicts(row: Row, story: bool | None = None) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [
        (pull, verdict)
        for pull in SNAP["pulls"]
        for verdict in pull["verdicts"]
        if inside(row, verdict["at"]) and (story is None or is_story_pull(pull) == story)
    ]


def changes_in(row: Row, story: bool | None = None) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [(pull, verdict) for pull, verdict in verdicts(row, story) if verdict["verdict"] == "changes-requested"]


def merged(row: Row, base: str | None = None) -> list[dict[str, Any]]:
    return [p for p in SNAP["pulls"] if inside(row, p["merged_at"]) and (base is None or p["base"] == base)]


def ci_conclusions(row: Row) -> list[str]:
    """One `ci` run per merge to main in the window, matched on the merge commit."""
    conclusions = []
    for pull in merged(row, "main"):
        runs = [r for r in SNAP["ci_main"] if r["workflow"] == "ci" and r["sha"] == pull["merge_commit_sha"]]
        assert len(runs) == 1, f"PR #{pull['number']}: expected one ci run on its merge commit, found {len(runs)}"
        conclusions.append(runs[0]["conclusion"])
    return conclusions


def first_labelled(label: str) -> dict[int, str]:
    """Issue number -> when it first got the label (label events, so a label removed later still counts)."""
    found = {}
    for issue in SNAP["issues"]:
        stamps = [e["at"] for e in issue["events"] if e["event"] == "labeled" and e.get("label") == label]
        if stamps:
            found[issue["number"]] = min(stamps)
    return found


def labelled(row: Row, label: str) -> list[int]:
    return sorted(number_ for number_, stamp in first_labelled(label).items() if inside(row, stamp))


def raised(rows: tuple[Row, ...] | list[Row], label: str, *, story: bool) -> list[int]:
    """Issues first given the label in those windows: the stories among them, or the rest.

    A blocked:architect issue that is not a story is an escalation raised for the architect; a story
    that carried the label is one that waited for a ruling.
    """
    found = [n for row in rows for n in labelled(row, label)]
    return [n for n in found if ("type:story" in ISSUES[n]["labels"]) == story]


def event_clock(issue: int, event: str, nth: int = 1) -> str:
    """Time of the nth `closed` or `reopened` event of an issue."""
    stamps = [e["at"] for e in ISSUES[issue]["events"] if e["event"] == event]
    return clock(stamps[nth - 1])


def label_clock(pull: int, label: str) -> str:
    return clock(next(e["at"] for e in PULLS[pull]["events"] if e["event"] == "labeled" and e.get("label") == label))


def reviewed_count(pull: int, verdict_id: int | None = None) -> str:
    """`2187 passed, 1 skipped at PR #52's head b8ef7fb`: the count and SHA a verdict comment quotes
    (the PR's last verdict unless one is named)."""
    record = PULLS[pull]["verdicts"][-1]
    if verdict_id is not None:
        record = next(v for v in PULLS[pull]["verdicts"] if v["id"] == verdict_id)
    count = f"{record['tests_passed']} passed"
    if record["tests_skipped"] is not None:
        count += f", {record['tests_skipped']} skipped"
    return f"{count} at PR #{pull}'s head {record['sha'][:7]}"


# ====================================================================== results/ and decisions/


def read(path: str) -> str:
    return (ROOT / path).read_text()


def load(path: str) -> Any:
    return json.loads(read(path))


REPORT = load("results/report.json")
DEV_USAGE = load("results/dev-usage.json")
TEST_USAGE = load("results/test-usage.json")
_story_30 = re.search(r"(\d+) of (\d+) scenario runs used", read("decisions/30.md"))
assert _story_30, "decisions/30.md no longer states its runs used"
# story -> (scenario runs used, runs allowed): #30 from its decisions file, #34 and #38 from results/
LIVE = {
    30: (int(_story_30.group(1)), int(_story_30.group(2))),
    DEV_USAGE["story"]: (DEV_USAGE["runs_used"], DEV_USAGE["cap"]),
    TEST_USAGE["story"]: (TEST_USAGE["runs_used"], TEST_USAGE["cap"]),
}
LIVE_USED = sum(used for used, _ in LIVE.values())
LIVE_ALLOWED = sum(cap for _, cap in LIVE.values())
LOGGED_RUNS = DEV_USAGE["runs_used"] + TEST_USAGE["runs_used"]


def list_price_estimate(totals: dict[str, int]) -> Decimal:
    prices = REPORT["pricing"]["usd_per_million_tokens"]
    return sum((Decimal(totals[kind]) * Decimal(price) for kind, price in prices.items()), Decimal(0)) / 1_000_000


DEV_COST = list_price_estimate(DEV_USAGE["totals"])
TEST_COST = list_price_estimate(TEST_USAGE["totals"])


def score(system: str, split: str) -> dict[str, Any]:
    return next(s for s in REPORT["scores"] if s["system"] == system and s["split"] == split)


def live_runs(rows: tuple[Row, ...] | list[Row]) -> int:
    return sum(LIVE[issue["number"]][0] for row in rows for issue in stories(row) if issue["number"] in LIVE)


_sign_off = re.search(r"30 Nov 2026 (\d\d):(\d\d) ET", read("decisions/M0.md"))
assert _sign_off, "decisions/M0.md no longer states the Phase 0 sign-off time"
SIGN_OFF_ET = f"{_sign_off.group(1)}:{_sign_off.group(2)} ET"
SIGN_OFF = datetime(2026, 11, 30, int(_sign_off.group(1)), int(_sign_off.group(2)), tzinfo=UTC) - ET
RUN_2_START = "18:08Z"  # STATED by the orchestrator (NOT_REDERIVED); the 45 min below is computed from it
# runs of #30 that its decisions file marks as never having sent a request
FAILED_BEFORE_REQUEST = len(re.findall(r"(?m)^\| \d+ \| S-\d+ \| failed before any request", read("decisions/30.md")))
assert FAILED_BEFORE_REQUEST, "decisions/30.md no longer marks a run as failed before any request"

# ====================================================================== readings the snapshot cannot hold

# Which blocked:architect issues are oracle disagreements (HARNESS_DESIGN §2). A reading of the issue
# titles, which the snapshot does not store; a blocked:architect issue is counted only if listed here.
ORACLE_ISSUES = {50, 53}

# What each changes-requested verdict required. A reading of the comment text (not in the snapshot),
# taken from the page's own per-run descriptions and, for PR #49, #57, #67 and #75, from the comments.
# The test fails when a changes-requested verdict of M0 to M3 is missing here, or an ID here is not one.
RECORD, TEST_GAP, PRODUCT, RED_CHECK = "record", "test gap", "product", "red check"
CATCHES: dict[int, tuple[str, ...]] = {
    7489054410: (RECORD,),  # PR #45
    7489116448: (RECORD,),  # PR #45
    7489118336: (TEST_GAP,),  # PR #48
    7489339227: (RECORD, TEST_GAP, PRODUCT),  # PR #49
    7489442413: (RECORD,),  # PR #49
    7489578081: (RECORD,),  # PR #51
    7489568794: (RECORD,),  # PR #52
    7490492438: (RECORD,),  # PR #57
    7491644129: (RECORD, RED_CHECK),  # PR #61
    7492694321: (RED_CHECK,),  # PR #61
    7492246163: (RECORD,),  # PR #65
    7492658684: (RECORD,),  # PR #66
    7492860128: (RECORD,),  # PR #67
    7494685936: (RECORD,),  # PR #72
    7495294748: (RECORD,),  # PR #74
    7495500174: (RECORD,),  # PR #75
    7530750872: (RECORD,),  # PR #86
    7532872267: (PRODUCT, TEST_GAP),  # PR #94
    7534351187: (RECORD,),  # PR #98
    7534574419: (RECORD,),  # PR #99
    7534848271: (TEST_GAP, RECORD),  # PR #85
}
# Verdicts that included a defect in a file the orchestrator wrote (STATE.md, docs/HARNESS.md, a packet).
ORCHESTRATOR_FILES = {
    7489054410, 7489116448, 7490492438, 7492246163, 7492658684, 7492860128,
    7495294748, 7495500174, 7530750872, 7534574419, 7534848271,
}  # fmt: skip


def built_changes() -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [pair for row in BUILT for pair in changes_in(row)]


def where(comment_ids: set[int]) -> str:
    """`PRs #45 (2), #49 (2), #51`: the PRs those verdicts are on, with a count when above one."""
    counts: dict[int, int] = {}
    for pull, verdict in built_changes():
        if verdict["id"] in comment_ids:
            counts[pull["number"]] = counts.get(pull["number"], 0) + 1
    listed = ", ".join(f"#{n} ({k})" if k > 1 else f"#{n}" for n, k in sorted(counts.items()))
    return f"{'PR' if len(counts) == 1 else 'PRs'} {listed}"


def in_category(category: str) -> set[int]:
    return {comment for comment, categories in CATCHES.items() if category in categories}


# ====================================================================== evidence


@dataclass(frozen=True)
class Fact:
    scope: str  # "<row> | <column>" for a cell of the per-milestone table, else a section heading
    phrase: str  # must occur in the scope; measurements inside it are covered
    source: str
    file: str | None = None  # stated_in_file(): the file that records it ...
    needles: tuple[str, ...] = ()  # ... and each text the file must contain
    markers: tuple[str, ...] = ()  # what the sentence or cell around the phrase must carry (who stated it, the file)


def run_cells(row: Row) -> list[Fact]:
    """The cells every run row is derived for, M4 included once the orchestrator writes it."""
    facts: list[Fact] = []

    def cell(column: str, phrase: str, source: str) -> None:
        facts.append(Fact(f"{row.name} | {column}", phrase, source))

    closed = stories(row)
    listed = f" ({ids([i['number'] for i in closed])})" if closed else ""
    cell("Stories closed", f"{len(closed)} of {planned(row)}{listed}",
         "closed type:story issues of the milestone whose PR merged in the window, of those created by its end")  # fmt: skip
    if row.milestone != "M0":
        pulls = story_pulls(row)
        for base in sorted({pull["base"] for pull in pulls}):
            count = sum(1 for pull in pulls if pull["base"] == base)
            cell("Stories closed", f"{count} into {'main' if base == 'main' else f'`{base}`'}", "base branch of each story PR")
        rounds = sorted(len(changes(pull)) for pull in pulls)
        if rounds:
            cell("Median fix rounds", f"{number(statistics.median(rounds))} (per PR: {','.join(map(str, rounds))})",
                 "changes-requested verdicts per story PR merged in the window")  # fmt: skip
        cell("Blocking reviewer catches",
             f"{plural(len(changes_in(row, True)), 'changes-requested verdict')} in "
             f"{plural(len(verdicts(row, True)), 'story review')}",
             "verdict comments posted in the window on story PRs")  # fmt: skip
        cell("Blocking reviewer catches", f"{len(changes_in(row, False))} on other PRs",
             "changes-requested verdicts posted in the window on PRs with no story ID")  # fmt: skip
    blocked = raised([row], "blocked:architect", story=False)
    cell("Escalations", plural(len(blocked), "blocked:architect issue") + (f" ({ids(blocked)})" if blocked else ""),
         "issues that are not stories, first labelled blocked:architect in the window")  # fmt: skip
    waiting = raised([row], "blocked:architect", story=True)
    if waiting:
        cell("Escalations", f"{len(waiting)} blocked {'story' if len(waiting) == 1 else 'stories'} ({ids(waiting)})",
             "stories first labelled blocked:architect in the window")  # fmt: skip
    scope = labelled(row, "scope-question")
    if scope:
        cell("Escalations", f"{plural(len(scope), 'scope-question issue')} ({ids(scope)})",
             "issues first labelled scope-question in the window")  # fmt: skip
    conclusions = ci_conclusions(row)
    failures = sum(1 for conclusion in conclusions if conclusion != "success")
    cell("Hard-gate fails on main", f"{plural(failures, 'failure')} in {plural(len(conclusions), '`ci` run')}",
         "the ci run on each merge commit to main in the window")  # fmt: skip
    oracle = [n for n in blocked if n in ORACLE_ISSUES]
    cell("Oracle disagreements", f"{plural(len(oracle), 'issue')} ({ids(oracle)})" if oracle else "0",
         "blocked:architect issues of the window that ORACLE_ISSUES lists")  # fmt: skip
    used = live_runs([row])
    cell("Live calls", f"{used} scenario runs counted of {LIVE_ALLOWED} allowed" if used else "0",
         "runs used by the row's stories: decisions/30.md, results/dev-usage.json, results/test-usage.json")  # fmt: skip
    if row is ROWS[-1]:  # the open row: its Tests and Wall-clock cells are derived the same way for every refresh
        landed = sorted(merged(row), key=lambda pull: pull["merged_at"])
        reviewed = [pull for pull in landed if is_story_pull(pull) and pull["verdicts"]]
        if reviewed:
            cell("Tests", reviewed_count(reviewed[-1]["number"]), "last verdict comment of the last story PR merged")
        if landed:
            opened_by = PULLS[ROWS[-2].last_pr]
            cell("Wall-clock",
                 f"{span(minutes(opened_by['merged_at'], landed[-1]['merged_at']))}: PR #{opened_by['number']} merged "
                 f"{clock(opened_by['merged_at'])} → PR #{landed[-1]['number']} merged {clock(landed[-1]['merged_at'])}",
                 "mergedAt of the PR that closed the previous row and of the last PR merged since")  # fmt: skip
    return facts


def total_cells(name: str, rows: tuple[Row, ...]) -> list[Fact]:
    facts: list[Fact] = []

    def cell(column: str, phrase: str, source: str = "sum over the rows it totals") -> None:
        facts.append(Fact(f"{name} | {column}", phrase, source))

    per_row = [len(stories(row)) for row in rows]
    closed = [issue["number"] for row in rows for issue in stories(row)]
    cell("Stories closed", f"{len(closed)} of {planned(rows[-1])} ({ids(closed)}): {' + '.join(map(str, per_row))}")
    rounds = [len(changes(pull)) for row in rows for pull in story_pulls(row)]
    spread = ", ".join(f"{rounds.count(k)} with {k}" for k in sorted(set(rounds)))
    cell("Median fix rounds", f"{number(statistics.median(rounds))} over {len(rounds)} story PRs ({spread})")
    blocked = raised(rows, "blocked:architect", story=False)
    cell("Escalations", f"{plural(len(blocked), 'blocked:architect issue')} ({ids(blocked)})")
    waiting = raised(rows, "blocked:architect", story=True)
    if waiting:
        cell("Escalations", f"{len(waiting)} blocked {'story' if len(waiting) == 1 else 'stories'} ({ids(waiting)})")
    scope = [n for row in rows for n in labelled(row, "scope-question")]
    if scope:
        cell("Escalations", f"{plural(len(scope), 'scope-question issue')} ({ids(scope)})")
    cell("Blocking reviewer catches",
         f"{sum(len(changes_in(row, True)) for row in rows)} changes-requested verdicts in "
         f"{sum(len(verdicts(row, True)) for row in rows)} story reviews")  # fmt: skip
    cell("Blocking reviewer catches", f"{sum(len(changes_in(row, False)) for row in rows)} on other PRs")
    conclusions = [conclusion for row in rows for conclusion in ci_conclusions(row)]
    failures = sum(1 for conclusion in conclusions if conclusion != "success")
    cell("Hard-gate fails on main", f"{plural(failures, 'failure')} in {plural(len(conclusions), '`ci` run')}")
    oracle = [n for n in blocked if n in ORACLE_ISSUES]
    cell("Oracle disagreements", f"{plural(len(oracle), 'issue')} ({ids(oracle)})" if oracle else "0")
    used = live_runs(rows)
    cell("Live calls", f"{used} scenario runs counted of {LIVE_ALLOWED} allowed" if used else "0")
    return facts


def wall_bounds() -> dict[str, tuple[datetime, datetime]]:
    """Per run, the two records the row's Wall-clock cell names. This span is shorter than the row's window."""
    stated_start = at(PULLS[66]["merged_at"]).replace(hour=int(RUN_2_START[:2]), minute=int(RUN_2_START[3:5]), second=0)
    return {
        "M1 run 1": (at(PULLS[45]["created_at"]), at(PULLS[56]["merged_at"])),
        "M1 run 2": (stated_start, at(PULLS[66]["merged_at"])),
        "M1 run 3": (at(PULLS[69]["merged_at"]), at(PULLS[52]["merged_at"])),
        "M2 label lock": (at(PULLS[77]["merged_at"]), at(PULLS[79]["merged_at"])),
        "M3 run 1": (at(PULLS[79]["merged_at"]), at(PULLS[85]["verdicts"][0]["at"])),
        "M3 run 2": (at(PULLS[88]["merged_at"]), at(PULLS[85]["merged_at"])),
    }


def wall_clocks() -> dict[str, int]:
    """Minutes per run, between the two records the row's Wall-clock cell names."""
    return {name: minutes(start, end) for name, (start, end) in wall_bounds().items()}


def verdicts_in_wall_clock(name: str) -> list[dict[str, Any]]:
    """Verdict comments posted between the two records that bound the run's wall-clock: the interval a
    sentence names when it puts a count beside that span. Not the row's window, which ends later."""
    start, end = wall_bounds()[name]
    return [verdict for pull in SNAP["pulls"] for verdict in pull["verdicts"] if start <= at(verdict["at"]) <= end]


def catch_on(pull: int, category: str) -> str:
    """`(PR #94)`, once a changes-requested verdict on that PR is in the category the sentence gives it."""
    assert any(category in CATCHES[verdict["id"]] for verdict in changes(PULLS[pull])), f"PR #{pull}: no {category} catch"
    return f"(PR #{pull})"


def moved_after_review() -> list[dict[str, Any]]:
    return [pull for row in BUILT for pull in merged(row) if "after_last_verdict" in pull]


def merged_unreviewed() -> list[dict[str, Any]]:
    return [pull for row in BUILT for pull in merged(row) if not pull["verdicts"]]


def derived() -> list[Fact]:
    """One long list, meant to be read top to bottom against the page."""
    facts: list[Fact] = []
    for row in ROWS:
        facts += run_cells(row)
    for name, rows in TOTALS.items():
        facts += total_cells(name, rows)

    def add(scope: str, phrase: str, source: str) -> None:
        facts.append(Fact(scope, phrase, source))

    walls = wall_clocks()
    m1 = sum(walls[row.name] for row in TOTALS["M1 total"])
    m3 = sum(walls[row.name] for row in TOTALS["M3 total"])
    to_gates = minutes(PULLS[88]["merged_at"], PULLS[99]["merged_at"])
    lock_wait = minutes(PULLS[79]["created_at"], next(e["at"] for e in PULLS[79]["events"] if e.get("label") == "architect-approved"))  # fmt: skip

    # ---- per-milestone table: the cells that are not generic
    add("M0 + Gate 1 | Wall-clock", f"{minutes(SIGN_OFF, PULLS[42]['created_at'])} min",
        "decisions/M0.md sign-off time to PR #42 createdAt")  # fmt: skip
    add("M0 + Gate 1 | Wall-clock", f"({clock(SIGN_OFF)})", "the sign-off time in UTC (ET + 5 h)")
    add("M0 + Gate 1 | Wall-clock", f"PR #42 opened {clock(PULLS[42]['created_at'])}", "PR #42 createdAt")
    add("M1 run 1 | Tests", reviewed_count(56), "PR #56 verdict comment")
    add("M1 run 1 | Tests", reviewed_count(49), "PR #49 last verdict comment")
    add("M1 run 1 | Wall-clock",
        f"{walls['M1 run 1']} min: PR #45 opened {clock(PULLS[45]['created_at'])} → "
        f"PR #56 merged {clock(PULLS[56]['merged_at'])}", "PR #45 createdAt, PR #56 mergedAt")  # fmt: skip
    add("M1 run 2 | Tests", reviewed_count(66), "PR #66 last verdict comment")
    add("M1 run 2 | Tests", reviewed_count(61), "PR #61 last verdict comment")
    add("M1 run 2 | Wall-clock", f"{walls['M1 run 2']} min", "RUN_2_START (STATED) to PR #66 mergedAt")
    add("M1 run 2 | Wall-clock", f"PR #66 merged {clock(PULLS[66]['merged_at'])}", "PR #66 mergedAt")
    in_run_3 = sorted(len(changes(pull, BY_NAME["M1 run 3"])) for pull in story_pulls(BY_NAME["M1 run 3"]))
    add("M1 run 3 | Median fix rounds", f"{number(statistics.median(in_run_3))} counting only this run's verdicts",
        "changes-requested verdicts posted inside the run 3 window")  # fmt: skip
    add("M1 run 3 | Tests", reviewed_count(70), "PR #70 verdict comment")
    add("M1 run 3 | Tests", reviewed_count(52), "PR #52 last verdict comment")
    add("M1 run 3 | Wall-clock",
        f"{walls['M1 run 3']} min: PR #69 merged {clock(PULLS[69]['merged_at'])} → "
        f"PR #52 merged {clock(PULLS[52]['merged_at'])}", "PR #69 and PR #52 mergedAt")  # fmt: skip
    add("M1 total | Tests", reviewed_count(52), "PR #52 last verdict comment")
    add("M1 total | Wall-clock",
        f"{span(m1)} ({' + '.join(str(walls[row.name]) for row in TOTALS['M1 total'])} min)", "sum of the three runs")  # fmt: skip
    add("M2 label lock | Tests", reviewed_count(79), "PR #79 verdict comment")
    add("M2 label lock | Wall-clock",
        f"{walls['M2 label lock']} min: PR #77 merged {clock(PULLS[77]['merged_at'])} → "
        f"PR #79 merged {clock(PULLS[79]['merged_at'])}", "PR #77 and PR #79 mergedAt")  # fmt: skip
    add("M3 run 1 | Tests", reviewed_count(84), "PR #84 verdict comment")
    add("M3 run 1 | Tests", reviewed_count(85, PULLS[85]["verdicts"][0]["id"]), "PR #85 first verdict comment")
    add("M3 run 1 | Wall-clock",
        f"{walls['M3 run 1']} min: PR #79 merged {clock(PULLS[79]['merged_at'])} → "
        f"PR #85's first verdict {clock(PULLS[85]['verdicts'][0]['at'])}", "PR #79 mergedAt, PR #85 first verdict")  # fmt: skip
    add("M3 run 2 | Tests", reviewed_count(99, PULLS[99]["verdicts"][0]["id"]), "PR #99 first verdict comment")
    add("M3 run 2 | Tests", reviewed_count(85), "PR #85 last verdict comment (the task's 4373 → 4382 fix)")
    add("M3 run 2 | Wall-clock",
        f"{span(walls['M3 run 2'])}: PR #88 merged {clock(PULLS[88]['merged_at'])} → "
        f"PR #85 merged {clock(PULLS[85]['merged_at'])}", "PR #88 and PR #85 mergedAt")  # fmt: skip
    for name in ("M3 run 2", "M3 total"):
        add(f"{name} | Spend", f"{dollars(DEV_COST + TEST_COST)} estimated at list prices",
            "tokens in results/dev-usage.json and results/test-usage.json × prices in results/report.json")  # fmt: skip
    add("M3 total | Tests", reviewed_count(85), "PR #85 last verdict comment")
    add("M3 total | Wall-clock",
        f"{span(m3)} ({' + '.join(str(walls[row.name]) for row in TOTALS['M3 total'])} min)", "sum of the two runs")  # fmt: skip

    # ---- How to read this page
    add("How to read this page", f"(PRs {', '.join(f'#{row.last_pr}' for row in BUILT)})",
        "the PR whose merge ends each window, from ROWS")  # fmt: skip

    # ---- Summary
    scope = "Summary"
    corpus = REPORT["corpus"]
    add(scope, f"{corpus['scenarios']} scenarios: {corpus['dev']} dev, {corpus['test']} test", "results/report.json corpus")
    built_stories = {row.milestone: 0 for row in BUILT}
    for row in BUILT:
        built_stories[row.milestone] += len(stories(row))
    add(scope, f"{sum(built_stories.values())} stories in {len(built_stories)} milestones "
               f"({', '.join(f'{name} {count}' for name, count in built_stories.items())})", "stories() per row")  # fmt: skip
    all_merged = [pull for row in BUILT for pull in merged(row)]
    add(scope, f"merged through {len(all_merged)} PRs (#{all_merged[0]['number']} to #{all_merged[-1]['number']})",
        "PRs merged in the windows M0 to M3")  # fmt: skip
    all_verdicts = [pair for row in BUILT for pair in verdicts(row)]
    all_changes = built_changes()
    on_story = [pair for pair in all_changes if is_story_pull(pair[0])]
    add(scope, f"{len(all_verdicts)} verdict comments on {len({pull['number'] for pull, _ in all_verdicts})} PRs",
        "verdict comments posted in the windows M0 to M3")  # fmt: skip
    add(scope, f"{len(all_changes)} asked for changes: {len(on_story)} on story PRs, "
               f"{len(all_changes) - len(on_story)} on records and carrier PRs", "changes-requested verdicts")  # fmt: skip
    rounds = [len(changes(pull)) for row in BUILT for pull in story_pulls(row)]
    spread = ", ".join(f"{rounds.count(k)} with {k}" for k in sorted(set(rounds)))
    add(scope, f"{number(statistics.median(rounds))} over {len(rounds)} story PRs ({spread})", "rounds per story PR")
    blocked = raised(BUILT, "blocked:architect", story=False)
    waiting = raised(BUILT, "blocked:architect", story=True)
    asked = [n for row in BUILT for n in labelled(row, "scope-question")]
    add(scope, f"{len(blocked)} blocked:architect issues ({ids(blocked)}), {len(waiting)} stories that carried the "
               f"label while they waited ({ids(waiting)}) and {len(asked)} scope-question issues ({ids(asked)})",
        "label events")  # fmt: skip
    conclusions = [conclusion for row in BUILT for conclusion in ci_conclusions(row)]
    add(scope, f"{sum(c != 'success' for c in conclusions)} failures in {len(conclusions)} `ci` runs", "ci on main")
    add(scope, "one per merge to main", "ci_conclusions() fails unless each merge commit to main has exactly one ci run")
    for number_ in (59, 88):
        assert "architect-approved" in PULLS[number_]["labels"], f"PR #{number_} no longer carries architect-approved"
    add(scope, "`architect-approved` PRs (#59, #88)", "labels of PRs #59 and #88 (asserted above)")
    add(scope, catch_on(94, PRODUCT), "CATCHES: a product defect caught on PR #94")
    add(scope, catch_on(48, TEST_GAP), "CATCHES: a test gap caught on PR #48")
    add(scope, catch_on(85, TEST_GAP), "CATCHES: a test gap caught on PR #85")
    add(scope, f"{LIVE_USED} scenario runs counted of {LIVE_ALLOWED} allowed", "LIVE")
    add(scope, f"{dollars(DEV_COST + TEST_COST)} at list prices for the {LOGGED_RUNS} runs logged", "results/")
    add(scope, f"{span(m1 + walls['M2 label lock'] + m3)} over {len(RUNS)} runs "
               f"({span(m1)} + {span(walls['M2 label lock'])} + {span(m3)})", "wall_clocks()")  # fmt: skip
    records_ = in_category(RECORD)
    add(scope, f"{len(records_)} of the {len(all_changes)} changes-requested verdicts", "CATCHES")
    add(scope, f"{len(ORCHESTRATOR_FILES)} of the {len(all_changes)} included a defect in a file the orchestrator wrote",
        "ORCHESTRATOR_FILES")  # fmt: skip
    add(scope, f"{len(in_category(TEST_GAP))} named a test gap and {len(in_category(PRODUCT))} a product defect", "CATCHES")
    margin = REPORT["margin"]
    add(scope, f"(n={margin['n']})", "results/report.json margin")
    add(scope, f"{len(margin['agent_right_baseline_wrong'])} routes, {margin['dollars_gained'][0]} of "
               f"{margin['dollars_gained'][1]} dollars at stake", "results/report.json margin")  # fmt: skip

    # ---- Architect minutes and Console spend per gate
    scope = "Architect minutes and Console spend per gate"
    add(scope, f"{LIVE_USED} scenario runs counted against {LIVE_ALLOWED} allowed", "LIVE")
    add(scope, f"#34 {LIVE[34][0]} of {LIVE[34][1]}, #38 {LIVE[38][0]} of {LIVE[38][1]}", "results/*-usage.json")
    add(scope, f"The {LOGGED_RUNS} runs of #34 and #38", "results/*-usage.json")
    add(scope, f"{dollars(DEV_COST + TEST_COST)} ({dollars(DEV_COST)} dev, {dollars(TEST_COST)} test)",
        "tokens × list prices, results/")  # fmt: skip

    # ---- Review queue time and the H4 verdict
    scope = "Review queue time and the H4 verdict"
    # a count beside a wall-clock span is counted over that span, not over the row's window
    add(scope, f"{len(verdicts_in_wall_clock('M3 run 2'))} verdict comments in the {span(walls['M3 run 2'])} of M3 run 2, "
               f"against {len(verdicts_in_wall_clock('M1 run 1'))} in the {span(walls['M1 run 1'])} of M1 run 1",
        "verdict comments posted between the two records that bound each run's wall-clock")  # fmt: skip
    add(scope, f"{clock(PULLS[95]['verdicts'][-1]['at'])} (PR #95)", "PR #95 verdict comment createdAt")
    add(scope, f"{clock(PULLS[94]['verdicts'][-1]['at'])} (PR #94)", "PR #94 last verdict comment createdAt")

    # ---- Blocking reviewer catches by category
    scope = "Blocking reviewer catches by category"
    add(scope, f"All {len(all_changes)} changes-requested verdicts", "changes-requested verdicts, M0 to M3")
    for category in (RECORD, TEST_GAP, PRODUCT, RED_CHECK):
        chosen = in_category(category)
        add(scope, f"| {len(chosen)} | {where(chosen)} |", f"CATCHES: {category}")
    add(scope, f"{len(ORCHESTRATOR_FILES)} of the {len(all_changes)} included a defect in a file the orchestrator "
               f"wrote: {where(ORCHESTRATOR_FILES)}", "ORCHESTRATOR_FILES")  # fmt: skip
    add(scope, f"Only {len(all_changes) - len(records_)} of the {len(all_changes)}", "CATCHES")
    add(scope, f"on story PRs: {', '.join(str(len(changes_in(row, True))) for row in RUNS)}.", "per run")
    add(scope, f"On other PRs: {', '.join(str(len(changes_in(row, False))) for row in RUNS)}.", "per run")

    # ---- What I'd change
    scope = "What I'd change"
    moved = moved_after_review()
    assert all(p["after_last_verdict"] == {"commits": 1, "files": ["STATE.md"]} for p in moved), "see item 1 of the page"
    add(scope, f"on {len(moved)} merged PRs ({ids([p['number'] for p in moved])})", "PRs whose head is not the reviewed SHA")
    add(scope, f"On each of the {len(moved)} the difference is 1 commit that changes STATE.md only",
        "after_last_verdict: commits and files between the reviewed SHA and the merged head")  # fmt: skip
    add(scope, f"{len(ORCHESTRATOR_FILES)} of the {len(all_changes)} changes-requested verdicts landed", "ORCHESTRATOR_FILES")
    unreviewed = merged_unreviewed()
    labelled_ = [p["number"] for p in unreviewed if "architect-approved" in p["labels"]]
    bare = [p["number"] for p in unreviewed if "architect-approved" not in p["labels"]]
    assert len(labelled_) == 4 and len(bare) == 3, "item 2 of the page names four labelled and three unlabelled PRs"
    assert all(not p["labels"] for p in unreviewed if p["number"] in bare)
    add(scope, f"{len(unreviewed)} PRs merged with no reviewer verdict: #{labelled_[0]}, #{labelled_[1]}, "
               f"#{labelled_[2]} and #{labelled_[3]} carried `architect-approved`; "
               f"#{bare[0]}, #{bare[1]} and #{bare[2]} carried neither label. All {len(unreviewed)} are",
        "merged PRs with no verdict comment, and their labels")  # fmt: skip
    timed = [row.name for row in RUNS if any(s == f"{row.name} | Review queue (median)" for s, _, _ in NOT_REDERIVED)]
    add(scope, f"measured in {len(timed)} runs of {len(RUNS)}",
        "the dispatched runs whose Review queue cell holds a STATED timing, of the runs M1 run 1 to M3 run 2")  # fmt: skip
    add(scope, f"of the {len(blocked)} blocked:architect issues", "label events")
    add(scope, f"reopened for #87 at {event_clock(4, 'reopened', 2)}", "epic #4 second reopened event")
    add(scope, f"#87 closed at {event_clock(87, 'closed')}", "#87 closed event")
    add(scope, f"closed it at {event_clock(4, 'closed', 3)}", "epic #4 third closed event")

    # ---- Comparison with the earlier demos
    scope = "Comparison with the earlier demos"
    close_out = window(BUILT[-1])[1]
    epics = [issue for issue in SNAP["issues"] if "type:epic" in issue["labels"]]
    existing = [issue for issue in all_stories() if at(issue["created_at"]) <= close_out]
    late = sorted(i["number"] for i in existing if at(i["created_at"]) > window(ROWS[0])[1])
    add(scope, f"has {len(epics)} epics and {len(existing)} stories on GitHub", "type:epic and type:story issues")
    add(scope, f"{len(late)} stories were added during the build ({ids(late)})", "stories created after Gate 1 closed")

    # ---- Notes per run
    scope = "Notes: M0 and Gate 1"
    add(scope, f"PR #42 opened at {clock(PULLS[42]['created_at'])}", "PR #42 createdAt")
    add(scope, f"PR #42 (merged {at(PULLS[42]['merged_at']):%-d %b %Y} as {PULLS[42]['merge_commit_sha'][:7]}",
        "PR #42 mergedAt and merge commit")  # fmt: skip
    scope = "Notes: M1 run 1"
    add(scope, f"Epic #3 closed at {event_clock(3, 'closed')}", "epic #3 first closed event")
    add(scope, ", ".join(f"{len(changes(PULLS[n]))} on PR #{n}" for n in (45, 48, 49, 51)), "rounds per PR")
    assert {verdict["id"] for verdict in changes(PULLS[45])} <= ORCHESTRATOR_FILES, "PR #45's rounds are no longer all listed"
    add(scope, f"The {len(changes(PULLS[45]))} on PR #45 were on the orchestrator's STATE.md", "ORCHESTRATOR_FILES, PR #45")
    add(scope, f"had {len(changes(PULLS[57]))} of its own", "PR #57 changes-requested verdicts")
    add(scope, f"PR #45 took {len(PULLS[45]['verdicts'])} reviews", "PR #45 verdict comments")
    scope = "Notes: M1 run 2"
    so_far = sum(len(stories(row)) for row in ROWS[1:3])
    add(scope, f"{so_far} of {planned(BY_NAME['M1 run 2'])} M1 stories closed", "stories() of run 1 and run 2")
    add(scope, f"epic #2 closed at {event_clock(2, 'closed')}", "epic #2 closed event")
    add(scope, f"{len(changes(PULLS[65]))} on PR #65", "rounds on PR #65")
    add(scope, f"{len(changes(PULLS[66]))} on PR #66", "rounds on PR #66")
    add(scope, f"had {len(changes(PULLS[61], BY_NAME['M1 run 2']))} changes-requested verdicts in it", "PR #61 in the window")
    add(scope, f"had {len(changes(PULLS[67]))} of its own", "PR #67 changes-requested verdicts")
    run_2 = {verdict["id"] for _, verdict in changes_in(BY_NAME["M1 run 2"], True)}
    add(scope, f"{len(run_2 & ORCHESTRATOR_FILES)} of this run's {len(run_2)} changes-requested verdicts on story PRs",
        "ORCHESTRATOR_FILES among the run's verdicts")  # fmt: skip
    scope = "Notes: M1 run 3"
    m1_story = {verdict["id"] for row in TOTALS["M1 total"] for _, verdict in changes_in(row, True)}
    add(scope, f"{len(m1_story & records_)} of the {len(m1_story)} changes-requested verdicts on story PRs",
        "CATCHES, M1 story PRs")  # fmt: skip
    add(scope, reviewed_count(74), "PR #74 last verdict comment")
    add(scope, f"closed again at {event_clock(3, 'closed', 2)}", "epic #3 second closed event")
    add(scope, f"epic #4 closed at {event_clock(4, 'closed')}", "epic #4 first closed event")
    add(scope, f"{len(changes(PULLS[72]))} on PR #72", "rounds on PR #72")
    add(scope, f"PR #61 carried {len(changes(PULLS[61]))} from run 2", "PR #61 lifetime rounds")
    add(scope, f"PR #52 carried {len(changes(PULLS[52]))} from run 1", "PR #52 lifetime rounds")
    lifetime = sorted(len(changes(pull)) for pull in story_pulls(BY_NAME["M1 run 3"]))
    add(scope, f"the median is {number(statistics.median(lifetime))} at lifetime counts and "
               f"{number(statistics.median(in_run_3))} for this run's verdicts alone", "both medians")  # fmt: skip
    add(scope, f"PR #74 merged at {clock(PULLS[74]['merged_at'])}", "PR #74 mergedAt")
    add(scope, f"PR #75 at {clock(PULLS[75]['merged_at'])}", "PR #75 mergedAt")
    # the PR the briefs statement names is the PR the counts are split at: one constant gives both
    assert [verdict["verdict"] for verdict in PULLS[BRIEFS_FROM]["verdicts"]][:1] == ["approved"], "its first verdict"
    add(scope, f"PR #{BRIEFS_FROM} was approved on its first review", "that PR's first verdict comment (asserted above)")
    cut = at(PULLS[BRIEFS_FROM]["created_at"])
    story_reviews = [verdict for row in BUILT for _, verdict in verdicts(row, True)]
    before = [verdict for verdict in story_reviews if at(verdict["at"]) < cut]
    after = [verdict for verdict in story_reviews if at(verdict["at"]) >= cut]
    blocking = [sum(v["verdict"] == "changes-requested" for v in part) for part in (before, after)]
    add(scope, f"Story reviews posted before PR #{BRIEFS_FROM} opened had {blocking[0]} changes-requested verdicts in "
               f"{len(before)}, and those from then to the M3 close-out {blocking[1]} in {len(after)}",
        "verdict comments on story PRs, before and from that PR's createdAt")  # fmt: skip
    for name in ("M1 run 2", "M1 run 3", "M2 label lock"):
        oracle = [n for n in raised([BY_NAME[name]], "blocked:architect", story=False) if n in ORACLE_ISSUES]
        add(f"Notes: {name}", f"{len(oracle)} raised", "blocked:architect issues of the window that ORACLE_ISSUES lists")
    scope = "Notes: M2 label lock"
    add(scope, f"closed again at {event_clock(4, 'closed', 2)}", "epic #4 second closed event")
    add(scope, f"opened {clock(PULLS[79]['created_at'])}, labelled {label_clock(79, 'architect-approved')}, "
               f"{lock_wait} min of the run's {walls['M2 label lock']}", "PR #79 createdAt and its label event")  # fmt: skip
    scope = "Notes: M3 run 1"
    base_test, base_dev = score("baseline", "test"), score("baseline", "dev")
    root = base_test["root_cause_top1"]
    add(scope, f"the baseline is {root['numerator']}/{root['denominator']}", "results/report.json baseline, test")
    misses = [int(s["route_accuracy"]["denominator"]) - int(s["route_accuracy"]["numerator"]) for s in (base_test, base_dev)]
    add(scope, f"{misses[0]} of {base_test['scenarios']} on test, {misses[1]} of {base_dev['scenarios']} on dev",
        "results/report.json baseline route accuracy")  # fmt: skip
    add(scope, f"all {corpus['scenarios']} scenarios", "results/report.json corpus")
    add(scope, f"None on the {len(verdicts(BY_NAME['M3 run 1'], True))} story reviews", "story reviews in the window")
    add(scope, f"had {len(changes(PULLS[86]))} (comment", "PR #86 changes-requested verdicts")
    first_85 = PULLS[85]["verdicts"][0]
    assert first_85["verdict"] == "approved", "PR #85's first verdict"
    add(scope, f"PR #85, approved at {first_85['sha'][:7]}", "PR #85 first verdict comment")
    quiet = len(verdicts(BY_NAME["M2 label lock"], True)) + len(verdicts(BY_NAME["M3 run 1"], True))
    add(scope, f"{quiet} story reviews is a small sample", "story reviews in the M2 and M3 run 1 windows")
    scope = "Notes: M3 run 2"
    carrier_merge = PULLS[99]["merge_commit_sha"][:7]
    add(scope, f"on main at {carrier_merge}, the merge of the carrier PR #99 at {clock(PULLS[99]['merged_at'])}, "
               f"{span(to_gates)} into the run", "PR #99 merge commit; PR #88 to PR #99 mergedAt")  # fmt: skip
    add(scope, f"merged at {clock(PULLS[85]['merged_at'])} as {PULLS[85]['merge_commit_sha'][:7]}",
        "PR #85 mergedAt and merge commit")  # fmt: skip
    add(scope, f"From {carrier_merge} the agent gates", "PR #99 merge commit")
    final_85 = PULLS[85]["verdicts"][-1]
    assert final_85["verdict"] == "approved" and final_85["sha"] == PULLS[85]["head_sha"]
    add(scope, f"PR #85's final head {final_85['sha'][:7]} was approved in comment {final_85['id']}",
        "PR #85 last verdict comment, on the merged head")  # fmt: skip
    add(scope, f"M3 has {planned(BY_NAME['M3 run 2'])} stories", "M3 stories")
    add(scope, f"Epic #5 closed at {event_clock(5, 'closed')} and epic #6 at {event_clock(6, 'closed')}", "close events")
    add(scope, f"was closed at {event_clock(4, 'closed', 3)}", "epic #4 third closed event")
    add(scope, f"was reopened at {event_clock(6, 'reopened')}", "epic #6 reopened event")
    for n in (94, 98, 85):
        assert len(changes(PULLS[n])) == 1, f"the page says 1 fix round each on PRs #94, #98, #85; PR #{n} differs"
    add(scope, "1 each on PR #94, PR #98 and PR #85", "rounds per PR (asserted above)")
    add(scope, f"#30 {LIVE[30][0]}, #34 {LIVE[34][0]}, #38 {LIVE[38][0]}", "LIVE")
    add(scope, f"{LIVE_USED - FAILED_BEFORE_REQUEST} of the {LIVE_USED} reached the API",
        "LIVE less the runs decisions/30.md marks 'failed before any request'")  # fmt: skip
    add(scope, f"the {TEST_USAGE['runs_used'] // REPORT['variance']['runs_per_scenario']} reference recordings",
        "results/test-usage.json runs over results/report.json runs per scenario")  # fmt: skip
    add(scope, f"{REPORT['usage']['passes'][-1]['recordings']} distinct recordings", "results/report.json usage, total pass")
    add(scope, f"Dev (n={corpus['dev']})", "results/report.json corpus")
    add(scope, f"the test split (n={corpus['test']})", "results/report.json corpus")
    return facts


def m4_row_is_written(page: str) -> bool:
    return M4_PLACEHOLDER not in scopes(page).get("M4 | Stories closed", M4_PLACEHOLDER)


COLUMNS = ("Milestone", "Stories closed", "Median fix rounds", "Escalations", "Blocking reviewer catches",
           "Orchestrator catches", "Hard-gate fails on main", "2+ lanes active", "Review queue (median)",
           "Oracle disagreements", "Tests", "Wall-clock", "Live calls", "Architect min", "Spend")  # fmt: skip


def m4_row() -> str:
    """The M4 row as the snapshot gives it: every cell the test derives, the STATED ones left empty.

    `uv run python tests/test_harness_doc.py` prints it, for the orchestrator to paste after a refresh.
    """
    cells: dict[str, list[str]] = {"Architect min": ["asked in the Gate 3 packet"], "Spend": ["asked in the Gate 3 packet"]}
    for fact in run_cells(ROWS[-1]):
        cells.setdefault(fact.scope.split(" | ")[1], []).append(fact.phrase)
    return "| M4 | " + " | ".join("; ".join(cells.get(column, [])) for column in COLUMNS[1:]) + " |"


def stated_in_file() -> list[Fact]:
    """Statements that a file on main records. The test checks the file, not the statement."""
    g1, g2, g2b = "decisions/gate-1.md", "decisions/gate-2.md", "decisions/gate-2b.md"
    g3 = "decisions/gate-3.md"
    d16, d26, d29 = "decisions/16.md", "decisions/26.md", "decisions/29.md"
    plan, design = "docs/PLAN.md", "docs/HARNESS_DESIGN.md"
    gates = "Architect minutes and Console spend per gate"
    queue = "Review queue time and the H4 verdict"

    def filed(scope: str, phrase: str, file: str, *needles: str, says: tuple[str, ...] = ()) -> Fact:
        """The sentence or cell must name the file, and carry each of `says` (who stated it, or FACT)."""
        return Fact(scope, phrase, f"recorded in {file}", file, needles, (file, *says))

    architect, stated, fact = ("STATED by the architect",), ("STATED",), ("records as FACT",)
    assert 16 in PULLS[54]["part_of"], "PR #54 is no longer story #16's PR, whose decisions file is cited for it"
    return [
        filed("Summary", "hard gate 4 was changed", g2b, "#83, hard gate 4: option A"),
        filed("Summary", "A single reviewer was enough (H4", g2, "**one reviewer in M3** (H4)"),
        filed(queue, "H4 allowed up to 2 reviewers at once", design, "Two reviewers (H4).** Up to two reviewer instances at once"),
        filed(queue, 'the architect ruled it at Gate 2 (decisions/gate-2.md: "one reviewer in M3")', g2,
              "**one reviewer in M3** (H4)"),
        filed("Notes: M1 run 1", "PR #54 added 1 oracle-marked test so the job could run (decisions/16.md", d16,
              "One oracle-marked test, `test_pinned_oracle_does_not_cover_277ca`"),
        filed("Notes: M1 run 2", "82 oracle-marked fixture tests", d26, "82 earlier fixture tests"),
        filed("Notes: M1 run 3", "201 passed, 82 earlier fixture tests plus 119", d26,
              "FACT: `uv run pytest -q -m oracle`: 201 passed (82 earlier fixture tests plus 119", says=fact),
        filed("Notes: M1 run 3", "197 files", d26, "197 files: 196 corpus files plus `README.md`"),
        filed("Notes: M3 run 1", "6 of 8 tools", d29, "six tools", "all eight tools built"),
        filed("Notes: M3 run 1", "the 3 scenario pairs behind #80 (S-005/S-007, S-026/S-040, S-027/S-036)", d29,
              "FACT: three scenario pairs share patient and service date (S-005/S-007", "S-026/S-040", "S-027/S-036",
              says=fact),
        filed("Notes: M3 run 1", "run 1 built 6 tools and stopped on the other 2", d29,
              "six tools", "stopped on `get_claim` and `find_prior_claims`"),
        filed("Notes: M3 run 1", "#83: hard gate 4 could not pass", g2b, "#83, hard gate 4"),
        filed("M0 + Gate 1 | Wall-clock", SIGN_OFF_ET, "decisions/M0.md", f"30 Nov 2026 {SIGN_OFF_ET}"),
        filed("M0 + Gate 1 | Architect min", "45 (STATED", g1, "45 minutes, $0 Console spend", says=stated),
        filed("M0 + Gate 1 | Spend", "$0 (STATED", g1, "45 minutes, $0 Console spend", says=stated),
        filed("M1 total | Architect min", "75 for Gate 1b through M1", g2, "Gate 1b through M1: 75 minutes", says=stated),
        filed("M1 total | Architect min", "120 with Gate 1", g2, "120 minutes and $0 in total so far", says=stated),
        filed("M1 total | Spend", "$0 (STATED", g2, "75 minutes (1 h 15 min), $0 Console spend", says=stated),
        filed("Summary", "120 minutes and $0 Console spend through Gate 2", g2, "120 minutes and $0 in total so far",
              says=architect),
        filed(gates, "| 45 | $0 |", g1, "45 minutes, $0 Console spend", says=architect),
        filed(gates, "11:04 ET", g1, "STATED by the architect, 7 Dec 2026 11:04 ET", says=architect),
        filed(gates, "| 75 | $0 |", g2, "75 minutes (1 h 15 min), $0 Console spend", says=architect),
        filed(gates, "15:58 ET", g2, "STATED, 7 Dec 2026 15:58 ET", says=architect),
        filed(gates, "| 120 | $0 |", g2, "120 minutes and $0 in total so far"),
        filed(gates, "| 90 | $3.33 |", g3, "90 minutes, $3.33", says=architect),
        filed(gates, "9 Dec 2026", g3, "All rows STATED by the architect on 9 Dec 2026", says=architect),
        filed(gates, "| 210 | $3.33 |", g3, "210 minutes (3 h 30 min) and $3.33 in total"),
        filed("Summary", "90 minutes and $3.33, so 210 minutes (3 h 30 min) and $3.33 in all", g3, "90 minutes, $3.33",
              "210 minutes (3 h 30 min) and $3.33 in total", says=architect),
        filed("Comparison with the earlier demos", "210 minutes (3 h 30 min) through Gate 3", g3,
              "210 minutes (3 h 30 min) and $3.33 in total", says=architect),
        filed("Comparison with the earlier demos", "$0 through Gate 2", g2, "120 minutes and $0 in total so far"),
        filed("Comparison with the earlier demos", "$3.33 since", g3, "90 minutes, $3.33", says=architect),
        filed("Comparison with the earlier demos", "~4 hours", plan, "(~4 hours)"),
        filed(gates, "about 1 hour each", plan, "About 1 hour each for Phase 0, Gate 1, Gate 2 and Gate 3"),
        filed(gates, "~4 hours in all", plan, "(~4 hours)"),
        filed(gates, "#30 3 of 3", "decisions/30.md", "3 of 3 scenario runs used"),
        filed(gates, "about $3.33 for all 111", "decisions/38.md", "about $3.33 for all 111 scenario runs"),
        filed(gates, "the $30 tripwire", g2b, "stop and ask at an estimated $30"),
        filed(gates, "the $40 cap", "decisions/M0.md", "$40 Console cap"),
        filed(queue, "1 reviewer for M3", g2, "**one reviewer in M3** (H4)"),
        filed("What I'd change", "the $40 total", "decisions/M0.md", "$40 Console cap"),
        filed("Comparison with the earlier demos", "Demo 2 had 29 issues and demo 1 had 36", plan, "Demo 2 had 29 issues; demo 1 had 36"),
        filed("Comparison with the earlier demos", "planned 7 epics and 34 stories", plan, "7 epics, 34 stories"),
        filed("Comparison with the earlier demos", "Demo 2 took about 4 hours", plan, "Demo 2 took about 4 hours"),
        filed("Comparison with the earlier demos", "120 minutes through Gate 2", g2, "120 minutes and $0 in total so far",
              says=architect),
        filed("Comparison with the earlier demos", "the eight lessons", design, "plus the eight lessons"),
        filed("Notes: M0 and Gate 1", "6 ambiguity candidates", g1, "6 ambiguity candidates"),
        filed("Notes: M0 and Gate 1", SIGN_OFF_ET, "decisions/M0.md", f"30 Nov 2026 {SIGN_OFF_ET}", says=stated),
    ]


@dataclass(frozen=True)
class Why:
    """Why a statement cannot be re-derived, and the attribution its sentence must carry on the page.

    `carries` records who stated it: the test fails when the sentence that holds the pinned phrase lacks
    any of these, so a dropped STATED marker or a swapped stater is caught. In a cell of the per-milestone
    table the cell must carry "STATED" alone: the cells do not say who."""

    reason: str
    carries: tuple[str, ...]


ORCHESTRATOR = ("STATED by the orchestrator",)
SESSION = Why("STATED by the orchestrator from its own session; no dispatch time, lane count or catch is on GitHub "
              "or in a file", ORCHESTRATOR)  # fmt: skip
HAND_BACK = Why("STATED in an agent's hand-back report to the orchestrator; hand-back reports are not on GitHub",
                ("STATED", "hand-back report"))  # fmt: skip
PROSE = Why("from the text of a verdict comment; the snapshot stores IDs, verdicts, SHAs and the first test count, no prose",
            ("STATED", "verdict comment"))  # fmt: skip
SUM = Why("a sum or restatement of STATED figures in the rows above, none of which can be re-derived", ORCHESTRATOR)
BOOTSTRAP = Why("STATED by the bootstrap session about its own work; no record of that session is on GitHub or in "
                "a file", ("STATED by the bootstrap session",))  # fmt: skip
JOB_LOG = Why("read from the CI `test` job log of PR #42; the snapshot holds conclusions, not logs", ("STATED", "job log"))
BRIEFS_FROM = 73  # the PR from which, STATED by the orchestrator, briefs said every number must name its command

# (scope, phrase, why): every statement on the page that no committed record holds.
NOT_REDERIVED: list[tuple[str, str, Why]] = [
    ("M0 + Gate 1 | Orchestrator catches", "1 (STATED)", BOOTSTRAP),
    ("M0 + Gate 1 | Tests", "86 (STATED)", JOB_LOG),
    ("M1 run 1 | Orchestrator catches", "1 (STATED)", SESSION),
    ("M1 run 1 | 2+ lanes active", "3 lanes, then 1 (STATED)", SESSION),
    ("M1 run 1 | Review queue (median)", "22 s over 6 timed dispatches (STATED)", SESSION),
    ("M1 run 2 | Orchestrator catches", "1 (STATED)", SESSION),
    ("M1 run 2 | 2+ lanes active", "2 lanes, then 1 (STATED)", SESSION),
    ("M1 run 2 | Review queue (median)", "19 s over 7 timed dispatches (STATED)", SESSION),
    ("M1 run 2 | Wall-clock", f"run start {RUN_2_START} (STATED)", SESSION),
    ("M1 run 3 | Orchestrator catches", "1 (STATED)", SESSION),
    ("M1 run 3 | 2+ lanes active", "2 lanes, then 1 (STATED)", SESSION),
    ("M1 total | Orchestrator catches", "3 (STATED)", SUM),
    ("M1 total | 2+ lanes active", "3 lanes at most (STATED)", SUM),
    ("M1 total | Review queue (median)", "under 1 min in every timed dispatch (STATED)", SUM),
    ("M2 label lock | Orchestrator catches", "1 (STATED)", SESSION),
    ("M2 label lock | 2+ lanes active", "1 lane (STATED)", SESSION),
    ("M3 run 1 | Orchestrator catches", "0 (STATED)", SESSION),
    ("M3 run 1 | 2+ lanes active", "2 lanes, then 1 (STATED)", SESSION),
    ("M3 run 2 | Escalations", "2 stops for the architect (STATED)", SESSION),
    ("M3 run 2 | Orchestrator catches", "0 (STATED)", SESSION),
    ("M3 run 2 | 2+ lanes active", "2 lanes (STATED)", SESSION),
    ("M3 total | Orchestrator catches", "0 (STATED)", SUM),
    ("M3 total | 2+ lanes active", "2 lanes at most (STATED)", SUM),
    ("Summary", "under 1 minute", SUM),
    ("Review queue time and the H4 verdict", "22 s median over the 6 dispatches that were timed (8 to 51 s)", SESSION),
    ("Review queue time and the H4 verdict", "19 s median over 7 timed dispatches (7 to 26 s); 1 more", SESSION),
    ("Review queue time and the H4 verdict", "34 min after its CI finished", SESSION),
    ("Review queue time and the H4 verdict", "1 wait of 51 s", SESSION),
    ("Review queue time and the H4 verdict", "was used once more in M1 run 2 (PRs #60 and #61 overlapped)", SESSION),
    ("Review queue time and the H4 verdict", "the only wait in M3 was PR #94's re-review, which waited for PR #95's review", SESSION),
    ("What I'd change", "4 of the 6 blocked:architect issues (#50, #53, #80, #83)",
     Why("a reading of what issues #50, #53, #80 and #83 were about; the snapshot stores no issue text",
         ("this page's reading",))),
    ("What I'd change", "chaining on 8 stories",
     Why("sum of the hand-back reports in the notes: 5 in M1 run 1, 1 in M1 run 2, 2 in M3 run 1", HAND_BACK.carries)),
    ("What I'd change", "in 3 runs",
     Why("the notes of M1 run 1, M1 run 2 and (in the earlier page) M3 run 1; orchestrator session statements", ORCHESTRATOR)),
    ("Notes: M0 and Gate 1", "from 7 to 6", BOOTSTRAP),
    ("Notes: M0 and Gate 1", "86 passed", JOB_LOG),
    ("Notes: M0 and Gate 1", "3 times", BOOTSTRAP),
    ("Notes: M0 and Gate 1", "2 empty no-ops", BOOTSTRAP),
    ("Notes: M1 run 1", "3 lanes (data, x12, sim)", SESSION),
    ("Notes: M1 run 1", "the last 2 stories", SESSION),
    ("Notes: M1 run 1", "on 5 stories", HAND_BACK),
    ("Notes: M1 run 2", "2 lanes (x12, data)", SESSION),
    ("Notes: M1 run 3", "2 lanes (data, sim)", SESSION),
    ("Notes: M1 run 3", "200 written", PROSE),
    ("Notes: M1 run 3", "payment above zero", Why(PROSE.reason, (*ORCHESTRATOR, "comment 7494779807"))),
    ("Notes: M1 run 3", f"from PR #{BRIEFS_FROM} on, briefs said",
     Why("STATED by the orchestrator in the earlier version of this page; no file or GitHub record holds the text of a brief",
         ORCHESTRATOR)),
    ("Notes: M1 run 3", "3 reviewers and a data author each tried a heredoc once", HAND_BACK),
    ("Notes: M2 label lock", "on 2 data paths",
     Why("STATED by the orchestrator: a local run before the push, described in PR #79's body", ORCHESTRATOR)),
    ("Notes: M2 label lock", "1 lane (data)", SESSION),
    ("Notes: M3 run 1", "2 lanes (agent, scoring)", SESSION),
    ("Notes: M3 run 1", "6 single-line mutations", PROSE),
    ("Notes: M3 run 2", "3 unsourced statements", Why(PROSE.reason, ("comment 7534351187",))),
    ("Notes: M3 run 2", "4 STATE.md statements", Why(PROSE.reason, ("comment 7534574419",))),
    ("Notes: M3 run 2", "All 102 of its tests", PROSE),
    ("Notes: M3 run 2", "2 lanes (agent, scoring)", SESSION),
    ("Notes: M3 run 2", "2 agent-lane builders at once", SESSION),
    ("Notes: M3 run 2", "The test split was run once", PROSE),
    ("Notes: M3 run 2", "commit order 884f5b7, 60236e5, e52c6f4", PROSE),
]


def not_rederived() -> list[Fact]:
    return [Fact(scope, phrase, why.reason, markers=("STATED",) if " | " in scope else why.carries)
            for scope, phrase, why in NOT_REDERIVED]  # fmt: skip


# SHAs the page cites that are in no PR, verdict or ci record of the snapshot, with a reason each.
UNLISTED_SHAS: dict[str, str] = {
    "884f5b7": "first commit of PR #98 (`gh api .../pulls/98/commits`, read 8 Dec 2026); the snapshot keeps heads, not commits",
    "60236e5": "second commit of PR #98 (`gh api .../pulls/98/commits`, read 8 Dec 2026); the snapshot keeps heads, not commits",
}

# ====================================================================== reading the page

ROWS_SECTION = "Per-milestone rows"


def scopes(page: str) -> dict[str, str]:
    """Scope name -> text. One scope per `##` section (heading included, named without any
    parenthesis), and one per cell of the per-milestone table, named `<row> | <column>`."""
    found: dict[str, list[str]] = {"(top)": []}
    section = "(top)"
    header: list[str] | None = None
    for line in page.splitlines():
        if line.startswith("## "):
            section = line[3:].split(" (")[0].strip()
            found[section] = [line[3:]]
        elif section == ROWS_SECTION and line.startswith("| Milestone"):
            header = [cell.strip() for cell in line.strip().strip("|").split("|")]
        elif section == ROWS_SECTION and header and line.startswith("|"):
            if set(line) <= set("|- "):
                continue
            cells = [cell.strip() for cell in line.strip()[1:-1].split("|")]
            assert len(cells) == len(header), f"row {cells[0]!r} has {len(cells)} cells, the header {len(header)}"
            name = cells[0].strip("*")
            for column, cell in zip(header, cells, strict=True):
                found[f"{name} | {column}"] = [cell]
        else:
            found[section].append(line)
    return {name: "\n".join(lines) for name, lines in found.items()}


# Quantity words: the range tests/test_readme.py refuses on the README (story #40), written out again here
# because that module reads its own pages at import; `test_the_quantity_words_cover_the_readme_s_range`
# reads that file's lists and its refused phrases as text and compares.
_CARDINALS = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty",
    "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million", "billion", "dozen",
)  # fmt: skip
_ORDINALS = (
    "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth", "eleventh",
    "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth", "eighteenth", "nineteenth",
    "twentieth", "thirtieth", "fortieth", "fiftieth", "sixtieth", "seventieth", "eightieth", "ninetieth",
    "hundredth", "thousandth", "millionth", "billionth",
)  # fmt: skip
QUANTITY_WORDS = (
    *_CARDINALS, *_ORDINALS,
    *(f"{word}s" for word in (*_CARDINALS[-5:], *_ORDINALS[1:])),
    *(f"{word}fold" for word in _CARDINALS), "fold", "manifold",
    "once", "twice", "thrice", "half", "halves", "quarter", "quarters", "double", "doubled", "triple", "tripled",
    "quadruple", "quadrupled",
    "both", "couple", "pair", "several", "few", "most", "majority", "percent", "percentage",
)  # fmt: skip
# Quantity words the page may use outside an evidence phrase, each with the reason. A blind spot: one of
# these used as a count ("a second failure") is not seen.
ORDER_WORDS = {
    "first": "an order, not a count (the first review, the first dispatch, red-first)",
    "second": "an order, not a count: the second reviewer slot is the page's name for the slot H4 added",
    "third": "an order, not a count (the third run of the harness, in the page's opening line)",
}
COUNT_WORDS = frozenset(QUANTITY_WORDS) - frozenset(ORDER_WORDS)
NAMED = (r"Gates?|gates?|[Rr]uns?|stop conditions?|[Ii]nvariants?|[Oo]ptions?|Changes?|lessons?|Phase|Build|"
         r"[Dd]emos?|fix rounds?|[Cc]onventions?")  # fmt: skip
IDENTIFIERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("path", re.compile(r"[\w.<>*{}-]*[A-Za-z_][\w.<>*{}-]*(?:/[\w.<>*{}-]+)+/?")),
    ("time", re.compile(r"(?<![\w.:])\d{1,2}:\d{2}(?:Z| ET)(?!\w)")),  # a measurement; taken whole
    ("sha", re.compile(r"(?<![\w.:#])(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,40}(?!\w)")),
    ("comment", re.compile(r"(?<![\w.#])\d{10}(?!\w|\.\d)")),
    ("issue", re.compile(r"#\d+")),
    ("date", re.compile(r"(?<![\w.])\d{1,2} (?:Nov|Dec)(?: 2026)?(?!\w)")),
    ("version", re.compile(r"(?<![\w.])\d+\.\d+\.\d+(?!\w|\.\d)")),
    ("name", re.compile(r"(?<![\w.])[A-Za-z][A-Za-z_]*(?:[-.][A-Za-z_]+)*[-.]?\d[\w.-]*")),
    ("x12", re.compile(r"(?<![\w.#])(?:837P|277CA|835)(?!\w|\.\d)")),
    ("list item", re.compile(r"(?m)^\s*\d+\.(?=\s)")),  # the marker of a numbered list
    ("ordinal", re.compile(r"(?<![\w.])\d+(?:st|nd|rd|th)\b")),
    ("named", re.compile(rf"\b(?:{NAMED})\s\d+[a-z]?(?:\.\d+)*\b|§\s?\d+(?:\.\d+)*")),
)
NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?!\w|\.\d)")
WORD = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)*")  # a word with its hyphenated parts
Span = tuple[int, int, str]  # start, end, text


@dataclass
class Tokens:
    identifiers: dict[str, list[Span]]
    measurements: list[Span]
    stray: list[str]  # digits no rule recognised


def tokenise(text: str) -> Tokens:
    chars = list(text)
    identifiers: dict[str, list[Span]] = {}
    measurements: list[Span] = []

    def take(pattern: re.Pattern[str]) -> list[Span]:
        taken = [(m.start(), m.end(), m.group(0)) for m in pattern.finditer("".join(chars))]
        for start, end, _ in taken:
            chars[start:end] = " " * (end - start)
        return taken

    for kind, pattern in IDENTIFIERS:
        taken = take(pattern)
        if kind == "time":
            measurements += taken
        else:
            identifiers[kind] = taken
    measurements += take(NUMBER)
    # a hyphenated word counts when any part of it is a quantity word, so a hyphen hides nothing
    measurements += [(m.start(), m.end(), m.group(0)) for m in WORD.finditer("".join(chars))
                     if COUNT_WORDS & set(m.group(0).lower().split("-"))]  # fmt: skip
    stray = re.findall(r"\S*\d\S*", "".join(chars))
    return Tokens(identifiers, sorted(measurements), stray)


def occurrences(phrase: str, text: str) -> list[tuple[int, int]]:
    """Where the phrase occurs as whole tokens: `45` is not found inside `145`, `#45` or `4.45`."""
    spans = []
    start = text.find(phrase)
    while start != -1:
        end = start + len(phrase)
        before, after = text[start - 1 : start] or " ", text[end : end + 2]
        glued_before = phrase[0].isalnum() and (before.isalnum() or before in "._#")
        glued_after = phrase[-1].isalnum() and (after[:1].isalnum() or (phrase[-1].isdigit() and re.match(r"\.\d", after)))
        if not glued_before and not glued_after:
            spans.append((start, end))
        start = text.find(phrase, start + 1)
    return spans


def all_evidence(page: str) -> list[Fact]:
    """Every fact the page must carry. The M4 row's facts apply once the orchestrator has written that row."""
    evidence = derived() + stated_in_file() + not_rederived()
    return [fact for fact in evidence if not fact.scope.startswith("M4 | ") or m4_row_is_written(page)]


def check(page: str) -> list[str]:
    return problems(page, all_evidence(page))


def known_shas() -> set[str]:
    shas = {run["sha"] for run in SNAP["ci_main"]}
    for pull in SNAP["pulls"]:
        shas |= {pull["head_sha"], *(v["sha"] for v in pull["verdicts"])}
        if pull["merge_commit_sha"]:
            shas.add(pull["merge_commit_sha"])
    return shas


def known_dates() -> set[str]:
    stamps = [pull[key] for pull in SNAP["pulls"] for key in ("created_at", "merged_at") if pull[key]]
    stamps += [issue[key] for issue in SNAP["issues"] for key in ("created_at", "closed_at") if issue[key]]
    days = {moment.strftime("%-d %b") for stamp in stamps for moment in (at(stamp), at(stamp) + ET)}
    return days | {f"{day} 2026" for day in days}


def problems(page: str, evidence: list[Fact]) -> list[str]:
    """Everything wrong with the page against the evidence; empty when the page holds."""
    found: list[str] = []
    text_of = scopes(page)
    by_scope: dict[str, list[Fact]] = {}
    for fact in evidence:
        by_scope.setdefault(fact.scope, []).append(fact)
    for scope in by_scope:
        if scope not in text_of:
            found.append(f"[{scope}] the page has no such row, column or section")
    shas, dates = known_shas(), known_dates()
    for scope, text in text_of.items():
        covered: list[tuple[int, int]] = []
        for fact in by_scope.get(scope, []):
            spans = occurrences(fact.phrase, text)
            if not spans:
                found.append(f"[{scope}] expected {fact.phrase!r} ({fact.source})")
            covered += spans
            for start, end in spans:
                around = container(scope, text, start, end)
                found += [f"[{scope}] {fact.phrase!r} must stand in a sentence or cell that carries {marker!r}: {around[:120]}"
                          for marker in fact.markers if marker not in around]  # fmt: skip

        def bound(start: int, end: int, covered: list[tuple[int, int]] = covered) -> bool:
            return any(left <= start and end <= right for left, right in covered)

        def near(start: int, end: int, text: str = text) -> str:
            return text[max(0, start - 40) : end + 25].replace("\n", " ")

        tokens = tokenise(text)
        for start, end, token in tokens.measurements:
            if not bound(start, end):
                found.append(f"[{scope}] number {token!r} has no derivation: ...{near(start, end)}...")
        found += [f"[{scope}] unrecognised token with a digit: {token!r}" for token in tokens.stray]
        references = tokens.identifiers.get("issue", [])
        found += [f"[{scope}] {problem}" for problem in reference_problems(text, references)]
        for start, _, comment in tokens.identifiers.get("comment", []):
            found += [f"[{scope}] {problem}" for problem in comment_problems(comment, start, references)]
        for start, end, sha in tokens.identifiers.get("sha", []):
            if not any(full.startswith(sha) for full in shas) and sha not in UNLISTED_SHAS:
                found.append(f"[{scope}] SHA {sha} is in no PR, verdict or ci record of the snapshot")
            elif not bound(start, end):
                found.append(f"[{scope}] SHA {sha} has no derivation: ...{near(start, end)}...")
        for _, _, date in tokens.identifiers.get("date", []):
            if date not in dates:
                found.append(f"[{scope}] no record in the snapshot is dated {date}")
    return found


SENTENCE_END = re.compile(r"(?<=[.?!])[*)\"]*\s+(?=\S)")


def container(scope: str, text: str, start: int, end: int) -> str:
    """What must carry a phrase's attribution: the table cell or table row it is in, else its sentence
    (the line it is on, cut at each full stop that is followed by a space)."""
    if " | " in scope:
        return text
    left = text.rfind("\n", 0, start) + 1
    right = text.find("\n", end)
    line = text[left : len(text) if right == -1 else right]
    if line.lstrip().startswith("|"):
        return line
    cuts = [0, *(match.end() for match in SENTENCE_END.finditer(line)), len(line)]
    begin = max(cut for cut in cuts if cut <= start - left)
    finish = min(cut for cut in cuts if cut >= end - left)
    return line[begin:finish]


EPICS = {issue["number"] for issue in SNAP["issues"] if "type:epic" in issue["labels"]}
LIST_JOIN = re.compile(r"(?: \(\d+\))?(?:, | and )")  # between two references of one list: `#45 (2), #49 and #51`


def reference_problems(text: str, references: list[Span]) -> list[str]:
    """`#N` must be in the snapshot; after "PR"/"PRs" it must be a PR, after "epic" an epic. The kind
    carries along a list (`PRs #54, #55 and #56`). Which PR or issue the sentence should name is not checked."""
    found: list[str] = []
    kind, last_end = None, 0
    for start, end, reference in sorted(references):
        number_ = int(reference[1:])
        lead = text[max(0, start - 8) : start]
        if re.search(r"\bPRs? \(?$", lead):
            kind = "PR"
        elif re.search(r"\b[Ee]pic $", lead):
            kind = "epic"
        elif not LIST_JOIN.fullmatch(text[last_end:start]):
            kind = None
        last_end = end
        if number_ not in PULLS and number_ not in ISSUES:
            found.append(f"{reference} is neither an issue nor a PR in the snapshot")
        elif kind == "PR" and number_ not in PULLS:
            found.append(f"{reference} is called a PR and is an issue in the snapshot")
        elif kind == "epic" and number_ not in EPICS:
            found.append(f"{reference} is called an epic and is not one in the snapshot")
    return found


def comment_problems(comment: str, start: int, references: list[Span]) -> list[str]:
    """A comment ID must be a verdict comment of the snapshot, on the PR the text names last before it."""
    owners = [pull["number"] for pull in SNAP["pulls"] for verdict in pull["verdicts"] if verdict["id"] == int(comment)]
    if not owners:
        return [f"{comment} is not a verdict comment in the snapshot"]
    before = [reference for _, end, reference in sorted(references) if end <= start]
    if not before or int(before[-1][1:]) != owners[0]:
        return [f"comment {comment} is on PR #{owners[0]}, and the text names {before[-1] if before else 'no PR'} before it"]
    return []


# ====================================================================== the page against the records


def test_every_number_on_the_page_has_a_derivation_and_matches_the_records() -> None:
    found = check(PAGE.read_text())
    assert not found, "\n" + "\n".join(found)


def test_the_m4_row_can_be_written_from_the_snapshot_and_the_page_still_holds() -> None:
    # whatever the M4 line holds today (the placeholder, or the orchestrator's row), the row the records
    # give must be accepted in its place: refreshing the snapshot and adding the row keeps this file green
    page = PAGE.read_text()
    (current,) = [line for line in page.splitlines() if line.startswith("| M4 |")]
    row = m4_row()
    assert len(row.strip()[1:-1].split("|")) == len(COLUMNS)
    written = page.replace(current, row)
    assert m4_row_is_written(written)
    assert check(written) == []
    assert check(written.replace(row, row.replace(" of ", " of 1", 1))), "a wrong M4 number is caught too"


def test_stated_numbers_are_still_in_the_files_that_record_them() -> None:
    facts = stated_in_file()
    assert facts
    for fact in facts:
        assert fact.file and fact.needles
        for needle in fact.needles:
            assert needle in read(fact.file), f"{fact.file} no longer holds {needle!r}"


def test_not_rederived_entries_each_carry_a_reason_and_are_listed_once() -> None:
    assert len(set(NOT_REDERIVED)) == len(NOT_REDERIVED)
    assert len({(scope, phrase) for scope, phrase, _ in NOT_REDERIVED}) == len(NOT_REDERIVED)
    for scope, phrase, why in NOT_REDERIVED:
        assert len(why.reason) > 40, f"{scope}: {phrase!r} needs a reason"
        assert why.carries and all(why.carries), f"{scope}: {phrase!r} must record what its sentence carries (who stated it)"
        tokens = tokenise(phrase)
        pinned = tokens.measurements or any(tokens.identifiers.get(kind) for kind in ("issue", "comment", "sha"))
        assert pinned, f"{scope}: {phrase!r} holds no number, reference or SHA, so it does not belong in this list"


def committed(pattern: str) -> list[str]:
    """Lines under decisions/ and of results/report.md that match, for the check below."""
    files = sorted((ROOT / "decisions").glob("*.md")) + [ROOT / "results" / "report.md"]
    return [f"{path.name}: {line[:160]}" for path in files if path.name != "41.md"
            for line in path.read_text().splitlines() if re.search(pattern, line)]  # fmt: skip


@pytest.mark.parametrize(
    "pattern",
    [
        r"\b86 (passed|tests)", r"\b200 (files|written)", r"\b102 (passed|tests|of)\b", r"single-line mutations?",
        r"\b(22|19|51) s\b|\b34 min\b", r"timed dispatch", r"\b18:08", r"\b[23] lanes\b|\b(two|three) lanes (at|then|\()",
        r"(7|seven) ambiguity", r"(5|five|8|eight) stories.*chain|chain.*(5|five|8|eight) stories",
        r"(3|three) reviewers", r"(3|three) unsourced", r"(4|four) STATE\.md statements", r"\b2 data paths",
        r"briefs? said|every number (must )?names? the command",
    ],
)  # fmt: skip
def test_no_committed_file_records_what_the_page_lists_as_not_rederivable(pattern: str) -> None:
    # the reviewer found figures in NOT_REDERIVED that decisions/16.md, 26.md and 29.md do record; those
    # moved to stated_in_file(). This holds the rest: when a file starts recording one, move it too.
    assert committed(pattern) == []


def test_no_gate_record_since_gate_2_holds_minutes_or_spend() -> None:
    # the page says Gate 2b and the M3 close-out recorded neither, so both are "asked in the Gate 3 packet"
    for path in ("decisions/gate-2b.md", "decisions/m3-close.md"):
        assert not re.search(r"\d+ minutes|Console spend", read(path)), path
    cells = scopes(PAGE.read_text())
    for row in ("M3 run 2", "M3 total", "M4"):
        assert "asked in the Gate 3 packet" in cells[f"{row} | Architect min"]
        assert "asked in the Gate 3 packet" in cells[f"{row} | Spend"]


def test_the_m3_run_2_row_carries_the_reviewed_count_of_pr_85s_final_head() -> None:
    final = PULLS[85]["verdicts"][-1]
    assert final["verdict"] == "approved" and final["sha"] == PULLS[85]["head_sha"], "the last verdict is on the merged head"
    cell = scopes(PAGE.read_text())["M3 run 2 | Tests"]
    assert f"{final['tests_passed']} passed, {final['tests_skipped']} skipped at PR #85's head {final['sha'][:7]}" in cell
    earlier = {v["tests_passed"] for v in PULLS[85]["verdicts"][:-1]}
    assert not [count for count in earlier if str(count) in cell], "an earlier head's count is in the cell"


def test_the_page_keeps_a_place_for_the_m4_row_and_every_row_the_design_asks_for() -> None:
    cells = scopes(PAGE.read_text())
    for name in [row.name for row in ROWS] + list(TOTALS):
        assert f"{name} | Stories closed" in cells, name
    columns = [scope.split(" | ")[1] for scope in cells if scope.startswith("M4 | ")]
    assert len(columns) == 15
    for section in ("Summary", "Architect minutes and Console spend per gate", "Review queue time and the H4 verdict",
                    "Blocking reviewer catches by category", "What I'd change", "Comparison with the earlier demos"):  # fmt: skip
        assert cells.get(section, "").strip(), section


def test_the_page_names_no_person_and_no_personal_path() -> None:
    page = PAGE.read_text()
    assert not re.search(r"@\w|/Users/|/home/|https?://", page)


# ====================================================================== the checker can fail


def mutate(page: str, old: str, new: str) -> str:
    assert page.count(old) >= 1, old
    return page.replace(old, new, 1)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("4382 passed, 1 skipped at PR #85's head c8d83dd |", "4373 passed, 1 skipped at PR #85's head c8d83dd |"),
        ("9 of 16 (#13", "8 of 16 (#13"),
        ("7 changes-requested verdicts in 19", "6 changes-requested verdicts in 19"),
        ("45 (STATED, decisions/gate-1.md)", "40 (STATED, decisions/gate-1.md)"),
        ("| 18 | PRs #45 (2)", "| 17 | PRs #45 (2)"),
        ("56 min: PR #45 opened 16:32Z", "56 min: PR #45 opened 16:23Z"),
        ("111 scenario runs counted of 139 allowed |", "112 scenario runs counted of 139 allowed |"),
        ("22 s over 6 timed dispatches (STATED)", "21 s over 6 timed dispatches (STATED)"),
        # a count beside a wall-clock span is counted over that span: the row's window count (21) is refused
        ("against 19 in the 56 min of M1 run 1", "against 21 in the 56 min of M1 run 1"),
        # a reference inside an evidence phrase is bound by the phrase
        ("9 of 16 (#13, #16", "9 of 16 (#13, #17"),
        ("PR #45 opened 16:32Z", "PR #46 opened 16:32Z"),
        # the mutations the reviewer of PR #104 ran (comment 7538880616), each now caught
        ("from PR #73 on, briefs said", "from PR #75 on, briefs said"),
        ("was grounded by the model's own input (PR #94)", "was grounded by the model's own input (PR #95)"),
        ("PR #94 (comment 7532872267", "PR #95 (comment 7532872267"),
        ("PR #94's re-review, which waited", "PR #95's re-review, which waited"),
        ("#86, #101). A story", "#86, #99). A story"),
        ("ruled it at Gate 2", "ruled it at Gate 1"),
        ("hard gate 4 was changed", "hard gate 3 was changed"),
        ("#83: hard gate 4 could", "#83: hard gate 3 could"),
        ("enough (H4;", "enough (H5;"),
        ("H4 allowed", "H5 allowed"),
        ("and the H4 verdict", "and the H5 verdict"),
        # the re-review of PR #104 (comment 7539275841): the boundary PR, and the attribution around a pinned phrase
        ("Story reviews posted before PR #73 opened", "Story reviews posted before PR #74 opened"),
        ("STATED by the orchestrator in the earlier version of this page", "Said in the earlier version of this page"),
        ("STATED by the orchestrator: the only wait in M3", "The only wait in M3"),
        ("STATED by the orchestrator: 3 lanes (data, x12, sim)", "STATED by the architect: 3 lanes (data, x12, sim)"),
        ("STATED by the orchestrator: 3 lanes (data, x12, sim)", "There were 3 lanes (data, x12, sim)"),
        ("STATED by the architect, 7 Dec 2026 11:04 ET", "STATED by the orchestrator, 7 Dec 2026 11:04 ET"),
        ("records as FACT the 3 scenario pairs", "records the 3 scenario pairs"),
        ("records as FACT that `pytest -m oracle`", "records that `pytest -m oracle`"),
        ("STATED in their hand-back reports); no hook", "as they said); no hook"),
        ("(decisions/M0.md) until Gate 2b", "until Gate 2b"),
        ("(STATED: read from the job log,", "(read from the job log,"),
    ],
)
def test_a_changed_number_reference_or_name_inside_an_evidence_phrase_is_caught(old: str, new: str) -> None:
    page = PAGE.read_text()
    assert check(page) == []
    assert check(mutate(page, old, new))


@pytest.mark.parametrize(
    "planted",
    [
        "Reviewers also ran 17 mutations.",
        "The queue was 45m long.",
        "It took three attempts.",
        "See PR #999.",
        "The head was abc1234.",
        "As comment 7000000000 says.",
        "It closed at 03:33Z.",
        "That was on 25 Dec 2026.",
        # number words: the range of tests/test_readme.py, "fifteen" and "one" being the reviewer's two
        "Reviewers also ran fifteen mutations.",
        "It took one more attempt.",
        "It failed ninety times.",
        "A few reviews were late.",
        "Both reviews were late.",
        "Half of the reviews were late.",
        "It was the twenty-first review.",
        "It happened once.",
        "Most reviews were late.",
        # references and SHAs
        "Main was at 45655c7 then.",
        "See PR #43.",
        "See epic #43.",
        "PR #45 comment 7489118336 said so.",
    ],
)
def test_a_planted_number_or_unknown_identifier_is_caught(planted: str) -> None:
    page = PAGE.read_text().replace("## Sources", f"{planted}\n\n## Sources", 1)
    found = check(page)
    assert len(found) == 1, found


# What the test cannot see, one case per blind spot the module docstring and decisions/41.md list. Each
# is a change to the page that leaves the test green. When a case here starts failing, a blind spot has
# closed: move it to the tests above and correct the page's "How to read this page" and decisions/41.md.
BLIND_SPOTS = [
    ("a reference in free prose swapped for another issue", "and #27 tightened it", "and #28 tightened it"),
    ("a reference in free prose swapped for another PR", "had to be corrected first (PR #91)",
     "had to be corrected first (PR #92)"),
    ("a number that is part of a name, in free prose", "(7 Dec 2026; stopped on stop condition 4, exit not met)",
     "(7 Dec 2026; stopped on stop condition 1, exit not met)"),
    ("a gate named in free prose", "raised in #53; Gate 1b changed", "raised in #53; Gate 2b changed"),
    ("a count written straight after a naming word", "## Sources", "It failed in run 7.\n\n## Sources"),
    ("an order word used as a count", "## Sources", "A second reviewer failed.\n\n## Sources"),
    ("a count of exactly 835", "## Sources", "They parsed 835 files.\n\n## Sources"),
    ("a number that opens a line as a list marker", "## Sources", "12. reviews were late.\n\n## Sources"),
    ("a quantity the word list does not hold", "## Sources", "A single review was late, and every other on time.\n\n## Sources"),
    ("who did or checked something, in a sentence the test does not pin", "The reviewer of PR #82 recomputed",
     "The builder of PR #82 recomputed"),
    ("a STATED marker on a sentence the test does not pin", "STATED by the orchestrator: M3 ran that way", "M3 ran that way"),
    ("a new claim with no number in it", "## Sources", "The architect reviewed every pull request.\n\n## Sources"),
    ("the name of a source or of a label", "- **Architect statements:**", "- **Reviewer statements:**"),
]  # fmt: skip


def test_every_pinned_or_filed_statement_fails_without_its_attribution() -> None:
    # the re-review took STATED markers off the page one at a time and the test stayed green. For every
    # NOT_REDERIVED and stated_in_file() entry: take what its sentence or cell must carry out of that
    # sentence or cell, and the page must fail.
    page = PAGE.read_text()
    text_of = scopes(page)
    checked = 0
    for fact in stated_in_file() + not_rederived():
        assert fact.markers, fact.phrase
        ((start, end), *_) = occurrences(fact.phrase, text_of[fact.scope])
        around = container(fact.scope, text_of[fact.scope], start, end)
        for marker in fact.markers:
            assert page.count(around) >= 1, around
            assert check(page.replace(around, around.replace(marker, ""))), f"{fact.scope}: {fact.phrase!r} without {marker!r}"
            checked += 1
    assert checked >= len(NOT_REDERIVED) + len(stated_in_file())


def test_a_sentence_is_cut_at_full_stops_and_a_table_row_is_kept_whole() -> None:
    text = "- **Lanes.** STATED by X: 3 lanes (a, b) until v3.2.0 ran out; c alone. The next one. \n| a | 45 | STATED |"
    start = text.index("3 lanes")
    assert container("Notes", text, start, start + 7) == "STATED by X: 3 lanes (a, b) until v3.2.0 ran out; c alone. "
    start = text.index("45")
    assert container("Notes", text, start, start + 2) == "| a | 45 | STATED |"
    assert container("M1 run 1 | Tests", "450 passed (STATED)", 0, 3) == "450 passed (STATED)"


@pytest.mark.parametrize(("blind_spot", "old", "new"), BLIND_SPOTS)
def test_a_documented_blind_spot_is_still_one(blind_spot: str, old: str, new: str) -> None:
    page = PAGE.read_text()
    assert check(mutate(page, old, new)) == [], f"{blind_spot}: now caught, so it is no longer a blind spot"


def test_every_blind_spot_case_is_listed_in_the_decisions_file() -> None:
    listed = read("decisions/41.md")
    for blind_spot, _, _ in BLIND_SPOTS:
        assert blind_spot in listed, f"decisions/41.md does not list the blind spot {blind_spot!r}"


def test_the_page_says_what_the_test_does_not_check() -> None:
    how = scopes(PAGE.read_text())["How to read this page"]
    assert "Every number" not in how and "every number" not in how
    for said in ("What the test does not check", "free prose", "part of a name", "decisions/41.md",
                 "A statement with no number in it is not checked", "who did, said or checked"):  # fmt: skip
        assert said in how, said


def test_the_quantity_words_cover_the_readme_s_range() -> None:
    # story #40's check (tests/test_readme.py) refuses these words on the README; here the same words are
    # measurements that need a derivation. Read as text: that module reads its own pages when imported.
    theirs: dict[str, tuple[str, ...]] = {}
    for node in ast.parse(read("tests/test_readme.py")).body:
        target = node.targets[0] if isinstance(node, ast.Assign) else None
        if isinstance(target, ast.Name) and target.id in ("_CARDINALS", "_ORDINALS", "SPELLED_OUT"):
            theirs[target.id] = ast.literal_eval(node.value)
    assert set(theirs["_CARDINALS"]) <= set(QUANTITY_WORDS) and set(theirs["_ORDINALS"]) <= set(QUANTITY_WORDS)
    unseen = [phrase for phrase in theirs["SPELLED_OUT"] if not tokenise(phrase).measurements]
    assert unseen == ["a third"], "only the order words are let through, and each has a reason"
    assert all(len(reason) > 20 for reason in ORDER_WORDS.values()) and set(ORDER_WORDS) <= set(QUANTITY_WORDS)


def test_identifiers_are_not_mistaken_for_measurements() -> None:
    text = ("PR #45 at 81d3b14 on 7 Dec 2026, comment 7489054410, Gate 1b, run 2, stop condition 4, §7.3, H4, M3, "
            "E5.3, S-001, m1-carrier, x12sdk 3.2.0, 837P and 835, the 40th, decisions/30.md, claude-sonnet-5-5")  # fmt: skip
    tokens = tokenise(text)
    assert tokens.measurements == [] and tokens.stray == []
    measured = tokenise("9 of 16 at 16:32Z, 0.5 median, $3.28, 14/14, two routes, 15:19 ET, 0,0,1")
    assert [token for _, _, token in measured.measurements] == [
        "9", "16", "16:32Z", "0.5", "3.28", "14", "14", "two", "15:19 ET", "0", "0", "1",
    ]  # fmt: skip
    worded = tokenise("one run, fifteen more, a denied-plus-zero-pay case, both slots, at once, red-first, the second slot")
    assert [token for _, _, token in worded.measurements] == ["one", "fifteen", "denied-plus-zero-pay", "both", "once"]


def test_a_reference_is_checked_for_its_kind_and_a_comment_for_its_pr() -> None:
    def refs(text: str) -> list[str]:
        return reference_problems(text, tokenise(text).identifiers["issue"])

    assert refs("PRs #45 (2), #49 and #51, then issue #50 and epic #3") == []
    assert len(refs("PRs #45, #50 and #51")) == 1, "#50 is an issue, and the list is of PRs"
    assert len(refs("epic #8")) == 1 and len(refs("PR #3")) == 1 and len(refs("#999")) == 1
    assert refs("PR #45 and then #50") == [], "the kind does not carry past the end of a list"
    text = "PR #48 (comment 7489118336), not PR #45"
    tokens = tokenise(text)
    ((start, _, comment),) = tokens.identifiers["comment"]
    assert comment_problems(comment, start, tokens.identifiers["issue"]) == []
    assert comment_problems(comment, start, [span for span in tokens.identifiers["issue"] if span[2] != "#48"])


def test_a_phrase_covers_only_whole_tokens() -> None:
    assert occurrences("45", "145 and #45 and 4.45 and 45.5 and 45") == [(34, 36)]
    assert occurrences("2 lanes", "12 lanes, 2 lanes") == [(10, 17)]
    assert occurrences("$0", "$0.50 and $0 (STATED") == [(10, 12)]


# ====================================================================== the derivations hold together


def test_every_merged_pr_and_every_verdict_falls_in_exactly_one_row() -> None:
    for pull in SNAP["pulls"]:
        if pull["merged_at"]:
            assert sum(inside(row, pull["merged_at"]) for row in ROWS) == 1, pull["number"]
        for verdict in pull["verdicts"]:
            assert sum(inside(row, verdict["at"]) for row in ROWS) == 1, verdict["id"]
    for row in ROWS[:-1]:
        assert PULLS[row.last_pr]["merged_at"] and PULLS[row.last_pr]["base"] == "main"
        assert not is_story_pull(PULLS[row.last_pr]), "a window ends at a records PR, not a story PR"


def test_every_reviewed_pr_of_the_build_ends_on_an_approval_and_carries_the_label() -> None:
    # the verdict parser and GitHub's labels are two records of the same thing; they must agree
    reviewed = [pull for row in BUILT for pull in merged(row) if pull["verdicts"]]
    assert len(reviewed) >= 40
    for pull in reviewed:
        assert pull["verdicts"][-1]["verdict"] == "approved", pull["number"]
        assert "reviewer-approved" in pull["labels"], pull["number"]
    for pull in merged_unreviewed():
        assert "reviewer-approved" not in pull["labels"], pull["number"]


def test_every_merged_story_pr_has_a_reviewer_verdict_and_the_setup_stories_had_none() -> None:
    # what README.md's "Who checked what" says about code review, and item 2 of "What I'd change"
    story_prs = [pull for pull in SNAP["pulls"] if is_story_pull(pull) and pull["merged_at"]]
    assert len(story_prs) >= 31
    for pull in story_prs:
        assert pull["verdicts"] and pull["verdicts"][-1]["verdict"] == "approved", pull["number"]
    unreviewed = merged_unreviewed()
    assert not [pull["number"] for pull in unreviewed if is_story_pull(pull)]
    setup = PULLS[BOOTSTRAP_PR]
    assert setup in unreviewed and "architect-approved" in setup["labels"]
    assert {issue["number"] for issue in stories(ROWS[0])} == {8, 9, 10, 11, 12}
    row = next(line for line in read("README.md").splitlines() if line.startswith("| Code review |"))
    assert "docs/HARNESS.md" in row and "with no reviewer verdict" in row and "each story's pull request" in row


def test_every_closed_story_is_counted_in_exactly_one_row() -> None:
    counted = [issue["number"] for row in ROWS for issue in stories(row)]
    assert len(counted) == len(set(counted))
    assert sorted(counted) == sorted(issue["number"] for issue in all_stories() if issue["closed_at"])
    for row in BUILT:
        assert len(stories(row)) <= planned(row)
    for name, rows in TOTALS.items():
        assert sum(len(stories(row)) for row in rows) == planned(rows[-1]), f"{name}: every planned story is closed"


def test_every_changes_requested_verdict_of_the_build_has_a_category() -> None:
    posted = {verdict["id"] for _, verdict in built_changes()}
    assert posted == set(CATCHES), posted ^ set(CATCHES)
    assert ORCHESTRATOR_FILES <= in_category(RECORD)
    assert all(categories and set(categories) <= {RECORD, TEST_GAP, PRODUCT, RED_CHECK} for categories in CATCHES.values())


def test_live_run_caps_add_up_to_the_gate_2b_ruling() -> None:
    assert f"#30 {LIVE[30][1]}, #34 {LIVE[34][1]}, #38 {LIVE[38][1]} ({LIVE_ALLOWED} in all)" in read("decisions/gate-2b.md")
    assert LIVE[38][0] == REPORT["usage"]["runs_used"]
    assert dollars(TEST_COST) == dollars(Decimal(REPORT["usage"]["passes"][-1]["cost_usd_estimate"]))


# ====================================================================== the snapshot and its script

PULL_KEYS = {"number", "tag", "part_of", "base", "state", "created_at", "merged_at", "head_sha", "merge_commit_sha",
             "labels", "events", "verdicts", "after_last_verdict"}  # fmt: skip
ISSUE_KEYS = {"number", "tag", "state", "created_at", "closed_at", "milestone", "labels", "events"}
TOKEN = re.compile(r"[\w:./` -]{1,60}")


def strings(node: Any) -> list[str]:
    if isinstance(node, dict):
        return [found for value in node.values() for found in strings(value)]
    if isinstance(node, list):
        return [found for value in node for found in strings(value)]
    return [node] if isinstance(node, str) else []


def test_the_snapshot_holds_ids_timestamps_counts_labels_and_paths_only() -> None:
    assert set(SNAP) == {"schema", "taken_at", "pulls", "issues", "ci_main"}
    for pull in SNAP["pulls"]:
        assert set(pull) <= PULL_KEYS and PULL_KEYS - set(pull) <= {"after_last_verdict"}
        for verdict in pull["verdicts"]:
            assert set(verdict) == {"id", "at", "verdict", "sha", "tests_passed", "tests_skipped"}
            assert verdict["verdict"] in ("approved", "changes-requested")
    for issue in SNAP["issues"]:
        assert set(issue) == ISSUE_KEYS
    for run in SNAP["ci_main"]:
        assert set(run) == {"workflow", "sha", "status", "conclusion", "created_at"}
    events = [event for item in SNAP["pulls"] + SNAP["issues"] for event in item["events"]]
    assert all(set(event) <= {"event", "at", "label"} and event["event"] in records.KEPT_EVENTS for event in events)
    text = SNAPSHOT.read_text()
    for forbidden in ("login", "user", "author", "email", "body", "title", "http", "@", "github.com"):
        assert forbidden not in text, forbidden
    for value in strings(SNAP):
        assert TOKEN.fullmatch(value), f"not a short token: {value!r}"
    assert text == records.render(SNAP), "the committed file is exactly what the script renders"


VERDICTS = [
    ("Reviewer verdict: APPROVED. Head SHA " + "a" * 40 + ". Tests: 2705 passed, 1 skipped (ruff clean)",
     {"verdict": "approved", "sha": "a" * 40, "tests_passed": 2705, "tests_skipped": 1}),
    ("Review of head " + "b" * 40 + ". Verdict: changes requested (one fix). pytest: 170 passed.",
     {"verdict": "changes-requested", "sha": "b" * 40, "tests_passed": 170, "tests_skipped": None}),
    ("Verdict: changes-requested. Head SHA " + "c" * 40 + ". The earlier APPROVED no longer applies. 4373 passed, 1 skipped",
     {"verdict": "changes-requested", "sha": "c" * 40, "tests_passed": 4373, "tests_skipped": 1}),
    ("Reviewer verdict: APPROVED (re-review). Head SHA " + "d" * 40 + ". Previous verdict: changes-requested at eee.",
     {"verdict": "approved", "sha": "d" * 40, "tests_passed": None, "tests_skipped": None}),
    ("**Verdict: reviewer-approved.** Head reviewed: `" + "e" * 40 + "`. Test count: **798 passed**",
     {"verdict": "approved", "sha": "e" * 40, "tests_passed": 798, "tests_skipped": None}),
]  # fmt: skip


@pytest.mark.parametrize(("body", "expected"), VERDICTS)
def test_parse_verdict_keeps_the_verdict_the_sha_and_the_first_count(body: str, expected: dict[str, Any]) -> None:
    assert records.parse_verdict(body) == expected


@pytest.mark.parametrize(
    "body",
    [
        "Gate 1 review packet: docs/gate-1-packet.md (~25 min). Open decisions: #11.",
        "Approved in principle, but no head is quoted here.",
        "Head SHA " + "f" * 40 + " builds. " + "x" * 400 + " approved",
        "",
    ],
)
def test_parse_verdict_ignores_a_comment_that_is_not_a_verdict(body: str) -> None:
    assert records.parse_verdict(body) is None


def test_story_tag_and_part_of_keep_ids_only() -> None:
    assert records.story_tag("[E1.2] Render 837P") == "E1.2"
    assert records.story_tag("Gate 2 records: decisions") is None
    assert records.part_of("Part of #41\n\nAlso Part of #7 and part of nothing") == [7, 41]
    assert records.part_of(None) == []


def raw_records() -> dict[str, Any]:
    person = {"login": "somebody", "email": "somebody@example.test"}
    reviewed, head = "1" * 40, "2" * 40
    return {
        "pulls": [{
            "number": 2, "title": "[E9.9] A secret title", "body": "Part of #1. Prose by somebody.", "user": person,
            "base": {"ref": "main"}, "head": {"sha": head, "ref": "somebody/branch"}, "state": "closed",
            "created_at": "2026-12-01T10:00:00Z", "merged_at": "2026-12-01T11:00:00Z", "merge_commit_sha": "3" * 40,
            "labels": [{"name": "reviewer-approved"}],
        }],
        "issues": [
            {"number": 1, "title": "[E9.9] A secret title", "state": "closed", "user": person, "body": "prose",
             "created_at": "2026-12-01T09:00:00Z", "closed_at": "2026-12-01T11:00:05Z",
             "milestone": {"title": "M9"}, "labels": [{"name": "type:story"}]},
            {"number": 2, "title": "the PR again", "pull_request": {}, "state": "closed", "labels": [],
             "created_at": "2026-12-01T10:00:00Z", "closed_at": None, "milestone": None},
        ],
        "comments": [
            {"id": 11, "created_at": "2026-12-01T10:30:00Z", "user": person, "issue_url": "https://api.example.test/issues/2",
             "body": f"Reviewer verdict: APPROVED. Head SHA {reviewed}. 12 passed, 1 skipped. Prose by somebody."},
            {"id": 12, "created_at": "2026-12-01T10:40:00Z", "user": person, "issue_url": "https://api.example.test/issues/2",
             "body": "Thanks, somebody."},
        ],
        "events": [
            {"event": "labeled", "created_at": "2026-12-01T10:31:00Z", "actor": person, "issue": {"number": 2},
             "label": {"name": "reviewer-approved"}},
            {"event": "closed", "created_at": "2026-12-01T11:00:05Z", "actor": person, "issue": {"number": 1}},
            {"event": "assigned", "created_at": "2026-12-01T09:00:00Z", "actor": person, "issue": {"number": 1}},
        ],
        "runs": [{"name": "ci", "head_sha": "3" * 40, "status": "completed", "conclusion": "success",
                  "created_at": "2026-12-01T11:00:10Z", "actor": person}],
        "compares": {f"{reviewed}...{head}": {"total_commits": 1, "files": [{"filename": "STATE.md", "patch": "prose"}]}},
    }  # fmt: skip


def test_build_snapshot_drops_people_and_prose_and_keeps_the_records() -> None:
    snapshot = records.build_snapshot(raw_records(), "2026-12-01T12:00:00Z")
    text = records.render(snapshot)
    for dropped in ("somebody", "secret", "Prose", "prose", "Thanks", "example.test", "assigned"):
        assert dropped not in text, dropped
    (pull,) = snapshot["pulls"]
    assert pull["tag"] == "E9.9" and pull["part_of"] == [1] and pull["state"] == "merged"
    assert pull["verdicts"] == [{"id": 11, "at": "2026-12-01T10:30:00Z", "verdict": "approved", "sha": "1" * 40,
                                 "tests_passed": 12, "tests_skipped": 1}]  # fmt: skip
    assert pull["after_last_verdict"] == {"commits": 1, "files": ["STATE.md"]}
    assert pull["events"] == [{"event": "labeled", "at": "2026-12-01T10:31:00Z", "label": "reviewer-approved"}]
    (issue,) = snapshot["issues"]
    assert issue["number"] == 1 and issue["milestone"] == "M9" and issue["events"] == [
        {"event": "closed", "at": "2026-12-01T11:00:05Z"}
    ]
    assert snapshot["ci_main"] == [{"workflow": "ci", "sha": "3" * 40, "status": "completed", "conclusion": "success",
                                    "created_at": "2026-12-01T11:00:10Z"}]  # fmt: skip


def test_build_snapshot_does_not_depend_on_the_order_the_api_returns() -> None:
    raw = raw_records()
    turned = {key: (list(reversed(value)) if isinstance(value, list) else value) for key, value in raw.items()}
    assert records.render(records.build_snapshot(raw, "t")) == records.render(records.build_snapshot(turned, "t"))


def test_the_script_never_writes_the_repository_owner_into_a_request_or_the_file() -> None:
    source = SCRIPT.read_text()
    assert 'REPO = "repos/{owner}/{repo}"' in source
    assert not re.search(r"repos/(?!\{owner\}/\{repo\})", source)
    assert "refusing to write" in source


if __name__ == "__main__":  # uv run python tests/test_harness_doc.py: the M4 row as the snapshot gives it
    print(m4_row())
