"""Load fictional payer rules from YAML (docs/SPEC.md §5).

A file is accepted only if it (1) parses, (2) validates against the frozen config/payer_rules.schema.json and
(3) passes the checks the schema cannot express: every code it emits or names exists in data/codes/, rule IDs
are unique, front-end rules emit a rejection category and the member-ID pattern compiles. Every problem in a
file is reported in one RulesError; each line names the file and the rule ID. (A rule the schema refuses is
not checked further, so a duplicate ID hidden behind a schema error shows up on the next run.)

Nothing here applies a rule or touches money: amounts stay the schema's two-decimal strings for the engine.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from triage import codes

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "config" / "payer_rules.schema.json"


class RulesError(ValueError):
    """One or more problems in payer rule files; str() has one line per problem."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("\n".join(problems))


@dataclass(frozen=True)
class Rule:
    id: str
    type: str
    note: str | None
    params: Mapping[str, Any]  # every other key of the rule, as validated by the schema; read-only


@dataclass(frozen=True)
class PayerRules:
    payer_id: str
    name: str
    plan_type: str
    rules: tuple[Rule, ...]  # file order: the simulator applies adjudication rules in this order
    source: Path


@cache
def schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text())


@cache
def _validator() -> Draft202012Validator:
    return Draft202012Validator(schema())


def load_payer(path: Path) -> PayerRules:
    """Load and validate one payer file; raise RulesError listing every problem found."""
    data, problems = _read(path)
    if problems:
        raise RulesError(problems)
    return _build(path, data)


def load_payers(directory: Path) -> dict[str, PayerRules]:
    """Load every *.yaml payer file in a directory, keyed by payer_id (sorted). Problems from all files are
    reported together."""
    paths = sorted(directory.glob("*.yaml"))
    if not paths:
        raise RulesError([f"{directory}: no payer rule files (*.yaml) found"])
    payers: list[PayerRules] = []
    problems: list[str] = []
    for path in paths:
        data, file_problems = _read(path)
        problems += file_problems
        if not file_problems:
            payers.append(_build(path, data))
    for payer_id, count in sorted(Counter(p.payer_id for p in payers).items()):
        if count > 1:
            files = ", ".join(str(p.source) for p in payers if p.payer_id == payer_id)
            problems.append(f"payer {payer_id} is defined in more than one file: {files}")
    if problems:
        raise RulesError(problems)
    return {p.payer_id: p for p in sorted(payers, key=lambda p: p.payer_id)}


def emitted(rule: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """Every (code set, code) a rule emits or names, for checking against data/codes/ via codes.missing()."""
    for key, value in rule.items():
        if key.startswith("emit"):
            yield from _emit_codes(value)
    for code in rule.get("codes", ()):
        yield "procedure", code
    for pair in rule.get("pairs", ()):
        yield "procedure", pair["primary"]
        yield "procedure", pair["included"]
    for code in rule.get("allowed", {}):
        yield "procedure", code


def _emit_codes(emit: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    if "status_category" in emit:  # a 277CA rejection
        yield "claim_status_category", emit["status_category"]
        yield "claim_status", emit["status_code"]
        return
    yield "group", emit["group"]  # an 835 adjustment
    yield "carc", emit["carc"]
    for rarc in emit.get("rarcs", ()):
        yield "rarc", rarc


def _read(path: Path) -> tuple[Any, list[str]]:
    """Parse and check one file. Semantic checks run only on schema-valid rules, so they can trust their shape."""
    try:
        data = yaml.safe_load(path.read_text())
    except OSError as exc:
        return None, [f"{path}: cannot read file: {exc.strerror or exc}"]
    except yaml.YAMLError as exc:
        return None, [f"{path}: not valid YAML: {' '.join(str(exc).split())}"]
    problems, bad_rules = _schema_problems(path, data)
    if isinstance(data, dict) and isinstance(data.get("rules"), list):
        problems += _semantic_problems(path, data, bad_rules)
    return data, problems


def _where(path: Path, data: Any, index: int | None) -> str:
    """The prefix of a problem line: the file, plus the rule ID (or its position when it has no usable ID)."""
    if index is None:
        return f"{path}"
    rule = data["rules"][index]
    rule_id = rule.get("id") if isinstance(rule, dict) else None
    if isinstance(rule_id, str):
        return f"{path}: rule {rule_id}"
    return f"{path}: rule #{index + 1} (no usable id)"


def _schema_problems(path: Path, data: Any) -> tuple[list[str], set[int]]:
    """Problem lines from the JSON schema, and the positions of the rules they are in."""
    problems: list[str] = []
    bad_rules: set[int] = set()
    for error in sorted(_validator().iter_errors(data), key=lambda e: list(map(str, e.absolute_path))):
        location = list(error.absolute_path)
        in_rule = len(location) >= 2 and location[0] == "rules"
        index = location[1] if in_rule else None
        if in_rule:
            bad_rules.add(index)
        for field, message in _details(error, data["rules"][index] if in_rule else None):
            inner = ".".join(str(part) for part in [*location[2 if in_rule else 0:], *field])
            problems.append(f"{_where(path, data, index)}: {inner + ': ' if inner else ''}{message}")
    return list(dict.fromkeys(problems)), bad_rules  # the rule-level schema and its oneOf branch can say the same


def _details(error: ValidationError, rule: Any) -> list[tuple[list, str]]:
    """(path inside the failing value, message) pairs. The schema's per-type oneOf fails with "not valid under
    any of the given schemas"; report instead what the branch for this rule's own type objects to."""
    if error.validator != "oneOf" or not isinstance(rule, dict):
        return [([], error.message)]
    branch = next(
        (i for i, sub in enumerate(error.validator_value) if sub["properties"]["type"].get("const") == rule.get("type")),
        None,
    )
    found = [e for e in error.context or () if e.relative_schema_path[0] == branch]
    if not found:  # unknown or missing type: the `type` enum / required error already says so
        return []
    details = [(list(e.relative_path), e.message) for e in _leaves(found)]
    return sorted(details, key=lambda detail: ([str(part) for part in detail[0]], detail[1]))


def _leaves(errors: list[ValidationError]) -> Iterator[ValidationError]:
    for error in errors:
        if error.context:
            yield from _leaves(list(error.context))
        else:
            yield error


def _semantic_problems(path: Path, data: dict, bad_rules: set[int]) -> list[str]:
    """The checks the schema cannot express, on every rule the schema accepted."""
    problems = []
    good = [(index, rule) for index, rule in enumerate(data["rules"]) if index not in bad_rules]
    ids = Counter(rule["id"] for _, rule in good)
    for index, rule in good:
        where = _where(path, data, index)
        if ids[rule["id"]] > 1:
            problems.append(f"{where}: rule id is used {ids[rule['id']]} times in this file (rule #{index + 1})")
        for code_set, code in emitted(rule):
            if codes.missing(code_set, [code]):
                problems.append(f"{where}: {code_set} code {code!r} is not in data/codes/")
        problems += [f"{where}: {message}" for message in _frontend_problems(rule)]
    return problems


def _frontend_problems(rule: dict) -> Iterator[str]:
    category = rule.get("emit", {}).get("status_category")
    if category in codes.codes("claim_status_category") and category not in codes.rejection_categories():
        yield f"status_category {category!r} is not a rejection category; a front-end rule must reject"
    if rule["type"] == "frontend_member_id_format":
        try:
            re.compile(rule["pattern"])
        except re.error as exc:
            yield f"pattern {rule['pattern']!r} is not a valid Python regular expression: {exc}"


def _build(path: Path, data: dict) -> PayerRules:
    rules = tuple(
        Rule(
            id=rule["id"],
            type=rule["type"],
            note=rule.get("note"),
            params=MappingProxyType({k: v for k, v in rule.items() if k not in ("id", "type", "note")}),
        )
        for rule in data["rules"]
    )
    return PayerRules(data["payer_id"], data["name"], data["plan_type"], rules, path)
