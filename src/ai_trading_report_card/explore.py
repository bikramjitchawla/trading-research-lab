"""Local, script-free daily stock explorer. No dependency on the replay engine."""
from datetime import date
from decimal import Decimal
from html import escape

from .sources import nse

STYLE = """
:root{--bg:#fff;--fg:#171824;--tint:#f4f1ff;--muted:#606479;--line:#dedee6;--panel:#fff;--pos:#087452;--neg:#b03628}
main{max-width:1192px;overflow-wrap:anywhere;padding-inline:28px}
h1{font:400 clamp(40px,5vw,64px)/1.06 Georgia,serif;letter-spacing:-.04em;margin:42px 0 16px}
h2{font:400 30px/1.2 Georgia,serif;letter-spacing:-.02em}
body{font-size:16px}
.meta,.bar a{color:#5639c6;font-weight:650}
.bar{justify-content:space-between}
@media(max-width:620px){main{padding:16px}}
a{color:inherit}
.hero{padding:22px;border:1px solid var(--line);border-radius:12px;background:var(--tint);margin:26px 0 32px}
.controls{display:flex;gap:12px;align-items:end;flex-wrap:wrap}
.controls label{margin:0;flex:1 1 210px}
.controls input,.controls select{display:block;width:100%;font:inherit;color:inherit;background:var(--bg);
 border:1px solid #787890;border-radius:8px;min-height:44px;padding:8px}
button{min-height:44px;border-radius:8px;background:#5639c6;color:white}
.alt{background:transparent;color:inherit;border:1px solid var(--line)}
.tiles{display:flex;flex-direction:column}
.tiles button{display:flex;align-items:center;justify-content:space-between;gap:6px;text-align:left;padding:14px 8px;flex-wrap:wrap;border:0;border-radius:0;border-bottom:1px solid var(--line)}
.tiles small{font-weight:400}
.price{font-size:30px;font-weight:650;font-variant-numeric:tabular-nums}
.meta{font-size:14px;font-weight:600}
@media(prefers-color-scheme:dark){
  :root{--bg:#141518;--fg:#fff;--panel:#202126;--line:#404148;--tint:#282634;--muted:#bdbed3;--pos:#75dfae;--neg:#ff9e98}
  .meta,.bar a{color:#beb2ff}

  .controls input,.controls select,.alt{border-color:#9191aa}
}
@keyframes show-session{from{opacity:0}to{opacity:1}}
@media screen and (prefers-reduced-motion:no-preference){
  figure svg g{animation:show-session .18s ease-out var(--delay) backwards}
  .tiles button{transition:background-color 120ms ease-out}
}
@media(hover:hover){.tiles button:hover{background:var(--tint);text-decoration:underline}}
@media(max-width:660px){.controls button{width:100%}.hero{padding:16px}}
.hero .muted{font-size:14px;margin-bottom:0}
figure{margin:20px 0}
svg{display:block;width:100%;min-width:540px}
.axis{font:13px system-ui;fill:var(--muted)}
.pos{color:var(--pos)}.neg{color:var(--neg)}
"""


def _demo():
    points = [(2, 100, 103), (5, 102, 101), (6, 101, 105), (7, 106, 103),
              (8, 103, 107), (9, 106, 109), (12, 110, 108), (13, 108, 111)]
    return [dict(date=f"2026-01-{day:02}", open=o, high=max(o, c) + 2, low=min(o, c) - 1,
                 close=c, volume=1000 + 30 * day, series="Demo") for day, o, c in points]


def _chart(rows):
    """Calendar-day spacing leaves non-observed dates blank."""
    start = date.fromisoformat(rows[0]["date"])
    span = (date.fromisoformat(rows[-1]["date"]) - start).days
    base = Decimal(min(r["low"] for r in rows))
    top = Decimal(max(r["high"] for r in rows))
    pad = (top - base) / 12 if top > base else Decimal("0.01")
    low, high = base - pad, top + pad

    def y(value):
        return float((high - value) * 232 / (high - low)) + 14

    plot = ['<svg role="img" aria-label="Daily candles in rupees. Exact values in the price table." '
            'viewBox="0 0 840 285" xmlns="http://www.w3.org/2000/svg">']
    for i in range(5):
        price = low + (high - low) * i / 4
        line = y(price)
        plot.append(f'<path stroke="var(--line)" d="M95 {line:.2f}H828"/>'
                    f'<text class="axis" x="86" y="{line+4:.2f}" text-anchor="end">{price:,.2f}</text>')
    width = min(26, 450 / (span + 1))
    for row in rows:
        offset = (date.fromisoformat(row["date"]) - start).days
        x = 96 + (offset + .5) * 730 / (span + 1)
        a, b = y(row["open"]), y(row["close"])
        color = "var(--pos)" if row["close"] >= row["open"] else "var(--neg)"
        delay = round(650 * offset / span) if span else 0
        plot.append(f'<g fill="{color}" style="--delay:{delay}ms"><title>{row["date"]} · Close ₹{row["close"]}</title>'
                    f'<path stroke="{color}" stroke-width="1.5" d="M{x:.2f} {y(row["high"]):.2f}V{y(row["low"]):.2f}"/>'
                    f'<rect x="{x-width/2:.2f}" y="{min(a,b):.2f}" width="{width:.2f}" '
                    f'height="{max(abs(a-b),1):.2f}" rx="1"/></g>')
    plot.append(f'<text class="axis" x="95" y="271">{rows[0]["date"]}</text>')
    if span:
        plot.append(f'<text class="axis" x="828" y="271" text-anchor="end">{rows[-1]["date"]}</text>')
    return "".join(plot) + "</svg>"


def _prices(symbol, rows, demo=False):
    source = "Fictional example · Offline" if demo else "NSE Bhavcopy · Daily · " + escape(rows[0]["series"])
    latest = rows[-1]
    table = []
    for row in reversed(rows):
        values = [row["date"], *[str(row[k]) for k in ("open", "high", "low", "close")],
                  "Unknown" if row.get("volume") is None else f'{row["volume"]:,}']
        table.append("<tr>" + "".join(f'<td class="n">{escape(v)}</td>' for v in values) + "</tr>")
    return f"""
<p class="meta">{source}</p><h2 style="margin-top:0">{escape(symbol)} · Daily prices</h2>
<div class="price">₹{latest['close']:,}</div>
<p>Last observed close on {latest['date']} · {len(rows)} sessions from {rows[0]['date']} through {latest['date']}</p>
<figure><div class="scroll" tabindex="0" role="region" aria-label="Daily price chart">{_chart(rows)}</div>
<figcaption><span class="pos">▲ Closed at or above open</span> · <span class="neg">▼ Closed below open</span>
<p>The body shows the opening and closing prices. The thin line shows the day’s range.
Blank days have no observation. Coverage may be incomplete. Adjustments for splits and dividends are unverified.</p>
</figcaption></figure>
<div class="scroll" tabindex="0" role="region" aria-label="Daily price table">
<table><caption>Daily prices in INR · newest first</caption><thead><tr>
{''.join(f'<th class="n">{key}</th>' for key in ('Date (IST)', 'Open', 'High', 'Low', 'Close', 'Volume'))}
</tr></thead><tbody>{''.join(table)}</tbody></table></div>"""


def render(token, css, fields):
    action = fields.get("action", "")
    query = fields.get("query", "").strip().upper()
    symbol = fields.get("symbol", "").strip().upper()
    months = fields.get("months", "1")
    form = ('<form method="post" action="/explore" enctype="multipart/form-data">'
            f'<input type="hidden" name="form_token" value="{escape(token)}">')
    status, content = 200, ""
    try:
        if action == "demo":
            content = _prices("SYNTH", _demo(), demo=True)
        elif action == "search":
            matches = nse.search(query)
            if matches:
                buttons = "".join(f'<button class="alt" name="symbol" value="{escape(name)}">{escape(name)}'
                                  f'<small>Last data · {day}</small></button>' for name, day in matches)
                content = (f'<h2>Select a ticker</h2>{form}<input type="hidden" name="action" value="history">'
                           f'<input type="hidden" name="months" value="{escape(months)}">'
                           f'<div class="tiles">{buttons}</div></form>')
            else:
                content = '<p role="status">No matches. Try a shorter ticker fragment, such as INF.</p>'
        elif action == "history":
            content = _prices(symbol, nse.history(symbol, months))
        elif fields:
            raise ValueError("Choose a search or example.")
    except (nse.DataError, ValueError) as exc:
        status = 502 if isinstance(exc, nse.DataError) else 400
        content = f'<p class="error" role="alert">{escape(str(exc))}</p>'
    options = "".join(f'<option value="{i}"{" selected" if months == str(i) else ""}>{i} month'
                      f'{"s" if i > 1 else ""}</option>' for i in range(1, 4))
    return status, f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Explore a stock · Trading Research Lab</title>
<style>{css}{STYLE}</style></head><body><main><div class="bar"><a href="/">← Trading Research Lab</a>
{form}<button class="alt" name="action" value="demo">Try offline example</button></form></div>
<h1>Explore NSE stocks</h1>
<p>Search by ticker, then choose a stock to see its daily prices and trading volume.</p>
<div class="hero">{form}<div class="controls"><label>Ticker or part of a ticker
<input name="query" type="text" value="{escape(query or symbol)}" maxlength="40" required placeholder="e.g. INFY or TATA"></label>
<label>History<select name="months">{options}</select></label><button name="action" value="search">Search NSE</button>
</div></form><p class="muted">Search sends the ticker query to NSE. Selecting a match sends the symbol and period.
No personal trading records are shared.</p></div>{content}
<p class="muted">For personal learning only. Daily data cannot be used for intraday replay.
No live quotes or investment advice.</p></main></body></html>"""
