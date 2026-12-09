"""Snapshot the GitHub records that docs/HARNESS.md cites (story #41).

Run by hand, never by CI (CI makes no network call for this):

    uv run python scripts/harness_records.py

It reads the current repository through `gh api` (read-only GET requests) and rewrites
results/harness-records.json. tests/test_harness_doc.py re-derives the page's numbers from that
file, so refresh it whenever the page gains a row.

What is stored: issue and PR numbers, story IDs (the `[E1.2]` prefix of a title), branch names,
commit SHAs, timestamps, label names, close/reopen/label events, verdict-comment IDs with the
verdict, the head SHA and the test count each one quotes, and `ci` conclusions for pushes to main.
What is never stored: logins, names, emails, titles, bodies or any comment prose. The repository
is addressed as `repos/{owner}/{repo}`, which `gh` fills in at run time; the owner's login is
looked up only to prove it is absent from the output.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "results" / "harness-records.json"
SCHEMA = 1
REPO = "repos/{owner}/{repo}"  # gh replaces both placeholders from the checkout's remote

KEPT_EVENTS = ("closed", "reopened", "labeled", "unlabeled")
VERDICT_WINDOW = 400  # a verdict is stated near the top of its comment
VERDICT_RE = re.compile(r"changes[ -]requested|approved", re.IGNORECASE)
SHA_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])")
TESTS_RE = re.compile(r"(\d+) passed(?:, (\d+) skipped)?")
TAG_RE = re.compile(r"^\[([A-Za-z0-9. ]+)\]")
PART_OF_RE = re.compile(r"Part of #(\d+)")


# ------------------------------------------------------------------ pure parsing (unit-tested)


def parse_verdict(body: str) -> dict[str, Any] | None:
    """A reviewer verdict comment names a verdict near its top and quotes the full head SHA.

    Returns the verdict, that SHA and the first test count the comment quotes; None for any
    other comment. Nothing else of the comment is kept.
    """
    found = VERDICT_RE.search(body[:VERDICT_WINDOW])
    sha = SHA_RE.search(body)
    if found is None or sha is None:
        return None
    verdict = "approved" if found.group(0).lower() == "approved" else "changes-requested"
    tests = TESTS_RE.search(body)
    return {
        "verdict": verdict,
        "sha": sha.group(0),
        "tests_passed": int(tests.group(1)) if tests else None,
        "tests_skipped": int(tests.group(2)) if tests and tests.group(2) else None,
    }


def story_tag(title: str) -> str | None:
    """`[E1.2] Render 837P` -> `E1.2`; the rest of the title is not kept."""
    found = TAG_RE.match(title)
    return found.group(1) if found else None


def part_of(body: str | None) -> list[int]:
    return sorted({int(number) for number in PART_OF_RE.findall(body or "")})


def issue_number(url: str) -> int:
    return int(url.rstrip("/").rsplit("/", 1)[1])


def unreviewed_tail(pull: dict[str, Any]) -> str | None:
    """`<sha the last verdict quotes>...<merged head>` when a merged PR's head moved after its
    last verdict; None when the reviewed SHA is the head that merged (or nothing was reviewed)."""
    if not pull["merged_at"] or not pull["verdicts"]:
        return None
    reviewed = pull["verdicts"][-1]["sha"]
    return None if reviewed == pull["head_sha"] else f"{reviewed}...{pull['head_sha']}"


def build_snapshot(raw: dict[str, Any], taken_at: str) -> dict[str, Any]:
    """Reduce raw API objects to the fields the page cites. No network; unit-tested.

    `raw["compares"]` (optional) maps an `unreviewed_tail` pair to the API's compare object; from
    it only the commit count and the changed file paths are kept.
    """
    events: dict[int, list[dict[str, Any]]] = {}
    for event in raw["events"]:
        if event["event"] not in KEPT_EVENTS or not event.get("issue"):
            continue
        entry = {"event": event["event"], "at": event["created_at"]}
        if event.get("label"):
            entry["label"] = event["label"]["name"]
        events.setdefault(event["issue"]["number"], []).append(entry)
    for entries in events.values():
        entries.sort(key=lambda e: (e["at"], e["event"], e.get("label", "")))

    verdicts: dict[int, list[dict[str, Any]]] = {}
    for comment in raw["comments"]:
        parsed = parse_verdict(comment["body"] or "")
        if parsed is not None:
            record = {"id": comment["id"], "at": comment["created_at"], **parsed}
            verdicts.setdefault(issue_number(comment["issue_url"]), []).append(record)
    for records in verdicts.values():
        records.sort(key=lambda v: (v["at"], v["id"]))

    pulls = [
        {
            "number": pull["number"],
            "tag": story_tag(pull["title"]),
            "part_of": part_of(pull.get("body")),
            "base": pull["base"]["ref"],
            "state": "merged" if pull.get("merged_at") else pull["state"],
            "created_at": pull["created_at"],
            "merged_at": pull.get("merged_at"),
            "head_sha": pull["head"]["sha"],
            "merge_commit_sha": pull.get("merge_commit_sha") if pull.get("merged_at") else None,
            "labels": sorted(label["name"] for label in pull["labels"]),
            "events": events.get(pull["number"], []),
            "verdicts": verdicts.get(pull["number"], []),
        }
        for pull in sorted(raw["pulls"], key=lambda p: p["number"])
    ]
    compares = raw.get("compares", {})
    for pull in pulls:
        pair = unreviewed_tail(pull)
        if pair is not None and pair in compares:
            pull["after_last_verdict"] = {
                "commits": compares[pair]["total_commits"],
                "files": sorted(item["filename"] for item in compares[pair]["files"]),
            }
    issues = [
        {
            "number": issue["number"],
            "tag": story_tag(issue["title"]),
            "state": issue["state"],
            "created_at": issue["created_at"],
            "closed_at": issue.get("closed_at"),
            "milestone": issue["milestone"]["title"] if issue.get("milestone") else None,
            "labels": sorted(label["name"] for label in issue["labels"]),
            "events": events.get(issue["number"], []),
        }
        for issue in sorted(raw["issues"], key=lambda i: i["number"])
        if "pull_request" not in issue
    ]
    ci_main = sorted(
        (
            {
                "workflow": run["name"],
                "sha": run["head_sha"],
                "status": run["status"],
                "conclusion": run["conclusion"],
                "created_at": run["created_at"],
            }
            for run in raw["runs"]
        ),
        key=lambda r: (r["created_at"], r["workflow"]),
    )
    return {"schema": SCHEMA, "taken_at": taken_at, "pulls": pulls, "issues": issues, "ci_main": ci_main}


def render(snapshot: dict[str, Any]) -> str:
    return json.dumps(snapshot, indent=1, sort_keys=True) + "\n"


# ------------------------------------------------------------------ network (run by hand only)


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, cwd=ROOT).stdout


def gh_pages(path: str) -> list[Any]:
    """Every page of a GET, as a list of decoded documents (one per page)."""
    text = gh("api", "--paginate", path)
    decoder = json.JSONDecoder()
    documents: list[Any] = []
    position = 0
    while position < len(text):
        while position < len(text) and text[position].isspace():
            position += 1
        if position == len(text):
            break
        document, position = decoder.raw_decode(text, position)
        documents.append(document)
    return documents


def gh_list(path: str) -> list[dict[str, Any]]:
    return [item for page in gh_pages(path) for item in page]


def fetch() -> dict[str, Any]:
    runs = [run for page in gh_pages(f"{REPO}/actions/runs?branch=main&event=push&per_page=100")
            for run in page["workflow_runs"]]  # fmt: skip
    raw: dict[str, Any] = {
        "pulls": gh_list(f"{REPO}/pulls?state=all&per_page=100"),
        "issues": gh_list(f"{REPO}/issues?state=all&per_page=100"),
        "comments": gh_list(f"{REPO}/issues/comments?per_page=100"),
        "events": gh_list(f"{REPO}/issues/events?per_page=100"),
        "runs": runs,
    }
    pairs = [unreviewed_tail(pull) for pull in build_snapshot(raw, "")["pulls"]]
    raw["compares"] = {pair: json.loads(gh("api", f"{REPO}/compare/{pair}")) for pair in pairs if pair}
    return raw


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    taken_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = render(build_snapshot(fetch(), taken_at))
    owner = gh("repo", "view", "--json", "owner", "--jq", ".owner.login").strip()
    if owner and owner.lower() in text.lower():
        print("refusing to write: the repository owner's login appears in the snapshot", file=sys.stderr)
        return 1
    args.out.write_text(text)
    snapshot = json.loads(text)
    verdict_count = sum(len(pull["verdicts"]) for pull in snapshot["pulls"])
    print(f"wrote {args.out.relative_to(ROOT)}: {len(snapshot['pulls'])} PRs, {len(snapshot['issues'])} issues, "
          f"{verdict_count} verdict comments, {len(snapshot['ci_main'])} runs on main")  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
