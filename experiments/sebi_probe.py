"""One-off probe. Reads robots.txt first and fetches nothing it disallows. Stops at a refusal; never retries around one."""
import io
import re
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

HOST = "https://www.sebi.gov.in"
AGENT = "TradingResearchLab-access-test/0.1 (+https://github.com/bikramjitchawla/trading-research-lab)"
BASE = HOST + "/sebi_data/commondocs/dec-2026/"
LISTING = HOST + "/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11"
DOCS = {"supreet": "Supreet%20Chemicals%20Limited_AP_p.pdf", "krishna": "KBL_Annexure%20II_Abridged%20Prospectus_p.pdf",
        "sagar": "Sagar%20Defence%20Engineering%20Limite%20-%20AP_p.pdf"}
WORDS = r"revenue from operations|profit.{0,25}(tax|year|period)|net worth|total borrowings|operating activities|ROCE|capital employed|earnings per"


def get(url):
    try:
        with urlopen(Request(url, headers={"User-Agent": AGENT}), timeout=40) as r:
            return r.status, r.headers.get("Content-Type"), r.read(20_000_000)
    except HTTPError as e:
        return e.code, e.headers.get("Content-Type"), b""
    except Exception as e:
        return None, type(e).__name__ + ": " + str(e)[:150], b""


status, kind, body = get(HOST + "/robots.txt")
print("robots.txt", status, kind, len(body))
print(body[:3000].decode("utf-8", "replace"))
rules = RobotFileParser()
if status == 200 and "html" not in (kind or ""):
    rules.parse(body.decode("utf-8", "replace").splitlines())
elif status == 404:
    rules.parse([])
else:
    raise SystemExit("STOP: could not read the robots rules, so nothing else was fetched.")

for name, url in {"listing": LISTING, **{k: BASE + v for k, v in DOCS.items()}}.items():
    if not rules.can_fetch(AGENT, url):
        print("\n##", name, "DISALLOWED by robots.txt, skipped")
        continue
    time.sleep(5)
    status, kind, body = get(url)
    print("\n##", name, status, kind, len(body))
    if status in (401, 403, 429):
        raise SystemExit("STOP: refused.")
    if name == "listing":
        text = body.decode("utf-8", "replace")
        for link, title in re.findall(r"href=['\"]([^'\"]*filings/public-issues[^'\"]*)['\"][^>]*>([^<]*)", text)[:25]:
            print(link, "|", title.strip())
    elif body[:4] == b"%PDF":
        from pypdf import PdfReader
        pages = PdfReader(io.BytesIO(body)).pages
        print("pages", len(pages))
        for number, page in enumerate(pages, 1):
            lines = (page.extract_text() or "").splitlines()
            for i, line in enumerate(lines):
                if re.search(WORDS, line, re.I) and re.search(r"\d[\d,]*\.\d\d", " ".join(lines[i:i + 3])):
                    print(number, "|", " / ".join(x.strip() for x in lines[i:i + 3])[:260])
