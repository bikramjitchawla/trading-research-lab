"""Review actual fills from a Groww order history or Zerodha tradebook (R23). No replay, network or file writes.

The rows above the header hold the client's name and code. They are skipped and
never placed in a result or an error message.
"""

from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import io
import re
from statistics import median
from xml.etree import ElementTree
import zipfile

from .contracts import InputError
from .numeric import to_json

IST = timezone(timedelta(hours=5, minutes=30))
MAX_FILE = 16 * 1024 * 1024
MAX_UNPACKED = 64 * 1024 * 1024
MAX_ERRORS = 10
MAX_COLUMNS = 256
MAX_CELLS = 2_000_000
MIN_GROUP = 5
MIN_SAMPLE = 20
REENTRY = timedelta(minutes=30)
ZERO = Decimal(0)

HEADERS = {
    "stock name": "name", "symbol": "symbol", "isin": "isin", "type": "side", "quantity": "quantity",
    "value": "value", "exchange": "exchange", "exchange order id": "order_id",
    "execution date and time": "time", "order status": "status",
    # Zerodha Console tradebook: one row per fill, price per share, no status.
    "trade type": "side", "price": "price", "order id": "order_id", "order execution time": "time", "segment": "segment",
}
REQUIRED = {
    "groww": {"side": "Type", "quantity": "Quantity", "value": "Value", "time": "Execution date and time",
              "status": "Order status"},
    "zerodha": {"side": "trade_type", "quantity": "quantity", "price": "price", "time": "order_execution_time"},
}
BROKERS = {"groww": "Groww", "zerodha": "Zerodha"}
EXECUTED = {"executed", "complete", "completed"}
TIME_FORMATS = ("%d-%m-%Y %I:%M %p", "%d-%m-%Y %I:%M:%S %p", "%d-%m-%Y %H:%M", "%d-%m-%Y %H:%M:%S",
                "%d %b %Y %I:%M %p", "%d %b %Y %H:%M")

# One published rate card, checked 2026-12-23. Estimates only; a contract note is authoritative.
RATES = {
    "stt_intraday_sell": "0.00025", "stt_delivery": "0.001",
    "stamp_intraday_buy": "0.00003", "stamp_delivery_buy": "0.00015",
    "exchange_nse": "0.0000297", "exchange_bse": "0.0000375",
    "sebi": "0.000001", "ipft_nse": "0.000001", "gst": "0.18",
    "dp_minimum_value": "100",
}
RATES_CHECKED = "2026-12-23"  # a test compares this with the date in every disclosure
PLANS = {
    "groww": {"intraday_rate": "0.001", "intraday_min": "5", "delivery_rate": "0.001", "delivery_min": "5",
              "brokerage_max": "20", "dp_per_stock_day": "20"},
    "zerodha": {"intraday_rate": "0.0003", "intraday_min": "0", "delivery_rate": "0", "delivery_min": "0",
                "brokerage_max": "20", "dp_per_stock_day": "13"},
}


def rate_card(broker):
    return {**RATES, **PLANS[broker]}


DISCLOSURES = (
    "Charges are estimated at {broker} rates checked on 23 December 2026 and applied to every date. "
    "Your contract notes show the exact amounts.",
    "The file does not say whether an order was intraday (MIS) or delivery (CNC). Shares bought and sold on the "
    "same day are treated as intraday.",
    "Trades still open, and sales of shares bought before this file starts, are left out of the results. "
    "If you held shares from before that date, export from your first purchase so sales match the right buys.",
    "Separating bad entries from bad exits needs price history, which this review does not use.",
    "Patterns describe past trades. They do not predict future results or recommend any trade.",
)


# -- reading ---------------------------------------------------------------------------

def _tag(element):
    return element.tag.rsplit("}", 1)[-1]


def _xml(archive, name):
    data = archive.read(name)
    # Real Excel files use UTF-8. Another encoding could hide a declaration from this check.
    if b"\x00" in data[:256] or data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise InputError("This Excel file contains unsupported content. Download it again from Groww.")
    return ElementTree.fromstring(data)


def _column(reference):
    index = 0
    for char in reference:
        if not char.isalpha():
            break
        index = index * 26 + ord(char.upper()) - 64
    return index - 1


def _text(element):
    return "".join(node.text or "" for node in element.iter() if _tag(node) == "t")


def _xlsx_sheets(data):
    """Yield each worksheet as [(row number, [cell text])]."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED:
                raise InputError("This Excel file is too large when unpacked. Export a shorter date range.")
            names = archive.namelist()
            shared = []
            if "xl/sharedStrings.xml" in names:
                shared = [_text(item) for item in _xml(archive, "xl/sharedStrings.xml") if _tag(item) == "si"]
            total = 0
            for name in sorted(n for n in names if re.fullmatch(r"xl/worksheets/[^/]+\.xml", n)):
                rows = []
                for row in (e for e in _xml(archive, name).iter() if _tag(e) == "row"):
                    values = []
                    for cell in (e for e in row if _tag(e) == "c"):
                        index = _column(cell.get("r", "")) if cell.get("r") else len(values)
                        if not 0 <= index < MAX_COLUMNS:
                            raise InputError("This Excel file has cells far outside a normal table. Download it again from "
                                             "your broker.")
                        raw = next((e.text or "" for e in cell if _tag(e) == "v"), "")
                        kind = cell.get("t")
                        if kind == "s":
                            raw = shared[int(raw)]
                        elif kind == "inlineStr":
                            raw = _text(cell)
                        values += [""] * (index + 1 - len(values))
                        values[index] = raw
                    total += len(values)
                    if total > MAX_CELLS:
                        raise InputError("This Excel file has too many cells. Export a shorter date range.")
                    rows.append((int(row.get("r") or len(rows) + 1), values))
                yield rows
    except (zipfile.BadZipFile, ElementTree.ParseError, RuntimeError, ValueError, IndexError, KeyError,
            NotImplementedError) as exc:
        if isinstance(exc, InputError):
            raise
        raise InputError("Could not read this Excel file. Download it again from Groww without editing it.") from None


def _csv_rows(data):
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise InputError(LOCKED)
    try:
        text = data.decode("utf-8-sig")
        return [(i, row) for i, row in enumerate(csv.reader(io.StringIO(text, newline="")), 1)]
    except (UnicodeDecodeError, csv.Error):
        raise InputError("Choose the .xlsx or .csv file from your broker.") from None


LOCKED = ("This Excel file is locked with a password or in an old format. Open it on your device, save a copy as .xlsx "
          "without a password, and choose that copy. Never type your PAN or password on this site.")


def _clean(value):
    return re.sub(r"\s+", " ", str(value)).strip()


def _find_header(rows):
    for position, (_, cells) in enumerate(rows):
        found = {}
        for index, cell in enumerate(cells):
            field = HEADERS.get(_clean(cell).lower().replace("_", " "))
            if field:
                if field in found:
                    raise InputError(f"The column '{_clean(cell)}' appears twice.")
                found[field] = index
        if {"side", "quantity"} <= set(found) and set(found) & {"symbol", "isin", "name"}:
            broker = "zerodha" if "price" in found and "value" not in found else "groww"
            missing = [label for field, label in REQUIRED[broker].items() if field not in found]
            if missing:
                raise InputError(f"Missing columns: {', '.join(missing)}. Use Groww's stocks Order history or Zerodha's "
                                 "equity Tradebook, not a P&L or holdings report.")
            return position, found, broker
    return None


def _number(text):
    try:
        value = Decimal(re.sub(r"[,\s₹]", "", text))
    except InvalidOperation:
        raise ValueError from None
    if not value.is_finite() or value <= 0:
        raise ValueError
    return value


def _time(text):
    text = _clean(text)
    if re.fullmatch(r"\d{5}(\.\d+)?", text):  # Excel serial date
        serial = Decimal(text)
        if serial == int(serial):
            raise ValueError
        seconds = int((serial * 86400).to_integral_value())
        return (datetime(1899, 12, 30) + timedelta(seconds=seconds)).replace(tzinfo=IST)
    if re.match(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", text):
        value = datetime.fromisoformat(text)
        return value.astimezone(IST) if value.tzinfo else value.replace(tzinfo=IST)
    for pattern in TIME_FORMATS:
        try:
            return datetime.strptime(text.replace("/", "-").upper(), pattern).replace(tzinfo=IST)
        except ValueError:
            pass
    raise ValueError


def read_orders(data):
    """Return (executed fills, {other status: rows}, identical row count, broker)."""
    if not data.strip():
        raise InputError("Choose your Groww or Zerodha file.")
    if len(data) > MAX_FILE:
        raise InputError("This file is larger than 16 MB. Export a shorter date range.")
    sheets = _xlsx_sheets(data) if data[:2] == b"PK" else [_csv_rows(data)]
    for rows in sheets:
        header = _find_header(rows)
        if header:
            break
    else:
        raise InputError("No order table found. Use Groww's stocks Order history or Zerodha's equity Tradebook. "
                         "The steps for each are on this page.")
    start, columns, broker = header
    fills, skipped, errors, seen = [], Counter(), [], Counter()
    for line, cells in rows[start + 1:]:
        item = {field: _clean(cells[i]) if i < len(cells) else "" for field, i in columns.items()}
        if not any(item.values()):
            continue
        if broker == "zerodha":
            item["status"] = "Executed"  # a tradebook lists only completed trades
            if len([v for v in item.values() if v]) == 2:  # a footnote below the table
                continue
        elif not item["status"] and not item["side"]:
            if len([v for v in item.values() if v]) == 1:  # a footnote below the table
                continue
        if item["status"].lower() not in EXECUTED:
            skipped[item["status"] or "No status"] += 1
            continue
        problems = []
        side = {"BUY": "BUY", "B": "BUY", "SELL": "SELL", "S": "SELL"}.get(item["side"].upper())
        if not side:
            problems.append("Type must be BUY or SELL")
        quantity = value = moment = None
        try:
            quantity = _number(item["quantity"])
            if quantity != int(quantity):
                raise ValueError
        except ValueError:
            problems.append("Quantity must be a whole number above zero")
        amount = "price" if broker == "zerodha" else "value"
        try:
            value = _number(item[amount])
            if broker == "zerodha" and quantity:
                value *= quantity
        except ValueError:
            problems.append(f"{amount.title()} must be an amount above zero")
        if item.get("segment", "EQ").upper() not in ("EQ", ""):
            raise InputError(f"Row {line} is not an equity trade (segment {item['segment']}). Download the tradebook again "
                             "with the Equity segment. Options and futures are not supported yet.")
        if re.fullmatch(r"\d(\.\d+)?E\+?\d+", item.get("order_id", ""), re.IGNORECASE):
            problems.append("Order id was shortened by a spreadsheet, so download the file again and don't edit it")
        try:
            moment = _time(item["time"])
        except ValueError:
            problems.append("Execution date and time must look like 02-11-2026 09:45 AM")
        label = item.get("symbol") or item.get("name") or item.get("isin")
        if not label:
            problems.append("Stock is blank")
        if problems:
            errors.append(f"Row {line}: {'; '.join(problems)}")
            continue
        seen[tuple(sorted(item.items()))] += 1
        fills.append({
            "key": item.get("isin") or label, "symbol": label, "side": side, "quantity": quantity, "value": value,
            "price": value / quantity, "time": moment, "row": line, "bse": item.get("exchange", "").upper() == "BSE",
            "order": (item.get("exchange", "").upper(), item["order_id"], moment.date()) if item.get("order_id")
            else ("row", line),
        })
    if errors:
        more = f"\n…and {len(errors) - MAX_ERRORS} more" if len(errors) > MAX_ERRORS else ""
        raise InputError("Some executed orders could not be read:\n" + "\n".join(errors[:MAX_ERRORS]) + more)
    if not fills:
        raise InputError("No executed orders in this file. Choose a date range that includes completed trades.")
    fills.sort(key=lambda f: (f["time"], f["side"], f["row"]))  # BUY sorts before SELL
    return fills, dict(sorted(skipped.items())), sum(n - 1 for n in seen.values()), broker


# -- pairing ---------------------------------------------------------------------------

def _pair(fills):
    """First in, first out. Returns (pairs, open lots, unmatched sales)."""
    left = {id(f): f["quantity"] for f in fills}
    pairs = []

    def take(buy, sell, kind):
        quantity = min(left[id(buy)], left[id(sell)])
        left[id(buy)] -= quantity
        left[id(sell)] -= quantity
        pairs.append({"buy": buy, "sell": sell, "quantity": quantity, "kind": kind})

    stocks = defaultdict(list)
    for fill in fills:
        stocks[fill["key"]].append(fill)
    for orders in stocks.values():
        days = defaultdict(lambda: {"BUY": [], "SELL": []})
        for fill in orders:
            days[fill["time"].date()][fill["side"]].append(fill)
        for day in days.values():
            buys, sells = list(day["BUY"]), list(day["SELL"])
            while buys and sells:
                take(buys[0], sells[0], "intraday")
                buys = [f for f in buys if left[id(f)]]
                sells = [f for f in sells if left[id(f)]]
        lots = []
        for fill in orders:
            if not left[id(fill)]:
                continue
            if fill["side"] == "BUY":
                lots.append(fill)
                continue
            while left[id(fill)] and lots:
                take(lots[0], fill, "delivery")
                if not left[id(lots[0])]:
                    lots.pop(0)
    remaining = [(f, left[id(f)]) for f in fills if left[id(f)]]
    return (pairs, [r for r in remaining if r[0]["side"] == "BUY"], [r for r in remaining if r[0]["side"] == "SELL"])


# -- charges ---------------------------------------------------------------------------

def _charge_pairs(fills, pairs, unmatched, broker):
    R = {name: Decimal(value) for name, value in rate_card(broker).items()}
    orders = defaultdict(lambda: ZERO)
    order_key = lambda f: (f["key"], f["side"], f["order"])
    for fill in fills:
        orders[order_key(fill)] += fill["value"]

    # Whole-day delivery sales, including unmatched shares, share one DP charge.
    sold = defaultdict(lambda: [ZERO, ZERO])
    for sell, quantity in [(p["sell"], p["quantity"]) for p in pairs if p["kind"] == "delivery"] + unmatched:
        total = sold[sell["key"], sell["time"].date()]
        total[0] += quantity
        total[1] += quantity * sell["price"]

    def leg(fill, quantity, kind):
        value = quantity * fill["price"]
        whole = orders[order_key(fill)]
        brokerage = max(R[f"{kind}_min"], min(R["brokerage_max"], whole * R[f"{kind}_rate"])) * value / whole
        venue = value * (R["exchange_bse"] if fill["bse"] else R["exchange_nse"] + R["ipft_nse"]) + value * R["sebi"]
        if fill["side"] == "BUY":
            tax = value * (R["stamp_intraday_buy"] if kind == "intraday" else R["stamp_delivery_buy"] + R["stt_delivery"])
        else:
            tax = value * (R["stt_intraday_sell"] if kind == "intraday" else R["stt_delivery"])
        return {"brokerage": brokerage, "taxes": tax + venue + (brokerage + venue) * R["gst"], "dp": ZERO}

    for pair in pairs:
        legs = [leg(pair[side], pair["quantity"], pair["kind"]) for side in ("buy", "sell") if side in pair]  # an IPO sale has no buy order
        costs = {name: sum((part[name] for part in legs), ZERO) for name in ("brokerage", "taxes", "dp")}
        if pair["kind"] == "delivery":
            quantity, value = sold[pair["sell"]["key"], pair["sell"]["time"].date()]
            if value >= R["dp_minimum_value"]:
                costs["dp"] = R["dp_per_stock_day"] * (1 + R["gst"]) * pair["quantity"] / quantity
        pair["costs"] = costs


# -- trades ----------------------------------------------------------------------------

def _group(pairs):
    """Join pairs that share an order, within one stock, kind and side."""
    trades, owner = [], {}
    for pair in pairs:
        side = "SHORT" if pair["kind"] == "intraday" and pair["sell"]["time"] < pair["buy"]["time"] else "LONG"
        keys = [(pair["buy"]["key"], pair["kind"], side, leg, pair[leg]["order"]) for leg in ("buy", "sell")]
        homes = []
        for key in keys:
            if key in owner and owner[key] not in homes:
                homes.append(owner[key])
        home = homes[0] if homes else len(trades)
        if not homes:
            trades.append({"side": side, "pairs": [], "keys": []})
        for other in homes[1:]:
            trades[home]["pairs"] += trades[other]["pairs"]
            trades[home]["keys"] += trades[other]["keys"]
            for key in trades[other]["keys"]:
                owner[key] = home
            trades[other] = {"side": side, "pairs": [], "keys": []}
        trades[home]["pairs"].append(pair)
        trades[home]["keys"] += keys
        for key in keys:
            owner[key] = home

    result = []
    for trade in trades:
        parts = trade["pairs"]
        if not parts:
            continue
        quantity = sum(p["quantity"] for p in parts)
        average = lambda leg: sum(p["quantity"] * p[leg]["price"] for p in parts) / quantity
        buy, sell = average("buy"), average("sell")
        first, last = ("sell", "buy") if trade["side"] == "SHORT" else ("buy", "sell")
        costs = {name: sum(p["costs"][name] for p in parts) for name in ("brokerage", "taxes", "dp")}
        gross = sum(p["quantity"] * (p["sell"]["price"] - p["buy"]["price"]) for p in parts)
        charges = sum(costs.values())
        result.append({
            "symbol": parts[0]["buy"]["symbol"], "kind": parts[0]["kind"], "side": trade["side"], "quantity": quantity,
            "entry_time": min(p[first]["time"] for p in parts), "exit_time": max(p[last]["time"] for p in parts),
            "entry_price": sell if first == "sell" else buy, "exit_price": buy if first == "sell" else sell,
            "gross": gross, "costs": costs, "charges": charges, "net": gross - charges,
        })
    result.sort(key=lambda t: (t["exit_time"], t["entry_time"], t["symbol"], t["side"]))
    return result


def _compare(fills, pairs, unmatched, broker):
    """R26: price the same pairs with every rate card, leaving `broker` charges in place."""
    rows = []
    for name in sorted(BROKERS, key=lambda b: b == broker):  # the file's own broker last
        _charge_pairs(fills, pairs, unmatched, name)
        costs = {part: sum((p["costs"][part] for p in pairs), ZERO) for part in ("brokerage", "dp", "taxes")}
        rows.append({"broker": BROKERS[name], "yours": name == broker, **costs, "total": sum(costs.values())})
    return rows[::-1]


def _compare_text(rows):
    mine, other = rows[0], rows[1]
    gap = mine["total"] - other["total"]
    if rupees(gap) == "₹0":
        return f"These trades would have cost about the same at {other['broker']}."
    return (f"These same trades would have cost {rupees(abs(gap))} {'less' if gap > 0 else 'more'} at {other['broker']}: "
            f"{rupees(other['total'])} instead of {rupees(mine['total'])}.")


# -- results ---------------------------------------------------------------------------

def _stats(trades):
    nets = [t["net"] for t in trades]
    wins, losses = [n for n in nets if n > 0], [n for n in nets if n <= 0]
    average = lambda values: sum(values) / len(values) if values else None
    win, loss = average(wins), average(losses)
    needed = -loss / (win - loss) if win is not None and loss is not None and loss < 0 else None
    return {
        "trades": len(nets), "wins": len(wins), "gross": sum((t["gross"] for t in trades), ZERO),
        "charges": sum((t["charges"] for t in trades), ZERO), "net": sum(nets, ZERO),
        "win_rate": Decimal(len(wins)) / len(nets) if nets else None,
        "average_net": average(nets), "average_win": win, "average_loss": loss,
        "breakeven_win_rate": needed,
        "profit_factor": sum(wins) / -sum(losses) if wins and sum(losses) < 0 else None,
    }


def _slot(trade):
    clock = trade["entry_time"].strftime("%H:%M")
    for limit, label in (("10:00", "Before 10:00"), ("11:30", "10:00–11:29"), ("13:30", "11:30–13:29")):
        if clock < limit:
            return label
    return "13:30 or later"


GROUPS = {
    "Entry time": _slot,
    "Stock": lambda t: t["symbol"],
    "Side": lambda t: "Bought first" if t["side"] == "LONG" else "Sold first (short)",
    "Type": lambda t: "Same-day" if t["kind"] == "intraday" else "Overnight or longer",
    "Weekday": lambda t: t["entry_time"].strftime("%A"),
}
WHERE = {"Entry time": "Trades opened {}", "Stock": "{}", "Side": "{} trades", "Type": "{} trades",
         "Weekday": "{} trades"}
ORDER = ["Before 10:00", "10:00–11:29", "11:30–13:29", "13:30 or later",
         "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def rupees(value):
    """Whole rupees with Indian digit grouping."""
    amount = int(abs(value).quantize(Decimal(1)))
    text = str(amount)
    if len(text) > 3:
        head, tail = text[:-3], text[-3:]
        text = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head) + "," + tail
    return ("−" if value < 0 and amount else "") + "₹" + text


def _percent(value):
    return f"{(value * 100).quantize(Decimal(1))}%"


def _count(number, noun="trade"):
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _headline(total):
    net, gross = total["net"], total["gross"]
    if net > 0:
        return f"You made {rupees(net)} after charges."
    if gross > 0:
        return f"Your trades made {rupees(gross)}, but charges of {rupees(total['charges'])} turned it into a loss."
    if net == 0:
        return "You broke even after charges."
    return f"You lost {rupees(-net)}, of which {rupees(total['charges'])} was charges."


def _findings(trades, total, groups, reentry):
    found = []
    add = lambda title, text, tone: found.append({"title": title, "text": text, "tone": tone})
    if total["trades"] < MIN_SAMPLE:
        add("Small sample", f"Only {_count(total['trades'], 'closed trade')}. Treat everything below as a description, "
            f"not a pattern. {MIN_SAMPLE} or more gives a better picture.", "note")
    flipped = [t for t in trades if t["gross"] > 0 >= t["net"]]
    if flipped:
        verb = "was a winner" if len(flipped) == 1 else "were winners"
        add("Small gains lost to charges", f"{_count(len(flipped))} {verb} before charges and not after. "
            f"Charges averaged {rupees(total['charges'] / total['trades'])} a trade.", "bad")
    if total["breakeven_win_rate"] is not None:
        rate, needed = total["win_rate"], total["breakeven_win_rate"]
        sizes = f"Your average win is {rupees(total['average_win'])} and your average loss is {rupees(-total['average_loss'])}."
        if rate < needed:
            cause = "Losses are bigger than wins" if -total["average_loss"] > total["average_win"] else "Too few winners"
            add(cause, f"{sizes} At those sizes you need {_percent(needed)} winners to break even. You had {_percent(rate)}.",
                "bad")
        else:
            add("Wins cover the losses", f"{sizes} You needed {_percent(needed)} winners to break even and had "
                f"{_percent(rate)}.", "good")
    eligible = [(name, row) for name, rows in groups.items() for row in rows
                if row["trades"] >= MIN_GROUP and row["trades"] * 5 <= total["trades"] * 4]
    for tone, title, pick in (("bad", "Weakest group", min), ("good", "Strongest group", max)):
        pool = [e for e in eligible if (e[1]["net"] < 0 if tone == "bad" else e[1]["net"] > 0)]
        if pool:
            name, row = pick(pool, key=lambda e: e[1]["net"])
            label = row["label"]
            if name == "Entry time":
                label = {"Before 10:00": "before 10:00", "13:30 or later": "at 13:30 or later"}.get(
                    label, "between " + label.replace("–", " and "))
            result = f"lost {rupees(-row['net'])}" if tone == "bad" else f"made {rupees(row['net'])}"
            add(title, f"{WHERE[name].format(label)}: {row['trades']} trades {result} after charges, "
                f"with {_percent(row['win_rate'])} winners.", tone)
    after, rest = reentry["after_loss"], reentry["other"]
    if after["trades"] >= MIN_GROUP and rest["trades"] and after["average_net"] < rest["average_net"]:
        add("Trading straight after a loss", f"{after['trades']} trades were opened within 30 minutes of a losing exit. "
            f"They averaged {rupees(after['average_net'])} each, against {rupees(rest['average_net'])} for the rest.", "bad")
    if total["net"] > 0 and total["trades"] > 3 and total["net_without_best_3"] <= 0:
        add("A few trades carry the result", f"Without your 3 best trades the total is "
            f"{rupees(total['net_without_best_3'])}.", "note")
    held = {won: [t["exit_time"] - t["entry_time"] for t in trades if t["kind"] == "intraday" and (t["net"] > 0) == won]
            for won in (True, False)}
    if min(len(v) for v in held.values()) >= MIN_GROUP:
        won, lost = (round(median(held[k]).total_seconds() / 60) for k in (True, False))
        if lost > won * 1.5:
            add("Losers held longer", f"Half of your same-day losers ran longer than {lost} minutes. "
                f"For winners it was {won} minutes.", "bad")
    return found


def _share(total, groups, period):
    """R27 card text. Never includes stock names, prices or quantities."""
    net, gross, charges = total["net"], total["gross"], total["charges"]

    def part(whole):
        shown = _percent(charges / whole)
        return "Under 1%" if shown == "0%" else "Almost all" if shown == "100%" and charges != whole else shown

    if net > 0:
        private, amounts = f"Charges took {part(gross).lower()} of my trading profit.", f"I made {rupees(net)} after charges."
    elif gross > 0:
        private = "Charges wiped out my trading profit."
        amounts = f"I made {rupees(gross)} trading. Charges took {rupees(charges)}."
    else:
        private = f"{part(-net)} of my trading loss was charges."
        amounts = f"I lost {rupees(-net)}, of which {rupees(charges)} was charges."
    lines = [f"{_count(total['trades'], 'closed trade')}, {_percent(total['win_rate'])} winners"]
    slots = [row for row in groups["Entry time"] if row["trades"] >= MIN_GROUP and row["net"] < 0]
    if slots and len(groups["Entry time"]) > 1:
        lines.append(f"Weakest entry time: {min(slots, key=lambda r: r['net'])['label']}")
    day = lambda d: f"{d.day} {d:%b %Y}"
    note = f"{day(period[0])} to {day(period[1])} · charges estimated"
    return {"private": {"headline": private, "lines": lines, "note": note},
            "amounts": {"headline": amounts, "lines": lines, "note": note}}


def _plain(value):
    if isinstance(value, Decimal):
        return to_json(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _holdings(rows):
    totals = {}
    for fill, quantity in rows:
        entry = totals.setdefault(fill["key"], {"symbol": fill["symbol"], "quantity": ZERO, "value": ZERO})
        entry["quantity"] += quantity
        entry["value"] += quantity * fill["price"]
    return sorted(totals.values(), key=lambda e: (-e["value"], e["symbol"]))


def review_orders(data):
    """Validated, JSON-ready review of one order history file."""
    fills, skipped, identical, broker = read_orders(data)
    pairs, open_lots, unmatched = _pair(fills)
    comparison = _compare(fills, pairs, unmatched, broker)
    trades = _group(pairs)
    warnings = []
    if identical:
        warnings.append(f"{_count(identical, 'row')} repeat an earlier row exactly. They are counted as separate fills. "
                        "Check that your file has no copied rows.")
    for trade in trades:
        if trade["kind"] == "delivery" and trade["exit_price"] <= trade["entry_price"] * Decimal("0.6"):
            warnings.append(f"{trade['symbol']} was sold far below its buy price. If it had a split or bonus in between, "
                            "its result here is wrong.")
    total = _stats(trades)
    best = sorted((t["net"] for t in trades), reverse=True)
    total["net_without_best_3"] = sum(best[3:], ZERO)
    total["costs"] = {name: sum((t["costs"][name] for t in trades), ZERO) for name in ("brokerage", "taxes", "dp")}
    groups = {}
    for name, label_of in GROUPS.items():
        members = defaultdict(list)
        for trade in trades:
            members[label_of(trade)].append(trade)
        rows = [{"label": label, **_stats(items)} for label, items in members.items()]
        rows.sort(key=lambda r: (ORDER.index(r["label"]) if r["label"] in ORDER and name != "Stock" else 0,
                                 r["net"], r["label"]))
        groups[name] = rows
    losing_exits = [t["exit_time"] for t in trades if t["net"] <= 0]
    quick = lambda t: any(x.date() == t["entry_time"].date() and timedelta(0) <= t["entry_time"] - x <= REENTRY
                          for x in losing_exits)
    flags = [quick(t) for t in trades]
    reentry = {"after_loss": _stats([t for t, f in zip(trades, flags) if f]),
               "other": _stats([t for t, f in zip(trades, flags) if not f])}
    running, curve = ZERO, []
    for trade in trades:
        running += trade["net"]
        curve.append({"time": trade["exit_time"], "net": running})
    return _plain({
        "schema_version": 1, "source": BROKERS[broker], "currency": "INR",
        "period": {"from": fills[0]["time"], "to": fills[-1]["time"]},
        "executed_rows": len(fills), "skipped_statuses": skipped, "warnings": list(dict.fromkeys(warnings)),
        "headline": _headline(total) if trades else "No closed trades in this file yet.",
        "total": total, "findings": _findings(trades, total, groups, reentry) if trades else [],
        "comparison": {"rows": comparison, "text": _compare_text(comparison)} if trades else None,
        "share": _share(total, groups, (fills[0]["time"], fills[-1]["time"])) if trades else None,
        "groups": groups, "reentry": reentry, "curve": curve, "trades": trades,
        "open": _holdings(open_lots), "unmatched_sales": _holdings(unmatched),
        "rates": rate_card(broker), "disclosures": [d.format(broker=BROKERS[broker]) for d in DISCLOSURES],
    })


def trades_csv(review):
    """One row per closed trade. Leading formula characters are neutralized for spreadsheets."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    columns = ("symbol", "kind", "side", "quantity", "entry_time", "entry_price", "exit_time", "exit_price", "gross",
               "charges", "net")
    writer.writerow(columns)
    for trade in review["trades"]:
        row = [trade[c] for c in columns]
        if str(row[0])[:1] in "=+-@":
            row[0] = "'" + row[0]
        writer.writerow(row)
    return out.getvalue()
