"""Read figures from an IPO's Abridged Prospectus that the person supplies (R29). On-device, no network.

A figure is returned only when its row has one value per period and every copy of that row agrees.
Anything doubtful is left out, with a reason, for the person to fill in.
"""

from collections import Counter
from decimal import Decimal, InvalidOperation
import hashlib
import io
from pathlib import Path
import re
import sys

from .contracts import InputError

WHEEL = "pypdf-7.4.2-py3-none-any.whl"
WHEEL_SHA256 = "50c057d2928b337757944aff50d9da4f72666381f9f94f3684f490f1380bd3f7"
MAX_BYTES = 20_000_000
MAX_PAGES = 80  # an Abridged Prospectus is 8 to 20 pages; the full RHP is hundreds
MAX_TEXT = 60_000
PER_CRORE = {"million": Decimal(10), "lakh": Decimal(100), "crore": Decimal(1)}

VALUE = r"\(\s?-?₹?\s?\d[\d,]*\.\d+\s?%?\s?\)\s?%?|-?₹?\s?\d[\d,]*\.\d+\s?%?|(?<![\w.])(?:N\.?\s?A\.?|Nil|NA)(?![\w])|(?<=\s)[-–](?=\s|$)"
NOTE = r"\s*(?:[\[(]\s?(?:\d{1,2}|[a-z*#^@]{1,3})\s?[\])]|\([A-Z]\s?=\s?[A-Z+ ()-]+\)|[*#^@$]|[⁰¹²³⁴⁵⁶⁷⁸⁹⁽⁾])"
UNIT = r"(?:₹|`|rs\.?|inr|rupees)\s*\.?\s*\(?(?:in\s+)?(million|lakh|crore)s?|\bin\s+(million|lakh|crore)s?\b"
NAMES = {"revenue": "Revenue", "profit": "Profit", "cash": "Operating cash flow", "net_worth": "Net worth",
         "debt": "Borrowings", "roce": "ROCE"}
LABELS = {
    "revenue": r"(?:total )?revenues? from operations?",
    "profit": r"(?:restated )?(?:net )?\(?(?:profit|loss)\)?(?:\s?[/ ]\s?\(?(?:profit|loss)\)?)?\s?(?:after tax(?:ation|es)?|for the (?:financial )?(?:year|period))"
              r"(?:[ ,/&-]|\(pat\)|for|the|financial|year|period)*",
    "net_worth": r"net ?worth",
    "debt": r"(?:total )?borrowings?(?: and lease liabilities| \(including lease liabilities\))?",
    "cash": r"(?:net )?cash (?:in|out)?-?(?:flows?|generated|used|inflows?|outflows?|provided)?[a-z ,/()-]{0,60}?operating activities|operating cash flows?",
    "roce": r"(?:return on (?:average )?capital employed|roce)(?: ?/? ?\(?roce\)?)?",
    "ronw": r"(?:return on (?:average )?net ?worth|ronw)(?: \(?ronw\)?)?",
}
TAIL = r"(?:[ ,/:–&*#^-]|\((?:[^()\d]{0,24})\)|₹|`|rs\.?|inr|in|million|lakhs?|crores?|%|per ?cent|as restated|restated)*"


def _pypdf():
    """Import the pinned copy that ships with the app, after checking it."""
    if "pypdf" not in sys.modules:
        wheel = Path(__file__).with_name("vendor") / WHEEL
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != WHEEL_SHA256:
            raise InputError("The PDF reader file has been changed, so it was not used. Reload the page.")
        sys.path.insert(0, str(wheel))
    import logging
    import pypdf
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)  # problems are reported to the person instead
    return pypdf


def _pages(data):
    if len(data) > MAX_BYTES:
        raise InputError("This file is over 20 MB. Choose the Abridged Prospectus, which is much smaller.")
    if b"%PDF-" not in data[:1024]:
        raise InputError("This is not a PDF. Choose the Abridged Prospectus PDF.")
    pypdf = _pypdf()
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise InputError("This PDF is locked. Download the Abridged Prospectus from SEBI and try again.")
        if len(reader.pages) > MAX_PAGES:
            raise InputError(f"This PDF has {len(reader.pages)} pages, so it looks like the full RHP. "
                             "Choose the Abridged Prospectus, which has about 10 to 20 pages.")
        return [(page.extract_text() or "")[:MAX_TEXT] for page in reader.pages]
    except InputError:
        raise
    except Exception:  # a damaged file can fail anywhere inside the parser
        raise InputError("This PDF could not be read. Download it again and retry.") from None


def _number(token):
    token = re.sub(r"[\s,₹%]", "", token)
    if not re.search(r"\d", token):
        return None
    negative = token.startswith("(")
    try:
        value = Decimal(token.strip("()"))
    except InvalidOperation:
        return None
    return -abs(value) if negative else value


def _clean(line):
    line = line.replace("\u00a0", " ").replace("−", "-").replace("’", "'")
    line = re.sub(r"(?<=\d)\s*,\s*(?=\d{2,3}\b)", ",", line)
    return re.sub(r"\s+", " ", line).strip()


def _row(lines, start, pattern, limit):
    """The values in a labelled row that starts at this line, or None. A label can wrap over four lines."""
    label = ""
    for index in range(start, min(start + 4, len(lines))):
        label = f"{label} {lines[index]}".strip()
        bare = re.sub(NOTE, " ", label)
        bare = re.sub(r"^\(?\d{1,2}[.)]?\s*(?=[A-Za-z])", "", re.sub(r"\s+", " ", bare)).strip()
        found = re.match(rf"(?:{pattern}){TAIL}(?=$|{VALUE})", bare, re.I)
        if not found:
            if re.search(VALUE, bare):
                return None
            continue
        rest, values, used = bare[found.end():], [], index
        if not rest.strip() and index + 1 < len(lines) and not re.match(VALUE, lines[index + 1]):
            continue  # the label runs on to the next line
        while True:
            tokens = re.findall(VALUE, f" {rest} ")
            if re.sub(VALUE, " ", f" {rest} ").strip(" |*#^₹`"):
                return values if len(values) >= 3 else None  # words after the numbers: the next row, or a sentence
            values += tokens
            used += 1
            if len(values) >= limit or used >= len(lines) or used > index + 14:
                break
            rest = re.sub(NOTE, " ", lines[used]) if not re.fullmatch(VALUE, lines[used]) else lines[used]
        return values
    return None


def _units(text):
    return [(a or b).lower() for a, b in re.findall(UNIT, text, re.I)]


def _years(lines, index):
    """The nearest three financial years printed in sequence above a row, or an empty list."""
    text = " ".join(lines[max(0, index - 40):index])
    found = re.findall(r"(?:march 31,?|31(?:st)? march,?|fiscals?(?: year)?|fy|financial years?(?: ended)?(?: march 31,?)?)\s*'?(20\d\d)",
                       text, re.I)
    found = [int(year) for year in found]
    for end in range(len(found), 2, -1):
        a, b, c = found[end - 3:end]
        if a - b == b - c and abs(a - b) == 1:
            return [a, b, c]
    return []


def _near(a, b, slack=Decimal("0.006")):
    return abs(a - b) <= max(abs(a), abs(b)) * slack


def read_pages(pages):
    """{"figures": {name: {"value", "page"}}, "year", "missing": {name: reason}} from page texts."""
    rows = {key: [] for key in LABELS}
    stub = False
    named = Counter(unit for text in pages for unit in _units(" ".join(text.split())))
    common = named.most_common(1)[0][0] if named and named.most_common(1)[0][1] >= 0.8 * sum(named.values()) else None
    for number, text in enumerate(pages, 1):
        lines = [line for line in map(_clean, text.splitlines()) if line]
        stub = stub or bool(re.search(r"(?:three|six|nine)[- ]months?|(?:june|september|december) 30|(?:june|september|december) 31", " ".join(lines), re.I))
        for index in range(len(lines)):
            for key, pattern in LABELS.items():
                row = _row(lines, index, pattern, 5)
                if key == "debt" and index and re.search(r"(?:current|term|-|and|of)$", lines[index - 1], re.I) and lines[index][:5].lower() != "total":
                    continue
                if row and len(row) <= 5:
                    tokens = row
                    percent = sum("%" in token for token in tokens)
                    if percent and key not in ("roce", "ronw"):
                        continue
                    rows[key].append({"page": number, "values": [_number(t) for t in tokens], "unit": (_units(" ".join(lines[index:index + 2])) or [None])[0] if common is None else common,
                                      "years": _years(lines, index)})
    # The summary table is the page holding most of the labels. Its width is the number of periods.
    pages_seen = Counter(row["page"] for key in ("net_worth", "debt", "revenue", "profit", "cash") for row in rows[key][:9])
    main = None
    if rows["net_worth"]:
        main = max(rows["net_worth"], key=lambda row: pages_seen[row["page"]])
    elif rows["debt"]:
        main = max(rows["debt"], key=lambda row: pages_seen[row["page"]])
    if main is None:
        raise InputError("The financial table was not found in this PDF. Check that it is the Abridged Prospectus, or type "
                         "the figures below.")
    width = len(main["values"])
    first = width - 3  # part-year columns come before three full years
    years = main["years"]
    if (first and not stub) or any(a < b for a, b in zip(years, years[1:])):
        raise InputError("The columns in this PDF are in an order the reader does not know. Type the figures below.")
    figures, missing = {}, {}

    def pick(key):
        fit = [row for row in rows[key] if len(row["values"]) == width]
        same = [row for row in fit if row["page"] == main["page"]] or fit
        if not same:
            return None, "not found"
        lead = same[0]
        now, before = lead["values"][first], lead["values"][first + 1]
        if now is None:
            return None, "not given"
        scale = 1 if key in ("roce", "ronw") else PER_CRORE.get(lead["unit"])
        if scale is None:
            return None, "unit not clear"
        for other in fit:
            factor = 1 if key in ("roce", "ronw") else PER_CRORE.get(other["unit"])
            value = other["values"][first]
            if value is not None and factor and not _near(value / factor, now / scale):
                return None, "shown with different values"
        return (now / scale, None if before is None else before / scale, lead["page"]), None

    for key in NAMES:
        got, reason = pick(key)
        if reason:
            missing[key] = reason
            continue
        figures[key] = {"value": got[0], "page": got[2]}
        if key in ("revenue", "profit") and got[1] is not None:
            figures[f"{key}_before"] = {"value": got[1], "page": got[2]}

    def drop(reason, *keys):
        for key in keys:
            if figures.pop(key, None):
                figures.pop(f"{key}_before", None)
                missing[key] = reason

    for key in ("revenue", "net_worth", "debt"):
        if key in figures and key != "net_worth" and figures[key]["value"] < 0:
            drop("negative, which can't be right", key)
    # The document's own return on net worth must match profit and net worth, on closing or average net worth.
    ratio, _ = pick("ronw")
    if ratio and "profit" in figures and "net_worth" in figures and figures["net_worth"]["value"] > 0:
        profit, worth = figures["profit"]["value"], figures["net_worth"]["value"]
        row = next(r for r in rows["net_worth"] if len(r["values"]) == width and r["page"] == figures["net_worth"]["page"])
        earlier = row["values"][first + 1]
        bases = [worth] + ([(worth + earlier * worth / row["values"][first]) / 2] if earlier else [])
        if not any(abs(profit / base * 100 - ratio[0]) <= max(Decimal("0.6"), abs(ratio[0]) * Decimal("0.03")) for base in bases if base > 0):
            drop("doesn't match the return on net worth in the same document", "profit", "net_worth")
    if "roce" in figures and abs(figures["roce"]["value"]) > 300:
        drop("too large to be right", "roce")
    return {"figures": figures, "missing": missing, "year": years[0] if years else None, "width": width, "unit": main["unit"],
            "checked": bool(ratio)}


def read_prospectus(data):
    """JSON-ready figures for the IPO form, in rupees crore, each with its page in the PDF."""
    read = read_pages(_pages(data))
    order = ("revenue", "revenue_before", "profit", "profit_before", "cash", "net_worth", "debt", "roce")
    titles = {**NAMES, "revenue_before": "Revenue, year before", "profit_before": "Profit, year before", "roce": "ROCE (%)"}
    figures = [{"name": name, "label": titles[name], "value": f"{read['figures'][name]['value'].normalize():f}",
                "page": read["figures"][name]["page"]} for name in order if name in read["figures"]]
    if not figures:
        raise InputError("No figure in this PDF was clear enough to use. Type them below.")
    year = read["year"]
    notes = [f"Latest full year: ended March {year}." if year else
             "The year was not clear. Check that these are for the latest full year.",
             "A computer read these. Compare each one with its page before you rely on it."]
    if read["missing"]:
        notes.append("Left blank: " + "; ".join(f"{NAMES[k]} ({reason})" for k, reason in read["missing"].items()) + ".")
    return {"schema_version": 1, "unit": "INR crore", "year": year, "figures": figures, "notes": notes}
