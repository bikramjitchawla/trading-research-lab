"""One-off check: run the draft reader over recent Abridged Prospectuses. PDFs are cached, so SEBI is asked once."""
import hashlib
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError
from urllib.parse import quote, urljoin
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

sys.path.insert(0, "src")
from ai_trading_report_card.contracts import InputError
from ai_trading_report_card.ipo_pdf import _pages, _clean, read_pages

HOST = "https://www.sebi.gov.in"
AGENT = "TradingResearchLab-access-test/0.1 (+https://github.com/bikramjitchawla/trading-research-lab)"
LISTING = HOST + "/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11"
CACHE = Path("pdf-cache")


def fetch():
    def get(url):
        if rules and not rules.can_fetch(AGENT, url):
            return b""
        time.sleep(3)
        try:
            with urlopen(Request(url, headers={"User-Agent": AGENT}), timeout=60) as r:
                return r.read(40_000_000)
        except HTTPError as e:
            if e.code in (401, 403, 429):
                raise SystemExit(f"STOP: refused with {e.code}")
            return b""
    rules = None
    text = get(HOST + "/robots.txt").decode()
    rules = RobotFileParser()
    rules.parse(text.splitlines())
    links = re.findall(r"href=['\"]([^'\"]*filings/public-issues/[^'\"]*)['\"]", get(LISTING).decode("utf-8", "replace"))
    CACHE.mkdir(exist_ok=True)
    for link in list(dict.fromkeys(links))[:25]:
        if re.search("addendum|corrigendum", link):
            continue
        name = link.rsplit("/", 1)[1].rsplit("_", 1)[0]
        html = get(urljoin(HOST, link)).decode("utf-8", "replace")
        pdfs = [p for p in re.findall(r"[^'\"=\s>]*commondocs[^'\"<>]*?\.pdf", html, re.I)]
        if pdfs:
            data = get(quote(urljoin(HOST, pdfs[0]), safe=":/%?=&"))
            if data[:4] == b"%PDF":
                (CACHE / f"{name}.pdf").write_bytes(data)


if not any(CACHE.glob("*.pdf")):
    fetch()
files = sorted(CACHE.glob("*.pdf"))
print("documents", len(files))
for path in files:
    try:
        pages = _pages(path.read_bytes())
        out = read_pages(pages)
    except InputError as e:
        print(f"\n## {path.stem}\n  REFUSED {e}")
        out = {"missing": {"net_worth": "x", "debt": "x", "revenue": "x"}, "figures": {}}
    else:
        print(f"\n## {path.stem} | pages {len(pages)} width {out['width']} unit {out['unit']} FY{out['year']} ratio-check {out['checked']}")
        print("  ", "; ".join(f"{k}={v['value'].quantize(__import__('decimal').Decimal('0.001'))}@{v['page']}" for k, v in out["figures"].items()))
        print("   missing", out["missing"])
    words = {"cash": "operating", "roce": "capital employed|roce", "net_worth": "net ?worth", "debt": "total borrowing", "revenue": "from operations", "profit": "profit.*(tax|year)"}
    for key in out["missing"]:
        shown = 0
        for n, page in enumerate(pages, 1):
            lines = [l for l in map(_clean, page.splitlines()) if l]
            for i, line in enumerate(lines):
                near = " / ".join(lines[i:i + 6])
                if shown < 3 and re.match(r"\W*(?:\w+\W+){0,4}(?:" + words[key] + ")", line, re.I) and len(re.findall(r"\d\.\d", near)) >= 3 and len(line) < 130:
                    print(f"   > {key} p{n}: {near[:230]}")
                    shown += 1
