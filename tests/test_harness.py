"""The harness guards themselves: protected-path hook and CI check, heredoc hook, session context, settings, agents,
oracle pin. Adapted from recall-investigation-agent tests/test_harness.py (harness v2)."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / ".claude/hooks/protect_paths.py"
CHECK = ROOT / "scripts/protected_paths_check.py"
PIN = ROOT / "scripts/oracle_pin_check.py"
PROTECTED = [line for line in (ROOT / ".claude/protected-paths.txt").read_text().splitlines()
             if line and not line.startswith("#")]


def _run_hook(project: Path, file_path: str) -> subprocess.CompletedProcess:
    payload = {"tool_name": "Edit", "tool_input": {"file_path": file_path}}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True,
                          check=False, env={**os.environ, "CLAUDE_PROJECT_DIR": str(project)})


def _example(pattern: str) -> str:
    return pattern.replace("*", "example.md")


@pytest.mark.parametrize("pattern", PROTECTED)
def test_hook_blocks_every_protected_path(pattern: str) -> None:
    result = _run_hook(ROOT, str(ROOT / _example(pattern)))
    assert result.returncode == 2, pattern
    assert "BLOCKED" in result.stderr and "blocked:architect" in result.stderr


@pytest.mark.parametrize("rel", ["src/triage/sim/engine.py", "src/triage/x12/render_835.py", "src/triage/codes.py",
                                 "src/triage/cli.py", "STATE.md", "decisions/7.md", "data/x12/S-001/meta.json",
                                 "data/labels_card.md", "docs/HARNESS.md", "docs/PLAN.md", "pyproject.toml",
                                 "tests/test_schema.py", "prompts/triage_v1.md"])
def test_hook_allows_ordinary_paths(rel: str) -> None:
    assert _run_hook(ROOT, str(ROOT / rel)).returncode == 0


@pytest.mark.parametrize("rel", ["data/scenarios/S-001.yaml", "data/scenarios/LOCKED", "data/universe/payers/a.yaml",
                                 "data/universe/prior_submissions.yaml", "data/generator/build.py"])
def test_the_corpus_is_locked_in_this_repo(rel: str) -> None:
    """Gate 2 (decisions/gate-2.md): data/scenarios/LOCKED exists, so the hook blocks the locked data here."""
    assert (ROOT / "data/scenarios/LOCKED").is_file()
    result = _run_hook(ROOT, str(ROOT / rel))
    assert result.returncode == 2, rel
    assert "BLOCKED" in result.stderr


def test_hook_ignores_paths_outside_the_project(tmp_path: Path) -> None:
    assert _run_hook(ROOT, str(tmp_path / "CLAUDE.md")).returncode == 0


def _project_copy(tmp_path: Path) -> Path:
    (tmp_path / ".claude").mkdir()
    shutil.copy(ROOT / ".claude/protected-paths.txt", tmp_path / ".claude/protected-paths.txt")
    return tmp_path


def test_locked_file_protects_scenarios_universe_and_generator(tmp_path: Path) -> None:
    project = _project_copy(tmp_path)
    targets = ["data/scenarios/S-001.yaml", "data/universe/payers/sh_plan_a.yaml", "data/generator/build.py"]
    assert all(_run_hook(project, str(project / t)).returncode == 0 for t in targets)
    (project / "data/scenarios").mkdir(parents=True)
    (project / "data/scenarios/LOCKED").write_text("")
    assert all(_run_hook(project, str(project / t)).returncode == 2 for t in targets)
    assert _run_hook(project, str(project / "data/x12/S-001/835.x12")).returncode == 0


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"})


def _ci_check(repo: Path, approved: bool = False) -> subprocess.CompletedProcess:
    env = {**os.environ, "BASE_REF": "base", "APPROVED": "true" if approved else "false"}
    return subprocess.run([sys.executable, str(CHECK)], cwd=repo, capture_output=True, text=True, env=env, check=False)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _project_copy(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/X12_SUBSET.md").write_text("subset\n")
    (tmp_path / "data/codes").mkdir(parents=True)
    (tmp_path / "data/codes/carc.yaml").write_text("codes: {}\n")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "branch", "base")
    return tmp_path


@pytest.mark.parametrize("rel", ["docs/X12_SUBSET.md", "data/codes/carc.yaml"])
def test_ci_check_fails_on_a_planted_protected_change(repo: Path, rel: str) -> None:
    (repo / rel).write_text("quietly changed\n")
    _git(repo, "commit", "-q", "-am", "plant")
    result = _ci_check(repo)
    assert result.returncode == 1 and rel in result.stdout
    assert _ci_check(repo, approved=True).returncode == 0


def test_ci_check_passes_an_ordinary_change(repo: Path) -> None:
    (repo / "STATE.md").write_text("state\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "ordinary")
    assert _ci_check(repo).returncode == 0


def test_protected_list_matches_harness_design() -> None:
    design = (ROOT / "docs/HARNESS_DESIGN.md").read_text()
    line = next(x for x in design.splitlines() if x.startswith("**Protected paths:**"))
    listed = [part.strip(" `") for part in line.split(":**", 1)[1].split(", plus")[0].split(",")]
    assert sorted(listed) == sorted(PROTECTED)


def test_session_context_reinjects_invariants_and_state() -> None:
    out = subprocess.run([sys.executable, str(ROOT / ".claude/hooks/session_context.py")], capture_output=True,
                         text=True, env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)}, check=True).stdout
    assert "## Invariants" in out and "## Commands" not in out
    assert "The agent never computes money" in out
    assert "# STATE" in out


def test_settings_hooks_point_at_existing_scripts() -> None:
    settings = json.loads((ROOT / ".claude/settings.json").read_text())
    commands = [h["command"] for groups in settings["hooks"].values() for g in groups for h in g["hooks"]]
    assert len(commands) == 3  # protect_paths, block_heredoc, session_context
    for cmd in commands:
        rel = cmd.split("$CLAUDE_PROJECT_DIR/", 1)[1].rstrip('"')
        assert (ROOT / rel).is_file()
    assert not any("live" in rule or "env-file" in rule for rule in settings["permissions"]["allow"])


@pytest.mark.parametrize("agent", ["orchestrator", "builder", "reviewer", "data-author"])
def test_agent_briefs_have_valid_frontmatter(agent: str) -> None:
    text = (ROOT / f".claude/agents/{agent}.md").read_text()
    front = yaml.safe_load(text.split("---")[1])
    assert front["name"] == agent and front["description"]
    assert front.get("model", "inherit") in {"sonnet", "opus", "haiku", "fable", "inherit"}


def test_no_agent_brief_or_template_uses_a_closing_keyword() -> None:
    """Demo 2 lesson 2: PRs say 'Part of #N'. A closing keyword auto-closed #23 in demo 2."""
    texts = [p.read_text() for p in (ROOT / ".claude/agents").glob("*.md")]
    texts.append((ROOT / ".github/pull_request_template.md").read_text())
    for text in texts:
        for word in ("Closes #", "Fixes #", "Resolves #"):
            assert word not in text
    assert (ROOT / ".github/pull_request_template.md").read_text().startswith("Part of #")


def test_claude_md_is_short_and_keeps_the_hook_headings() -> None:
    text = (ROOT / "CLAUDE.md").read_text()
    assert len(text.splitlines()) <= 60
    assert text.index("## Invariants") < text.index("## Commands")


HEREDOC_HOOK = ROOT / ".claude/hooks/block_heredoc.py"


def _run_bash_hook(command: str) -> subprocess.CompletedProcess:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}}
    return subprocess.run([sys.executable, str(HEREDOC_HOOK)], input=json.dumps(payload), capture_output=True,
                          text=True, check=False)


@pytest.mark.parametrize("command", ["cat > f.md <<EOF\nx\nEOF", "gh pr create --body \"$(cat <<'EOF'\nx\nEOF\n)\"",
                                     "python3 - <<-PY\nprint(1)\nPY", 'git commit -F - << "MSG"\nm\nMSG'])
def test_heredoc_hook_blocks_heredocs(command: str) -> None:
    result = _run_bash_hook(command)
    assert result.returncode == 2 and "BLOCKED" in result.stderr


@pytest.mark.parametrize("command", ["uv run pytest -q", "make score", "echo $((1<<4))", 'grep -c x <<< "$y"',
                                     "gh pr create --body-file body.md"])
def test_heredoc_hook_allows_plain_commands(command: str) -> None:
    assert _run_bash_hook(command).returncode == 0


def _pin_check(tmp_path: Path, pyproject: str) -> subprocess.CompletedProcess:
    (tmp_path / "pyproject.toml").write_text(pyproject)
    return subprocess.run([sys.executable, str(PIN)], cwd=tmp_path, capture_output=True, text=True, check=False)


def test_oracle_pin_passes_on_the_repo() -> None:
    result = subprocess.run([sys.executable, str(PIN)], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("pyproject", [
    '[project]\ndependencies=[]\n[dependency-groups]\ndev=["x12sdk==3.3.0"]\n',
    '[project]\ndependencies=[]\n[dependency-groups]\ndev=["x12sdk>=3.2.0"]\n',
    '[project]\ndependencies=["x12sdk==3.2.0"]\n[dependency-groups]\ndev=["x12sdk==3.2.0"]\n',
    '[project]\ndependencies=[]\n[dependency-groups]\ndev=[]\n',
])
def test_oracle_pin_fails_on_any_drift(tmp_path: Path, pyproject: str) -> None:
    assert _pin_check(tmp_path, pyproject).returncode == 1
