#!/usr/bin/env python3
"""Write the pages people can find through a search engine (R32).

    python3 scripts/build_pages.py --site .vercel/output/static --config .vercel/output/config.json

build_web.py calls static_pages() for the calculators, the lessons, robots.txt and the sitemap. The command above runs in the
deploy job once data/ipos.json is there, and adds the IPO pages. Every page is plain HTML, so nothing is fetched to read it.
Lessons, styles and the sliders come from web/index.html, and amounts come from the calculators, so no text or figure is kept twice.
"""

import argparse
from datetime import date, datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://trading-research-lab-jade.vercel.app"
IST = timezone(timedelta(hours=5, minutes=30))
LESSONS = {  # section in index.html: (address, title, description)
    "charges": ("what-a-share-trade-costs", "Brokerage, STT and other charges on a share trade in India",
                "Every charge on an intraday and a delivery trade at Groww and Zerodha, with one trade worked out both ways."),
    "breakeven": ("breakeven-and-trade-size", "Breakeven price: how far a share must move to cover charges",
                  "Why small trades need a bigger move to break even, with the rise needed at Groww and Zerodha by trade size."),
    "winrate": ("win-rate-and-average-win", "Win rate and average win: why winning often can still lose money",
                "How the size of your wins and losses decides the win rate you need, with a worked example."),
    "stops": ("stop-loss-gaps-and-slippage", "Stop loss orders, gaps and slippage",
              "What a stop loss order can and can’t do, and how to size a trade around it."),
    "backtest": ("how-to-read-a-backtest", "How to read a backtest: six questions to ask",
                 "Six checks to make before you believe a backtest result."),
    "ipo": ("how-to-read-an-ipo-document", "How to read an IPO document (RHP)",
            "Where to look in an IPO’s offer document, and what the main terms mean."),
    "terms": ("glossary", "Trading and IPO terms, in plain words", "Short definitions of common share market and IPO terms."),
}
CALCULATORS = {
    "groww-charges-calculator": ("groww", "Groww charges calculator: intraday and delivery",
                                 "See what brokerage, STT and other charges leave you on a Groww intraday or delivery trade. Free, with no login."),
    "zerodha-charges-calculator": ("zerodha", "Zerodha charges calculator: intraday and delivery",
                                   "See what brokerage, STT and other charges leave you on a Zerodha intraday or delivery trade. Free, with no login."),
}
COMPARE = ("groww-vs-zerodha-charges", "Groww vs Zerodha: charges on the same trade",
           "Intraday and delivery charges at Groww and Zerodha for the same trades, from ₹5,000 to ₹5 lakh.")
IPOS = ("ipo", "IPO list: open, upcoming and recently listed IPOs",
        "Open and upcoming IPOs in India with dates, price band, lot size, smallest application and total bids.")


# -- pieces ----------------------------------------------------------------------------

def _index():
    return (ROOT / "web" / "index.html").read_text(encoding="utf-8")


def _section(page, name):
    start = page.index(f'<section class="panel prose lesson" id="learn-{name}" hidden>')
    return page[page.index("\n", start) + 1:page.index("</section>", start)]


def styles():
    page = _index()
    return page[page.index("<style>") + 7:page.index("</style>")].strip() + "\n"


def _links(html):
    """Links inside the app become addresses of their own page, or open the tool on the home page."""
    def swap(match):
        name = match.group(1)
        if name == "learn":
            return 'href="/learn"'
        if name.startswith("learn-"):
            return f'href="/learn/{LESSONS[name[6:]][0]}"'
        return f'href="/#{name}"'
    return re.sub(r'href="#([\w-]+)"', swap, html)


def shell(path, title, description, body, script=""):
    logo = re.search(r'<button id="home"[^>]*>(<svg.*?</svg>)', _index(), re.S).group(1)
    toggle = re.search(r'<button type="button" id="theme".*?</button>', _index(), re.S).group(0)
    current = lambda name: ' aria-current="page"' if path.split("/")[0] == name else ""
    menu = "".join(f'<a href="{href}"{current(name)}>{text}</a>\n' for name, href, text in (
        ("trades", "/#trades", "Trades"), ("plan", "/#plan", "Calculator"), ("backtest", "/#backtest", "Backtest"),
        ("ipo", "/ipo", "IPOs"), ("replay", "/#replay", "Replay"), ("learn", "/learn", "Learn")))
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="color-scheme" content="light dark">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} | Trading Research Lab</title>
<meta name="description" content="{escape(description)}">
<link rel="canonical" href="{SITE}/{path}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Trading Research Lab">
<meta property="og:title" content="{escape(title)}">
<meta property="og:description" content="{escape(description)}">
<meta property="og:url" content="{SITE}/{path}">
<meta property="og:image" content="{SITE}/og.png">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/page.css">
<script src="/theme.js"></script>{script}
</head>
<body>
<header><div class="bar">
<a id="home" href="/" aria-label="Trading Research Lab home">{logo}Trading Research Lab</a>
<nav id="menu" aria-label="Tools">
{menu}</nav>
{toggle}
</div></header>
<main>
{body}</main>
<footer class="soft"><div class="cols">
<div><h2>Trading Research Lab</h2><p>Trade analysis for Indian equity investors.</p></div>
{footer_links()}
<nav aria-label="Information"><a href="/learn">Learn</a><a href="/#mcp">Use in AI apps</a><a href="/#about">About</a><a href="/#privacy">Privacy</a><a href="/#terms">Terms</a></nav>
</div><div class="legal"><p>For research and learning only. This is not investment advice, and past results don’t predict future ones.</p></div></footer>
</body>
</html>
'''


def footer_links():
    links = [*((f"/{path}", f"{path.split('-')[0].capitalize()} charges") for path in CALCULATORS), (f"/{COMPARE[0]}", "Groww vs Zerodha"), ("/ipo", "IPO list")]
    return '<nav aria-label="Popular pages">' + "".join(f'<a href="{href}">{text}</a>' for href, text in links) + "</nav>"


def table(label, headers, rows, kind="table"):
    head = "".join(f'<th scope="col">{escape(text)}</th>' for text in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row) + "</tr>\n" for row in rows)
    return f'<div class="{kind}" tabindex="0" role="region" aria-label="{escape(label)}"><table><thead><tr>{head}</tr></thead>\n<tbody>{body}</tbody></table></div>\n'


def money(value, digits=2):
    """Indian digit grouping, with paise below ₹1,000 as on the home page."""
    amount = f"{abs(value):.{digits}f}" if abs(value) < 1000 else f"{abs(value):.0f}"
    whole, _, paise = amount.partition(".")
    if len(whole) > 3:
        whole = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", whole[:-3]) + "," + whole[-3:]
    paise = "" if paise.strip("0") == "" and digits == 0 else paise
    return ("−\u2060" if value < 0 else "") + "₹" + whole + (f".{paise}" if paise else "")


# -- lessons and calculators -----------------------------------------------------------

def _lesson(page, name):
    path, title, description = LESSONS[name]
    part = _links(_section(page, name))
    part = re.sub(r'<h2 tabindex="-1">.*?</h2>', f"<h1>{escape(title)}</h1>", part, count=1)
    return shell(f"learn/{path}", title, description, f'<article class="panel prose lesson page">\n{part}</article>\n')


def _learn(page):
    start = page.index('<section class="panel prose" id="learn" hidden>')
    part = _links(page[page.index("\n", start) + 1:page.index("</section>", start)]).replace('<h2 tabindex="-1">Learn</h2>', "<h1>Learn about trading costs, results and IPOs</h1>")
    return shell("learn", "Learn about trading costs, results and IPOs", "Short, free lessons on share trading charges, breakeven, stops, backtests and IPO documents.",
                 f'<article class="panel prose page">\n{part}</article>\n')


def _sliders(page, broker, keep):
    """The home page sliders, starting at this broker."""
    start = page.index('<section class="try"')
    part = page[start:page.index("</section>", start) + 10]
    if broker != "groww":
        old, new = (keep["results"][name]["intraday"][2][2] for name in ("groww", broker))
        swaps = [(f"{old['net']:.2f}", f"{new['net']:.2f}"), (f"{old['charges']:.2f}", f"{new['charges']:.2f}"), (f"take {old['share']}%", f"take {new['share']}%"),
                 (f"Brokerage ₹{old['costs']['brokerage']:.2f}", f"Brokerage ₹{new['costs']['brokerage']:.2f}"), (f"fees ₹{old['costs']['taxes']:.2f}", f"fees ₹{new['costs']['taxes']:.2f}"),
                 ("width:71.935%", f"width:{100 * new['net'] / new['gross']:.3f}%"), ("width:28.065%", f"width:{100 * new['charges'] / new['gross']:.3f}%"), ('value="groww" checked', 'value="groww"'), (f'value="{broker}"', f'value="{broker}" checked')]
        for before, after in swaps:
            if before not in part:
                raise ValueError(f"the home page example changed: {before}")
            part = part.replace(before, after)
    return _links(part)


def _calculator(page, path, keep):
    broker, title, description = CALCULATORS[path]
    name, other = ("Groww", "Zerodha") if broker == "groww" else ("Zerodha", "Groww")
    rates = page[page.index('<div class="table wrap"', page.index('id="learn-charges"')):]
    rates = rates[:rates.index("</table></div>") + 14]
    rates = re.sub(rf"<tr><td>Brokerage, {other}</td>.*?</tr>\n", "", rates).replace(f"Brokerage, {name}", "Brokerage")
    rates = re.sub(r"(₹\d+) at Groww, (₹\d+) at Zerodha,", r"\1" if broker == "groww" else r"\2", rates)
    if other in rates:
        raise ValueError("the rate table changed")
    kinds, rise = keep["results"][broker], keep["rises"].index(1)
    rows = [[money(value, 0), money(kinds["intraday"][i][rise]["gross"]), money(kinds["intraday"][i][rise]["net"]), money(kinds["delivery"][i][rise]["net"])] for i, value in enumerate(keep["values"])]
    checked = re.search(r"Rates were checked on [^.]*?\.", page).group(0)
    body = f'''<div class="hero"><div class="pitch">
<h1>{name} charges calculator</h1>
<p>Brokerage, taxes and fees come out of every trade. Move the sliders to see what you keep at {name}.</p>
</div>
{_sliders(page, broker, keep)}
<div class="begin"><div class="actions"><a class="button" href="/#plan">Use your own prices</a></div>
<p class="hint">Free to use, with no account.</p></div>
</div>
<article class="panel prose lesson page">
<h2>What {name} trades cost</h2>
{rates}
<p class="privacy">{checked} Your contract note shows the exact amounts.</p>
<h2>What you keep when a ₹250 share rises 1%</h2>
{table(f"What you keep at {name} by trade value", ["You buy", "Gain", "Keep, intraday", "Keep, delivery"], rows)}
<p>Most charges depend on the value you trade, so you pay them on losing trades too. <a href="/learn/{LESSONS["charges"][0]}">See how each charge works</a>.</p>
<p>Already traded? <a href="/#trades">Add your {name} file</a> to see what charges took from your own trades. It stays on your device.</p>
<p class="more"><a href="/{COMPARE[0]}">Groww vs Zerodha charges</a><a href="/learn/{LESSONS["breakeven"][0]}">Breakeven and trade size</a></p>
</article>
'''
    return shell(path, title, description, body, '\n<script src="/try.js" defer></script>')


def _compare(page, keep):
    path, title, description = COMPARE
    rise, parts = keep["rises"].index(1), []
    for kind in ("intraday", "delivery"):
        rows = []
        for i, value in enumerate(keep["values"]):
            one, two = (keep["results"][broker][kind][i][rise]["charges"] for broker in ("groww", "zerodha"))
            gap = round(one - two, 2)
            rows.append([money(value, 0), money(one), money(two), "Same" if abs(gap) < .01 else f"{money(abs(gap))} {'more' if gap > 0 else 'less'} at Groww"])
        parts.append(f"<h2>{kind.capitalize()} trades</h2>\n" + table(f"{kind.capitalize()} charges by trade value", ["You buy", "Groww", "Zerodha", "Difference"], rows))
    rates = page[page.index('<div class="table wrap"', page.index('id="learn-charges"')):]
    checked = re.search(r"Rates were checked on [^.]*?\.", page).group(0)
    body = f'''<article class="panel prose lesson page">
<h1>{escape(title)}</h1>
<p>These are the total charges for buying a ₹250 share on NSE and selling it 1% higher, with one order each way.</p>
{"".join(parts)}
<h2>Where the difference comes from</h2>
{rates[:rates.index("</table></div>") + 14]}
<p class="privacy">{checked} Account fees, offers and service aren’t included, and this doesn’t recommend a broker.</p>
<p>Try other prices: <a href="/groww-charges-calculator">Groww charges calculator</a> or <a href="/zerodha-charges-calculator">Zerodha charges calculator</a>.</p>
</article>
'''
    return shell(path, title, description, body)


def static_pages():
    """Every page that needs no IPO data: {file: text}."""
    page, keep = _index(), json.loads((ROOT / "web" / "keep.json").read_text())
    files = {f"learn/{LESSONS[name][0]}.html": _lesson(page, name) for name in LESSONS}
    files["learn.html"] = _learn(page)
    files |= {f"{path}.html": _calculator(page, path, keep) for path in CALCULATORS}
    files[f"{COMPARE[0]}.html"] = _compare(page, keep)
    files["ipo.html"] = ipo_list(None)  # replaced in the deploy job when a list is there
    files["page.css"] = styles()
    files["robots.txt"] = f"User-agent: *\nAllow: /\nDisallow: /py/\nDisallow: /examples/\n\nSitemap: {SITE}/sitemap.xml\n"
    files["sitemap.xml"] = sitemap()
    return files


def sitemap(ipos=(), changed=""):
    paths = [("", ""), *((path, "") for path in CALCULATORS), (COMPARE[0], ""), ("ipo", changed), ("learn", ""), *((f"learn/{item[0]}", "") for item in LESSONS.values()),
             *((f"ipo/{slug}", changed) for slug in ipos)]
    lines = "".join(f"<url><loc>{SITE}/{path}</loc>{f'<lastmod>{day}</lastmod>' if day else ''}</url>\n" for path, day in paths)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{lines}</urlset>\n'


# -- IPOs ------------------------------------------------------------------------------

def _short(name):
    return re.sub(r"\s+(limited|ltd\.?)$", "", name.strip(), flags=re.I)


def _initials(name):
    return "".join(word[0] for word in re.findall(r"[^\W_]+", name)[:2]).upper()


def slug(name):
    """The same address from both sources, before and after listing."""
    plain = _short(re.sub(r"\([^)]*\)", " ", name)).lower().replace("&", " and ")
    return "-".join(re.findall(r"[a-z0-9]+", plain))[:80].strip("-")


def _day(text):
    value = date.fromisoformat(text)
    return f"{value.day} {value:%B %Y}"


def _brief(text):
    value = date.fromisoformat(text)
    return f"{value.day} {value:%b}"


def bars(rows):
    """Losses to the left of a line and gains to the right, as in the app."""
    high, low = max(0, *(net for _, net in rows)), min(0, *(net for _, net in rows))
    span, cells = high - low or 1, []
    for label, net in rows:
        left, width, zero = ((min(0, net) - low) * 100 / span, abs(net) * 100 / span, -low * 100 / span)
        cells.append(f'<span>{escape(label)}</span><div class="lane"><u style="left:{zero:.1f}%"></u><i class="{"loss" if net < 0 else "gain"}" style="left:{left:.1f}%;width:{width:.1f}%"></i></div>'
                     f'<b class="{"neg" if net < 0 else "pos"}">{money(round(net), 0)}</b>')
    return '<div class="bars split">' + "\n".join(cells) + "</div>\n"


def _moment(text):
    value = datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(IST)
    return f"{value.day} {value:%B %Y}, {value.hour % 12 or 12}:{value:%M} {'am' if value.hour < 12 else 'pm'}"


def _gain(ipo):
    gain = float(ipo["gain"])
    return "at its issue price" if gain == 0 else f"{abs(gain):.1f}% {'above' if gain > 0 else 'below'} its issue price"


def _credit(data):
    guru = '<a href="https://www.ipoguru.in/" target="_blank" rel="noopener noreferrer">IPO data by IPO Guru</a> and ' if data.get("calendar") else "IPO data by "
    return f'<p class="credit">{guru}<a href="https://ipoalerts.in/" target="_blank" rel="noopener noreferrer">ipoalerts</a>.</p>'


def collect(data):
    """(slug, ipo) for current IPOs and those listed in the last 30 days. A current one wins a clash of names."""
    found = {}
    for ipo in [*data["ipos"], *(row for row in (data.get("calendar") or {}).get("ipos", []) if row["listed"])]:
        name = slug(ipo["name"])
        if name:
            found.setdefault(name, ipo)
    return found


def _company(ipo):
    """The source's own summary, named as such."""
    about = re.split(r"(?<=[a-z0-9)%]\.)\s*(?=[A-Z])", ipo.get("about") or "")
    paragraphs = "".join(f"<p>{escape(' '.join(about[i:i + 2]))}</p>\n" for i in range(0, len(about), 2) if about[i])
    lists = "".join(f'<div class="{kind}"><h2>{title}</h2>\n<ul>' + "".join(f"<li>{escape(item)}</li>" for item in ipo[key]) + "</ul></div>\n"
                    for key, title, kind in (("strengths", "Strengths", "good"), ("risks", "Risks", "watch")) if ipo.get(key))
    if not paragraphs and not lists:
        return ""
    return (f"<h2>What the company does</h2>\n{paragraphs}" if paragraphs else "") + (f'<div class="sides">{lists}</div>\n' if lists else "") + '<p class="privacy">Company summary by ipoalerts. The offer document has the full details.</p>\n'


def ipo_page(name, ipo, data):
    short, sme, listed = _short(ipo["name"]), ipo["board"] == "sme", bool(ipo.get("listed"))
    price = ipo["price"] and (money(float(ipo["price"]), 0 if float(ipo["price"]).is_integer() else 2) if ipo["price"] == ipo["price_low"] else f"₹{ipo['price_low']} to ₹{ipo['price']}")
    updated = (data.get("calendar") or data)["updated_at"] if listed or ipo.get("from") else data["updated_at"]
    initials = _initials(short)
    made = (ipo.get("made") or {}).get("groww") or 0
    tiles = [("Price", price, ipo["issue"] and f"Issue size ₹{ipo['issue']} crore" if listed else "For each share"),
             ("Listing price", listed and f"₹{ipo['listed']}", listed and f"{_gain(ipo).capitalize()} of ₹{ipo['issued']}"),
             ("Smallest application", ipo.get("least") and money(float(ipo["least"]), 0), ipo["lot"] and f"{'2 lots' if sme else '1 lot'} of {ipo['lot']} shares"),
             ("Smallest application made" if made > 0 else "Smallest application lost", listed and made and money(abs(made)), "Sold at the listing price at Groww, after charges"),
             ("Total bids", ipo["bids"] and f"{ipo['bids']}x", "" if listed else f"As of {_moment(ipo.get('seen') or updated)}"),
             ("Issue size", not listed and ipo["issue"] and f"₹{ipo['issue']} crore", "Total value of the IPO")]
    facts = '<dl class="facts">' + "".join(f"<div><dt>{label}</dt><dd>{escape(value)}</dd>{f'<small>{escape(note)}</small>' if note else ''}</div>" for label, value, note in tiles if value) + "</dl>\n"
    days = [("Opens", ipo["opens"]), ("Closes", ipo["closes"]), ("Allotment", ipo.get("allots")), ("Listing", ipo.get("lists"))]
    when = '<ol class="when">' + "".join(f'<li{" class=past" if listed else ""}><small>{label}</small>{_brief(day)}</li>' for label, day in days if day) + "</ol>\n"
    outcome = ""
    if not listed and ipo.get("result"):
        name_of = lambda row: "Issue price" if row["move"] == 0 else f"{abs(row['move'])}% {'above' if row['move'] > 0 else 'below'}"
        outcome = ('<h2>If you get shares and sell on listing day</h2>\n' + bars([(name_of(row), row["groww"]) for row in ipo["result"]])
                   + '<p class="privacy">What you’d keep on the smallest application at Groww, after selling charges. The listing prices are examples, not predictions.</p>\n<details><summary>Compare Groww and Zerodha</summary>'
                   + table("What you keep after selling charges, by listing price", ["If it lists at", "At Groww", "At Zerodha"],
                           [[f"{money(row['price'])} ({name_of(row).lower()})", money(round(row["groww"]), 0), money(round(row["zerodha"]), 0)] for row in ipo["result"]]) + "</details>\n")
    lead = (f"{short} listed on {_day(ipo['lists'])} at ₹{ipo['listed']}, {_gain(ipo)}." if listed
            else f"{'SME' if sme else 'Mainboard'} IPO. Bidding runs from {_brief(ipo['opens'])} to {_day(ipo['closes'])}, {'4' if sme else '5'} pm.")
    allot = "" if listed or not ipo.get("allots") else (f"<h2>When to check the allotment</h2>\n<p>Allotment is expected on {_day(ipo['allots'])}. After that, look in your broker’s app or on the "
                                                        "website of the IPO’s registrar, which is named in the offer document. Dates can change.</p>\n")
    ending = (f'''<p>One listing doesn’t predict the next. <a href="/ipo">See open and upcoming IPOs</a>.</p>
<p class="privacy">Updated {_moment(updated)}. This isn’t a recommendation to buy or sell.</p>''' if listed else f'''<h2>Before you apply</h2>
<p>More bids don’t mean a better company. <a href="/learn/{LESSONS["ipo"][0]}">See where to look in the offer document</a>. Brokers can stop taking bids earlier than the time above.</p>
<p class="privacy">Updated {_moment(updated)}. This isn’t a recommendation to apply. Check the details in your broker’s app.</p>''')
    title = f"{short} IPO: {'listing price and dates' if listed else 'dates, price, lot size and allotment'}"
    description = (lead if listed else f"{short} {lead}") + " " + ("See the issue price, dates and total bids." if listed else "See the price band, lot size, smallest application, allotment date and total bids.")
    body = f'''<article class="panel prose lesson page">
<a class="back" href="/ipo">All IPOs</a>
<div class="ipo-head"><span class="mono" aria-hidden="true">{escape(initials)}</span><div><h1>{escape(short)} IPO</h1><p>{escape(lead)}</p></div></div>
{facts}{when}{_company(ipo)}{outcome}{allot}{ending}
{_credit(data)}
</article>
'''
    return shell(f"ipo/{name}", title, description, body)


def ipo_list(data):
    path, title, description = IPOS
    if data is None:
        body = '<article class="panel prose page"><h1>IPO list</h1>\n<p>The IPO list isn’t available right now. Your broker’s app shows what’s open.</p>\n</article>\n'
        return shell(path, title, description, body)
    today = datetime.fromisoformat(data["updated_at"].replace("Z", "+00:00")).astimezone(IST).date().isoformat()
    found = collect(data)
    current = sorted(((name, ipo) for name, ipo in found.items() if not ipo.get("listed")), key=lambda item: (item[1]["closes"], item[0]))
    listed = sorted(((name, ipo) for name, ipo in found.items() if ipo.get("listed")), key=lambda item: (item[1]["lists"], item[0]), reverse=True)
    groups = [("Open for bidding", [item for item in current if item[1]["opens"] <= today <= item[1]["closes"]]), ("Upcoming", [item for item in current if item[1]["opens"] > today]),
              ("Closed, waiting to list", [item for item in current if item[1]["closes"] < today]), ("Listed in the last 30 days", listed)]

    def line(name, ipo):
        short, gain = _short(ipo["name"]), float(ipo["gain"]) if ipo.get("listed") else 0
        if ipo.get("listed"):
            facts = f"Listed {_brief(ipo['lists'])} at ₹{ipo['listed']}, issue price ₹{ipo['issued']}"
            side = f'<strong{(" class=pos" if gain > 0 else " class=neg") if gain else ""}>{"+" if gain > 0 else "−" if gain < 0 else ""}{abs(gain):.1f}%</strong><small>at listing</small>'
        else:
            facts = ", ".join(filter(None, [f"{_brief(ipo['opens'])} to {_brief(ipo['closes'])}", ipo.get("least") and f"minimum {money(float(ipo['least']), 0)}"]))
            side = f'<strong>{escape(ipo["bids"])}x</strong><small>total bids</small>' if ipo["bids"] else ""
        initials = _initials(short)
        kind = '<span class="kind">SME</span>' if ipo["board"] == "sme" else ""
        return (f'<li><a class="row" href="/ipo/{name}"><span class="mono" aria-hidden="true">{escape(initials)}</span><span><strong>{escape(short)}</strong>{kind}<br><small>{escape(facts)}</small></span>'
                f'<span class="bids">{side}</span></a></li>\n')
    parts = "".join(f"<h2>{heading}</h2>\n<ul class=\"ipo-rows\">\n{''.join(line(*item) for item in items)}</ul>\n" for heading, items in groups if items)
    body = f'''<article class="panel prose page">
<h1>IPO list</h1>
<p>Updated {_moment(data["updated_at"])}. This list may not include every IPO, so check your broker’s app too.</p>
<p><a href="/#ipo">See dates and listing results as charts</a></p>
{parts or "<p>No IPO is in the list right now.</p>"}
{_credit(data)}
</article>
'''
    return shell(path, title, description, body)


def add_ipos(site, config=None):
    """Write one page for each IPO, the list and the sitemap into a built site. Returns how many IPO pages it wrote."""
    data = json.loads((site / "data" / "ipos.json").read_text(encoding="utf-8"))
    pages = {}
    for name, ipo in collect(data).items():
        try:
            pages[name] = ipo_page(name, ipo, data)
        except (KeyError, TypeError, ValueError) as exc:
            print(f"::warning::No page for one IPO ({type(exc).__name__}).")
    listing = ipo_list({**data, "ipos": [i for i in data["ipos"] if slug(i["name"]) in pages],
                        **({"calendar": {**data["calendar"], "ipos": [i for i in data["calendar"]["ipos"] if slug(i["name"]) in pages]}} if data.get("calendar") else {})})
    for ipo in [*data["ipos"], *(data.get("calendar") or {}).get("ipos", [])]:
        ipo["page"] = slug(ipo["name"]) if slug(ipo["name"]) in pages else ""
    (site / "data" / "ipos.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    (site / "ipo").mkdir(exist_ok=True)
    for name, text in pages.items():
        (site / "ipo" / f"{name}.html").write_text(text, encoding="utf-8")
    (site / "ipo.html").write_text(listing, encoding="utf-8")
    (site / "sitemap.xml").write_text(sitemap(sorted(pages), data["updated_at"][:10]), encoding="utf-8")
    if config:  # these files are added after the build, so their addresses without .html are added here
        settings = json.loads(config.read_text())
        settings.setdefault("overrides", {}).update({f"ipo/{name}.html": {"path": f"ipo/{name}"} for name in pages})
        config.write_text(json.dumps(settings, indent=2) + "\n")
    return len(pages)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--site", required=True, type=Path)
    parser.add_argument("--config", type=Path)
    args = parser.parse_args(argv)
    if not (args.site / "data" / "ipos.json").exists():
        print("::notice::No IPO list, so no IPO pages.")
        return 0
    try:
        print(f"IPO pages: {add_ipos(args.site, args.config)}.")
    except (KeyError, TypeError, ValueError, AttributeError) as exc:  # never stop a deploy
        print(f"::warning::The IPO pages were not written ({type(exc).__name__}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
