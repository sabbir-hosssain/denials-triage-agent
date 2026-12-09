"""scripts/leak_scan.py: finds planted terms, keys and personal paths everywhere it claims to look, and never prints a term."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "leak_scan.py"
_spec = importlib.util.spec_from_file_location("leak_scan", SCRIPT)
assert _spec and _spec.loader
leak_scan = importlib.util.module_from_spec(_spec)
sys.modules["leak_scan"] = leak_scan  # dataclasses look the module up while the class is built
_spec.loader.exec_module(leak_scan)

TERM = "Quillfeather"  # a made-up word standing in for a denylisted term
PULL_TERM = "Zephyrine"  # planted only in a commit reachable from refs/pull/*
KEY = "sk-ant-api03-" + "x" * 24
HOME = "/Users/" + "somebody" + "/code"


def run_git(repo: Path, *args: str) -> None:
    env = {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "1+a@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "noreply@anthropic.com",
           "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(repo)}  # fmt: skip
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


@pytest.fixture
def mirror(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    (repo / "clean.txt").write_text("nothing here\n")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "clean")
    run_git(repo, "switch", "-q", "-c", f"feature-{TERM.lower()}")
    (repo / "blob.txt").write_text(f"one {TERM}\nkey {KEY}\npath {HOME}\n")
    (repo / f"{TERM}.md").write_text("named file\n")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", f"message with {TERM}")
    run_git(repo, "switch", "-q", "--detach")
    run_git(repo, "commit", "-q", "--allow-empty", "-m", f"only on a PR ref: {PULL_TERM}")
    run_git(repo, "update-ref", "refs/pull/7/head", "HEAD")  # a PR head as GitHub stores it, on no branch
    run_git(repo, "switch", "-q", "main")
    (repo / "identity.txt").write_text("authored by a planted identity\n")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "clean", f"--author={TERM} <{TERM.lower()}@example.org>")
    out = tmp_path / "mirror.git"
    subprocess.run(["git", "clone", "-q", "--mirror", str(repo), str(out)], check=True, capture_output=True)
    return out


def test_scan_git_finds_a_term_in_a_blob_a_path_a_commit_message_and_a_ref(mirror: Path) -> None:
    stats, hits = leak_scan.scan_git(mirror, leak_scan.Scanner([TERM]))
    where = sorted({hit.split(" ", 1)[0] for hit in hits if hit.endswith("term #0")})
    assert where == ["blob", "commit", "path", "ref", "tree"]
    assert any(hit.startswith("blob") and hit.endswith(": key") for hit in hits)
    assert any(hit.startswith("blob") and hit.endswith(": personal-path") for hit in hits)
    assert stats["commits"] == 4 and stats["branches"] == 2 and stats["pull_refs"] == 1
    assert dict(stats["identities"]) == {"GitHub noreply": 1, "noreply@anthropic.com": 1, "other": 1}
    assert all(TERM.lower() not in hit.lower() for hit in hits)


def test_scan_git_reads_a_commit_identity_and_a_commit_reachable_only_from_a_pr_ref(mirror: Path) -> None:
    _, hits = leak_scan.scan_git(mirror, leak_scan.Scanner([TERM, PULL_TERM]))
    commit_hits = [hit for hit in hits if hit.startswith("commit")]
    # message (1) + planted author name and email (2) for TERM; the PR-ref-only commit for PULL_TERM
    assert sorted(hit.rsplit(": ", 1)[1] for hit in commit_hits) == ["term #0"] * 3 + ["term #1"]
    assert all(PULL_TERM.lower() not in hit.lower() for hit in hits)


def test_scan_git_is_clean_without_a_planted_term(mirror: Path) -> None:
    _, hits = leak_scan.scan_git(mirror, leak_scan.Scanner(["Absentword"]))
    assert not [hit for hit in hits if "term #" in hit]


def test_scan_dir_masks_every_finding_and_reports_the_line(tmp_path: Path) -> None:
    logs = tmp_path / "logs" / "run"
    logs.mkdir(parents=True)
    (logs / "1_Set up job.txt").write_text(
        f"2026-12-09T02:00:00.1234567Z Cloud: {TERM}\n"
        f"2026-12-09T02:00:01.0000000Z HOME=/home/runner\n"
        f"ANTHROPIC_API_KEY={'y' * 30}\n"
        f"cd {HOME}\n"
    )
    stats, hits = leak_scan.scan_dir(tmp_path, leak_scan.Scanner([TERM]))
    assert stats == {"files": 1}
    assert [hit.split(": ")[1] for hit in hits] == ["term #0", "key", "personal-path"]
    assert hits[0] == "logs/run/1 Set up job.txt:1: term #0: Cloud: [term #0]"
    printed = "\n".join(hits)
    assert TERM not in printed and "y" * 30 not in printed and "somebody" not in printed


def test_scan_dir_finds_and_masks_a_term_in_a_file_name(tmp_path: Path) -> None:
    job = tmp_path / "logs" / "run"
    job.mkdir(parents=True)
    (job / f"3_{TERM} step.txt").write_text("clean line\n")
    _, hits = leak_scan.scan_dir(tmp_path, leak_scan.Scanner([TERM]))
    assert hits == ["logs/run/3 [term #0] step.txt:0: term #0: [file name]"]
    (job / f"3_{TERM} step.txt").write_text(f"has {TERM}\n")
    _, hits = leak_scan.scan_dir(tmp_path, leak_scan.Scanner([TERM]))
    assert len(hits) == 2 and all(TERM not in hit for hit in hits)


def test_whole_word_matching_ignores_a_term_inside_a_longer_word() -> None:
    scanner = leak_scan.Scanner(["Ann"])
    assert scanner.kinds("annual report") == []
    assert scanner.kinds("from ANN, with") == ["term #0"]


def test_the_report_exits_1_on_a_hit_and_0_on_control_hits_only(capsys: pytest.CaptureFixture[str]) -> None:
    assert leak_scan.report({"files": 1}, ["a.txt:1: control: x"]) == 0
    assert leak_scan.report({"files": 1}, ["a.txt:1: term #0: Cloud: [term #0]"]) == 1
    assert "line shape x1: Cloud: [term #0]" in capsys.readouterr().out


def test_an_empty_denylist_refuses_to_report_clean(tmp_path: Path) -> None:
    assert leak_scan.load_terms({}, tmp_path / "missing") == []
    assert leak_scan.load_terms({"REDACTION_DENYLIST": " a, ,b"}, tmp_path / "missing") == ["a", "b"]
