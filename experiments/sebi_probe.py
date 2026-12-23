"""One-off probe, step 2: find each recent RHP's abridged prospectus and try to read the figures. Blank when unsure."""
import io
import json
import re
import time
from collections import Counter
from urllib.error import HTTPError
from urllib.parse import urljoin, quote
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser
from pypdf import PdfReader

HOST = "https://www.sebi.gov.in"
AGENT = "TradingResearchLab-access-test/0.1 (+https://github.com/bikramjitchawla/trading-research-lab)"
LISTING = HOST + "/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11"
NUM = r"\(?-?\d[\d,]*\.\d+\)?%?|\bN\.?A\.?\d?\b|\bNil\b"
LABELS = {
    "revenue": r"^(total )?revenue from operations?", "profit": r"^(restated )?(net )?(profit|\(?loss).{0,45}(tax|year|period)(?!.*before)",
    "net_worth": r"^net ?worth", "debt": r"^total borrowings?", "cash": r"operating activities", "roce": r"^(return on capital employed|roce)",
    "eps": r"^(basic )?(earnings? per|eps)"}


def get(url):
    if not rules.can_fetch(AGENT, url):
        return 0, "disallowed", b""
    time.sleep(3)
    try:
        with urlopen(Request(url, headers={"User-Agent": AGENT}), timeout=60) as r:
            return r.status, r.headers.get("Content-Type"), r.read(40_000_000)
    except HTTPError as e:
        if e.code in (401, 403, 429):
            raise SystemExit(f"STOP: refused with {e.code}")
        return e.code, "", b""
    except Exception as e:
        return None, type(e).__name__, b""


def number(t):
    t = t.replace(",", "").replace("%", "")
    if not re.search(r"\d\.", t) or t[0] in "Nn":
        return None
    return (-1 if t.startswith("(") else 1) * float(t.strip("()"))


def read(pdf):
    pages = [(p.extract_text() or "") for p in PdfReader(io.BytesIO(pdf)).pages]
    text = "\n".join(pages)
    units = Counter(re.findall(r"(?:₹|rs\.?|inr|rupees)\s*\.?(?:in|\()?\s*(million|lakh|crore)", text.lower()))
    found = {k: [] for k in LABELS}
    for page, body in enumerate(pages, 1):
        lines = [re.sub(r"\s+", " ", l).strip() for l in body.splitlines()]
        for i, line in enumerate(lines):
            clean = re.sub(r"^\d+\.? (?=[A-Za-z])", "", line)
            for key, pattern in LABELS.items():
                if not re.search(pattern, clean, re.I) or "before tax" in clean.lower() or "margin" in clean.lower():
                    continue
                joined = ""
                for extra in lines[i:i + 4]:
                    joined += " " + extra
                    values = re.findall(NUM, re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁽⁾#*^@$]", "", joined))
                    if len(values) in (3, 4):
                        found[key].append((page, [number(v) for v in values]))
                    if len(values) >= 3:
                        break
    heads = re.findall(r"(?:fiscal|fy|march 31,?|31 march,?)\s*'?(20\d\d)", text.lower())
    return len(pages), units, found, heads[:8]


status, kind, body = 0, "", b""
with urlopen(Request(HOST + "/robots.txt", headers={"User-Agent": AGENT}), timeout=40) as r:
    rules = RobotFileParser()
    rules.parse(r.read().decode().splitlines())
_, _, body = get(LISTING)
seen = []
for link in re.findall(r"href=['\"]([^'\"]*filings/public-issues/[^'\"]*)['\"]", body.decode("utf-8", "replace")):
    if link not in seen and not re.search(r"addendum|corrigendum", link) and "prospectus_" not in link.replace("red-herring-prospectus_", ""):
        seen.append(link)
print("documents", len(seen))
DONE = ("shriram", "sagar", "krishna", "supreet", "ujin", "gujarat", "mehta")
for link in seen[:22]:
    if any(word in link for word in DONE):
        continue
    name = link.rsplit("/", 1)[1].rsplit("_", 1)[0]
    status, kind, page = get(urljoin(HOST, link))
    html = page.decode("utf-8", "replace")
    pdfs = list(dict.fromkeys(re.findall(r"[^'\"=\s>]*(?:sebi_data|commondocs|attachdocs)[^'\"<>]*?\.pdf", html, re.I)))
    print(f"\n## {name} | page {status} | pdf links {len(pdfs)}")
    for p in pdfs[:4]:
        print("   ", p[:200])
    small = [p for p in pdfs if "commondocs" in p]
    if not small:
        print("   no abridged link recognised")
        continue
    url = urljoin(HOST, small[0])
    status, kind, pdf = get(quote(url, safe=":/%?=&"))
    if pdf[:4] != b"%PDF":
        print("   download", status, kind)
        continue
    try:
        pages, units, found, heads = read(pdf)
    except Exception as e:
        print("   unreadable", type(e).__name__, e)
        continue
    if sum(bool(v) for v in found.values()) < 4:
        for n, pg in enumerate(PdfReader(io.BytesIO(pdf)).pages, 1):
            ls = (pg.extract_text() or "").splitlines()
            for i, l in enumerate(ls):
                if re.search(r"net ?worth|from operat|total borrowings|disbursement|total income", l, re.I):
                    print("   >", n, " / ".join(x.strip() for x in ls[i:i + 5])[:240])
    print("   pages", pages, "units", dict(units), "years", heads)
    for key, rows in found.items():
        print(f"   {key:10}", json.dumps(rows[:3]) if rows else "-- not found")
