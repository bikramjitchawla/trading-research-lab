#!/usr/bin/env python3
"""Compare the evaluator against independently checked outcomes for a local dataset.

A dataset directory holds decisions.jsonl, candles.csv, config.json and
expected.json. expected.json is written BEFORE running this script, by hand or
in a spreadsheet, and never copied from the evaluator's output:

    {"description": "...", "source": "where the candles came from",
     "outcomes": [{"decision_id": "...", "rule_id": "...",
                   "hand_calculation": "plain-language arithmetic",
                   "expected": {"status": "completed", "reason": "stop", "net_pnl": -2.5, ...}}]}

Every expected field is compared; numbers must match to within 1e-6. Every
(decision, rule) pair the evaluator produces must have an expected outcome.
Nothing is written. Exit 0 = all match, 1 = mismatch, 2 = invalid dataset.
"""

import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_trading_report_card.contracts import InputError, load_bundle  # noqa: E402
from ai_trading_report_card.engine import build_ledger  # noqa: E402

TOLERANCE = 1e-6
FILES = ("decisions.jsonl", "candles.csv", "config.json")


def load_expected(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise InputError(f"{path}: missing; write independently checked outcomes first")
    except json.JSONDecodeError as exc:
        raise InputError(f"{path}: invalid JSON: {exc}")
    outcomes = data.get("outcomes") if isinstance(data, dict) else None
    if not isinstance(outcomes, list) or not outcomes:
        raise InputError(f"{path}: needs a nonempty 'outcomes' list")
    table = {}
    for i, item in enumerate(outcomes):
        where = f"{path.name} outcomes[{i}]"
        if not isinstance(item, dict):
            raise InputError(f"{where}: must be an object")
        key = (item.get("decision_id"), item.get("rule_id"))
        if not all(isinstance(k, str) and k for k in key):
            raise InputError(f"{where}: decision_id and rule_id are required")
        if not str(item.get("hand_calculation", "")).strip():
            raise InputError(f"{where}: hand_calculation is required (explain the independent arithmetic)")
        if not isinstance(item.get("expected"), dict) or not item["expected"]:
            raise InputError(f"{where}: 'expected' must be a nonempty object of ledger fields")
        if key in table:
            raise InputError(f"{where}: duplicate outcome for {key}")
        table[key] = item
    return data, table


def same(actual, expected):
    if isinstance(expected, bool) or not isinstance(expected, (int, float)):
        return actual == expected
    if isinstance(actual, bool) or not isinstance(actual, (int, float)):
        return False
    return math.isclose(actual, expected, rel_tol=0, abs_tol=TOLERANCE)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("dataset", help="directory with decisions.jsonl, candles.csv, config.json, expected.json")
    args = parser.parse_args(argv)
    folder = Path(args.dataset)
    try:
        bundle = load_bundle(*(folder / name for name in FILES))
        meta, expected = load_expected(folder / "expected.json")
    except InputError as exc:
        print(f"invalid dataset: {exc}", file=sys.stderr)
        return 2

    ledger = {(r["decision_id"], r["rule_id"]): r for r in build_ledger(bundle)}
    problems = []
    for key in sorted(set(ledger) - set(expected)):
        problems.append(f"{key[0]} / {key[1]}: no independently checked outcome in expected.json")
    for key in sorted(set(expected) - set(ledger)):
        problems.append(f"{key[0]} / {key[1]}: expected outcome has no matching decision/rule")

    checked = 0
    for key in sorted(set(ledger) & set(expected)):
        row, item = ledger[key], expected[key]
        for field, want in item["expected"].items():
            if field not in row:
                problems.append(f"{key[0]} / {key[1]}: unknown ledger field '{field}'")
                continue
            checked += 1
            if not same(row[field], want):
                problems.append(f"{key[0]} / {key[1]}: {field} expected {want!r}, evaluator {row[field]!r}"
                                f"  [hand: {item['hand_calculation']}]")
        status = "MISMATCH" if any(p.startswith(f"{key[0]} / {key[1]}:") for p in problems) else "ok"
        print(f"{status:8} {key[0]} / {key[1]}: {row['status']} {row['reason']} net={row['net_pnl']}")

    print(f"\nDataset: {meta.get('description', folder)}")
    if meta.get("source"):
        print(f"Source: {meta['source']}")
    print(f"{len(expected)} outcomes, {checked} fields compared, {len(problems)} problem(s)")
    for p in problems:
        print("  - " + p)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
