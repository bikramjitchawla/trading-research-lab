"""Work out what one planned stock trade must do to cover its charges (R25). No prices, advice or network."""

from datetime import datetime, timedelta
from decimal import Decimal

from .contracts import InputError
from .trades import BROKERS, IST, _charge_pairs, _number, _percent, _plain, rate_card, rupees

PAISA = Decimal("0.01")
MIN_VALUE = Decimal(100)
MAX_VALUE = Decimal(10) ** 9


def _read(form, field, label, *, optional=False):
    text = str(form.get(field) or "").strip()
    if optional and not text:
        return None
    try:
        value = _number(text)
        if value != value.quantize(Decimal(1) if field == "quantity" else PAISA):
            raise ValueError
    except (ValueError, ArithmeticError):
        kind = "a whole number" if field == "quantity" else "a price in rupees and paise"
        raise InputError(f"{label} must be {kind} above zero.") from None
    return value


def _result(entry, exit_price, quantity, direction, kind, broker):
    """Exact money for one closed trade, using the R23 rate card."""
    start = datetime(2026, 1, 5, 10, tzinfo=IST)
    end = start + timedelta(hours=1 if kind == "intraday" else 24)
    leg = lambda side, price, when: {"key": "plan", "side": side, "quantity": quantity, "price": price,
                                     "value": price * quantity, "time": when, "bse": False, "order": side}
    buy, sell = (("BUY", entry, start), ("SELL", exit_price, end)) if direction == 1 else (
        ("BUY", exit_price, end), ("SELL", entry, start))
    pair = {"buy": leg(*buy), "sell": leg(*sell), "quantity": quantity, "kind": kind}
    _charge_pairs([pair["buy"], pair["sell"]], [pair], [], broker)
    gross = (exit_price - entry) * quantity * direction
    charges = sum(pair["costs"].values())
    return {"price": exit_price, "gross": gross, "costs": pair["costs"], "charges": charges, "net": gross - charges}


def _breakeven(entry, *rest):
    """First paisa step in the trade's favour with net at or above zero."""
    quantity, direction, kind, broker = rest
    at = lambda steps: _result(entry, entry + direction * steps * PAISA, quantity, direction, kind, broker)
    limit = int(entry / PAISA) - 1 if direction == -1 else int(entry / PAISA)
    if at(limit)["net"] < 0:
        raise InputError("Charges are larger than this trade could reasonably earn. Try a bigger trade value.")
    low, high = 0, limit
    while high - low > 1:
        middle = (low + high) // 2
        if at(middle)["net"] >= 0:
            high = middle
        else:
            low = middle
    return at(high)


def plan_trade(form):
    """Validated, JSON-ready arithmetic for one planned trade."""
    side, kind, broker = (str(form.get(k) or "") for k in ("side", "kind", "broker"))
    if side not in ("BUY", "SHORT") or kind not in ("intraday", "delivery") or broker not in BROKERS:
        raise InputError("Choose a side, a holding period and a broker.")
    if side == "SHORT" and kind == "delivery":
        raise InputError("You can't hold a short overnight in the cash market. Choose same day.")
    entry, quantity = _read(form, "entry", "Entry price"), _read(form, "quantity", "Quantity")
    stop, target = (_read(form, f, label, optional=True) for f, label in (("stop", "Stop"), ("target", "Target")))
    if not MIN_VALUE <= entry * quantity <= MAX_VALUE:
        raise InputError("Trade value must be between ₹100 and ₹100 crore.")
    direction = 1 if side == "BUY" else -1
    for price, label, sign in ((stop, "stop", -1), (target, "target", 1)):
        if price is not None and (price - entry) * direction * sign <= 0:
            where = "below" if direction * sign < 0 else "above"
            raise InputError(f"For a {'buy' if side == 'BUY' else 'short'}, the {label} must be {where} the entry price.")
    rest = (quantity, direction, kind, broker)
    breakeven = _breakeven(entry, *rest)
    at_stop = _result(entry, stop, *rest) if stop is not None else None
    at_target = _result(entry, target, *rest) if target is not None else None
    move = abs(breakeven["price"] - entry)
    text = [f"The price must {'rise' if direction == 1 else 'fall'} ₹{move:.2f} ({(move * 100 / entry).quantize(PAISA)}%) "
            "just to cover charges."]
    needed = None
    if at_target and at_target["net"] <= 0:
        text.append(f"Your target does not cover the charges. Reaching it would still lose {rupees(-at_target['net'])}.")
    elif at_target:
        text.append(f"Reaching your target makes {rupees(at_target['net'])}, after {rupees(at_target['charges'])} in charges.")
    if at_stop:
        text.append(f"Hitting your stop loses {rupees(-at_stop['net'])}, including {rupees(at_stop['charges'])} in charges.")
    if at_stop and at_target and at_target["net"] > 0:
        needed = -at_stop["net"] / (at_target["net"] - at_stop["net"])
        text.append(f"At these prices, you need to win more than {_percent(needed)} of trades like this to come out ahead.")
    return _plain({
        "schema_version": 1, "currency": "INR", "broker": BROKERS[broker], "side": side, "kind": kind, "entry": entry,
        "quantity": quantity, "value": entry * quantity, "breakeven": breakeven, "stop": at_stop, "target": at_target,
        "win_rate_needed": needed, "text": text, "rates": rate_card(broker),
        "disclosures": [f"Charges are estimated at {BROKERS[broker]} equity rates checked on 23 December 2026, for one buy "
                        "order and one sell order on NSE.",
                        "A stop can fill at a worse price, so the real loss can be larger.",
                        "This is arithmetic, not advice on whether to take the trade."],
    })
