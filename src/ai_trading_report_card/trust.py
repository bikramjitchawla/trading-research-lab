"""Check how far a backtest's closed trades deserve trust (R24). No strategy run, prices, network or model."""

from datetime import datetime, time
from decimal import Decimal
from itertools import product
import math
import re

from .contracts import InputError
from .trades import (BROKERS, IST, MAX_ERRORS, MAX_FILE, ZERO, _charge_pairs, _clean, _count, _csv_rows, _number,
                     _percent, _plain, _stats, _time, _xlsx_sheets, rate_card, rupees)

HEADERS = {
    "symbol": ("symbol", "stock", "ticker", "instrument", "scrip"),
    "side": ("side", "direction", "type", "position", "trade type"),
    "quantity": ("quantity", "qty", "shares", "size"),
    "entry_time": ("entry time", "entry date", "entry date and time", "entry datetime", "opened", "open time"),
    "entry_price": ("entry price", "entry", "avg entry price", "open price"),
    "exit_time": ("exit time", "exit date", "exit date and time", "exit datetime", "closed", "close time"),
    "exit_price": ("exit price", "exit", "avg exit price", "close price"),
}
LABELS = {name: field for field, names in HEADERS.items() for name in names}
SIDES = {"buy": 1, "long": 1, "b": 1, "sell": -1, "short": -1, "s": -1}
DERIVATIVE = re.compile(r"(\d\s*(CE|PE|CALL|PUT)|FUT|FUTURES?)\b", re.IGNORECASE)
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d %b %Y", "%d-%b-%Y")
SLIPPAGE = tuple(Decimal(v) for v in ("0", "0.0005", "0.001", "0.002"))
MAX_VERSIONS = 10_000
EXACT_LUCK = 15

DISCLOSURES = (
    "This checks the trades you uploaded. It does not re-run the strategy or confirm that its prices were achievable.",
    "Charges use {broker} equity rates checked on 23 December 2026 for every date. Other brokers differ.",
    "The pass marks are rules of thumb, not laws of statistics.",
    "The luck estimate assumes that trades, and the versions you tried, were independent. Treat it as rough.",
    "Even a clean result needs testing on new data that the strategy has never seen. This is not trading advice.",
)


def _moment(text):
    try:
        return _time(text)
    except ValueError:
        pass
    text = _clean(text)
    if re.fullmatch(r"\d{5}", text):  # Excel date without a time
        return datetime.combine(datetime.fromordinal(693594 + int(text)).date(), time(), IST)
    for pattern in DATE_FORMATS:
        try:
            return datetime.strptime(text.replace("/", "-"), pattern).replace(tzinfo=IST)
        except ValueError:
            pass
    raise ValueError


def _header(rows):
    for position, (_, cells) in enumerate(rows):
        found = {}
        for index, cell in enumerate(cells):
            field = LABELS.get(_clean(cell).lower().replace("_", " "))
            if field and field in found:
                if len(found) >= 3:
                    raise InputError(f"Two columns could both be '{field.replace('_', ' ')}'. Keep one, using the "
                                     "template's column names.")
            elif field:
                found[field] = index
        if "symbol" in found and len(found) >= 3:
            missing = [field.replace("_", " ") for field in HEADERS if field not in found]
            if missing:
                raise InputError(f"Missing columns: {', '.join(missing)}. Match your file to the template.")
            return position, found
    return None


def read_trades(data):
    if not data.strip():
        raise InputError("Choose your backtest's trade list.")
    if len(data) > MAX_FILE:
        raise InputError("This file is larger than 16 MB.")
    for rows in (_xlsx_sheets(data) if data[:2] == b"PK" else [_csv_rows(data)]):
        header = _header(rows)
        if header:
            break
    else:
        raise InputError("No trade list found. Use one row per closed trade, with the template's column names.")
    start, columns = header
    trades, errors = [], []
    for line, cells in rows[start + 1:]:
        item = {field: _clean(cells[i]) if i < len(cells) else "" for field, i in columns.items()}
        if not any(item.values()):
            continue
        problems, trade = [], {"symbol": item["symbol"], "row": line}
        if not item["symbol"]:
            problems.append("symbol is blank")
        elif DERIVATIVE.search(item["symbol"]):
            raise InputError(f"Row {line} looks like an option or future ({item['symbol']}). Only stocks are supported "
                             "for now, because options and futures have different charges.")
        trade["direction"] = SIDES.get(item["side"].lower())
        if not trade["direction"]:
            problems.append("side must be BUY or SHORT")
        for field in ("quantity", "entry_price", "exit_price"):
            try:
                trade[field] = _number(item[field])
                if field == "quantity" and trade[field] != int(trade[field]):
                    raise ValueError
            except ValueError:
                problems.append(f"{field.replace('_', ' ')} must be a {'whole ' if field == 'quantity' else ''}"
                                "number above zero")
        for field in ("entry_time", "exit_time"):
            try:
                trade[field] = _moment(item[field])
            except ValueError:
                problems.append(f"{field.replace('_', ' ')} must look like 2026-11-02 09:45")
        if not problems and trade["exit_time"] < trade["entry_time"]:
            problems.append("exit is before entry")
        if problems:
            errors.append(f"Row {line}: {'; '.join(problems)}")
        else:
            trades.append(trade)
    if errors:
        more = f"\n…and {len(errors) - MAX_ERRORS} more" if len(errors) > MAX_ERRORS else ""
        raise InputError("Some trades could not be read:\n" + "\n".join(errors[:MAX_ERRORS]) + more)
    if not trades:
        raise InputError("This file has column names but no trades.")
    return trades


def _priced(rows, broker="groww"):
    """Apply the R23 rate card, treating every row as its own pair of orders."""
    fills, pairs = [], []
    for row in rows:
        kind = "intraday" if row["entry_time"].date() == row["exit_time"].date() else "delivery"
        legs = {}
        for leg in ("entry", "exit"):
            side = "BUY" if (row["direction"] == 1) == (leg == "entry") else "SELL"
            price = row[f"{leg}_price"]
            legs[side] = {"key": row["symbol"], "symbol": row["symbol"], "side": side, "quantity": row["quantity"],
                          "price": price, "value": price * row["quantity"], "time": row[f"{leg}_time"], "bse": False,
                          "order": (row["row"], leg)}
        fills += legs.values()
        pairs.append({"buy": legs["BUY"], "sell": legs["SELL"], "quantity": row["quantity"], "kind": kind})
    _charge_pairs(fills, pairs, [], broker)
    trades = []
    for row, pair in zip(rows, pairs):
        gross = (row["exit_price"] - row["entry_price"]) * row["quantity"] * row["direction"]
        charges = sum(pair["costs"].values())
        trades.append({**{k: row[k] for k in ("symbol", "quantity", "entry_time", "entry_price", "exit_time",
                                              "exit_price", "row")},
                       "kind": pair["kind"], "side": "LONG" if row["direction"] == 1 else "SHORT", "gross": gross,
                       "charges": charges, "net": gross - charges,
                       "turnover": pair["buy"]["value"] + pair["sell"]["value"]})
    trades.sort(key=lambda t: (t["exit_time"], t["entry_time"], t["row"]))
    return trades


def luck(nets, versions=1):
    """Chance of a total this high if each result could equally have had the opposite sign."""
    total, sizes = sum(nets), [abs(n) for n in nets]
    if not any(sizes):
        return 1.0
    if len(nets) <= EXACT_LUCK:
        hits = sum(sum(s if up else -s for s, up in zip(sizes, signs)) >= total
                   for signs in product((True, False), repeat=len(sizes)))
        chance = hits / 2 ** len(sizes)
    else:
        chance = 0.5 * math.erfc(float(total) / math.sqrt(2 * float(sum(s * s for s in sizes))))
    return -math.expm1(versions * math.log1p(-chance)) if chance < 1 else 1.0


def _chance(value):
    if value < 0.01:
        return "under 1%"
    return "over 99%" if value > 0.99 else f"about {value * 100:.0f}%"


def _versions(value):
    try:
        number = int(str(value or 1).strip())
    except ValueError:
        number = 0
    if not 1 <= number <= MAX_VERSIONS:
        raise InputError("Versions tried must be a whole number from 1 to 10,000.")
    return number


def _checks(trades, total, versions):
    nets = [t["net"] for t in trades]
    net, gross, n = total["net"], total["gross"], len(nets)
    checks = []

    def add(key, title, fail, warn, text):
        checks.append({"id": key, "title": title, "status": "fail" if fail else "warn" if warn else "pass", "text": text})

    add("sample", "Enough trades?", n < 30, n < 100,
        f"{_count(n)}. " + ("Under 30 says very little." if n < 30 else "100 or more would be firmer." if n < 100
                            else "That is a reasonable number to judge."))
    add("charges", "Profitable after charges?", net <= 0, gross > 0 and total["charges"] * 2 > gross,
        f"{rupees(gross)} before charges, {rupees(net)} after. Charges take {rupees(total['charges'])}.")
    removed = max(1, -(-n * 5 // 100))
    rest = sum(sorted(nets, reverse=True)[removed:], ZERO)
    add("concentration", "Survives without its best trades?", rest <= 0, rest * 2 < net,
        f"Without the best {'trade' if removed == 1 else f'{removed} trades'}, the total goes from {rupees(net)} to "
        f"{rupees(rest)}.")
    turnover = sum(t["turnover"] for t in trades)
    slipped = {rate: net - rate * turnover for rate in SLIPPAGE}
    small, medium = slipped[Decimal("0.0005")], slipped[Decimal("0.001")]
    add("slippage", "Survives slightly worse prices?", small <= 0, medium <= 0,
        f"If every entry and exit were 0.05% worse, the total would be {rupees(small)}. At 0.10% worse, {rupees(medium)}.")
    half = n // 2
    early, late = sum(nets[:half], ZERO), sum(nets[half:], ZERO)
    add("time", "Still working in the later half?", late <= 0, early <= 0,
        f"Earlier {_count(half)}: {rupees(early)}. Later {_count(n - half)}: {rupees(late)}." if half else
        "One trade cannot be split into earlier and later halves.")
    chance = luck(nets, versions)
    tried = "" if versions == 1 else f" after trying {versions:,} versions"
    add("luck", "Better than luck?", chance > 0.2, chance > 0.05,
        f"With no real edge, a total this good would still turn up {_chance(chance)} of the time{tried}.")
    slippage = [{"rate": rate, "net": value} for rate, value in slipped.items()]
    return checks, slippage, chance, {"removed": removed, "net": rest}


def _verdict(checks, total):
    status = {c["id"]: c["status"] for c in checks}
    failed = [c for c in checks if c["status"] == "fail"]
    if total["net"] <= 0:
        return "fail", "This backtest loses money after charges.", "Fix that first. The other checks matter less until it does."
    if status["sample"] == "fail":
        extra = f" It also fails {_count(len(failed) - 1, 'other check')}." if len(failed) > 1 else ""
        return "fail", "Not enough evidence.", f"{_count(total['trades'])} cannot show whether this works.{extra}"
    if failed:
        return "fail", "Fragile.", f"It is profitable here, but it fails {_count(len(failed), 'check')} below."
    warned = sum(c["status"] == "warn" for c in checks)
    if warned:
        return "warn", "Promising, with gaps.", f"Nothing failed, but {_count(warned, 'check')} {'needs' if warned == 1 else 'need'} a closer look."
    return "pass", "Passed these checks.", "Now test it on new data that the strategy has never seen."


WEAKNESSES = {
    "sample": "Too few trades to judge", "charges": "Loses money after charges",
    "concentration": "Falls apart without its best trades", "slippage": "Breaks if prices are slightly worse",
    "time": "Loses money in the later half", "luck": "Could easily be luck",
}


def _share(checks, total, verdict, without_best, broker):
    """R27 card text. Never includes stock names, prices or quantities."""
    failed = [WEAKNESSES[c["id"]] for c in checks if c["status"] == "fail"]
    headline = f"{total['wins']} of {_count(total['trades'], 'backtest trade')} won. Verdict: {verdict.rstrip('.').lower()}."
    if verdict.startswith("This backtest"):
        headline = f"{total['wins']} of {_count(total['trades'], 'backtest trade')} won. It still loses money after charges."
        failed = [f for f in failed if f != WEAKNESSES["charges"]]
    lines = failed[:3] or ["No check failed. It still needs new data."]
    note = f"Six checks · {BROKERS[broker]} charges estimated"
    removed = without_best["removed"]
    money = (f"{rupees(total['net'])} after charges, {rupees(without_best['net'])} without the best "
             f"{'trade' if removed == 1 else f'{removed} trades'}")
    return {"private": {"headline": headline, "lines": lines, "note": note},
            "amounts": {"headline": headline, "lines": [money, *lines[:2]], "note": note}}


def check_trades(data, versions=1, broker="groww"):
    """Validated, JSON-ready verdict on one backtest trade list."""
    versions = _versions(versions)
    if broker not in BROKERS:
        raise InputError("Choose Groww or Zerodha charges.")
    trades = _priced(read_trades(data), broker)
    total = _stats(trades)
    checks, slippage, chance, without_best = _checks(trades, total, versions)
    level, title, text = _verdict(checks, total)
    warnings = []
    carried = sum(t["kind"] == "delivery" and t["side"] == "SHORT" for t in trades)
    if carried:
        warnings.append(f"{_count(carried, 'short trade')} stayed open overnight. You cannot carry a short in the cash "
                        "market, so those results may not be possible.")
    running = peak = drawdown = ZERO
    curve = []
    for trade in trades:
        running += trade["net"]
        peak = max(peak, running)
        drawdown = max(drawdown, peak - running)
        curve.append({"time": trade["exit_time"], "net": running})
    total["max_drawdown"] = drawdown
    return _plain({
        "schema_version": 1, "currency": "INR", "broker": BROKERS[broker], "versions_tried": versions,
        "period": {"from": min(t["entry_time"] for t in trades), "to": trades[-1]["exit_time"]},
        "verdict": {"level": level, "title": title, "text": text}, "checks": checks, "total": total,
        "share": _share(checks, total, title, without_best, broker),
        "slippage": slippage, "luck": round(chance, 8), "without_best": without_best, "warnings": warnings,
        "curve": curve, "trades": trades, "rates": rate_card(broker),
        "disclosures": [d.format(broker=BROKERS[broker]) for d in DISCLOSURES],
    })
