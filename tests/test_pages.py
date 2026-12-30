"""R32: pages for search engines, built from existing content."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

from support import ROOT


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pages, build_web = load("build_pages"), load("build_web")
IPO = {"id": "example-foods", "name": "Example Foods Limited", "board": "mainboard", "price_low": "134", "price": "142", "lot": "105", "issue": "400",
       "opens": "2026-12-22", "closes": "2026-12-24", "allots": "2026-12-28", "lists": "2026-12-30", "bids": "1.07", "about": "Makes snacks.", "strengths": ["Known brand"], "risks": [],
       "document": "", "least": "14910", "result": [{"move": -10, "price": 127.8, "groww": -1541.4, "zerodha": -1510.2}, {"move": 0, "price": 142, "groww": -56.5, "zerodha": -30.7}]}
DONE = {"id": "guru-done", "name": "A & B (India) Limited", "board": "sme", "price_low": "95", "price": "100", "lot": "1200", "issue": "", "opens": "2026-12-08", "closes": "2026-12-10",
        "allots": "", "lists": "2026-12-15", "bids": "", "issued": "100", "listed": "97.5", "gain": "-2.5", "made": {"groww": -6067.9, "zerodha": -6040.1}}
DATA = {"schema_version": 1, "updated_at": "2026-12-23T09:32:00Z", "complete": True, "ipos": [IPO, {**IPO, "id": "soon", "name": "Soon <b>Tools</b> Ltd", "opens": "2027-01-04", "closes": "2027-01-06",
        "price": "", "price_low": "", "lot": "", "issue": "", "allots": "", "lists": "", "bids": "", "least": "", "result": []}],
        "calendar": {"updated_at": "2026-12-23T09:33:00Z", "complete": True, "ipos": [DONE, {**DONE, "name": "Waiting Limited", "listed": ""}]}}


def words(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


class StaticPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = pages.static_pages()
        cls.html = {name: text for name, text in cls.files.items() if name.endswith(".html")}

    def test_every_page_has_its_own_address_title_and_description(self):
        self.assertEqual(len(self.html), 7 + 1 + 2 + 1 + 1)
        for pattern in (r"<title>(.*?)</title>", r'name="description" content="(.*?)"', r'rel="canonical" href="(.*?)"', r"<h1>(.*?)</h1>"):
            found = [re.findall(pattern, text) for text in self.html.values()]
            self.assertTrue(all(len(item) == 1 for item in found), pattern)
            self.assertEqual(len({item[0] for item in found}), len(self.html), pattern)
        for name, text in self.html.items():
            self.assertIn(f'href="{pages.SITE}/{name[:-5]}"', text)

    def test_links_lead_to_real_pages_or_tools(self):
        index = (ROOT / "web/index.html").read_text()
        for name, text in {**self.html, "index.html": index}.items():
            for href in re.findall(r'<a [^>]*?href="(/[^"]*)"', text):
                path, _, tool = href.partition("#")
                if tool:
                    self.assertEqual(path, "/", (name, href))
                    self.assertTrue(f'id="{tool}"' in index or tool == "replay", (name, href))
                else:
                    self.assertIn(f"{path[1:] or 'index'}.html", {**self.html, "index.html": ""}, (name, href))
            if name != "index.html":
                self.assertNotRegex(text, r'href="#')

    def test_no_inline_script_or_outside_file(self):
        for name, text in self.html.items():
            self.assertNotRegex(text, r"<script>|<style| on\w+=")
            self.assertEqual(set(re.findall(r'(?:src|rel="stylesheet" href)="([^"]+)"', text)) - {"/page.css", "/theme.js", "/try.js"}, set(), name)
            self.assertEqual("/try.js" in text, "charges-calculator" in name)

    def test_broker_pages_match_the_calculator(self):
        groww, zerodha = (words(self.files[f"{broker}-charges-calculator.html"]) for broker in ("groww", "zerodha"))
        self.assertIn("You keep ₹143.87 Charges take 28% of your ₹200 gain.", groww)
        self.assertIn("You keep ₹173.30 Charges take 13% of your ₹200 gain.", zerodha)
        self.assertIn("Charges ₹26.70", zerodha)
        for text in ("56.13", "143.87", "16.13"):
            self.assertNotIn(text, self.files["zerodha-charges-calculator.html"])
        self.assertIn('value="zerodha" checked', self.files["zerodha-charges-calculator.html"])
        self.assertEqual(self.files["zerodha-charges-calculator.html"].count("checked>"), 2)
        self.assertIn("DP charge when you sell None ₹20 for each share a day", groww)
        self.assertIn("Brokerage 0.03% an order, up to ₹20 None", zerodha)
        keep = json.loads((ROOT / "web/keep.json").read_text())["results"]["groww"]
        self.assertIn(f"₹25,000 ₹250.00 ₹{keep['intraday'][2][3]['net']:.2f} ₹{keep['delivery'][2][3]['net']:.2f}", groww)
        self.assertIn("₹25,000 ₹56.14 ₹26.73 ₹29.41 more at Groww", words(self.files["groww-vs-zerodha-charges.html"]))

    def test_sitemap_lists_every_page_once(self):
        listed = re.findall(r"<loc>(.*?)</loc>", self.files["sitemap.xml"])
        self.assertEqual(sorted(listed), sorted([f"{pages.SITE}/", *(f"{pages.SITE}/{name[:-5]}" for name in self.html)]))
        self.assertIn(f"Sitemap: {pages.SITE}/sitemap.xml", self.files["robots.txt"])


class IpoPageTests(unittest.TestCase):
    def add(self, data=DATA):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()) as log:
            site, config = build_web.build(Path(folder) / "site"), Path(folder) / "config.json"
            config.write_text('{"version": 3, "overrides": {"learn.html": {"path": "learn"}}}')
            if data is not None:
                (site / "data").mkdir()
                (site / "data/ipos.json").write_text(json.dumps(data))
            self.assertEqual(pages.main(["--site", str(site), "--config", str(config)]), 0)
            return {str(p.relative_to(site)): p.read_text() for p in [*site.glob("*.html"), *site.glob("ipo/*"), site / "sitemap.xml"]}, json.loads(config.read_text())["overrides"], log.getvalue()

    def test_pages_addresses_and_sitemap(self):
        files, overrides, _ = self.add()
        names = {"example-foods", "soon-b-tools-b", "a-and-b"}
        self.assertEqual({name[4:-5] for name in files if name.startswith("ipo/")}, names)  # one that hasn't listed yet comes only from the main list
        self.assertEqual(overrides, {"learn.html": {"path": "learn"}, **{f"ipo/{name}.html": {"path": f"ipo/{name}"} for name in names}})
        for name in names:
            self.assertIn(f"<loc>{pages.SITE}/ipo/{name}</loc><lastmod>2026-12-23</lastmod>", files["sitemap.xml"])
            self.assertIn(f'href="/ipo/{name}"', files["ipo.html"])

    def test_facts_on_an_open_and_a_listed_ipo(self):
        files, *_ = self.add()
        text = words(files["ipo/example-foods.html"])
        for part in ("Example Foods IPO", "Mainboard IPO. Bidding runs from 22 Dec to 24 December 2026, 5 pm.", "Price ₹134 to ₹142", "Smallest application ₹14,910 1 lot of 105 shares",
                     "Allotment 28 Dec", "Total bids 1.07x As of 23 December 2026, 3:02 pm", "₹142.00 (issue price) −\u2060₹56 −\u2060₹31",
                     "What the company does Makes snacks.", "Strengths Known brand", "Company summary by ipoalerts",
                     "IPO data by IPO Guru and ipoalerts"):
            self.assertIn(part, text)
        self.assertNotRegex(text, r"(?i)today|should apply")
        self.assertNotIn("Risks", text)  # this made-up company has none
        done = words(files["ipo/a-and-b.html"])
        self.assertIn("A &amp; B (India) listed on 15 December 2026 at ₹97.5, 2.5% below its issue price.", done)
        self.assertNotRegex(done, r"Before you apply|What the company does")
        self.assertIn("Smallest application lost ₹6,068 Sold at the listing price at Groww, after charges", done)

    def test_names_are_text_and_missing_facts_are_left_out(self):
        files, *_ = self.add()
        page = files["ipo/soon-b-tools-b.html"]
        self.assertNotIn("<b>Tools", page + files["ipo.html"])
        self.assertNotRegex(words(page), r"None|Price|Smallest|allotment is")

    def test_problems_never_stop_a_deploy(self):
        files, overrides, log = self.add(None)
        self.assertIn("isn’t available right now", files["ipo.html"])
        self.assertIn("No IPO list", log)
        files, _, log = self.add({**DATA, "ipos": [{**IPO, "closes": "soon"}, IPO | {"name": "Fine Limited"}]})
        self.assertIn("ipo/fine.html", files)
        self.assertIn("No page for one IPO (ValueError)", log)
        self.assertNotIn("example-foods", files["ipo.html"] + files["sitemap.xml"])
        self.assertIn("were not written", self.add({"ipos": 3})[2])

    def test_the_deploy_job_writes_them_without_secrets(self):
        steps = (ROOT / ".github/workflows/deploy.yml").read_text().split("      - ")
        order = [next(i for i, step in enumerate(steps) if step.startswith(f"name: {name}\n")) for name in ("Add the IPO list", "Add the IPO pages", "Deploy")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("secrets.", steps[order[1]].replace("steps.secrets.", ""))

    def test_the_local_app_has_no_links_to_them(self):
        from ai_trading_report_card import local_ui
        self.assertNotIn("Popular pages", local_ui.home("token"))
