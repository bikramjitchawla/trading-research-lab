#!/usr/bin/env python3
"""Write web/keep.json, the results behind the home page sliders (R25).

    python3 scripts/make_keep.py

The page only looks these up. Every amount comes from the charges calculator, so no formula is repeated in JavaScript.
Run it again after changing the rate card; a test compares the file with the calculator.
"""

from decimal import Decimal
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ai_trading_report_card.plan import _result  # noqa: E402
from ai_trading_report_card.trades import BROKERS  # noqa: E402

PRICE = Decimal(250)
VALUES = (5000, 10000, 25000, 50000, 100000, 200000, 500000)
RISES = ("0.2", "0.4", "0.8", "1", "1.5", "2", "3", "5")  # percent


def cell(value, rise, kind, broker):
    result = _result(PRICE, PRICE * (1 + Decimal(rise) / 100), Decimal(value) / PRICE, 1, kind, broker)
    money = lambda amount: float(round(amount, 2))
    return {"gross": money(result["gross"]), "charges": money(result["charges"]), "net": money(result["net"]),
            "share": int((100 * result["charges"] / result["gross"]).to_integral_value("ROUND_HALF_UP")),
            "costs": {name: money(amount) for name, amount in result["costs"].items()}}


def table():
    return {"schema_version": 1, "values": list(VALUES), "rises": [float(rise) for rise in RISES],
            "results": {broker: {kind: [[cell(value, rise, kind, broker) for rise in RISES] for value in VALUES]
                                 for kind in ("intraday", "delivery")} for broker in BROKERS}}


def text():
    return json.dumps(table(), separators=(",", ":")) + "\n"


if __name__ == "__main__":
    (ROOT / "web" / "keep.json").write_text(text())
