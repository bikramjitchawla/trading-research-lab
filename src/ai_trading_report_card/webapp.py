"""Loopback-only local web app (R14): a form in front of the same loader, engine and report.

`App.handle` can be tested offline with mocked data sources;
`serve` wraps it in a standard-library ThreadingHTTPServer bound to loopback.
"""

from collections import OrderedDict
from datetime import datetime
from email import policy
from email.parser import BytesParser
import hashlib
import html
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .contracts import InputError, load_bundle
from .engine import evaluate_bundle
from .report import CSS, render_report

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
MAX_BODY = 64 * 1024 * 1024
MAX_RUNS = 20
RUN_FILES = {
    "ledger.json": "application/json",
    "summary.json": "application/json",
    "manifest.json": "application/json",
    "config.json": "application/json",
    "decisions.jsonl": "application/x-ndjson",
    "candles.csv": "text/csv",
}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                               "frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
NUMBER_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")
RUN_PATH_RE = re.compile(r"^/runs/([0-9a-f]{16})/([A-Za-z0-9_.-]*)$")

FORM_DEFAULTS = {
    "currency": "INR", "timezone": "Asia/Kolkata", "session_open": "09:15", "session_close": "15:30",
    "bar_minutes": "5", "entry_slippage_bps": "0", "exit_slippage_bps": "0", "flat_per_order": "0",
    "rate_bps": "0", "rule_fixed": "on", "fixed_target_r": "", "rule_breakeven": "on", "breakeven_r": "1",
    "breakeven_target_r": "", "candles_source": "upload", "config_source": "form",
}

APP_CSS = CSS + """
a{color:inherit}
:focus-visible{outline:3px solid var(--fg);outline-offset:3px}
input[type=file]{max-width:100%}
@media(prefers-reduced-motion:no-preference){
  button:enabled{transition:scale 150ms ease-out,box-shadow 150ms ease-out}
  button:enabled:active{scale:.96}
}
@media(hover:hover){button:enabled:hover{box-shadow:inset 0 0 0 40px #77779824}}
form section{border:1px solid var(--line);border-radius:8px;padding:16px 18px;margin:18px 0;background:var(--panel)}
form h2{margin:0 0 10px;border:0;padding:0;font-size:17px}
label{display:block;margin:8px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:4px 16px}
.grid label{margin:4px 0}
input[type=text],input[type=number]{width:100%;padding:6px 8px;border:1px solid var(--line);border-radius:5px;
  background:var(--bg);color:var(--fg);font:inherit}
input[type=file]{margin-top:4px}
.choice{display:flex;gap:18px;flex-wrap:wrap;margin:4px 0 8px}
.choice label{display:flex;gap:6px;align-items:center;margin:0}
button{font:inherit;font-weight:600;padding:10px 22px;border-radius:6px;border:0;background:var(--fg);color:var(--bg);
  cursor:pointer}
.error{background:var(--panel);border-left:4px solid var(--neg);padding:12px 16px;margin:18px 0;white-space:pre-wrap}
.ok{color:var(--pos)}.warn{color:var(--warn)}
.bar{display:flex;gap:14px;flex-wrap:wrap;align-items:center;padding:10px 0 14px;border-bottom:1px solid var(--line);
  margin-bottom:12px;font-size:14px}
.bar a{color:inherit}
"""


NAV_CSS = """
.bar{display:flex;gap:10px 24px;flex-wrap:wrap;align-items:center;padding:10px 0 14px;margin-bottom:14px;
  border-bottom:1px solid var(--line);font-size:14px}
.bar a{color:inherit}
"""
APP_CSS += """
.rules{display:grid;grid-template-columns:minmax(170px,max-content) repeat(2,minmax(170px,240px));gap:6px 16px;
  align-items:end;margin-top:10px}
.rules .rule{align-self:center;margin:0}
@media (max-width:640px){.rules{grid-template-columns:1fr}}
"""


class App:
    def __init__(self, *, host="127.0.0.1", port=8765, form_token=None):
        self.port = port
        self.allowed_hosts = {f"{h}:{port}" for h in ("127.0.0.1", "localhost")} | {f"[::1]:{port}"}
        if host not in LOOPBACK_HOSTS:
            raise ValueError(f"refusing to serve on {host!r}: only {', '.join(LOOPBACK_HOSTS)} are allowed")
        self.form_token = form_token or secrets.token_urlsafe(24)
        self.runs = OrderedDict()

    # -- routing -------------------------------------------------------------------

    def handle(self, method, path, headers, body=b""):
        """Return (status, headers, body bytes). `headers` keys are case-insensitive."""
        headers = {k.lower(): v for k, v in headers.items()}
        if headers.get("host", "").lower() not in self.allowed_hosts:
            return self._text(403, "Forbidden: this app only answers requests addressed to its loopback address.")
        route = urlsplit(path).path
        from . import local_ui
        if route == "/" and local_ui.available():
            if method != "GET":
                return self._only(method, "GET")
            status, hdrs, content = self._form_response(200, local_ui.home(self.form_token))
            hdrs["Content-Security-Policy"] = local_ui.CSP
            return status, hdrs, content
        if route in local_ui.ASSETS and local_ui.available():
            asset, mime = local_ui.ASSETS[route]
            return self._only(method, "GET") or (200, {"Content-Type": mime, **SECURITY_HEADERS}, asset.read_bytes())
        if route in ("/guided/preview", "/guided/run", "/guided/trades", "/guided/backtest",
                     "/guided/plan", "/guided/ipo", "/guided/ipo-pdf"):
            return self._only(method, "POST") or self._submit(headers, body, guided=route)
        if route in ("/", "/classic"):
            return self._only(method, "GET") or self._form_response(200, self._form_page())
        if route == "/health":
            return self._only(method, "GET") or (200, {"Content-Type": "application/json", **SECURITY_HEADERS},
                                                b'{"status": "ok"}')
        if route == "/explore":
            if method == "GET":
                return self._explore({})
            if method != "POST":
                return self._text(405, "Use GET or POST.")
            return self._submit(headers, body, explore=True)
        if route == "/evaluate":
            return self._only(method, "POST") or self._submit(headers, body)
        match = RUN_PATH_RE.match(route)
        if match:
            return self._only(method, "GET") or self._run_file(match.group(1), match.group(2))
        return self._text(404, "Not found.")

    def _only(self, method, allowed):
        if method != allowed:
            status, hdrs, body = self._text(405, "Method not allowed.")
            hdrs["Allow"] = allowed
            return status, hdrs, body
        return None

    # -- evaluation ----------------------------------------------------------------

    def _explore(self, fields):
        from .explore import render
        return self._form_response(*render(self.form_token, APP_CSS, fields))

    def _submit(self, headers, body, *, explore=False, guided=None):
        if len(body) > MAX_BODY:
            return self._text(413, "Upload too large (limit 64 MiB).")
        origin = headers.get("origin")
        if origin and urlsplit(origin).netloc.lower() not in self.allowed_hosts:
            return self._text(403, "Forbidden: cross-site form submission refused.")
        try:
            fields, files = parse_multipart(headers.get("content-type", ""), body)
        except ValueError as exc:
            return self._text(400, f"Could not read the form: {exc}")
        if not secrets.compare_digest(fields.get("form_token", ""), self.form_token):
            return self._text(403, "Forbidden: missing or stale form token. Reload the page and try again.")
        if guided:
            from .browser import _process, calculate_plan, check_backtest, check_ipo, read_ipo_pdf, review_trades
            if guided == "/guided/trades":
                result = review_trades(files.get("orders", b""))
            elif guided == "/guided/plan":
                result = calculate_plan(fields)
            elif guided == "/guided/ipo-pdf":
                result = read_ipo_pdf(files.get("orders", b""))
            elif guided == "/guided/ipo":
                result = check_ipo(fields)
            elif guided == "/guided/backtest":
                result = check_backtest(files.get("orders", b""), fields.get("versions", 1), fields.get("broker", "groww"))
            else:
                result = _process(files.get("decisions"), files.get("candles"), files.get("config"), fields,
                                  preview=guided == "/guided/preview", runtime="local")
            return 200, {"Content-Type": "application/json", **SECURITY_HEADERS}, json.dumps(result).encode()
        if explore:
            if files:
                return self._text(400, "The stock explorer does not accept files.")
            return self._explore(fields)
        values = {**FORM_DEFAULTS, **{k: v for k, v in fields.items() if k != "form_token"}}
        for box in ("rule_fixed", "rule_breakeven"):
            values[box] = fields.get(box, "")
        try:
            run_id = self._run(values, files)
        except InputError as exc:
            return self._form_response(400, self._form_page(values, error=str(exc)))
        return 303, {"Location": f"/runs/{run_id}/", **SECURITY_HEADERS}, b""

    def _run(self, values, files):
        decisions = files.get("decisions", b"")
        if not decisions.strip():
            raise InputError("Choose a decisions file (JSONL, one decision per line).")
        if values.get("config_source") == "upload":
            config_bytes = files.get("config", b"")
            if not config_bytes.strip():
                raise InputError("Choose a config file, or switch to 'Set costs and rules here'.")
        else:
            config_bytes = (json.dumps(config_from_form(values), indent=2) + "\n").encode()

        workdir = Path(tempfile.mkdtemp(prefix="trl-run-"))
        try:
            (workdir / "decisions.jsonl").write_bytes(decisions)
            (workdir / "config.json").write_bytes(config_bytes)
            fetch_note = None
            if values.get("candles_source") == "groww":
                candles_bytes, fetch_note = self._fetch_groww(workdir)
            else:
                candles_bytes = files.get("candles", b"")
                if not candles_bytes.strip():
                    raise InputError("Choose a candles CSV file, or switch to 'Fetch from Groww'.")
            (workdir / "candles.csv").write_bytes(candles_bytes)
            bundle = load_bundle(workdir / "decisions.jsonl", workdir / "candles.csv", workdir / "config.json")
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

        results = evaluate_bundle(bundle)
        manifest = results["manifest"]
        manifest["input_sha256"] = {name: hashlib.sha256(data).hexdigest() for name, data in
                                    (("decisions", decisions), ("candles", candles_bytes), ("config", config_bytes))}
        manifest["input_hash_scope"] = "SHA-256 of original input bytes, not normalized records"
        manifest["candles_source"] = "groww" if fetch_note else "upload"
        if fetch_note:
            manifest["candles_fetch"] = fetch_note
        canonical = lambda v: (json.dumps(v, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
        run_files = {
            "report.html": render_report(results).encode(),
            "ledger.json": canonical(results["ledger"]),
            "summary.json": canonical(results["summary"]),
            "manifest.json": canonical(manifest),
            "config.json": config_bytes,
            "decisions.jsonl": decisions,
            "candles.csv": candles_bytes,
        }
        run_id = secrets.token_hex(8)
        by_rule = results["summary"]["by_rule"]
        self.runs[run_id] = {
            "files": run_files,
            "label": f"{len(bundle['decisions'])} decisions, {len(by_rule)} rules, candles from "
                     f"{'Groww' if fetch_note else 'upload'}",
        }
        while len(self.runs) > MAX_RUNS:
            self.runs.popitem(last=False)
        return run_id

    def _fetch_groww(self, workdir):
        from .contracts import _Errors, _validate_config, _validate_decisions
        from .sources import groww

        token = os.environ.get(groww.TOKEN_ENV, "").strip()
        if not token:
            raise InputError(f"Fetching from Groww needs the {groww.TOKEN_ENV} environment variable. Stop the app, "
                             f"run `export {groww.TOKEN_ENV}=...` in the same terminal, start it again, or upload "
                             "a candles CSV instead.")
        errors = _Errors()
        decisions = _validate_decisions(errors, workdir / "decisions.jsonl",
                                        (workdir / "decisions.jsonl").read_text(encoding="utf-8-sig"))
        config = _validate_config(errors, workdir / "config.json", (workdir / "config.json").read_text())
        errors.raise_if_any()
        tz = ZoneInfo(config["timezone"])
        trades = [d for d in decisions if d["action"] in ("BUY", "SHORT")]
        if not trades:
            raise InputError("No BUY or SHORT decisions, so there are no symbols to fetch from Groww.")
        symbols = sorted({d["symbol"] for d in trades})
        days = sorted(datetime.fromisoformat(d["decision_time"]).astimezone(tz).date() for d in trades)
        start, end = days[0].isoformat(), days[-1].isoformat()
        try:
            client = groww.GrowwClient(token, interval=config["bar_minutes"])
        except ValueError as exc:
            raise InputError(f"Groww fetch: {exc}") from None
        rows = []
        try:
            for symbol in symbols:
                rows.extend(client.fetch_candles(symbol, start, end))
        except (groww.GrowwError, ValueError) as exc:
            raise InputError(f"Groww fetch failed: {exc}") from None
        text = groww.candles_csv(rows)
        return text.encode(), {"source": "groww", "symbols": symbols, "from": start, "to": end,
                               "interval_minutes": config["bar_minutes"], "rows": len(rows),
                               "assumptions": list(groww.ASSUMPTIONS)}

    # -- run pages -----------------------------------------------------------------

    def _run_file(self, run_id, name):
        run = self.runs.get(run_id)
        if run is None:
            return self._text(404, "Run not found. Runs live in memory and are cleared when the app stops.")
        if name in ("", "report.html"):
            report = run["files"]["report.html"].decode()
            links = " · ".join(f'<a href="/runs/{run_id}/{n}">{n}</a>' for n in RUN_FILES)
            nav = (f'<nav class="bar"><a href="/classic"><strong>← New evaluation</strong></a>'
                   f'<span><span class="muted">Download:</span> {links}</span></nav>')
            report = report.replace("</style>", NAV_CSS + "</style>", 1)
            return self._page(200, report.replace("<main>", "<main>" + nav, 1))
        if name in RUN_FILES:
            return 200, {"Content-Type": f"{RUN_FILES[name]}; charset=utf-8",
                         "Content-Disposition": f'attachment; filename="{name}"', **SECURITY_HEADERS}, \
                run["files"][name]
        return self._text(404, "Not found.")

    # -- pages ---------------------------------------------------------------------

    def _form_page(self, values=None, error=None):
        from .sources.groww import TOKEN_ENV

        v = {**FORM_DEFAULTS, **(values or {})}
        e = lambda key: html.escape(str(v.get(key, "")), quote=True)
        checked = lambda key, want: " checked" if v.get(key) == want else ""
        box = lambda key: " checked" if v.get(key) else ""
        token_ok = bool(os.environ.get(TOKEN_ENV, "").strip())
        token_line = (f'<span class="ok">Groww token found in {TOKEN_ENV}.</span>' if token_ok else
                      f'<span class="warn">{TOKEN_ENV} is not set, so Groww fetch is unavailable. Upload a CSV, or '
                      f'restart the app after <code>export {TOKEN_ENV}=...</code></span>')
        recent = "".join(f'<li><a href="/runs/{rid}/">{html.escape(run["label"])}</a></li>'
                         for rid, run in reversed(self.runs.items()))
        error_html = (f'<div class="error"><strong>Could not evaluate.</strong>\n{html.escape(error)}</div>'
                      if error else "")

        def num(key, label, step="any"):
            return (f'<label>{label}<input type="number" step="{step}" min="0" name="{key}" '
                    f'value="{e(key)}"></label>')

        def text(key, label, pattern=None):
            pat = f' pattern="{pattern}"' if pattern else ""
            return f'<label>{label}<input type="text" name="{key}" value="{e(key)}"{pat}></label>'

        body = f"""
<a href="/">← Home</a><h1>Trading Research Lab</h1>
<div class="bar"><a href="/explore" style="font-size:18px;font-weight:650">Explore a stock →</a>
<span>Search NSE daily prices or try a fictional example. No files needed.</span></div>
<h2>Replay saved decisions</h2>
<p class="muted">Replay saved trading decisions against price bars and get an honest report card, after slippage and fees.
Runs on this computer only.</p>
{error_html}
<form method="post" action="/evaluate" enctype="multipart/form-data">
<input type="hidden" name="form_token" value="{html.escape(self.form_token, quote=True)}">
<section><h2>1. Decisions</h2>
<p>Start with your trading journal or saved signals. A broker fill can omit the original decision time and stop price. Never guess either value.</p>
<details><summary>How to prepare your files</summary>
<p>Open a copy of <code>examples/synthetic/decisions.jsonl</code> in a text editor. Replace the fictional rows with one JSON object per decision. Give each a unique ID, a time with offset, action, symbol, quantity and original stop. Save as UTF-8 JSONL. Raw broker statements and XML are unsupported.</p>
<p>To practise, choose the original decisions file, <code>candles.csv</code> and <code>config.json</code> from <code>examples/synthetic/</code>. Select Upload config.json below. For your own run you can enter settings directly.</p></details>
<label>Decisions file (<code>.jsonl</code>, one decision per line)<br><input type="file" name="decisions" accept=".jsonl,.json,.txt" required></label>
</section>
<section><h2>2. Price candles</h2>
<p>Export intraday prices from your chart provider for the same symbols and dates through session close. Match the columns in <code>examples/synthetic/candles.csv</code>. Use candle start times with offsets, e.g. <code>2026-01-05T09:15:00+05:30</code> for the 09:15–09:20 bar in India. Leave unknown volume blank. Match the bar size below.</p>
<div class="choice">
<label><input type="radio" name="candles_source" value="upload"{checked('candles_source', 'upload')}> Upload a CSV</label>
<label><input type="radio" name="candles_source" value="groww"{checked('candles_source', 'groww')}> Fetch from Groww (read-only)</label>
</div>
<label>Candles file (<code>symbol,time,open,high,low,close,volume</code>)<br><input type="file" name="candles" accept=".csv"></label>
<p class="muted">Groww fetch downloads candles for every symbol in your BUY/SHORT decisions, from the first to the last decision date. {token_line}</p>
</section>
<section><h2>3. Costs and exit rules</h2>
<div class="choice">
<label><input type="radio" name="config_source" value="form"{checked('config_source', 'form')}> Set them here</label>
<label><input type="radio" name="config_source" value="upload"{checked('config_source', 'upload')}> Upload config.json</label>
</div>
<div class="grid">
{text('currency', 'Currency')}{text('timezone', 'Timezone (IANA)')}
{text('session_open', 'Session open (HH:MM)', '[0-2][0-9]:[0-5][0-9]')}{text('session_close', 'Session close (HH:MM)', '[0-2][0-9]:[0-5][0-9]')}
{num('bar_minutes', 'Bar size (minutes)', '1')}{num('entry_slippage_bps', 'Entry slippage (bps)')}
{num('exit_slippage_bps', 'Exit slippage (bps)')}{num('flat_per_order', 'Flat fee per order')}
{num('rate_bps', 'Fee (bps of notional)')}
</div>
<p class="muted">Defaults are zero slippage and zero fees. Set your real costs: fees can turn a gross gain into a net loss.</p>
<h3>Exit rules to compare</h3>
<div class="rules">
<label class="rule"><input type="checkbox" name="rule_fixed"{box('rule_fixed')}> <strong>Fixed stop</strong></label>
<span></span>
{num('fixed_target_r', 'Target in R (blank = none)')}
<label class="rule"><input type="checkbox" name="rule_breakeven"{box('rule_breakeven')}> <strong>Breakeven</strong></label>
{num('breakeven_r', 'Move stop to entry after (R)')}
{num('breakeven_target_r', 'Target in R (blank = none)')}
</div>
<label>Config file (used only with "Upload config.json")<br><input type="file" name="config" accept=".json"></label>
</section>
<button type="submit">Evaluate</button>
</form>
{'<h2>Recent runs</h2><ul>' + recent + '</ul><p class="muted">Kept in memory until the app stops.</p>' if recent else ''}
<p class="muted">Simulation of independent opportunities, not a portfolio, not broker fills and not financial advice.</p>
"""
        return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
                "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                f"<title>Trading Research Lab</title><style>{APP_CSS}</style></head>"
                f"<body><main>{body}</main></body></html>\n")

    def _form_response(self, status, text):
        # Chrome sends Origin: null on POST under no-referrer.
        status, headers, body = self._page(status, text)
        headers["Referrer-Policy"] = "same-origin"
        return status, headers, body

    def _page(self, status, text):
        return status, {"Content-Type": "text/html; charset=utf-8", **SECURITY_HEADERS}, text.encode()

    def _text(self, status, message):
        return status, {"Content-Type": "text/plain; charset=utf-8", **SECURITY_HEADERS}, (message + "\n").encode()


def config_from_form(values):
    """Build a config dict from form fields. Numbers are parsed strictly; R02 validation happens in load_bundle."""
    problems = []

    def number(key, label, *, integer=False, optional=False):
        raw = str(values.get(key, "")).strip()
        if raw == "" and optional:
            return None
        if not NUMBER_RE.match(raw):
            problems.append(f"{label}: enter a number (got {raw!r})")
            return None
        if integer:
            if not re.fullmatch(r"[+-]?\d+", raw):
                problems.append(f"{label}: enter a whole number (got {raw!r})")
                return None
            return int(raw)
        value = float(raw)
        return int(value) if value.is_integer() and "." not in raw else value

    rules = []
    if values.get("rule_fixed"):
        rules.append({"rule_id": "fixed", "kind": "fixed_stop",
                      "target_r": number("fixed_target_r", "Fixed target R", optional=True)})
    if values.get("rule_breakeven"):
        rules.append({"rule_id": "breakeven", "kind": "breakeven",
                      "target_r": number("breakeven_target_r", "Breakeven target R", optional=True),
                      "breakeven_r": number("breakeven_r", "Breakeven trigger R")})
    config = {
        "schema_version": 1,
        "currency": str(values.get("currency", "")).strip(),
        "timezone": str(values.get("timezone", "")).strip(),
        "session_open": str(values.get("session_open", "")).strip(),
        "session_close": str(values.get("session_close", "")).strip(),
        "bar_minutes": number("bar_minutes", "Bar size", integer=True),
        "entry_slippage_bps": number("entry_slippage_bps", "Entry slippage"),
        "exit_slippage_bps": number("exit_slippage_bps", "Exit slippage"),
        "fees": {"flat_per_order": number("flat_per_order", "Flat fee"), "rate_bps": number("rate_bps", "Fee bps")},
        "exit_rules": rules,
    }
    if problems:
        raise InputError("Costs and rules form:\n" + "\n".join(f"  - {p}" for p in problems))
    return config


def parse_multipart(content_type, body):
    """Parse multipart/form-data into ({field: text}, {file field: bytes}) using the stdlib email parser."""
    if not content_type.lower().startswith("multipart/form-data") or "boundary=" not in content_type:
        raise ValueError("expected multipart/form-data")
    message = BytesParser(policy=policy.HTTP).parsebytes(
        b"Content-Type: " + content_type.encode("latin-1") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
    if not message.is_multipart():
        raise ValueError("malformed multipart body")
    fields, files = {}, {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        payload = part.get_payload(decode=True) or b""
        if part.get_filename() is not None:
            files[name] = payload
        else:
            fields[name] = payload.decode("utf-8", errors="replace")
    return fields, files


def serve(host="127.0.0.1", port=8765, open_browser=True):  # pragma: no cover - exercised manually
    """Run the app until Ctrl+C."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import sys
    import webbrowser

    app = App(host=host, port=port)

    class Handler(BaseHTTPRequestHandler):
        server_version = "TradingResearchLab"
        sys_version = ""

        def _dispatch(self, method):
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                status, headers, body = app._text(413, "Upload too large (limit 64 MiB).")
                self.close_connection = True
            else:
                status, headers, body = app.handle(method, self.path, dict(self.headers.items()),
                                                   self.rfile.read(length) if length else b"")
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def log_message(self, fmt, *args):
            sys.stderr.write(f"  {self.command} {urlsplit(self.path).path} -> {args[1] if len(args) > 1 else ''}\n")

    import socket

    bind = "::1" if host == "::1" else "127.0.0.1"

    class LoopbackServer(ThreadingHTTPServer):
        address_family = socket.AF_INET6 if bind == "::1" else socket.AF_INET
        daemon_threads = True

    httpd = LoopbackServer((bind, port), Handler)
    url = f"http://{'[::1]' if bind == '::1' else '127.0.0.1'}:{port}/"
    print(f"Trading Research Lab running at {url}  (Ctrl+C to stop; reachable from this computer only)")
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
    return 0
