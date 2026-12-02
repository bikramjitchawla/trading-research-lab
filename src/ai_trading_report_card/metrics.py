"""Cost-aware aggregation (R09); unknown outcomes are not zero-P&L trades.

Only ``completed`` rows contribute financial totals and denominators. Values are
taken from the exported ledger (already rounded to 8 places), so summary totals
match what a reader can add up from ledger.json.
"""

from collections import Counter
from datetime import datetime
from decimal import Decimal
import math
from statistics import median
from zoneinfo import ZoneInfo

from .numeric import dec, to_json

SIDES = {1: "BUY", -1: "SHORT", 0: "HOLD"}
TOP_STOCKS = 3
TOP_TRADE_FRACTION = Decimal("0.01")
DRAWDOWN_LABEL = "closed-trade cumulative P&L of independent opportunities"
DISCLOSURES = (
    "Results are independent counterfactual opportunities, not a capital-constrained portfolio.",
    "Win rate counts net P&L > 0 as success; zero and negative net P&L are failures.",
    "Not-entered and unreplayable decisions are excluded from completed-trade averages and shown separately.",
    "A positive total does not establish an edge; no significance testing is performed.",
)


def _completed(rows):
    return [r for r in rows if r["status"] == "completed"]


def _rule_metrics(rows):
    done = _completed(rows)
    nets = [dec(r["net_pnl"]) for r in done]
    wins = sum(1 for n in nets if n > 0)
    positive = sum((n for n in nets if n > 0), Decimal(0))
    negative = sum((n for n in nets if n < 0), Decimal(0))
    count = len(done)
    reasons = {status: dict(sorted(Counter(r["reason"] for r in rows if r["status"] == status).items()))
               for status in ("completed", "not_entered", "unreplayable")}
    return {
        "decisions": len(rows),
        "completed": count,
        "not_entered": sum(1 for r in rows if r["status"] == "not_entered"),
        "unreplayable": sum(1 for r in rows if r["status"] == "unreplayable"),
        "gross_pnl": to_json(sum((dec(r["gross_pnl"]) for r in done), Decimal(0))),
        "fees": to_json(sum((dec(r["fees"]) for r in done), Decimal(0))),
        "net_pnl": to_json(sum(nets, Decimal(0))),
        "mean_net": to_json(sum(nets, Decimal(0)) / count) if count else None,
        "median_net": to_json(median(nets)) if count else None,
        "win_rate": to_json(Decimal(wins) / count) if count else None,
        "wins": wins,
        "mean_net_r": to_json(sum((dec(r["net_r"]) for r in done), Decimal(0)) / count) if count else None,
        "profit_factor": to_json(positive / -negative) if negative < 0 else None,
        "reasons": reasons,
    }


def _concentration(rows):
    done = _completed(rows)
    contributions = {}
    for r in done:
        entry = contributions.setdefault(r["symbol"], {"symbol": r["symbol"], "trades": 0, "net_pnl": Decimal(0)})
        entry["trades"] += 1
        entry["net_pnl"] += dec(r["net_pnl"])
    ranked = sorted(contributions.values(), key=lambda e: (-e["net_pnl"], e["symbol"]))

    def removal(removed_ids):
        remaining = [r for r in done if r["decision_id"] not in removed_ids]
        return {
            "removed_count": len(done) - len(remaining),
            "remaining_count": len(remaining),
            "net_pnl": to_json(sum((dec(r["net_pnl"]) for r in remaining), Decimal(0))),
        }

    top_symbols = [e["symbol"] for e in ranked[:TOP_STOCKS]]
    stock_removal = removal({r["decision_id"] for r in done if r["symbol"] in top_symbols})

    limit = math.ceil(Decimal(len(done)) * TOP_TRADE_FRACTION)
    positives = sorted((r for r in done if dec(r["net_pnl"]) > 0),
                       key=lambda r: (-dec(r["net_pnl"]), r["decision_id"]))
    top_trades = [r["decision_id"] for r in positives[:limit]]
    trade_removal = removal(set(top_trades))

    return {
        "stock_contributions": [dict(e, net_pnl=to_json(e["net_pnl"])) for e in ranked],
        "without_top_trades": trade_removal,
        "without_top_stocks": stock_removal,
        "removed_top_trade_ids": top_trades,
        "removed_top_stocks": top_symbols,
    }


def _drawdown(rows):
    """Max drawdown of cumulative net P&L over closed trades ordered by exit time, starting at 0."""
    done = sorted(_completed(rows), key=lambda r: (datetime.fromisoformat(r["exit_time"]), r["decision_id"]))
    cumulative = peak = worst = Decimal(0)
    for r in done:
        cumulative += dec(r["net_pnl"])
        peak = max(peak, cumulative)
        worst = max(worst, peak - cumulative)
    return {"label": DRAWDOWN_LABEL, "start": 0, "trades": len(done),
            "ending_pnl": to_json(cumulative), "max_drawdown": to_json(worst)}


def summarize(ledger, config):
    """Return by_rule, groups, concentration and baseline; see R09."""
    tz = ZoneInfo(config["timezone"])
    rule_ids = [rule["rule_id"] for rule in config["exit_rules"]]
    rule_ids += sorted({r["rule_id"] for r in ledger} - set(rule_ids))
    by_rule_rows = {rid: [r for r in ledger if r["rule_id"] == rid] for rid in rule_ids}

    labelers = {
        "year": lambda r: str(datetime.fromisoformat(r["decision_time"]).astimezone(tz).year),
        "side": lambda r: SIDES[r["direction"]],
        "confidence": lambda r: r["confidence"] if r.get("confidence") is not None else "unknown",
    }
    groups = {}
    for name, label_of in labelers.items():
        labels = sorted({label_of(r) for r in ledger})
        groups[name] = {
            label: {rid: _rule_metrics([r for r in rows if label_of(r) == label])
                    for rid, rows in by_rule_rows.items()}
            for label in labels
        }

    return {
        "currency": config["currency"],
        "rule_ids": rule_ids,
        "by_rule": {rid: _rule_metrics(rows) for rid, rows in by_rule_rows.items()},
        "groups": groups,
        "concentration": {rid: _concentration(rows) for rid, rows in by_rule_rows.items()},
        "drawdown": {rid: _drawdown(rows) for rid, rows in by_rule_rows.items()},
        "baseline": {"name": "no_trade", "trades": 0, "net_pnl": 0, "win_rate": None},
        "disclosures": list(DISCLOSURES),
    }
