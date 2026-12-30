#!/usr/bin/env python3
"""Write the open-IPO list that ships with the hosted site (R30). Runs only in the deploy job, never in the app.

The key comes from IPOALERTS_KEY and is never printed or written. The plan allows 25 requests a day and one IPO per
request, so the list is fetched at most once after 10:00 and once after 15:00 in India. GitHub can start a scheduled run
late or not at all, so the workflow tries several times and a run that finds a fresh list only carries it forward.
The plan lists open IPOs only, so a closed one is kept from the previous list until its expected listing day.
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
from ai_trading_report_card.ipo import review_ipo  # noqa: E402

API = "https://api.ipoalerts.in/ipos?status=open&limit=1&page={}"
LIVE = "https://trading-research-lab-jade.vercel.app/data/ipos.json"
ROUNDS = (10, 15)  # hours in India; bidding opens at 10:00
MAX_PAGES = 12  # one fetch a round stays under 25 requests a day
PAUSE = 11  # seconds; the plan allows 6 requests a minute
LIMIT = 1_000_000
KEEP = 14  # days a closed IPO stays when no listing date is known
IST = timezone(timedelta(hours=5, minutes=30))
DOCUMENT_HOSTS = {"www.sebi.gov.in", "www.bseindia.com", "www.bsesme.com"}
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
    if sme and quantity * prices[-1] > 200_000:  # already the smallest application, which is two lots
        if quantity % 2:
            raise ValueError("lot")
        quantity //= 2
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
    key = os.environ.get("IPOALERTS_KEY", "").strip()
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
    if data is None:
        print("::notice::No IPO list to publish." + ("" if key else " IPOALERTS_KEY is not set."))
        return 0
    for ipo in data["ipos"]:
        ipo.update(worked_out(ipo))  # on every deploy, so a change in charges reaches the page
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"IPO list: {len(data['ipos'])} IPOs, updated {data['updated_at']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
