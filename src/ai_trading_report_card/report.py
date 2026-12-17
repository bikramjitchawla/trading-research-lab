"""Self-contained, escaped HTML from already evaluated results (R10).

No scripts, remote fonts, images, links or telemetry. Every value from inputs or
results passes through ``_e`` before it reaches the page.
"""

from decimal import ROUND_HALF_EVEN, Decimal
import html

from .numeric import dec

NA = "—"

CSS = """
:root{color-scheme:light dark;--bg:#fbfaf7;--fg:#1d1d1b;--muted:#5f5e58;--line:#dedcd4;--panel:#f2f0ea;--pos:#1d6b3a;--neg:#a3272a;--warn:#7a5200}
@media (prefers-color-scheme:dark){:root{--bg:#161614;--fg:#ecebe6;--muted:#a8a69d;--line:#34332f;--panel:#1f1e1b;--pos:#6fcf8f;--neg:#ff8a80;--warn:#e6b85c}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
main{max-width:1180px;margin:0 auto;padding:32px 20px 64px}
h1{font-size:26px;margin:0 0 4px}
h2{font-size:19px;margin:40px 0 10px;padding-bottom:6px;border-bottom:1px solid var(--line)}
h3{font-size:15px;margin:22px 0 8px}
p,li{max-width:80ch}
.muted{color:var(--muted)}
.notice{background:var(--panel);border-left:4px solid var(--warn);padding:12px 16px;margin:18px 0}
.scroll{overflow-x:auto;border:1px solid var(--line);border-radius:6px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:6px 10px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap;vertical-align:top}
th{background:var(--panel);font-weight:600}
td.n,th.n{text-align:right}
tr:last-child td{border-bottom:0}
.pos{color:var(--pos)}.neg{color:var(--neg)}
code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:13px}
code.hash{word-break:break-all}
dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 16px;margin:0}
dt{color:var(--muted)}dd{margin:0}
"""


def _e(value):
    return html.escape("" if value is None else str(value), quote=True)


def _num(value, places=2):
    if value is None:
        return NA
    quant = Decimal(1).scaleb(-places)
    return f"{dec(value).quantize(quant, rounding=ROUND_HALF_EVEN):,}"


def _money(value, currency):
    if value is None:
        return NA
    return f"{_num(value)} {currency}"


def _signed_class(value):
    if value is None:
        return "n"
    v = dec(value)
    return "n pos" if v > 0 else "n neg" if v < 0 else "n"


def _pct(value):
    return NA if value is None else f"{_num(dec(value) * 100, 1)}%"


def _table(headers, rows, numeric=()):
    head = "".join(f'<th class="n">{_e(h)}</th>' if i in numeric else f"<th>{_e(h)}</th>"
                   for i, h in enumerate(headers))
    body = "".join("<tr>" + "".join(rows_cell for rows_cell in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _td(text, cls=None):
    return f'<td class="{cls}">{text}</td>' if cls else f"<td>{text}</td>"


METRIC_ROWS = (
    ("Decisions", "decisions", "count"),
    ("Completed trades", "completed", "count"),
    ("Not entered (excluded)", "not_entered", "count"),
    ("Unreplayable (excluded, outcome unknown)", "unreplayable", "count"),
    ("Gross P&L (after modeled slippage, before fees)", "gross_pnl", "money"),
    ("Modeled fees", "fees", "money"),
    ("Net P&L (after modeled slippage and fees)", "net_pnl", "money"),
    ("Mean net per completed trade", "mean_net", "money"),
    ("Median net per completed trade", "median_net", "money"),
    ("Net win rate (net > 0)", "win_rate", "pct"),
    ("Mean net R", "mean_net_r", "r"),
    ("Net profit factor", "profit_factor", "r"),
)


def _metric_cell(metrics, key, kind, currency):
    value = metrics.get(key)
    if kind == "count":
        return _td(_e(value if value is not None else NA), "n")
    if kind == "money":
        return _td(_e(_money(value, currency)), _signed_class(value) if key != "fees" else "n")
    if kind == "pct":
        return _td(_e(_pct(value)), "n")
    return _td(_e(_num(value, 3)), _signed_class(value) if key == "mean_net_r" else "n")


def _rules_section(summary, rules, currency):
    rule_ids = summary.get("rule_ids") or list(summary.get("by_rule", {}))
    by_rule = summary.get("by_rule", {})
    policy_rows = []
    for rule in rules:
        policy_rows.append([
            _td(f"<code>{_e(rule.get('rule_id'))}</code>"),
            _td(_e(rule.get("kind"))),
            _td(_e(NA if rule.get("target_r") is None else f"{rule['target_r']} R"), "n"),
            _td(_e(f"{rule['breakeven_r']} R" if rule.get("breakeven_r") is not None else NA), "n"),
        ])
    parts = ["<h2>Exit policies</h2>",
             "<p>Every policy replays the same decisions, entry fills and quantities; only exit behaviour differs.</p>"]
    if policy_rows:
        parts.append(_table(["Policy", "Kind", "Target", "Breakeven trigger"], policy_rows, numeric=(2, 3)))
    rows = [[_td(_e(label))] + [_metric_cell(by_rule.get(rid, {}), key, kind, currency) for rid in rule_ids]
            for label, key, kind in METRIC_ROWS]
    rows.append([_td("No-trade baseline net P&L")] + [_td(_e(_money(summary.get("baseline", {}).get("net_pnl", 0), currency)), "n")
                                                    for _ in rule_ids])
    parts += ["<h2>Results by policy (gross vs net)</h2>",
              _table(["Metric"] + rule_ids, rows, numeric=tuple(range(1, len(rule_ids) + 1)))]
    return "".join(parts)


def _exclusions_section(summary):
    rows = []
    for rid, metrics in summary.get("by_rule", {}).items():
        for status in ("not_entered", "unreplayable"):
            for reason, count in (metrics.get("reasons", {}).get(status) or {}).items():
                rows.append([_td(f"<code>{_e(rid)}</code>"), _td(_e(status)), _td(_e(reason)), _td(_e(count), "n")])
    text = ("<h2>Exclusions: not entered and unreplayable</h2><p>These decisions are excluded from completed-trade "
            "win rate and averages. Not entered means no position and no cost. Unreplayable means a required candle "
            "was missing, so the outcome is unknown: it is not counted as zero.</p>")
    return text + (_table(["Policy", "Status", "Reason", "Count"], rows, numeric=(3,)) if rows
                   else "<p class=\"muted\">No exclusions.</p>")


def _baseline_section(summary, currency):
    base = summary.get("baseline", {})
    return ("<h2>Baseline</h2>"
            f"<p>No-trade baseline (<code>{_e(base.get('name', 'no_trade'))}</code>): {_e(base.get('trades', 0))} trades, "
            f"net P&amp;L {_e(_money(base.get('net_pnl', 0), currency))}, win rate not defined. A policy whose net P&amp;L "
            "does not beat this baseline lost money compared with doing nothing.</p>")


def _groups_section(summary, currency):
    groups = summary.get("groups", {})
    rule_ids = summary.get("rule_ids") or list(summary.get("by_rule", {}))
    titles = {"year": "By local session year", "side": "By side", "confidence": "By confidence label"}
    parts = ["<h2>Groups: year, side and confidence</h2>",
             "<p>Confidence is the label saved with each decision, not a measured probability. Missing labels appear as "
             "<code>unknown</code>.</p>"]
    for name in ("year", "side", "confidence"):
        rows = []
        for label, per_rule in groups.get(name, {}).items():
            for rid in rule_ids:
                m = per_rule.get(rid, {})
                rows.append([_td(_e(label)), _td(f"<code>{_e(rid)}</code>"), _td(_e(m.get("decisions", 0)), "n"),
                             _td(_e(m.get("completed", 0)), "n"),
                             _td(_e(_money(m.get("net_pnl"), currency)), _signed_class(m.get("net_pnl"))),
                             _td(_e(_pct(m.get("win_rate"))), "n"), _td(_e(_num(m.get("mean_net_r"), 3)), "n")])
        parts.append(f"<h3>{_e(titles[name])}</h3>")
        parts.append(_table(["Group", "Policy", "Decisions", "Completed", "Net P&L", "Win rate", "Mean net R"], rows,
                            numeric=(2, 3, 4, 5, 6)) if rows else '<p class="muted">No rows.</p>')
    return "".join(parts)


def _concentration_section(summary, currency):
    parts = ["<h2>Concentration</h2>",
             "<p>How much of the result depends on a few outcomes: net P&amp;L after removing the top 1% of positive "
             "trades (at least one when any trade completed) and after removing the top three contributing stocks.</p>"]
    for rid, conc in summary.get("concentration", {}).items():
        parts.append(f"<h3>Policy <code>{_e(rid)}</code></h3>")
        rows = []
        for label, key in (("Without top positive trades", "without_top_trades"),
                           ("Without top 3 stocks", "without_top_stocks")):
            r = conc.get(key, {})
            rows.append([_td(_e(label)), _td(_e(r.get("removed_count")), "n"), _td(_e(r.get("remaining_count")), "n"),
                         _td(_e(_money(r.get("net_pnl"), currency)), _signed_class(r.get("net_pnl")))])
        parts.append(_table(["Scenario", "Removed trades", "Remaining trades", "Remaining net P&L"], rows,
                            numeric=(1, 2, 3)))
        stocks = conc.get("stock_contributions", [])
        if stocks:
            parts.append(_table(["Stock", "Completed trades", "Net contribution"],
                                [[_td(_e(s.get("symbol"))), _td(_e(s.get("trades")), "n"),
                                  _td(_e(_money(s.get("net_pnl"), currency)), _signed_class(s.get("net_pnl")))]
                                 for s in stocks], numeric=(1, 2)))
    drawdowns = summary.get("drawdown", {})
    if drawdowns:
        label = next(iter(drawdowns.values())).get("label", "")
        parts.append(f"<h3>Drawdown ({_e(label)})</h3>")
        parts.append(_table(["Policy", "Closed trades", "Ending P&L", "Max drawdown from 0 start"],
                            [[_td(f"<code>{_e(rid)}</code>"), _td(_e(d.get("trades")), "n"),
                              _td(_e(_money(d.get("ending_pnl"), currency)), _signed_class(d.get("ending_pnl"))),
                              _td(_e(_money(d.get("max_drawdown"), currency)), "n")] for rid, d in drawdowns.items()],
                            numeric=(1, 2, 3)))
        parts.append("<p class=\"muted\">Mark-to-market drawdown, portfolio return and CAGR are not calculated.</p>")
    return "".join(parts)


LEDGER_COLUMNS = ("decision_id", "decision_time", "rule_id", "symbol", "direction", "confidence", "status", "reason",
                  "entry_time", "entry_price", "exit_time", "exit_price", "quantity", "gross_pnl", "fees", "net_pnl",
                  "initial_risk", "net_r")
NUMERIC_COLUMNS = {"entry_price", "exit_price", "quantity", "gross_pnl", "fees", "net_pnl", "initial_risk", "net_r"}


def _ledger_section(ledger):
    sides = {1: "BUY", -1: "SHORT", 0: "HOLD"}
    rows = []
    for r in ledger:
        cells = []
        for col in LEDGER_COLUMNS:
            value = r.get(col)
            if col == "direction":
                cells.append(_td(_e(sides.get(value, value))))
            elif col in NUMERIC_COLUMNS:
                text = NA if value is None else _e(value)
                cells.append(_td(text, _signed_class(value) if col in ("net_pnl", "net_r") else "n"))
            else:
                cells.append(_td(NA if value is None else _e(value)))
        rows.append(cells)
    numeric = tuple(i for i, c in enumerate(LEDGER_COLUMNS) if c in NUMERIC_COLUMNS)
    return ("<h2>Decision ledger</h2><p>One row per decision and policy. Prices are simulated fills; null fields are "
            f"shown as {NA} and mean the value is not established, not zero.</p>"
            + _table(LEDGER_COLUMNS, rows, numeric=numeric))


def _assumptions_section(manifest, config, currency):
    items = "".join(f"<li>{_e(a)}</li>" for a in manifest.get("assumptions", []))
    fees = config.get("fees", {})
    facts = [
        ("Currency", currency), ("Timezone", config.get("timezone")),
        ("Session", f"{config.get('session_open')}–{config.get('session_close')} local, "
                    f"{config.get('bar_minutes')}-minute bars"),
        ("Entry slippage", f"{config.get('entry_slippage_bps')} bps (adverse)"),
        ("Exit slippage", f"{config.get('exit_slippage_bps')} bps (adverse; not applied to target limits)"),
        ("Fee per order", f"{fees.get('flat_per_order')} flat + {fees.get('rate_bps')} bps of notional "
                          "(user-supplied assumption)"),
        ("Tool version", manifest.get("tool_version")), ("Development stage", manifest.get("development_stage")),
    ]
    for name, digest in sorted((manifest.get("input_sha256") or {}).items()):
        facts.append((f"SHA-256 {name}", digest))
    def fact_value(key, value):
        return '<code class="hash">' + _e(value) + "</code>" if key.startswith("SHA") else _e(value)

    dl = "".join(f"<dt>{_e(k)}</dt><dd>{fact_value(k, v)}</dd>" for k, v in facts if v is not None)
    return f"<h2>Assumptions</h2><dl>{dl}</dl>" + (f"<ul>{items}</ul>" if items else "")


def render_report(results):
    """Render without writes, remote assets, scripts or telemetry; see R10."""
    summary = results.get("summary", {})
    manifest = results.get("manifest", {})
    ledger = results.get("ledger", [])
    config = manifest.get("config", {})
    currency = summary.get("currency") or config.get("currency") or ""
    disclosures = "".join(f"<li>{_e(d)}</li>" for d in summary.get("disclosures", []))
    body = "".join([
        "<h1>Trading Research Lab <span class=\"muted\">— Report Card</span></h1>",
        f'<p class="muted">Offline replay of {_e(len({r.get("decision_id") for r in ledger}))} saved decisions '
        f"across {_e(len(summary.get('by_rule', {})))} exit policies. Amounts in {_e(currency)}.</p>",
        '<div class="notice"><strong>Simulation, not execution.</strong> Each decision is an independent '
        "counterfactual opportunity; summed P&amp;L is not a portfolio return, exits are not broker-confirmed fills, "
        "and a positive total does not establish an edge. This report is not a financial recommendation.</div>",
        _assumptions_section(manifest, config, currency),
        _rules_section(summary, config.get("exit_rules", []), currency),
        _baseline_section(summary, currency),
        _exclusions_section(summary),
        _groups_section(summary, currency),
        _concentration_section(summary, currency),
        _ledger_section(ledger),
        f"<h2>Limitations</h2><ul>{disclosures}<li>Partial fills, circuit limits, order-book depth, protective "
        "order caps, taxes beyond the modeled fee, financing and margin are not modeled.</li></ul>",
    ])
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<meta name=\"referrer\" content=\"no-referrer\">"
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            f"<title>Trading Research Lab — Report Card</title><style>{CSS}</style></head><body><main>{body}</main></body></html>\n")
