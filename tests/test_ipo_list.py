"""R30 open IPO list. Every company and figure here is made up."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
import importlib.util
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock
from urllib.error import URLError

from ai_trading_report_card.ipo import review_ipo
from ai_trading_report_card.webapp import App

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("fetch_ipos", ROOT / "scripts/fetch_ipos.py")
fetch_ipos = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch_ipos)
NOW = datetime(2026, 12, 24, 5, 17, tzinfo=timezone.utc)
KEY = "made-up-key"


def item(**change):
    return {"id": "1", "name": "Example Foods Limited", "symbol": "EXFOOD", "slug": "example-foods", "type": "EQ", "startDate": "2026-12-22",
            "endDate": "2026-12-24", "listingDate": "2026-12-30", "priceRange": "134-142", "minQty": 105, "minAmount": 14910,
            "issueSize": "400cr", "status": "open", "logo": "https://example.com/x.png", "gmp": {"value": 7},
            "prospectusUrl": "https://www.sebi.gov.in/filings/example.html", "about": "Makes snacks.",
            "strengths": ["Known brand", "GMP is strong"], "risks": ["Few customers", "Grey market interest is weak"],
            "mediaCoverageLinks": ["https://example.com"], "subscription": {"timesSubscribed": 1.0749, "noOfSharesOffered": None}, **change}


def server(items, live=None, seen=None):
    def get(url, key=None):
        if seen is not None:
            seen.append((url, key))
        if url == fetch_ipos.LIVE:
            if live is None:
                raise URLError("missing")
            return live
        page = int(re.search(r"page=(\d+)", url)[1])
        return {"meta": {"count": len(items), "totalPages": len(items), "page": page, "limit": 1}, "ipos": items[page - 1:page]}
    return get


class CleanTests(unittest.TestCase):
    def test_only_shown_fields_and_no_grey_market(self):
        out = fetch_ipos.clean(item())
        self.assertEqual(out, {"id": "example-foods", "name": "Example Foods Limited", "board": "mainboard", "price_low": "134", "price": "142",
                               "lot": "105", "issue": "400", "opens": "2026-12-22", "closes": "2026-12-24", "lists": "2026-12-30", "bids": "1.07",
                               "about": "Makes snacks.", "strengths": ["Known brand"], "risks": ["Few customers"],
                               "document": "https://www.sebi.gov.in/filings/example.html"})
        self.assertEqual(review_ipo({"broker": "groww", **{k: out[k] for k in ("price", "lot", "issue", "board")}})["application"]["amount"], 14910)

    def test_sme_quantity_can_be_one_lot_or_two(self):
        """2,400 x 108 = 2,59,200, above 2 lakh, so it is two lots. 1,200 x 108 = 1,29,600, so it is one."""
        for quantity in (2400, 1200):
            out = fetch_ipos.clean(item(type="SME", priceRange="102-108", minQty=quantity))
            self.assertEqual((out["board"], out["lot"]), ("sme", "1200"))
            self.assertEqual(review_ipo({"broker": "groww", "board": "sme", "price": out["price"], "lot": out["lot"]})["application"]["quantity"], 2400)

    def test_unusable_and_optional_fields(self):
        self.assertIsNone(fetch_ipos.clean(item(type="DEBT")))
        for change in ({"name": ""}, {"slug": "../x"}, {"priceRange": "to be decided"}, {"minQty": None}, {"minQty": True}, {"endDate": "2026-12-01"},
                       {"type": "NEW"}):
            with self.assertRaises(ValueError, msg=change):
                fetch_ipos.clean(item(**change))
        out = fetch_ipos.clean(item(priceRange="84", issueSize=None, subscription=None, strengths=None, listingDate=None, about=None,
                                    prospectusUrl="javascript:alert(1)"))
        self.assertEqual((out["price_low"], out["price"], out["issue"], out["bids"], out["strengths"], out["lists"], out["document"]),
                         ("84", "84", "", "", [], "", ""))
        for link in ("http://www.sebi.gov.in/a", "https://www.sebi.gov.in.example.com/a", "https://user@www.sebi.gov.in/a"):
            self.assertEqual(fetch_ipos.clean(item(prospectusUrl=link))["document"], "")


class RunTests(unittest.TestCase):
    def run_it(self, get, *flags, key=KEY):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict("os.environ", {"IPOALERTS_KEY": key}), redirect_stdout(io.StringIO()) as log:
            out = Path(folder) / "data/ipos.json"
            self.assertEqual(fetch_ipos.main(["--out", str(out), *flags], get, lambda s: self.waits.append(s), NOW), 0)
            text = out.read_text(encoding="utf-8") if out.exists() else ""
        self.assertNotIn(KEY, log.getvalue() + text)
        return (json.loads(text) if text else None), log.getvalue()

    def setUp(self):
        self.waits = []

    def test_scheduled_run(self):
        seen = []
        items = [item(), item(slug="old", endDate="2026-12-23"), item(type="DEBT", slug="bond"), item(slug="bad", minQty=None)]
        data, _ = self.run_it(server(items, seen=seen), "--fetch")
        self.assertEqual([i["id"] for i in data["ipos"]], ["example-foods"])
        self.assertEqual((data["complete"], data["updated_at"]), (False, "2026-12-24T05:17:00Z"))
        self.assertEqual(self.waits, [11, 11, 11])
        self.assertEqual({url.split("?")[0] for url, key in seen if key}, {"https://api.ipoalerts.in/ipos"})

    def test_daily_budget(self):
        seen = []
        data, _ = self.run_it(server([item(slug=f"ipo-{n}") for n in range(30)], seen=seen), "--fetch")
        self.assertEqual(sum(1 for _, key in seen if key), 12)
        self.assertEqual((len(data["ipos"]), data["complete"]), (12, False))
        workflow = (ROOT / ".github/workflows/deploy.yml").read_text()
        self.assertLess(len(fetch_ipos.ROUNDS) * fetch_ipos.MAX_PAGES, 25)
        # Every planned run falls after a round opens, and each round gets more than one try.
        tries = [(int(hour) * 60 + int(minute) + 330) // 60 for minutes, hour in re.findall(r"cron: '([\d,]+) (\d+) \* \* 1-5'", workflow)
                 for minute in minutes.split(",")]
        self.assertEqual(sorted(tries), [10, 10, 10, 11, 12, 13, 15, 15, 16])

    def test_one_fetch_after_each_round(self):
        """In India: 10:00 is 04:30 UTC and 15:00 is 09:30 UTC."""
        at = lambda text: datetime.fromisoformat(f"2026-12-28T{text}:00+00:00")
        for updated, now, expected in (("2026-12-26T09:49:57Z", "04:29", False), ("2026-12-26T09:49:57Z", "04:30", True),
                                       ("2026-12-28T04:38:00Z", "05:17", False), ("2026-12-28T04:38:00Z", "09:29", False),
                                       ("2026-12-28T04:38:00Z", "09:37", True), ("2026-12-28T09:38:00Z", "10:47", False)):
            self.assertEqual(fetch_ipos.due({"updated_at": updated}, at(now)), expected, (updated, now))
        fresh = {"schema_version": 1, "updated_at": "2026-12-24T04:40:00Z", "complete": True, "ipos": []}
        seen = []
        self.assertEqual(self.run_it(server([item()], fresh, seen), "--fetch")[0], fresh)
        self.assertEqual([key for _, key in seen], [None])

    def test_other_deploys_and_failures_keep_the_live_list(self):
        live = {"schema_version": 1, "updated_at": "2026-12-23T10:17:00Z", "complete": True, "ipos": []}
        seen = []
        self.assertEqual(self.run_it(server([item()], live, seen))[0], live)
        self.assertEqual([key for _, key in seen], [None])

        def broken(url, key=None):
            if key:
                raise URLError(KEY)
            return live
        data, log = self.run_it(broken, "--fetch")
        self.assertEqual(data, live)
        self.assertIn("Keeping the previous one", log)
        self.assertEqual(self.run_it(server([item()]))[0]["ipos"][0]["id"], "example-foods")  # first deploy with a key
        self.assertIsNone(self.run_it(server([item()]), "--fetch", key="")[0])

    def test_closed_ipos_stay_until_their_listing_day(self):
        old = lambda slug, **change: {**fetch_ipos.clean(item(slug=slug, **change)), "bids": "3.10"}
        live = {"schema_version": 1, "updated_at": "2026-12-23T09:40:00Z", "complete": True, "ipos": [
            old("waiting", endDate="2026-12-23"), old("lists-today", endDate="2026-12-22", listingDate="2026-12-24"),
            old("listed", endDate="2026-12-22", listingDate="2026-12-23"), old("no-date", endDate="2026-12-22", listingDate=None),
            old("example-foods"), old("withdrawn", endDate="2026-12-28")]}
        data, _ = self.run_it(server([item()], live), "--fetch")
        self.assertEqual([i["id"] for i in data["ipos"]], ["example-foods", "waiting", "lists-today", "no-date"])
        fresh, waiting = data["ipos"][:2]
        self.assertEqual((fresh["bids"], "seen" in fresh), ("1.07", False))
        self.assertEqual((waiting["bids"], waiting["seen"]), ("3.10", "2026-12-23T09:40:00Z"))
        # A later update keeps the time at which the bids were really seen.
        again = fetch_ipos.keep_closed(data, {"ipos": []}, NOW)
        self.assertEqual({i["id"]: i.get("seen") for i in again["ipos"]}["waiting"], "2026-12-23T09:40:00Z")
        ancient = {**live, "ipos": [old("no-date", startDate="2026-12-01", endDate="2026-12-09", listingDate=None)]}
        self.assertEqual(fetch_ipos.keep_closed(ancient, {"ipos": []}, NOW)["ipos"], [])

    def test_smallest_application_comes_from_the_calculator(self):
        live = {"schema_version": 1, "updated_at": "2026-12-23T10:17:00Z", "complete": True, "ipos": [
            fetch_ipos.clean(item()), fetch_ipos.clean(item(slug="small", type="SME", priceRange="102-108", minQty=2400)),
            fetch_ipos.clean(item(slug="odd", priceRange="5000", minQty=105))]}
        data, _ = self.run_it(server([], live))  # an ordinary deploy fills it in for a list that has none
        self.assertEqual([i["least"] for i in data["ipos"]], ["14910", "259200", ""])
        # The listing-day results are the R28 rows, for both brokers.
        form = {"board": "mainboard", "price": "142", "lot": "105"}
        rows = {b: json.loads(json.dumps(review_ipo({**form, "broker": b})["listing"])) for b in ("groww", "zerodha")}
        self.assertEqual(data["ipos"][0]["result"], [{"move": g["move"], "price": g["price"], "groww": g["net"], "zerodha": z["net"]}
                                                     for g, z in zip(rows["groww"], rows["zerodha"])])
        self.assertEqual(data["ipos"][2]["result"], [])

    def test_key_never_follows_a_redirect(self):
        self.assertIsNone(fetch_ipos._NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.com"))

    def test_key_is_given_to_one_step(self):
        steps = (ROOT / ".github/workflows/deploy.yml").read_text().split("      - ")
        holding = [step for step in steps if "IPOALERTS_KEY" in step]
        self.assertEqual(len(holding), 1)
        self.assertNotIn("VERCEL_TOKEN", holding[0])
        self.assertNotIn("ipoalerts", (ROOT / "scripts/build_web.py").read_text())

    def test_page_says_the_list_can_miss_an_ipo(self):
        self.assertIn("This list may not include every IPO.", (ROOT / "web/index.html").read_text())

    def test_local_app_has_no_list(self):
        self.assertEqual(App(port=8765).handle("GET", "/data/ipos.json", {"Host": "127.0.0.1:8765"})[0], 404)


if __name__ == "__main__":
    unittest.main()
