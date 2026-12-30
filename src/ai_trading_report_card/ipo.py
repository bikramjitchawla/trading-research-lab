"""Organize a person's own reading of an IPO offer document (R28). No prices, grey market data, rating or network.

Figures can be typed, or read from the person's own PDF by ipo_pdf (R29).
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
import re

from .contracts import InputError
from .trades import BROKERS, IST, _charge_pairs, _percent, _plain, rate_card, rupees

LIMIT = Decimal(10) ** 9
SME_MINIMUM = Decimal(200_000)
MOVES = (-20, -10, 0, 10, 20)
FIELDS = {  # name: (label, may be negative, whole number)
    "price": ("Issue price", False, False), "lot": ("Lot size", False, True),
    "revenue": ("Latest revenue", False, False), "revenue_before": ("Previous revenue", False, False),
    "profit": ("Latest profit", True, False), "profit_before": ("Previous profit", True, False),
    "cash": ("Operating cash flow", True, False), "net_worth": ("Net worth", True, False),
    "roce": ("ROCE", True, False), "debt": ("Borrowings", None, False), "issue": ("Total issue size", False, False),
    "ofs": ("Offer for sale", None, False), "shares": ("Shares after the issue", False, False),
    "peer_pe": ("Peer P/E", False, False), "qib": ("Institutional subscription", None, False),
    "individual": ("Individual subscription", None, False),
}
READING = {
    "promoters": ("Promoter background", "Our Promoters; Outstanding Litigation",
                  "Check their track record, open court cases, shares pledged, and deals between the company and its promoters."),
    "funds": ("Use of funds", "Objects of the Offer",
              "Check how much goes to growth, to repaying loans and to vague 'general corporate purposes'."),
    "risks": ("Business risks", "Risk Factors",
              "Check dependence on a few customers or suppliers, unpaid dues and anything that could stop the business."),
}

SOURCES = {  # point: the figures its sentence rests on
    "revenue": ("revenue", "revenue_before"), "profit": ("profit", "profit_before"), "cash": ("cash", "profit"),
    "returns": ("profit", "net_worth", "roce"), "debt": ("debt", "net_worth"),
}


def _cite(points, values, form):
    """Show the PDF page for a point while all its figures are still the ones read from the file."""
    text = _choice(form, "pdf_figures")
    if not text:
        return False
    try:
        read = {item["name"]: (Decimal(item["value"]), int(item["page"])) for item in json.loads(text[:5000])}
    except (ValueError, TypeError, KeyError, InvalidOperation):
        raise InputError("The figures from the PDF could not be used. Choose the PDF again.") from None
    used = False
    for point in points:
        used_here = [name for name in SOURCES.get(point["id"], ()) if values[name] is not None]
        if point["status"] != "open" and used_here and all(name in read and read[name][0] == values[name] for name in used_here):
            pages = sorted({read[name][1] for name in used_here})
            point["where"] = f"your PDF, page{'s' if len(pages) > 1 else ''} {' and '.join(map(str, pages))}"
            used = True
    return used


def _choice(form, key):
    return str(form.get(key) or "")


def _read(form):
    values, problems = {}, []
    for name, (label, negative, whole) in FIELDS.items():
        text = re.sub(r"[,\s₹%]", "", str(form.get(name) or ""))
        if not text:
            values[name] = None
            continue
        try:
            value = Decimal(text)
            if not value.is_finite() or abs(value) > LIMIT or (value != 0 and abs(value) < Decimal("0.0001")):
                raise ValueError
            if (whole and value != int(value)) or (negative is False and value <= 0) or (negative is None and value < 0):
                raise ValueError
        except (InvalidOperation, ValueError):
            kind = {False: "above zero", None: "zero or more", True: "a normal number, with a minus sign for a loss"}[negative]
            problems.append(f"{label} must be {'a whole number ' if whole else ''}{kind}.")
            continue
        values[name] = value
    for name in ("price", "lot"):
        if values.get(name, 0) is None:
            problems.append(f"Enter the {FIELDS[name][0].lower()}.")
    if values.get("ofs") is not None and values.get("issue") is not None and values["ofs"] > values["issue"]:
        problems.append("Offer for sale can't be larger than the total issue size.")
    if problems:
        raise InputError("\n".join(problems))
    return values


def _change(now, before):
    if now is None or before is None or before <= 0:
        return None
    return (now - before) / before


def _moved(what, change):
    if change == 0:
        return f"{what} did not change."
    return f"{what} {'grew' if change > 0 else 'fell'} {_percent(abs(change))}."


def _points(v, read):
    points = []

    def add(key, title, where, text=None, look=False):
        points.append({"id": key, "title": title, "where": where, "text": text or "Not filled in yet.",
                       "status": "open" if text is None else "look" if look else "noted"})

    money, sales = "Restated Financial Information", _change(v["revenue"], v["revenue_before"])
    add("revenue", "Revenue growth", money, None if sales is None else _moved("Revenue", sales), sales is not None and sales < 0)

    gain, text, look = _change(v["profit"], v["profit_before"]), None, False
    if v["profit"] is not None and v["profit"] <= 0:
        text, look = "The company did not make a profit in the latest year.", True
    elif gain is not None:
        text, look = _moved("Profit", gain), gain < 0
        if sales is not None and gain >= sales + Decimal("0.25") and gain > 2 * sales:
            text, look = f"{text} That is much faster than revenue. Find out why.", True
    elif v["profit"] is not None and v["profit_before"] is not None:
        text = "It moved from a loss to a profit. Check whether that came from the main business."
        look = True
    add("profit", "Profit growth", money, text, look)

    text, look, cash, profit = None, False, v["cash"], v["profit"]
    if cash is not None and cash < 0:
        text, look = "The business used up cash in its operations.", True
    elif cash is not None and profit is not None and profit > 0:
        look = cash * 2 < profit
        text = f"Operating cash was {_percent(cash / profit)} of profit." + (" Find out why profit is not arriving as cash." if look else "")
    elif cash is not None:
        text = "Operating cash flow was positive." if cash else "Operating cash flow was zero."
    add("cash", "Operating cash flow", money, text, look)

    parts, look, worth = [], False, v["net_worth"]
    if worth is not None and worth <= 0:
        parts, look = ["Net worth is not positive, so ROE has no useful meaning."], True
    elif worth is not None and profit is not None:
        roe = profit / worth
        parts, look = [f"ROE is about {_percent(roe)}, on year-end net worth."], roe < Decimal("0.1")
    if v["roce"] is not None:
        parts.append(f"ROCE is {v['roce'].normalize():f}%.")
        look = look or v["roce"] < 10
    add("returns", "ROCE and ROE", "Basis for Offer Price", " ".join(parts) or None, look)

    text, look = None, False
    if v["debt"] is not None and worth is not None:
        if v["debt"] == 0:
            text = "No borrowings entered."
        elif worth <= 0:
            text, look = "It has borrowings and no positive net worth.", True
        else:
            ratio = v["debt"] / worth
            text, look = f"Borrowings are {ratio.quantize(Decimal('0.01'))} times net worth.", ratio > 1
    add("debt", "Debt levels", "Financial Indebtedness", text, look)

    text, look = None, False
    if v["issue"] is not None and v["ofs"] is not None:
        share = v["ofs"] / v["issue"]
        look = share >= Decimal("0.5")
        text = ("All the money goes to the company." if share == 0 else
                "None of the money goes to the company. Existing owners are selling." if share == 1 else
                f"{_percent(share)} of the money goes to existing owners who are selling, not to the company.")
    add("ofs", "Fresh issue or owners selling", "The Offer", text, look)

    text, look, pe, value = None, False, None, None
    if v["shares"] is not None:
        value = v["shares"] * v["price"]  # shares in crore x rupees = rupees crore
        if profit is not None and profit > 0:
            pe = value / profit
            text = f"At this price the P/E is {pe.quantize(Decimal('0.1'))}."
            if v["peer_pe"] is not None:
                gap = pe / v["peer_pe"] - 1
                look = gap > Decimal("0.1")
                text += (" That is about the same as the peer P/E you entered." if _percent(abs(gap)) == "0%" else
                         f" That is {_percent(abs(gap))} {'above' if gap > 0 else 'below'} the peer P/E you entered.")
        elif profit is not None:
            text, look = "There is no P/E because the company made no profit.", True
    add("valuation", "Price against peers", "Basis for Offer Price", text, look)

    text = None
    if v["qib"] is not None:
        text = (f"Institutions have bid for {v['qib'].normalize():f} times their share. Most bid on the last day, so check "
                "the final figure.")
    add("qib", "Institutional subscription", "NSE or BSE bid details", text, v["qib"] is not None and v["qib"] < 1)

    for key, (title, where, ask) in READING.items():
        done = _choice(read, key) == "on"
        points.append({"id": key, "title": title, "where": where, "text": ask, "status": "noted" if done else "open"})
    return points, pe, value


def _listing(price, quantity, broker, sales=None):
    """Net result if every allotted share is sold at a listing price. An allotment itself has no trading charges."""
    rows = []
    for move, sale in sales or [(move, price * (100 + move) / 100) for move in MOVES]:
        when = datetime(2026, 1, 5, 10, tzinfo=IST)
        fill = {"key": "ipo", "side": "SELL", "quantity": quantity, "price": sale, "value": sale * quantity,
                "time": when, "bse": False, "order": "sell"}
        pair = {"sell": fill, "quantity": quantity, "kind": "delivery"}
        _charge_pairs([fill], [pair], [], broker)
        charges = sum(pair["costs"].values())
        gross = (sale - price) * quantity
        rows.append({"move": move, "price": sale, "gross": gross, "charges": charges, "net": gross - charges})
    return rows


def listing_day(board, price, lot, sale, broker):
    """What the smallest application came to, after charges, when it was sold at the actual listing price."""
    quantity = review_ipo({"board": board, "price": price, "lot": lot, "broker": broker})["application"]["quantity"]
    return _plain(_listing(Decimal(price), quantity, broker, [(None, Decimal(sale))])[0]["net"])


def _chance(times, sme):
    if times is None:
        return None
    if times <= 1:
        return "Not oversubscribed so far, so a valid application would normally get shares. This can change until bidding closes."
    odds = f"1 in {times.quantize(Decimal('0.1')).normalize():f}"
    if sme:
        return f"If this is the final figure, the chance of getting shares is about {odds} for each application."
    return (f"If this is the final figure, the chance of getting one lot is about {odds}, or somewhat better. Bidding for "
            "more lots does not improve the odds.")


def review_ipo(form):
    """Validated, JSON-ready notes on one IPO."""
    board, broker = _choice(form, "board"), _choice(form, "broker")
    if board not in ("mainboard", "sme") or broker not in BROKERS:
        raise InputError("Choose the type of IPO and a broker.")
    v = _read(form)
    sme = board == "sme"
    quantity = v["lot"] * (2 if sme else 1)
    amount = quantity * v["price"]
    if sme and amount <= SME_MINIMUM:
        raise InputError("Two lots of an SME IPO must cost more than ₹2 lakh. Check the price and lot size.")
    if not sme and amount > SME_MINIMUM:
        raise InputError("One mainboard lot can't cost more than ₹2 lakh. Check the price and lot size.")
    points, pe, value = _points(v, form)
    from_pdf = _cite(points, v, form)
    counts = {status: sum(p["status"] == status for p in points) for status in ("look", "noted", "open")}
    done = len(points) - counts["open"]
    headline = f"{done} of {len(points)} points covered."
    if counts["look"]:
        headline += f" {counts['look']} to look into."
    return _plain({
        "schema_version": 1, "currency": "INR", "board": board, "broker": BROKERS[broker], "headline": headline,
        "counts": counts, "points": points, "application": {"quantity": quantity, "amount": amount, "lots": 2 if sme else 1},
        "chance": _chance(v["individual"], sme), "pe": pe, "company_value_crore": value,
        "listing": _listing(v["price"], quantity, broker), "rates": rate_card(broker),
        "disclosures": [
            *(["Some figures were read from your PDF by a computer. Compare them with the pages shown."] if from_pdf else []),
            "This organizes numbers you entered. It is not a rating or advice to apply or stay away.",
            "'Look into' marks use simple rules of thumb. Banks, lenders and young companies often need different ones.",
            "Listing prices shown are examples, not predictions. Shares can list below the issue price.",
            f"Selling charges are estimated at {BROKERS[broker]} rates checked on 23 December 2026.",
            "Grey market premium is left out on purpose. It is unofficial, and SEBI has warned investors not to rely on it."],
    })
