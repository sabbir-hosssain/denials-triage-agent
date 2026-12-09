#!/usr/bin/env python3
"""Leak scan before the repo goes public: denylisted terms, key-shaped strings and personal paths.

Three subcommands, each one command (no shell loops):
  fetch-github OUT   dump this repo's GitHub records and workflow run logs into OUT (read-only GETs via `gh api`)
  scan-git MIRROR    scan every object in a `git clone --mirror` (blobs, trees = paths, commits = messages and
                     author/committer identities, tags) and every ref name (branches, tags, refs/pull/*)
  scan-dir DIR       scan every file under DIR (the output of fetch-github), line by line

The denylist is the one scripts/redaction_check.py uses (env REDACTION_DENYLIST, comma-separated, or the gitignored
<repo-root>/.redaction-denylist), with the same whole-word, case-insensitive matching. Output names a term by its
index only (`term #3`), never the term; a printed line has every term, key and personal path masked.
`--control TERM` adds a known-present term (not a secret) to prove the scan reads content; it is printed by name.
Exit status: 0 clean, 1 hits, 2 no denylist.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
REPO = "repos/{owner}/{repo}"  # gh fills both placeholders from the checkout's remote
KEY = re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}")
KEY_ASSIGNMENT = re.compile(r"ANTHROPIC_API_KEY\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{16,}")
PERSONAL_PATH = re.compile(r"/(?:Users|home)/([A-Za-z0-9._\-]+)")
ALLOWED_HOMES = {"runner"}  # the GitHub-hosted runner's home directory
TIMESTAMP = re.compile(r"^﻿?\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ")


def load_terms(env: dict[str, str] | None = None, local: Path | None = None) -> list[str]:
    env = os.environ if env is None else env
    local = ROOT / ".redaction-denylist" if local is None else local
    terms = [t.strip() for t in env.get("REDACTION_DENYLIST", "").split(",") if t.strip()]
    if local.exists():
        terms += [line.strip() for line in local.read_text().splitlines() if line.strip()]
    return terms


@dataclass
class Scanner:
    terms: list[str]
    control: str | None = None
    patterns: list[re.Pattern[str]] = field(init=False)

    def __post_init__(self) -> None:
        self.patterns = [re.compile(r"\b" + re.escape(t) + r"\b", re.IGNORECASE) for t in self.terms]

    def kinds(self, text: str) -> list[str]:
        """One entry per match: 'term #i', 'key', 'personal-path' or 'control'."""
        found = [f"term #{i}" for i, p in enumerate(self.patterns) for _ in p.finditer(text)]
        found += ["key" for _ in KEY.finditer(text)]
        found += ["key" for m in KEY_ASSIGNMENT.finditer(text) if not KEY.search(m.group(0))]
        found += ["personal-path" for m in PERSONAL_PATH.finditer(text) if m.group(1) not in ALLOWED_HOMES]
        if self.control:
            found += ["control" for _ in re.finditer(r"\b" + re.escape(self.control) + r"\b", text, re.IGNORECASE)]
        return found

    def mask(self, text: str) -> str:
        for i, p in enumerate(self.patterns):
            text = p.sub(f"[term #{i}]", text)
        text = KEY.sub("[key]", text)
        text = KEY_ASSIGNMENT.sub("[key]", text)
        return PERSONAL_PATH.sub(lambda m: m.group(0) if m.group(1) in ALLOWED_HOMES else "[personal-path]", text)


def git(mirror: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(mirror), *args], check=True, capture_output=True).stdout


def read_objects(mirror: Path) -> list[tuple[str, str, bytes]]:
    """Every object in the repository's object store: (sha, type, raw content)."""
    out = git(mirror, "cat-file", "--batch-all-objects", "--batch", "--unordered")
    objects, pos = [], 0
    while pos < len(out):
        end = out.index(b"\n", pos)
        sha, kind, size = out[pos:end].decode().split()
        start = end + 1
        objects.append((sha, kind, out[start : start + int(size)]))
        pos = start + int(size) + 1
    return objects


def tree_names(raw: bytes) -> list[str]:
    """Entry names of a raw tree object ('<mode> <name>\\0<20-byte sha>' repeated)."""
    names, pos = [], 0
    while pos < len(raw):
        space, nul = raw.index(b" ", pos), raw.index(b"\0", pos)
        names.append(raw[space + 1 : nul].decode("utf-8", "replace"))
        pos = nul + 21
    return names


def identities(objects: list[tuple[str, str, bytes]]) -> list[str]:
    found = set()
    for _, kind, raw in objects:
        if kind in ("commit", "tag"):
            for line in raw.decode("utf-8", "replace").split("\n\n", 1)[0].splitlines():
                if line.startswith(("author ", "committer ", "tagger ")):
                    found.add(line.split(" ", 1)[1].rsplit(" ", 2)[0])
    return sorted(found)


def identity_class(identity: str) -> str:
    email = identity[identity.rfind("<") + 1 : identity.rfind(">")].lower()
    if email.endswith("@users.noreply.github.com") or email == "noreply@github.com":
        return "GitHub noreply"
    if email == "noreply@anthropic.com":
        return "noreply@anthropic.com"
    return "other"


def scan_git(mirror: Path, scanner: Scanner) -> tuple[dict[str, Any], list[str]]:
    objects = read_objects(mirror)
    refs = git(mirror, "for-each-ref", "--format=%(refname)").decode().split()
    paths = {p for line in git(mirror, "rev-list", "--all", "--objects").decode().splitlines()
             if " " in line for p in [line.split(" ", 1)[1]]}  # fmt: skip
    hits: list[str] = []
    for sha, kind, raw in objects:
        text = "\n".join(tree_names(raw)) if kind == "tree" else raw.decode("utf-8", "replace")
        for found in scanner.kinds(text):
            hits.append(f"{kind} {sha[:12]}: {found}")
    for ref in refs:
        hits += [f"ref {scanner.mask(ref)}: {found}" for found in scanner.kinds(ref)]
    for path in sorted(paths):
        hits += [f"path {scanner.mask(path)}: {found}" for found in scanner.kinds(path)]
    ids = identities(objects)
    commit_text = [raw.decode("utf-8", "replace") for _, kind, raw in objects if kind == "commit"]
    stats = {
        "objects": Counter(kind for _, kind, _ in objects),
        "commits": len(commit_text),
        "refs": len(refs),
        "pull_refs": sum(r.startswith("refs/pull/") for r in refs),
        "branches": sum(r.startswith("refs/heads/") for r in refs),
        "paths": len(paths),
        "identities": Counter(identity_class(i) for i in ids),
    }
    return stats, hits


def scan_dir(root: Path, scanner: Scanner) -> tuple[dict[str, Any], list[str]]:
    files = sorted(p for p in root.rglob("*") if p.is_file())
    hits: list[str] = []
    for path in files:
        # File names come from job, step and artifact member names; log files are named `<n>_<job>`, and `_` is a
        # word character, so it is read as a separator here or `\b` would never match after it.
        name = str(path.relative_to(root)).replace("_", " ")
        shown_name = scanner.mask(name)
        hits += [f"{shown_name}:0: {found}: [file name]" for found in scanner.kinds(name)]
        for number, line in enumerate(path.read_text("utf-8", "replace").splitlines(), 1):
            for found in scanner.kinds(line):
                shown = TIMESTAMP.sub("", scanner.mask(line)).strip()[:160]
                hits.append(f"{shown_name}:{number}: {found}: {shown}")
    return {"files": len(files)}, hits


def report(stats: dict[str, Any], hits: list[str]) -> int:
    for key, value in stats.items():
        print(f"{key}: {dict(value) if isinstance(value, Counter) else value}")
    parts = [hit.split(": ", 2) for hit in hits]
    print(f"hits by kind: {dict(sorted(Counter(p[1] for p in parts).items())) or 'none'}")
    real = [(hit, p) for hit, p in zip(hits, parts, strict=True) if p[1] != "control"]
    for hit, _ in real:
        print(hit)
    for line, count in Counter(p[2] for _, p in real if len(p) == 3).most_common():
        print(f"line shape x{count}: {line}")
    return 1 if real else 0


# --- fetch-github -------------------------------------------------------------------------------------------------


def gh(*args: str) -> bytes:
    return subprocess.run(["gh", *args], check=True, capture_output=True, cwd=ROOT).stdout


def gh_list(path: str) -> list[Any]:
    text, decoder, items, pos = gh("api", "--paginate", path).decode(), json.JSONDecoder(), [], 0
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
            continue
        page, pos = decoder.raw_decode(text, pos)
        items += page if isinstance(page, list) else next(v for v in page.values() if isinstance(v, list))
    return items


def write_json(out: Path, name: str, data: Any) -> None:
    (out / name).write_text(json.dumps(data, indent=1, ensure_ascii=False))


def unpack(data: bytes, target: Path) -> int:
    """Extract a zip (and any tar inside it) under target; returns the number of files written."""
    count = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            body = archive.read(member)
            dest = target / member.filename
            if member.filename.endswith(".tar"):
                with tarfile.open(fileobj=io.BytesIO(body)) as tar:
                    tar.extractall(target / (member.filename + ".d"), filter="data")
                    count += sum(1 for m in tar.getmembers() if m.isfile())
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(body)
            count += 1
    return count


def fetch_github(out: Path) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    repo = json.loads(gh("api", REPO))
    write_json(out, "repo.json", repo)
    lists = {
        "issues": f"{REPO}/issues?state=all&per_page=100",  # PRs included
        "pulls": f"{REPO}/pulls?state=all&per_page=100",
        "issue_comments": f"{REPO}/issues/comments?per_page=100",
        "review_comments": f"{REPO}/pulls/comments?per_page=100",
        "commit_comments": f"{REPO}/comments?per_page=100",
        "branches": f"{REPO}/branches?per_page=100",
        "tags": f"{REPO}/tags?per_page=100",
        "releases": f"{REPO}/releases?per_page=100",
        "labels": f"{REPO}/labels?per_page=100",
        "milestones": f"{REPO}/milestones?state=all&per_page=100",
        "secrets": f"{REPO}/actions/secrets?per_page=100",  # names only; GitHub never returns values
        "workflows": f"{REPO}/actions/workflows?per_page=100",
        "artifacts": f"{REPO}/actions/artifacts?per_page=100",
        "runs": f"{REPO}/actions/runs?per_page=100",
    }
    data = {name: gh_list(path) for name, path in lists.items()}
    data["reviews"] = [r for pull in data["pulls"] for r in gh_list(f"{REPO}/pulls/{pull['number']}/reviews")]
    for name, items in data.items():
        write_json(out, f"{name}.json", items)
    log_files = 0
    for run in data["runs"]:
        for attempt in range(1, run["run_attempt"] + 1):
            try:
                body = gh("api", f"{REPO}/actions/runs/{run['id']}/attempts/{attempt}/logs")
            except subprocess.CalledProcessError:
                continue  # logs expired or never produced
            log_files += unpack(body, out / "logs" / f"{run['id']}-{attempt}")
    artifact_files = 0
    for artifact in data["artifacts"]:
        if not artifact["expired"]:
            body = gh("api", f"{REPO}/actions/artifacts/{artifact['id']}/zip")
            artifact_files += unpack(body, out / "artifacts" / f"{artifact['id']}-{artifact['name']}")
    wiki_url = repo["html_url"] + ".wiki.git"
    wiki = subprocess.run(["git", "ls-remote", wiki_url], check=False, capture_output=True, cwd=ROOT)
    counts: dict[str, Any] = {name: len(items) for name, items in data.items()}
    counts["topics"] = len(repo.get("topics", []))
    counts["run_log_files"] = log_files
    counts["artifact_files"] = artifact_files
    counts["wiki_repo"] = "exists" if wiki.returncode == 0 else "none"
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch-github").add_argument("out", type=Path)
    for name, arg in (("scan-git", "mirror"), ("scan-dir", "dir")):
        command = sub.add_parser(name)
        command.add_argument(arg, type=Path)
        command.add_argument("--control", help="a known-present, non-secret term, reported by name")
    args = parser.parse_args(argv)
    if args.command == "fetch-github":
        for key, value in fetch_github(args.out).items():
            print(f"{key}: {value}")
        return 0
    terms = load_terms()
    if not terms:
        print("leak_scan: no denylist (REDACTION_DENYLIST or .redaction-denylist); refusing to report clean")
        return 2
    scanner = Scanner(terms, args.control)
    print(f"denylist: {len(terms)} terms")
    stats, hits = scan_git(args.mirror, scanner) if args.command == "scan-git" else scan_dir(args.dir, scanner)
    return report(stats, hits)


if __name__ == "__main__":
    sys.exit(main())
