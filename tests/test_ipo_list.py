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


def row(**change):
    """One IPO Guru calendar row, in the documented format."""
    return {"slug": "example-foods-ipo", "name": "Example Foods Ltd. IPO", "display_name": "Example Foods", "type": "Mainboard", "sub_type": "Equity",
            "status": "Open", "stage": "open", "dates_tba": False, "is_listed": False, "open_date": "2026-12-22", "close_date": "2026-12-24",
            "allotment_date": "2026-12-28", "listing_date": "2026-12-30", "price_min": 134, "price_max": 142, "issue_price": "142", "issue_size": "400.00",
            "lot_size": 105, "min_investment": 14910, "subscription_total": "1.20", "listing_price": None, "cmp": "9", "gmp": 7, **change}


class CalendarTests(unittest.TestCase):
    """R30: the second source. All companies are made up."""
    TODAY = "2026-12-24"

    def clean(self, **change):
        return fetch_ipos.clean_row(row(**change), self.TODAY)

    def test_only_shown_fields(self):
        self.assertEqual(self.clean(), {"id": "guru-example-foods-ipo", "name": "Example Foods Ltd.", "board": "mainboard", "price_low": "134", "price": "142",
                                        "lot": "105", "issue": "400", "opens": "2026-12-22", "closes": "2026-12-24", "allots": "2026-12-28", "lists": "2026-12-30",
                                        "bids": "1.20", "issued": "", "listed": "", "gain": ""})
        self.assertEqual(self.clean(type="SME", price_max=108, price_min=102, lot_size=2400)["lot"], "1200")
        self.assertEqual(self.clean(type="SME", price_max=108, price_min=102, lot_size=1200)["lot"], "1200")

    def test_listing_gain_is_worked_out_from_the_two_prices(self):
        """Issued at 142 and listed at 149.10, so +5.0%. At 113.60 it is −20.0%."""
        past = {"is_listed": True, "open_date": "2026-12-10", "close_date": "2026-12-14", "listing_date": "2026-12-17"}
        out = self.clean(**past, listing_price="₹149.10", listing_gain_percent=99)
        self.assertEqual((out["issued"], out["listed"], out["gain"]), ("142", "149.1", "5.0"))
        self.assertEqual(self.clean(**past, listing_price="113.60")["gain"], "-20.0")
        self.assertEqual(self.clean(**past, listing_price=None)["gain"], "")
        self.assertIsNone(self.clean(**{**past, "open_date": "2026-11-01", "close_date": "2026-11-04", "listing_date": "2026-11-09"}, listing_price="150"))

    def test_skips_what_has_no_place_or_cannot_be_trusted(self):
        for change in ({"open_date": None}, {"sub_type": "InvIT Trust"}, {"type": "Debt"}, {"status": "Withdrawn"}):
            self.assertIsNone(self.clean(**change), change)
        for change in ({"type": "New"}, {"name": None, "display_name": ""}, {"slug": "../x"}, {"close_date": "2026-12-01"}, {"listing_date": "2026-12-23"},
                       {"price_max": None}, {"lot_size": 0}, {"lot_size": True}, {"price_max": "to be decided"}):
            with self.assertRaises(ValueError, msg=change):
                self.clean(**change)
        # An upcoming IPO can be shown before its price is known.
        soon = self.clean(open_date="2026-12-29", close_date="2026-12-31", allotment_date=None, listing_date=None, price_min=None, price_max=None, lot_size=None)
        self.assertEqual((soon["price"], soon["lot"], soon["lists"]), ("", "", ""))

    def run_it(self, rows, live=None, items=None, keys=None, reply=None):
        seen = []
        first = server([item()] if items is None else items, live, seen)

        def get(url, key=None):
            if url != fetch_ipos.CALENDAR:
                return first(url, key)
            seen.append((url, key))
            if isinstance(reply, Exception):
                raise reply
            return reply or {"success": True, "plan": "free", "count": len(rows), "data": rows}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", keys or {"IPOALERTS_KEY": KEY, "IPOGURU_KEY": "second-key"}):
            out, log = Path(tmp) / "ipos.json", io.StringIO()
            with redirect_stdout(log):
                self.assertEqual(fetch_ipos.main(["--out", str(out), "--fetch"], get=get, sleep=lambda s: None, now=NOW), 0)
            self.assertNotIn("second-key", log.getvalue() + out.read_text())
            return json.loads(out.read_text()), seen, log.getvalue()

    ROWS = [row(), row(slug="extra", name="Extra Tools (India) Limited", type="SME", price_min=60, price_max=63, lot_size=2000, subscription_total="2.5"),
            row(slug="soon", name="Soon Limited", open_date="2026-12-29", close_date="2026-12-31", listing_date="2027-01-05", allotment_date="2027-01-01"),
            row(slug="done", name="Done Limited", is_listed=True, open_date="2026-12-10", close_date="2026-12-14", listing_date="2026-12-17", listing_price="150"),
            row(slug="bad", name="Bad Limited", lot_size=None)]

    def test_adds_missing_ipos_and_allotment_dates(self):
        data, seen, log = self.run_it(self.ROWS)
        self.assertEqual([i["id"] for i in data["ipos"]], ["example-foods", "guru-extra", "guru-soon"])
        first, extra, _ = data["ipos"]
        self.assertEqual((first["allots"], first["about"]), ("2026-12-28", "Makes snacks."))
        self.assertEqual((first["bids"], first["seen"]), ("1.20", data["calendar"]["updated_at"]))
        older = json.loads(json.dumps(data))
        older["calendar"]["updated_at"], older["ipos"][0]["bids"] = "2026-12-23T10:00:00Z", "3.00"
        self.assertEqual(fetch_ipos.join(older, NOW)["ipos"][0]["bids"], "3.00")  # an old calendar never replaces newer bids
        self.assertEqual((extra["least"], extra["from"], extra["seen"]), ("252000", "ipoguru", data["calendar"]["updated_at"]))
        self.assertEqual([i["id"] for i in data["calendar"]["ipos"] if i["listed"]], ["guru-done"])
        self.assertIn("5 received, 4 kept, 1 unusable ['price']", log)
        # Each key goes to its own service only, and one request is enough.
        self.assertEqual([k for u, k in seen if u == fetch_ipos.CALENDAR], ["second-key"])
        self.assertTrue(all(k in (None, KEY) for u, k in seen if u != fetch_ipos.CALENDAR))
        self.assertNotIn("gmp", json.dumps(data).lower())
        # A later deploy with both lists still fresh asks nobody and changes nothing.
        again, seen, _ = self.run_it([], live=json.loads(json.dumps(data)))
        self.assertEqual((again, len(seen)), (data, 1))

    def test_a_listed_ipo_leaves_the_closed_group(self):
        closed = fetch_ipos.clean(item(startDate="2026-12-15", endDate="2026-12-17", listingDate="2026-12-24"))
        live = {"schema_version": 1, "updated_at": "2026-12-23T09:40:00Z", "complete": True, "ipos": [closed]}
        rows = [row(open_date="2026-12-15", close_date="2026-12-17", allotment_date="2026-12-18", listing_date="2026-12-24", is_listed=True, listing_price="150")]
        self.assertEqual([i["id"] for i in self.run_it(rows, live, items=[])[0]["ipos"]], [])

    def test_company_details_stay_after_listing(self):
        closed = fetch_ipos.clean(item(startDate="2026-12-15", endDate="2026-12-17", listingDate="2026-12-24"))
        live = {"schema_version": 1, "updated_at": "2026-12-23T09:40:00Z", "complete": True, "ipos": [closed]}
        rows = [row(open_date="2026-12-15", close_date="2026-12-17", allotment_date="2026-12-18", listing_date="2026-12-24", is_listed=True, listing_price="150")]
        first = self.run_it(rows, live, items=[])[0]
        done = first["calendar"]["ipos"][0]
        self.assertEqual((done["about"], done["strengths"]), ("Makes snacks.", ["Known brand"]))
        # A later calendar has no summary of its own, so the kept one moves on to it.
        first["updated_at"] = first["calendar"]["updated_at"] = "2026-12-23T10:00:00Z"
        self.assertEqual(self.run_it(rows, first, items=[])[0]["calendar"]["ipos"][0]["about"], "Makes snacks.")

    def test_what_the_smallest_application_made(self):
        """105 x (150 - 142) = 840 before charges. STT is 0.1% of 15,750 = 15.75. Groww's brokerage is 0.1% = 15.75, and its DP charge is 20."""
        data, *_ = self.run_it(self.ROWS)
        done = next(i for i in data["calendar"]["ipos"] if i["listed"])
        self.assertEqual((done["lot"], done["issued"], done["listed"]), ("105", "142", "150"))
        other = 15750 * (0.0000297 + 0.000001)  # NSE and SEBI fees, which also carry GST
        expected = 840 - 15.75 - 15.75 - 20 - other - 15750 * 0.000001 - 0.18 * (15.75 + 20 + other)
        self.assertAlmostEqual(done["made"]["groww"], expected, 2)
        self.assertGreater(done["made"]["zerodha"], done["made"]["groww"])
        self.assertEqual(fetch_ipos.made({**done, "lot": ""}), {})

    def test_different_companies_are_not_joined(self):
        one = {"name": "Shree Foods Limited", "board": "sme", "opens": "2026-12-22", "closes": "2026-12-24"}
        self.assertTrue(fetch_ipos.same_issue(one, {**one, "name": "Shree Foods (India) Ltd"}))
        for change in ({"name": "Shree Tools Limited"}, {"board": "mainboard"}, {"closes": "2026-12-26"}, {"name": "Limited"}):
            self.assertFalse(fetch_ipos.same_issue(one, {**one, **change}), change)

    def test_a_problem_keeps_the_first_list_and_the_old_calendar(self):
        data, *_ = self.run_it(self.ROWS)
        stale = {**json.loads(json.dumps(data)), "updated_at": "2026-12-23T10:00:00Z"}
        stale["calendar"]["updated_at"] = "2026-12-23T10:00:00Z"
        for reply in (URLError("down"), {"success": False, "error": "daily_quota_reached"}):
            out, _, log = self.run_it([], live=json.loads(json.dumps(stale)), reply=reply)
            self.assertEqual((len(out["ipos"]), out["calendar"]["updated_at"]), (3, "2026-12-23T10:00:00Z"))
            self.assertIn("calendar was not updated", log)
        alone, seen, _ = self.run_it(self.ROWS, keys={"IPOALERTS_KEY": KEY, "IPOGURU_KEY": ""})
        self.assertNotIn("calendar", alone)
        self.assertNotIn(fetch_ipos.CALENDAR, [u for u, _ in seen])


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
