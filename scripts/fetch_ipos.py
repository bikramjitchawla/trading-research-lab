#!/usr/bin/env python3
"""Write the open-IPO list that ships with the hosted site (R30). Runs only in the deploy job, never in the app.

The key comes from IPOALERTS_KEY and is never printed or written. The plan allows 25 requests a day and one IPO per
request, so the list is fetched at most once after 10:00 and once after 15:00 in India. GitHub can start a scheduled run
late or not at all, so the workflow tries several times and a run that finds a fresh list only carries it forward.
The plan lists open IPOs only, so a closed one is kept from the previous list until its expected listing day.
IPOGURU_KEY adds a calendar from a second source: upcoming and listed IPOs, allotment dates, and open ones that the first
source misses. One request returns it all, and the free plan allows 10 a day.
A problem here never stops a deploy: the previous list is kept, or the page shows no list.
"""

import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_trading_report_card.contracts import InputError  # noqa: E402
from ai_trading_report_card.ipo import listing_day, review_ipo  # noqa: E402

API = "https://api.ipoalerts.in/ipos?status=open&limit=1&page={}"
CALENDAR = "https://www.ipoguru.in/api/v2/ipos?months=2"
LIVE = "https://trading-research-lab-jade.vercel.app/data/ipos.json"
ROUNDS = (10, 15)  # hours in India; bidding opens at 10:00
MAX_PAGES = 12  # one fetch a round stays under 25 requests a day
PAUSE = 11  # seconds; the plan allows 6 requests a minute
LIMIT = 1_000_000
KEEP = 14  # days a closed IPO stays when no listing date is known
RECENT = 30  # days a listed IPO stays
IST = timezone(timedelta(hours=5, minutes=30))
DOCUMENT_HOSTS = {"www.sebi.gov.in", "www.bseindia.com", "www.bsesme.com"}
DETAILS = ("about", "strengths", "risks", "document")  # kept for an IPO after it lists
UNOFFICIAL = re.compile(r"\bgmp\b|gr[ea]y[- ]market", re.I)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # a redirect could carry the key to another host
        return None


_open = build_opener(_NoRedirect).open


def _get(url, key=None):
    headers = {"Accept": "application/json", "User-Agent": "TradingResearchLab/0.1"}
    if key:
        headers["x-api-key"] = key
    with _open(Request(url, headers=headers), timeout=30) as reply:
        body = reply.read(LIMIT + 1)
    if len(body) > LIMIT:
        raise ValueError("reply too large")
    return json.loads(body)


def _day(value):
    return date.fromisoformat(value).isoformat() if isinstance(value, str) and len(value) == 10 else None


def _text(value, size):
    if not isinstance(value, str) or UNOFFICIAL.search(value):
        return ""
    value = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", value)).strip()
    return value if len(value) <= size else value[:size].rsplit(" ", 1)[0] + "…"


def _plain(value):
    return f"{value.normalize():f}"


def _amount(value):
    """A positive number from a number or from text such as "₹1,234.50". None when there is none."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    found = re.fullmatch(r"\s*(?:₹|Rs\.?)?\s*([\d,]+(?:\.\d+)?)\s*(?:cr(?:ore)?s?\.?)?\s*", str(value), re.I)
    number = Decimal(found[1].replace(",", "")) if found and found[1].strip(",") else None
    return number if number and 0 < number < 10_000_000 else None


def _one_lot(quantity, price, sme):
    """Shares in one lot. Above ₹2 lakh, an SME quantity is already the smallest application, which is two lots."""
    if not sme or quantity * price <= 200_000:
        return quantity
    if quantity % 2:
        raise ValueError("lot")
    return quantity // 2


def clean(item):
    """One IPO reduced to the fields the page shows. None for debt issues; ValueError when a needed field is unusable."""
    if item.get("type") == "DEBT":
        return None
    if item.get("type") not in ("EQ", "SME"):
        raise ValueError("type")
    name, slug = _text(item.get("name"), 120), item.get("slug")
    if not name or not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9-]{1,100}", slug):
        raise ValueError("name")
    prices = [Decimal(p) for p in re.findall(r"\d+(?:\.\d+)?", str(item.get("priceRange") or "").replace(",", ""))]
    quantity = item.get("minQty")
    if len(prices) not in (1, 2) or not 0 < prices[0] <= prices[-1] < 1_000_000:
        raise ValueError("price")
    if type(quantity) is not int or not 0 < quantity < 1_000_000:
        raise ValueError("lot")
    opens, closes = _day(item.get("startDate")), _day(item.get("endDate"))
    if not opens or not closes or opens > closes:
        raise ValueError("dates")
    sme = item["type"] == "SME"
    quantity = _one_lot(quantity, prices[-1], sme)
    size = re.fullmatch(r"\s*₹?\s*([\d,]+(?:\.\d+)?)\s*cr(?:ore)?s?\.?\s*", str(item.get("issueSize") or ""), re.I)
    bids = item.get("subscription") if isinstance(item.get("subscription"), dict) else {}
    times = bids.get("timesSubscribed")
    times = Decimal(str(times)) if type(times) in (int, float) and 0 <= times < 100_000 else None
    link = item.get("prospectusUrl")
    link = link if isinstance(link, str) and urlsplit(link).scheme == "https" and urlsplit(link).netloc in DOCUMENT_HOSTS else ""
    points = lambda key: [t for t in (_text(v, 400) for v in (item.get(key) or [])[:8]) if t] if isinstance(item.get(key), list) else []
    return {"id": slug, "name": name, "board": "sme" if sme else "mainboard", "price_low": _plain(prices[0]),
            "price": _plain(prices[-1]), "lot": str(quantity), "issue": _plain(Decimal(size[1].replace(",", ""))) if size else "",
            "opens": opens, "closes": closes, "lists": _day(item.get("listingDate")) or "",
            "bids": "" if times is None else str(times.quantize(Decimal("0.01"))), "about": _text(item.get("about"), 1500),
            "strengths": points("strengths"), "risks": points("risks"), "document": link}


def clean_row(row, today):
    """One IPO Guru row reduced to what the page shows. None when it isn't a share issue or has no place on the page."""
    kind, sub = str(row.get("type") or "").lower(), str(row.get("sub_type") or "")
    if re.search(r"trust|reit|debt|ncd|bond", f"{kind} {sub}", re.I) or re.search(r"withdrawn|cancel|postpone", f"{row.get('status')} {row.get('stage')}", re.I):
        return None
    if not kind.startswith(("mainboard", "sme")):
        raise ValueError("type")
    name, slug = _text(row.get("name") or row.get("display_name"), 120), row.get("slug")
    name = re.sub(r"\s+IPO$", "", name, flags=re.I)
    if not name or not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9-]{1,120}", slug):
        raise ValueError("name")
    opens, closes, lists = (_day(row.get(f"{key}_date")) for key in ("open", "close", "listing"))
    if not opens or not closes:
        return None  # not scheduled yet
    if opens > closes or (lists and lists <= closes):
        raise ValueError("dates")
    sme = kind.startswith("sme")
    high, low, lot = _amount(row.get("price_max")), _amount(row.get("price_min")), row.get("lot_size")
    issued, first = _amount(row.get("issue_price")), _amount(row.get("listing_price"))
    listed = bool(row.get("is_listed") is True and lists and lists <= today and issued and first)
    if listed and lists < (date.fromisoformat(today) - timedelta(days=RECENT)).isoformat():
        return None
    known = bool(high and type(lot) is int and 0 < lot < 1_000_000)
    if not known and opens <= today and not listed:
        raise ValueError("price")
    size, bids = _amount(row.get("issue_size")), _amount(row.get("subscription_total"))
    return {"id": f"guru-{slug}", "name": name, "board": "sme" if sme else "mainboard",
            "price_low": _plain(min(low or high, high)) if known else "", "price": _plain(high) if known else "",
            "lot": str(_one_lot(lot, high, sme)) if known else "", "issue": _plain(size) if size else "", "opens": opens, "closes": closes,
            "allots": _day(row.get("allotment_date")) or "", "lists": lists or "", "bids": str(bids.quantize(Decimal("0.01"))) if bids and bids < 100_000 else "",
            "issued": _plain(issued) if listed else "", "listed": _plain(first) if listed else "",
            "gain": str(((first - issued) * 100 / issued).quantize(Decimal("0.1"))) if listed else ""}


def fetch_calendar(key, now, get=_get):
    reply = get(CALENDAR, key)
    if reply.get("success") is not True or not isinstance(reply.get("data"), list):
        raise ValueError("unexpected reply")
    rows, skipped, today = {}, [], now.astimezone(IST).date().isoformat()
    for item in reply["data"]:
        try:
            row = clean_row(item, today)
        except (ValueError, TypeError, AttributeError, InvalidOperation) as exc:
            skipped.append(str(exc)[:20])
            continue
        if row:
            rows[row["id"]] = row
    print(f"IPO calendar: {len(reply['data'])} received, {len(rows)} kept, {len(skipped)} unusable {sorted(set(skipped))[:5]}.")
    return {"updated_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "complete": not skipped, "ipos": list(rows.values())}


def _words(name):
    name = re.sub(r"\([^)]*\)", " ", name.lower())
    return [w for w in re.findall(r"[a-z0-9]+", name) if w not in ("limited", "ltd", "the", "ipo", "and", "india")]


def same_issue(one, two):
    """Two sources name companies and pages differently. Board, bidding dates and the start of the name must all agree."""
    a, b = _words(one["name"]), _words(two["name"])
    short = min(len(a), len(b))
    return bool(short and a[:short] == b[:short] and all(one[key] == two[key] for key in ("board", "opens", "closes")))


def join(data, now):
    """Add the calendar to the list. Where both have an IPO, only the dates and the newer bids come from the calendar. Repeating this changes nothing."""
    calendar, today = data.get("calendar"), now.astimezone(IST).date().isoformat()
    ipos = [ipo for ipo in data["ipos"] if ipo.get("from") != "ipoguru"]
    for row in (calendar or {}).get("ipos", []):
        match = next((ipo for ipo in ipos if same_issue(ipo, row)), None)
        if row["listed"]:
            if match:
                row.update({key: match[key] for key in DETAILS if match.get(key)})
            ipos = [ipo for ipo in ipos if ipo is not match]
        elif match:
            match["allots"], match["lists"] = row["allots"], row["lists"] or match["lists"]
            if row["bids"] and calendar["updated_at"] >= match.get("seen", data["updated_at"]):  # its bids run ahead of the first source's
                match["bids"], match["seen"] = row["bids"], calendar["updated_at"]
        elif row["closes"] >= today or (row["lists"] or (date.fromisoformat(row["closes"]) + timedelta(days=KEEP)).isoformat()) >= today:
            shown = {key: value for key, value in row.items() if key not in ("issued", "listed", "gain")}
            ipos.append({**shown, "from": "ipoguru", "seen": calendar["updated_at"], "about": "", "strengths": [], "risks": [], "document": ""})
    data["ipos"] = sorted(ipos, key=lambda i: (i["closes"], i["name"]))
    return data


def worked_out(entry):
    """Smallest application and listing-day results from the R28 calculator. Empty when the price and lot don't fit its rules."""
    try:
        form = {key: entry[key] for key in ("board", "price", "lot")}
        groww, zerodha = (review_ipo({**form, "broker": broker}) for broker in ("groww", "zerodha"))
    except (InputError, KeyError, TypeError):
        return {"least": "", "result": []}
    return {"least": str(groww["application"]["amount"]), "result": [
        {"move": a["move"], "price": a["price"], "groww": a["net"], "zerodha": b["net"]}
        for a, b in zip(groww["listing"], zerodha["listing"], strict=True)]}


def made(row):
    """The smallest application sold at the listing price, after charges, at both brokers. Empty when the price and lot don't fit R28."""
    try:
        return {broker: float(listing_day(row["board"], row["issued"], row["lot"], row["listed"], broker)) for broker in ("groww", "zerodha")}
    except (InputError, KeyError, TypeError, ValueError):
        return {}


def keep_closed(live, new, now):
    """Add IPOs from the previous list that have closed but not yet reached their listing day, as they were last seen."""
    today, listed = now.astimezone(IST).date(), {ipo["id"] for ipo in new["ipos"]}
    for ipo in (live or {}).get("ipos", []):
        last = _day(ipo.get("lists")) or (date.fromisoformat(ipo["closes"]) + timedelta(days=KEEP)).isoformat()
        if ipo["id"] not in listed and ipo["closes"] < today.isoformat() <= last:
            new["ipos"].append({"seen": live["updated_at"], **ipo})
    return new


def fetch(key, now, get=_get, sleep=time.sleep):
    """The list of IPOs open today, one request each."""
    ipos, complete, page, total = {}, True, 1, 1
    while page <= min(total, MAX_PAGES):
        if page > 1:
            sleep(PAUSE)
        reply = get(API.format(page), key)
        total = reply["meta"]["totalPages"]
        if type(total) is not int or total < 0 or not isinstance(reply["ipos"], list):
            raise ValueError("unexpected reply")
        for item in reply["ipos"]:
            try:
                entry = clean(item)
            except (ValueError, TypeError, AttributeError, InvalidOperation):
                complete = False
                continue
            if entry and entry["closes"] >= now.astimezone(IST).date().isoformat():
                ipos[entry["id"]] = entry
        page += 1
    return {"schema_version": 1, "source": "ipoalerts", "updated_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "complete": complete and total <= MAX_PAGES, "ipos": sorted(ipos.values(), key=lambda i: (i["closes"], i["name"]))}


def due(live, now):
    """True when the live list is older than the latest round that has started today in India."""
    local = now.astimezone(IST)
    started = [hour for hour in ROUNDS if hour <= local.hour]
    if not started:
        return False
    updated = datetime.fromisoformat(live["updated_at"].replace("Z", "+00:00"))
    return updated < local.replace(hour=started[-1], minute=0, second=0, microsecond=0)


def main(argv=None, get=_get, sleep=time.sleep, now=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--fetch", action="store_true", help="ask ipoalerts for a new list if the live one is out of date")
    args = parser.parse_args(argv)
    now = now or datetime.now(timezone.utc)
    key, calendar_key = (os.environ.get(name, "").strip() for name in ("IPOALERTS_KEY", "IPOGURU_KEY"))
    problems = (URLError, OSError, ValueError, KeyError, TypeError, AttributeError)
    try:
        live = get(LIVE)
        if live["schema_version"] != 1 or not isinstance(live["ipos"], list):
            live = None
        stale = live is None or due(live, now)
    except problems:
        live, stale = None, True
    data = live
    if key and stale and (args.fetch or live is None):
        try:
            data = keep_closed(live, fetch(key, now, get, sleep), now)
        except problems as exc:
            print(f"::warning::The IPO list was not updated ({type(exc).__name__}). Keeping the previous one.")
    calendar = (live or {}).get("calendar")
    if calendar_key and data and (args.fetch or live is None):
        try:
            if calendar is None or due(calendar, now):
                before = {row["id"]: row for row in (calendar or {}).get("ipos", [])}
                calendar = fetch_calendar(calendar_key, now, get)
                for row in calendar["ipos"]:
                    row.update({key: value for key, value in before.get(row["id"], {}).items() if key in DETAILS})
        except problems as exc:
            print(f"::warning::The IPO calendar was not updated ({type(exc).__name__} {getattr(exc, 'code', '')}). Keeping the previous one.")
    if data is None:
        print("::notice::No IPO list to publish." + ("" if key else " IPOALERTS_KEY is not set."))
        return 0
    if calendar:
        data["calendar"] = calendar
        data = join(data, now)
    for ipo in data["ipos"]:
        ipo.update(worked_out(ipo))  # on every deploy, so a change in charges reaches the page
    for row in (data.get("calendar") or {}).get("ipos", []):
        if row["listed"]:
            row["made"] = made(row)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"IPO list: {len(data['ipos'])} IPOs, updated {data['updated_at']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
