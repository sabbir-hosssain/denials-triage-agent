"""`python -m triage.baseline`: the baseline's answers on the DEV split beside the labels, for developing it.

Dev only, on purpose: the baseline is never tuned on the test split, so this command cannot show test-split
answers. The scorer (scoring/run.py, E5.2) is the one place the test split is scored; its numbers are the
authoritative ones. Here a root cause is right when it equals the label's, and a route is right when it equals
the label's or is `escalate` on a scenario labelled ambiguous (SPEC §7).
"""

from __future__ import annotations

import json

from triage.baseline import corpus

SPLIT = "dev"


def dev_report() -> str:
    rows, right_cause, right_route = [], 0, 0
    results = corpus.run_split(SPLIT)
    for result in results:
        label = json.loads((corpus.X12_DIR / result.scenario_id / "meta.json").read_text())["label"]
        cause_ok = result.root_cause == label["root_cause"]
        route_ok = result.route == label["route"] or (label["is_ambiguous"] and result.route == "escalate")
        right_cause += cause_ok
        right_route += route_ok
        rows.append(
            f"{result.scenario_id}  {'ok ' if cause_ok else 'NO '} {result.root_cause} (label {label['root_cause']})"
            f"  {'ok ' if route_ok else 'NO '} {result.route} (label {label['route']})"
            f"{'  ambiguous' if label['is_ambiguous'] else ''}  [{result.reason}]"
        )
    total = len(results)
    rows.append(f"{SPLIT} split, {total} scenarios: root cause {right_cause}/{total}, route {right_route}/{total}")
    return "\n".join(rows)


if __name__ == "__main__":
    print(dev_report())
