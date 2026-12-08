"""Architecture tests for the tools (docs/TOOLS.md conventions 3, 4 and 7; CLAUDE.md invariants 2 and 4).

Two kinds of check. Static: what the modules under src/triage/tools/ import and call. Dynamic: every registered tool
is run over the whole corpus with writing and the network disabled, while every file it opens is recorded.
"""

from __future__ import annotations

import ast
import builtins
import io
import json
import os
import shutil
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_tools import all_calls

from triage import codes
from triage.sim import rules
from triage.tools import TOOL_NAMES, corpus, run_tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS_DIR = ROOT / "src" / "triage" / "tools"
SOURCES = sorted(TOOLS_DIR.rglob("*.py"))

# Everything a tools module may import. A new import means editing this list in review, on purpose.
ALLOWED_IMPORTS = {
    "__future__", "collections.abc", "copy", "datetime", "decimal", "functools", "json", "pathlib", "re", "typing",
    "yaml", "pydantic",
    "triage.schema", "triage.codes", "triage.sim.rules", "triage.x12.parse_835", "triage.tools",
}  # fmt: skip
FORBIDDEN_ROOTS = {
    "socket", "ssl", "http", "urllib", "urllib3", "requests", "httpx", "httpx2", "aiohttp", "ftplib", "smtplib",
    "anthropic", "subprocess", "os", "shutil", "tempfile", "sqlite3", "pickle", "shelve", "logging", "importlib",
}  # fmt: skip
FORBIDDEN_CALLS = {
    "open", "write", "write_text", "write_bytes", "writelines", "unlink", "mkdir", "makedirs", "rmdir", "rmtree",
    "rename", "touch", "chmod", "remove", "truncate", "symlink_to", "hardlink_to", "system", "popen", "urlopen",
    "connect", "exec", "eval", "__import__", "dump", "safe_dump",
}  # fmt: skip
READABLE = (("data", "x12"), ("data", "universe"), ("data", "codes"), ("config", "payer_rules.schema.json"))


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name}: relative import; write the full module name"
            found |= {node.module} | {f"{node.module}.{alias.name}" for alias in node.names}
    return found


def _is_allowed(module: str) -> bool:
    return any(module == ok or module.startswith(ok + ".") for ok in ALLOWED_IMPORTS)


# ---------------------------------------------------------------- static


def test_there_are_tool_modules_to_check() -> None:
    assert (TOOLS_DIR / "__init__.py") in SOURCES and len(SOURCES) >= 2


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_a_tools_module_imports_only_from_the_allowed_list(path: Path) -> None:
    for module in _imports(path):
        assert module.split(".")[0] not in FORBIDDEN_ROOTS, f"{path.name} imports {module}"
        assert _is_allowed(module), f"{path.name} imports {module}, which is not on the allowed list"


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_a_tools_module_never_imports_the_review_queue_the_audit_log_the_agent_or_the_generator(path: Path) -> None:
    for module in _imports(path):
        assert not module.startswith(("triage.review", "triage.agent", "triage.audit", "triage.cli", "data", "scoring"))
        assert "audit" not in module and "render" not in module, f"{path.name} imports {module}"


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_a_tools_module_calls_nothing_that_writes_connects_or_runs_code(path: Path) -> None:
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            assert name not in FORBIDDEN_CALLS, f"{path.name}:{node.lineno} calls {name}()"


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_a_tools_module_names_no_file_it_must_not_read(path: Path) -> None:
    """Convention 3 and 7: never prompts/, the scenario specs, the label (meta.json carries it) or the review code."""
    strings = [n.value for n in ast.walk(ast.parse(path.read_text()))
               if isinstance(n, ast.Constant) and isinstance(n.value, str) and not _is_docstring_like(n.value)]  # fmt: skip
    for text in strings:
        for banned in ("meta.json", "scenarios", "prompts", "review", ".env", "labels", "mapping"):
            assert banned not in text, f"{path.name} names {text!r}"


def _is_docstring_like(text: str) -> bool:
    return "\n" in text or len(text) > 80  # docstrings and messages explain; short literals are paths and keys


def test_importing_the_tools_loads_no_client_writer_or_generator() -> None:
    """Invariant 2 seen from the tools: nothing they import can call a model, review, audit or render."""
    script = "import sys, json; import triage.tools; print(json.dumps(sorted(sys.modules)))"
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True, cwd=ROOT)
    loaded = set(json.loads(done.stdout))
    banned = [m for m in loaded if m.split(".")[0] in {"anthropic", "httpx", "httpx2", "requests", "data", "scoring"}
              or m.startswith(("triage.review", "triage.agent", "triage.cli", "triage.x12.render_837p",
                               "triage.x12.render_277ca", "triage.sim.engine", "triage.sim.frontend"))]  # fmt: skip
    assert not banned, banned


def test_the_public_surface_is_the_dispatcher_and_the_definitions() -> None:
    from triage import tools

    assert set(tools.__all__) == {"TOOL_NAMES", "run_tool", "tool_definitions", "corpus"}
    actions = ("write", "submit", "appeal", "bill", "post", "send", "update", "delete", "create", "set_", "save")
    assert not [name for name in TOOL_NAMES if any(word in name for word in actions)]


# ---------------------------------------------------------------- dynamic: no writes, no network, only allowed reads


class Blocked(AssertionError):
    pass


def _clear_every_cache() -> None:
    corpus.clear_caches()
    codes.load.cache_clear()
    codes.codes.cache_clear()
    rules.schema.cache_clear()


@pytest.fixture
def sandbox(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Path]]:
    """Writing, deleting, spawning and connecting raise `Blocked`; every path opened for reading is recorded."""
    opened: list[Path] = []
    real_open = io.open

    def guarded_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if set(mode) & set("wax+"):
            raise Blocked(f"a tool opened {file!r} with mode {mode!r}")
        if not isinstance(file, int):
            opened.append(Path(os.fspath(file)).resolve())
        return real_open(file, mode, *args, **kwargs)

    def block(what: str) -> Any:
        def blocked(*args: Any, **kwargs: Any) -> Any:
            raise Blocked(f"a tool called {what}{args!r}")

        return blocked

    _clear_every_cache()
    monkeypatch.setattr(io, "open", guarded_open)
    monkeypatch.setattr(builtins, "open", guarded_open)
    for name in ("remove", "unlink", "rename", "replace", "mkdir", "makedirs", "rmdir", "truncate", "symlink", "link",
                 "chmod", "system", "popen", "write"):  # fmt: skip
        monkeypatch.setattr(os, name, block(f"os.{name}"))
    for name in ("rmtree", "copy", "copyfile", "move"):
        monkeypatch.setattr(shutil, name, block(f"shutil.{name}"))
    monkeypatch.setattr(subprocess, "Popen", block("subprocess.Popen"))
    for name in ("socket", "create_connection", "getaddrinfo", "gethostbyname"):
        monkeypatch.setattr(socket, name, block(f"socket.{name}"))
    yield opened
    monkeypatch.undo()
    _clear_every_cache()


def test_the_sandbox_itself_blocks_a_write_a_delete_and_a_connection(sandbox: list[Path]) -> None:
    """The guard must be able to fail, or the next test proves nothing."""
    target = ROOT / "data" / "x12" / "S-001" / "should-never-exist.txt"
    with pytest.raises(Blocked):
        target.write_text("x")
    with pytest.raises(Blocked):
        open(target, "a")  # noqa: SIM115
    with pytest.raises(Blocked):
        (ROOT / "data" / "x12" / "S-001" / "835.edi").unlink()
    with pytest.raises(Blocked):
        socket.create_connection(("192.0.2.1", 443))
    with pytest.raises(Blocked):
        socket.socket()
    assert not target.exists()


def test_every_tool_runs_with_writing_and_the_network_disabled(sandbox: list[Path]) -> None:
    calls = all_calls()
    assert {tool for tool, _ in calls} == set(TOOL_NAMES)
    for tool, tool_input in calls:
        record = run_tool(tool, tool_input, 1)  # a Blocked here is a tool that wrote or connected
        assert not record.is_error, (tool, tool_input, record.output)
    for tool, tool_input in (("get_remit_claim", {"scenario_id": "S-999"}), ("get_remit_claim", {"bad": 1}),
                             ("no_such_tool", {}), ("get_coverage", {"member_id": "nobody", "on_date": "2026-01-01"})):  # fmt: skip
        assert run_tool(tool, tool_input, 1).is_error


def test_the_tools_read_only_the_corpus_the_universe_the_codes_and_the_rule_schema(sandbox: list[Path]) -> None:
    for tool, tool_input in all_calls():
        run_tool(tool, tool_input, 1)
    inside = [p.relative_to(ROOT) for p in sandbox if p.is_relative_to(ROOT) and ".venv" not in p.parts]
    assert any(p.parts[:2] == ("data", "x12") for p in inside), "the guard recorded no corpus read"
    assert any(p.parts[:2] == ("data", "universe") for p in inside)
    for path in inside:
        assert any(path.parts[: len(ok)] == ok for ok in READABLE), f"a tool read {path}"
        assert path.name != "meta.json", "meta.json carries the label; tools never read it (convention 7)"
        assert path.name != "mapping.yaml", "lookup_code never reads the root-cause mapping"
    assert any(p.name == "claim.json" for p in inside), "get_claim did not read the claim sidecar (convention 7)"
    assert any(p.name == "prior_submissions.yaml" for p in inside), "find_prior_claims skipped the earlier submissions"
    assert not [p for p in inside if p.suffix == ".edi" and p.name != "835.edi"], "the 837P and 277CA stay render-only"


# ---------------------------------------------------------------- no names in outputs (invariant 4)


def _names() -> list[str]:
    """Every synthetic person's name in the universe, whole and in parts, plus the billing provider's name."""
    patients = yaml.safe_load((ROOT / "data" / "universe" / "patients.yaml").read_text())["patients"]
    providers = yaml.safe_load((ROOT / "data" / "universe" / "providers.yaml").read_text())
    people = [p["name"] for p in patients] + [p["name"] for p in providers["rendering_providers"]]
    parts = {part for name in people for part in name.replace("-", " ").split() if len(part) >= 4}
    return sorted({*people, *parts, providers["billing_provider"]["name"]})


def test_the_universe_has_names_to_look_for() -> None:
    assert len(_names()) > 60


def test_no_tool_output_contains_a_persons_name() -> None:
    names = [name.lower() for name in _names()]
    for tool, tool_input in all_calls():
        text = json.dumps(run_tool(tool, tool_input, 1).model_dump(mode="json")).lower()
        found = [name for name in names if name in text]
        assert not found, (tool, tool_input, found)


def test_the_835_files_do_carry_names_so_the_check_above_can_fail() -> None:
    """The names are in the files the tools read; they are absent from the outputs because code drops them."""
    names = [name.lower() for name in _names()]
    text = "".join(p.read_text().lower() for p in sorted((ROOT / "data" / "x12").glob("S-*/835.edi")))
    assert sum(name in text for name in names) > 20


def test_the_claim_files_do_carry_names_and_get_claim_is_checked_against_them() -> None:
    """`claim.json` holds the canonical claim with party names (#87); `get_claim` is among the calls checked above."""
    names = [name.lower() for name in _names()]
    text = "".join(p.read_text().lower() for p in sorted((ROOT / "data" / "x12").glob("S-*/claim.json")))
    assert sum(name in text for name in names) > 20
    assert sum(tool == "get_claim" for tool, _ in all_calls()) == 40
    assert any(tool == "find_prior_claims" for tool, _ in all_calls())


def test_no_error_message_echoes_a_name_from_the_file() -> None:
    names = [name.lower() for name in _names()]
    for tool_input in ({"scenario_id": "S-999"}, {"scenario_id": "nope"}, {}):
        for tool in ("get_remit_claim", "get_acknowledgment", "compute_dollars_at_stake"):
            text = json.dumps(run_tool(tool, tool_input, 1).output).lower()
            assert not [name for name in names if name in text]
