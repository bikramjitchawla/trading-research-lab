"""Pure replay boundaries (R03–R08). Do not fetch data or write files here.

Every decision is an independent counterfactual opportunity with a fixed
quantity. Arithmetic uses Decimal; values are rounded once, in ``numeric.to_json``,
when a ledger row is produced.
"""

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from . import __version__, development_stage
from .numeric import dec, to_json

DIRECTIONS = {"BUY": 1, "SHORT": -1, "HOLD": 0}
BPS = dec(10000)

ASSUMPTIONS = (
    "Each decision is an independent counterfactual opportunity with a fixed quantity. Summed P&L is not a "
    "capital-constrained portfolio return, and overlapping or duplicate ideas are not netted.",
    "Entry is at the OPEN of the first session-grid bar starting at or after decision_time on the decision's local "
    "date, with adverse entry slippage. A missing expected entry bar means no entry; a later bar is never used.",
    "Per bar, in order: an opening gap through the current stop exits at the open; otherwise an intrabar stop touch "
    "exits at the stop; otherwise a target touch exits at the target limit; otherwise the session's last bar exits "
    "at its close. When stop and target are both touched in one bar, the stop wins.",
    "Stop, gap and session-close exits pay adverse exit slippage; target-limit exits do not.",
    "Breakeven moves the stop to the slipped entry price from the bar AFTER a bar reaches the threshold; it cannot "
    "protect the bar in which it was earned, and a gap through it can still lose money.",
    "Fees per filled order = flat_per_order + notional * rate_bps / 10000, charged on entry and exit. These are "
    "user-supplied modelling parameters, not a broker tariff; other taxes and costs are excluded unless folded in.",
    "Gross P&L already includes modeled slippage; net P&L subtracts modeled fees. A trade succeeds only when net "
    "P&L is greater than zero.",
    "Exits are hypothetical simulation results, not broker-confirmed fills. Partial fills, circuit limits, "
    "order-book depth, protective market-order caps, financing and margin are not modeled.",
    "Gap and touch exit times identify the bar start (the intrabar time is unknown); session-close exits use the "
    "session close instant.",
    "A positive total does not establish an edge. No statistical significance testing is performed.",
)


def _instant(text):
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def _clock(text):
    return time(int(text[:2]), int(text[3:]))


def _index_candles(candles):
    """Map (symbol, UTC instant) to candle; input order is irrelevant."""
    return {(c["symbol"], _instant(c["time"])): c for c in candles}


def _base_row(decision, rule_id, tz):
    return {
        "decision_id": decision["decision_id"],
        "decision_time": _instant(decision["decision_time"]).astimezone(tz).isoformat(),
        "rule_id": rule_id,
        "symbol": decision["symbol"],
        "direction": DIRECTIONS[decision["action"]],
        "confidence": decision.get("confidence"),
        "status": None,
        "reason": None,
        "entry_time": None,
        "exit_time": None,
        "quantity": decision["quantity"],
        "entry_price": None,
        "exit_price": None,
        "gross_pnl": None,
        "fees": None,
        "net_pnl": None,
        "initial_risk": None,
        "net_r": None,
    }


def _not_entered(row, reason):
    row.update(status="not_entered", reason=reason, gross_pnl=0, fees=0, net_pnl=0)
    return row


def _fee(price, quantity, fees):
    return dec(fees["flat_per_order"]) + price * quantity * dec(fees["rate_bps"]) / BPS


def _replay(decision, candle_index, config, rule):
    """Replay one validated decision under one exit rule; returns a ledger row."""
    tz = ZoneInfo(config["timezone"])
    row = _base_row(decision, rule["rule_id"], tz)
    direction = row["direction"]
    if direction == 0:
        return _not_entered(row, "abstained")

    decided = _instant(decision["decision_time"])
    day = decided.astimezone(tz).date()
    session_open = datetime.combine(day, _clock(config["session_open"]), tz).astimezone(timezone.utc)
    session_close = datetime.combine(day, _clock(config["session_close"]), tz).astimezone(timezone.utc)
    bar = timedelta(minutes=config["bar_minutes"])
    last_start = session_close - bar  # the bar ENDING at session close is the final eligible bar

    if decided <= session_open:
        entry_start = session_open
    else:
        whole, remainder = divmod(decided - session_open, bar)
        entry_start = session_open + (whole + (1 if remainder else 0)) * bar
    # At/after close, or too late for any bar to start before close: no eligible entry bar this session.
    if decided >= session_close or entry_start > last_start:
        return _not_entered(row, "after_session")

    symbol = decision["symbol"]
    entry_candle = candle_index.get((symbol, entry_start))
    if entry_candle is None:
        return _not_entered(row, "missing_entry_bar")

    quantity = decision["quantity"]
    stop = dec(decision["stop"])
    raw_open = dec(entry_candle["open"])
    if (raw_open - stop) * direction <= 0:
        return _not_entered(row, "entry_beyond_stop")

    entry_fill = raw_open * (1 + direction * dec(config["entry_slippage_bps"]) / BPS)
    risk_per_share = (entry_fill - stop) * direction
    if risk_per_share <= 0:  # unreachable with validated slippage < 10000 bps; kept as a guard
        return _not_entered(row, "entry_beyond_stop")
    exit_slip = dec(config["exit_slippage_bps"]) / BPS

    target = None
    if rule.get("target_r") is not None:
        target = entry_fill + direction * dec(rule["target_r"]) * risk_per_share
    breakeven_level = None
    if rule["kind"] == "breakeven":
        breakeven_level = entry_fill + direction * dec(rule["breakeven_r"]) * risk_per_share

    row.update(entry_time=entry_start.astimezone(tz).isoformat(), entry_price=to_json(entry_fill))

    current_stop = stop
    moved = False
    exit_raw = exit_fill = exit_at = reason = None
    moment = entry_start
    while moment <= last_start:
        candle = candle_index.get((symbol, moment))
        if candle is None:
            row.update(status="unreplayable", reason="missing_candle")
            return row
        o, h, l, c = (dec(candle[k]) for k in ("open", "high", "low", "close"))
        adverse_extreme, favorable_extreme = (l, h) if direction == 1 else (h, l)
        if (o - current_stop) * direction <= 0:
            exit_raw, slipped, exit_at = o, True, moment
            reason = "breakeven_gap" if moved else "stop_gap"
        elif (adverse_extreme - current_stop) * direction <= 0:
            exit_raw, slipped, exit_at = current_stop, True, moment
            reason = "breakeven" if moved else "stop"
        elif target is not None and (favorable_extreme - target) * direction >= 0:
            exit_raw, slipped, exit_at, reason = target, False, moment, "target"
        elif moment == last_start:
            exit_raw, slipped, exit_at, reason = c, True, session_close, "session_close"
        if reason is not None:
            exit_fill = exit_raw * (1 - direction * exit_slip) if slipped else exit_raw
            break
        if breakeven_level is not None and not moved and (favorable_extreme - breakeven_level) * direction >= 0:
            current_stop, moved = entry_fill, True  # effective from the NEXT bar
        moment += bar

    gross = direction * (exit_fill - entry_fill) * quantity
    fees = _fee(entry_fill, quantity, config["fees"]) + _fee(exit_fill, quantity, config["fees"])
    net = gross - fees
    initial_risk = risk_per_share * quantity
    row.update(
        status="completed",
        reason=reason,
        exit_time=exit_at.astimezone(tz).isoformat(),
        exit_price=to_json(exit_fill),
        gross_pnl=to_json(gross),
        fees=to_json(fees),
        net_pnl=to_json(net),
        initial_risk=to_json(initial_risk),
        net_r=to_json(net / initial_risk),
    )
    return row


def _find_rule(config, rule_id):
    for rule in config["exit_rules"]:
        if rule["rule_id"] == rule_id:
            return rule
    raise ValueError(f"rule_id {rule_id!r} is not defined in config exit_rules")


def replay_case(case):
    """Replay one normalized decision/rule; see specs.md R03–R08."""
    rule = _find_rule(case["config"], case["rule_id"])
    return _replay(case["decision"], _index_candles(case["candles"]), case["config"], rule)


def ledger_sort_key(row):
    return (_instant(row["decision_time"]), row["decision_id"], row["rule_id"])


def build_ledger(bundle):
    """Every (decision, rule) pair in deterministic (decision_time UTC, decision_id, rule_id) order."""
    config = bundle["config"]
    index = _index_candles(bundle["candles"])
    rows = [_replay(d, index, config, rule) for d in bundle["decisions"] for rule in config["exit_rules"]]
    return sorted(rows, key=ledger_sort_key)


def build_manifest(bundle, ledger):
    config = bundle["config"]
    return {
        "tool": "trading-research-lab",
        "tool_version": __version__,
        "schema_version": 1,
        "development_stage": development_stage()["active_stage"],
        "config": config,
        "assumptions": list(ASSUMPTIONS),
        "counts": {
            "decisions": len(bundle["decisions"]),
            "candles": len(bundle["candles"]),
            "exit_rules": len(config["exit_rules"]),
            "ledger_rows": len(ledger),
        },
        "result_order": "ledger sorted by (decision_time UTC, decision_id, rule_id); JSON keys sorted",
        "numeric_precision": "exact decimal arithmetic; JSON numbers rounded half-even to 8 decimal places",
    }


def evaluate_bundle(bundle):
    """Return ledger, summary and manifest for validated inputs."""
    from .metrics import summarize

    ledger = build_ledger(bundle)
    return {
        "ledger": ledger,
        "summary": summarize(ledger, bundle["config"]),
        "manifest": build_manifest(bundle, ledger),
    }
