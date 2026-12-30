# Product specification: Trading Research Lab

Version 0.2 draft. Trading Research Lab helps people explore historical stock prices, review trading decisions and compare simulated strategies. A beginner should be able to explain a result. A professional should be able to reproduce it.

| Scope | Status | Evidence |
|---|---|---|
| M1–M3 · R01–R12 | Implemented offline replay and reports | Cumulative `mvp` gate |
| M4–M6 · R13–R15 | Implemented optional fetch, local and hosted interfaces | Cumulative `hosted` gate plus separate browser and live checks |
| M7 · R16 | Implemented guided browser workflow | Cumulative `guided` gate and browser smoke test |
| M8–M9 · R17–R18 | Planned import and reporting improvements | Acceptance scenarios below |
| M10 increment · R19a | Local daily NSE explorer | Cumulative `explore` gate and live smoke check |
| M14 · R23 | Groww order-history review of actual fills | Cumulative `trades` gate and browser smoke test; not yet checked against a real Groww export |
| M15 · R24 | Backtest trust checks on another tool's trade list | Cumulative `backtest` gate and browser smoke test |
| M16 · R25–R27 | Charges calculator, broker comparison and share card | Cumulative `share` gate and browser smoke test |
| M17 · R28 | IPO notes from the offer document, without grey market data | Cumulative `ipo` gate and browser smoke test |
| M18 · R29 | Fill IPO financials from the person’s own Abridged Prospectus PDF | Cumulative `ipopdf` gate and browser smoke test |
| M19 · R30 | Pick an open IPO from a dated list published with the hosted site | Cumulative `ipolive` gate and browser smoke test |
| M21 · R32 | Pages that search engines can list, built from existing content | Cumulative `pages` gate and browser smoke test |
| M20 · R31 | Read-only calculators for AI apps at `/mcp` | Cumulative `mcp` gate; checked at the live address, not yet with a real AI app |
| Remaining M10–M13 · R19–R22 | Proposed research extensions | Separate data and calculation contracts required before implementation |

The active stage is recorded in [the harness manifest](harness/manifest.json). Implementation status does not certify a passing checkout or a live deployment. [The implementation plan](docs/implementation-plan.md) covers M0–M7. The roadmap below specifies subsequent work.

## Users and journeys

| User | Starting point | Successful outcome |
|---|---|---|
| First-time investor | Open a fictional example without files or an account | Explain how fees changed the result and identify the limits of the example |
| Self-directed trader | Enter a decision or map a spreadsheet and supply historical prices | Trace a simulated entry and exit, correct data errors and compare policies |
| Broker or research analyst | Load normalized files and an explicit configuration | Inspect assumptions, exclusions and individual fills, then reproduce the comparison offline |

Organize the experience around **Review my trades**, **Test a strategy** and, once R19 exists, **Explore a stock**. Offer **Learn with an example** from the first screen. Show only working actions. Explain that replay uses hypothetical fills even when the input decisions are real. Contract-note reconciliation beyond the R23 order-history review, personalized recommendations, accounts, order placement and live quotes are outside this roadmap.

## Original replay use case

An agent can produce convincing trading explanations while its decisions lose after costs. Researchers need an offline, reproducible way to replay saved decisions, compare exit policies and simple baselines, and distinguish simulated outcomes from actual execution.

The MVP serves a developer with normalized decision JSONL, OHLCV CSV and an explicit execution configuration. It requires no model account or broker subscription. It is not a trading bot and does not decide what to buy.

## MVP scope

- Load and validate normalized decisions, candles and configuration.
- Replay independent long/short decisions with fixed quantity under fixed-stop and breakeven exit policies, optionally with a target in R.
- Include explicit slippage and configurable, labelled fees.
- Calculate per-policy results, annual/side/confidence groups, concentration and the no-trade baseline.
- Export a reproducible manifest, ledger, summary JSON and a self-contained HTML report.

Deferred: live trading, model/API calls, automatic fetching, broker-specific importers, historical news reconstruction, order-book simulation, portfolio allocation/margin, tax advice, statistical significance claims, learned filters and optimization. Frozen breakout-entry queues and a candidate-selection/random baseline require separate later specs; do not present immediate-entry replay as a trigger rule.

## Requirements and contracts

### R01 — Standalone and offline

The package runs without any other project, secrets or network access. It only consumes explicit local inputs. Standard-library tests and the example evaluation must work offline after Python is installed. No telemetry, external assets or broker/model SDKs are required.

The exceptions include the explicit local NSE lookup (R19a) and the optional, separately invoked data-fetch command of R13, the loopback-only local web app of R14 and the hosted browser app of R15. That app runs this same Python code inside the visitor's browser. `evaluate`, the loader, replay, metrics and report never open a network connection. Fetching writes local files, and evaluation reads only those files.

R31 is the one exception that runs on a server. Calculator inputs that an AI app sends to `/mcp` are processed in memory by a function on the hosting provider. This code does not store or log them, and it makes no outside request.

### R02 — Validated inputs

Contract definitions are in `schemas/`. Decisions are JSONL with unique `decision_id`, an offset-aware ISO 8601 `decision_time`, `action` (`BUY`, `SHORT`, `HOLD`), `symbol`, integer `quantity`, `stop`, optional `confidence` and `reason`. Trading decisions require a nonempty symbol, quantity >=1 and finite positive stop. HOLD uses quantity 0 and stop null; its symbol may be null. Confidence is a label, not a probability.

Candles are CSV with `symbol,time,open,high,low,close,volume`. `time` is an offset-aware candle START timestamp. Prices are finite and positive; high >= open/close/low and low <= open/close/high. Volume is a finite nonnegative number or blank/null (unknown). Duplicate `(symbol,time)` rows, malformed rows and naive timestamps are rejected with actionable location information. The loader normalizes instants without changing their meaning, never silently overwrites duplicates and never fills missing observations.

Config has schema version 1, currency, IANA timezone, local session open/close, bar interval minutes, nonnegative entry/exit slippage bps, fee parameters and a nonempty list of uniquely identified exit rules. Reject invalid enums, non-finite numeric values, duplicate IDs and invalid/non-grid session boundaries. One bundle has one currency. Rounding money for display does not change calculation inputs.

Session open is earlier than close on the same local date; overnight sessions are outside this MVP. Session length is divisible by `bar_minutes`. Slippage must be below 10,000 bps to keep all fills positive. Reject booleans in numeric fields and unknown fields. JSON Schema describes record structure; the loader also enforces cross-field rules, timezones, uniqueness, finite values and OHLC bounds. Normalized records remain JSON-compatible objects, with offset-aware timestamp strings and numeric prices. Preserve null volume as null.

Python boundary: `contracts.load_bundle(decisions_path, candles_path, config_path) -> dict` returns `{"decisions": [...], "candles": [...], "config": {...}}` after validation; invalid input raises `InputError(ValueError)`. It must not mutate inputs. See synthetic examples for normalized shapes.

### R03 — Availability and entry

`decision_time` is when the decision becomes available. Enter at the first bar OPEN on the configured session grid at or after that instant; never use an earlier candle's open. A decision at 09:20 may use the 09:20 open, not 09:15. A decision at 09:17 waits until 09:20. The expected entry bar must exist; do not skip a missing expected bar and enter later.

Apply adverse entry slippage: BUY fill = open * (1 + bps/10000); SHORT fill = open * (1 - bps/10000). If the raw entry open is at/beyond the initial stop on the invalid side, return `not_entered` / `entry_beyond_stop`. A missing entry bar returns `not_entered` / `missing_entry_bar`. Decisions at or beyond the session close return `not_entered` / `after_session`; so does an earlier decision whose next grid bar would start at or after the close (no eligible bar remains). HOLD returns `not_entered` / `abstained`. Never charge a non-entered idea.

Each decision is independent; do not infer position allocation or account limits. Duplicate decisions are distinct only when their IDs differ. Clearly disclose that their summed P&L is not a tradable portfolio return.

Use the decision's local calendar date. A pre-session decision waits for that date's session open; a post-session decision does not roll forward to another day. Session-grid alignment is relative to session open.

### R04 — Stop, target and gap ordering

Effective initial risk/share is `(entry_fill - stop) * direction`, direction +1 BUY or -1 SHORT, and must be positive. For each bar from entry until exit:

1. Check an opening gap through the CURRENT stop: exit at the raw open. An open exactly at the stop, or a high/low exactly touching it, counts as reached.
2. Otherwise check the intrabar stop: exit at the stop.
3. Otherwise check the optional target: raw exit at its limit price, even if a favorable open is better (conservative convention).
4. If still open at the session's last bar, exit at its close.
5. For a surviving non-final bar, calculate any breakeven update for the NEXT bar.

Thus stop wins when both levels are touched; an earned stop update cannot protect the earlier portion of the same bar. Market/gap/close exits receive adverse exit slippage; target-limit exits do not. Broker partial fills, circuit bands and protective market-order caps are not modeled and must be disclosed.

### R05 — Exit-policy comparison

Each exit rule has `rule_id`, `kind` (`fixed_stop` or `breakeven`), nullable positive `target_r`, and for breakeven a positive `breakeven_r`. Target = slipped entry + direction * target_r * initial risk/share; null means none. Fixed-stop never modifies the initial stop. Breakeven moves it to the slipped entry after a bar reaches +threshold R, effective from the NEXT bar. A gap through that stop may still lose money.

Run the SAME decision, entry fill, quantity and inputs through each rule. Only exit behavior differs. Use actual trade direction for all comparisons. Do not label a hypothetical exit as a broker-confirmed fill.

### R06 — Session close and incomplete paths

The bar ENDING at session close is the final eligible bar. For a 09:30 close and 5-minute bars, use the 09:25 close; ignore bars starting at 09:30 or later. Require continuous expected bars from entry through actual exit. If a necessary bar is missing, return `unreplayable` / `missing_candle`, with unknown net/risk metrics null. A gap after an already determined exit is irrelevant. Never invent a close when the available data ends early. Mixed trading dates require the appropriate local session for each decision.

### R07 — Costs and outcomes

For each filled entry and exit, fee = `flat_per_order + notional * rate_bps / 10000`, charged separately per side, where notional = that side's slipped fill price * quantity. These are USER-SUPPLIED modelling parameters; they are not a claim about a broker's current tariffs. Other taxes, financing and subscription costs are absent unless explicitly incorporated into that fee assumption. Exit-rule comparisons use the same fee model.

Ledger numeric fields: `gross_pnl` = direction * (slipped_exit - slipped_entry) * quantity; `fees` = both modeled order fees; `net_pnl` = gross_pnl - fees; `initial_risk` = effective risk/share * quantity; `net_r` = net_pnl / initial_risk. Gross therefore already includes modeled execution slippage. Label it accordingly. JSON numbers retain up to eight decimal places, with display money rounded separately to two places. No NaN/Infinity output.

A successful completed trade has net_pnl > 0. Zero and negative net P&L are failures. Non-entered decisions and incomplete paths are separate statuses, excluded from completed-trade win rate and averages. Keep their counts and reasons visible.

### R08 — Deterministic ledger and summary

`engine.replay_case(case: dict) -> dict` evaluates one normalized fixture containing `decision`, `candles`, `config` and `rule_id`; tests compare its fields against the hand-calculated `expected` object. `engine.evaluate_bundle(bundle: dict) -> dict` produces `ledger` (all decision/rule pairs), `summary` and `manifest` ready for export.

Every ledger row has decision_id, rule_id, symbol, direction, status, reason, entry/exit timestamps and prices, quantity, gross_pnl, fees, net_pnl, initial_risk and net_r. Fields that have no established value are null, not zero. Non-entry reasons come from R03; completed exits use `stop`, `stop_gap`, `breakeven`, `breakeven_gap`, `target`, `session_close`.

Exact ledger key names are in `schemas/result.schema.json`, including `decision_time` and nullable `confidence` for grouping. Direction is +1 BUY, -1 SHORT, 0 HOLD. For `not_entered`, gross_pnl/fees/net_pnl are known zero; entry/exit fields, initial_risk and net_r are null. For an incomplete path, gross_pnl/fees/net_pnl/initial_risk/net_r are null, while already observed entry fields may remain populated. Exit timestamps for gaps/touches identify the bar start (intrabar time is unknown); a session-close exit uses the session close instant. Serialize result timestamps in the configured timezone with explicit offset.

Deterministic output order is `(decision_time UTC, decision_id, rule_id)` and canonical JSON uses sorted keys. Reordering valid input rows or appending bars strictly after a settled exit cannot change that outcome. Exclude generation timestamps from deterministic result comparisons. Hashes and timing assumptions are part of provenance.

### R09 — Metrics and honest baseline

For each rule, report decision count, completed trade count, non-entered/unreplayable counts, gross/net totals, mean/median net, net win rate, mean net R, modeled fees, and net profit factor. Profit factor is null when no losses exist; no divide-by-zero claims. Empty completed samples have count 0, totals 0 and rates/averages null.

Group by local session year, side and confidence (missing label = unknown). Rank stock contributions and show results after removing the top 1% positive trades (ceil of completed trade count; remove only positive trades) and the top three stock net contributors. Show counts as well as rupee amounts. No-trade baseline has net 0 and no trades; do not invent its win rate. Do not claim a positive total establishes an edge.

Any cumulative-P&L drawdown must include starting P&L 0, ordered closed trades, and the label 'closed-trade cumulative P&L of independent opportunities'. Mark-to-market drawdown, portfolio return/CAGR and significance testing are deferred.

API: `metrics.summarize(ledger, config) -> dict` returns `by_rule`, `groups`, `concentration`, and `baseline`. Every configured rule appears in `by_rule`, even without observations. Rule metrics use keys `decisions`, `completed`, `not_entered`, `unreplayable`, `gross_pnl`, `fees`, `net_pnl`, `mean_net`, `median_net`, `win_rate` (fraction 0–1), `mean_net_r`, `profit_factor`. Only completed rows contribute financial totals and denominators. Profit factor is sum of positive net divided by absolute sum of negative net; zeros count in win-rate denominator.

`groups[year|side|confidence][label][rule_id]` contains the same metrics; year is the local decision-session year, side is BUY/SHORT/HOLD, and unknown confidence uses `unknown`. `concentration[rule_id]` includes `stock_contributions` and `without_top_trades` / `without_top_stocks`; each removal summary has `removed_count`, `remaining_count`, `net_pnl`. Rank completed-stock net contributions descending (symbol breaks ties); remove up to three stocks, even if some contributions are zero or negative. Rank positive trades by net descending (decision ID breaks ties); remove up to ceil(completed count * .01). Baseline is exactly `{"name":"no_trade","trades":0,"net_pnl":0,"win_rate":null}`. Currency labels come from config, not a hardcoded rupee assumption.

### R10 — Report and CLI

`report.render_report(results: dict) -> str` returns HTML containing explicit assumptions, policy names, gross/net distinction, counts and exclusions, baseline, confidence and concentration summaries, and an individual decision ledger. Escape user-provided text. Include no remote scripts/fonts/assets, auto-submission or tracking.

`python -m ai_trading_report_card evaluate --decisions PATH --candles PATH --config PATH --output DIR` loads, validates, evaluates and writes `manifest.json`, `ledger.json`, `summary.json`, `report.html`. Exit 0 means success, 2 invalid inputs/config/arguments, 1 unexpected failure. No partial success report after an input error. Existing output artifacts are not overwritten unless `--overwrite` is explicitly supplied; never permit output paths that overwrite inputs.

For a simple verifiable input boundary, reject an output directory that is any input file's parent or is itself an input file, including resolved-path aliases, even with `--overwrite`. All tests exercise this using temporary copies, never the supplied example directory.

`status` is implemented in the scaffold and reports the active development stage without claiming the evaluator works. Until implementation, `evaluate` fails explicitly. Output manifest records tool/schema version, SHA-256 hashes of all three inputs, normalized config, assumptions and stage. Never embed raw prompts, credentials or account metadata implicitly.

Manifest uses `input_sha256` keys `decisions`, `candles`, `config` regardless of source filenames. Its hashes cover original bytes, not normalized records. Update packaged `src/ai_trading_report_card/development-stage.json` alongside the harness active stage; only a completed MVP may set `evaluation_available` true.

### R11 — Harness and delivery

`python scripts/check.py` reads the active stage in `harness/manifest.json`; `--stage scaffold|inputs|replay|mvp` selects a gate explicitly. Gates are cumulative. Run from any working directory. Tests run without network and use temporary output directories. M0 passing does not satisfy R02–R10.

CI runs the active gate on Python 3.11 and 3.12. A tagged release must also pass `--stage mvp`. Do not skip product tests or rewrite golden values to claim completion. See the stage/test mapping in the harness manifest and [docs/implementation-plan.md](docs/implementation-plan.md).

### R12 — Provenance and public boundary

All included examples use fabricated instruments and prices. This project has no dependency on any other project. Design lessons are documented in [docs/design-lessons.md](docs/design-lessons.md). The project is released under the MIT license ([LICENSE](LICENSE)). Package publication still requires a separate user request.

### R13 — Optional read-only Groww candle fetch

`python -m ai_trading_report_card fetch-groww --symbols SYM[,SYM...] --from YYYY-MM-DD --to YYYY-MM-DD --output DIR [--exchange NSE|BSE] [--interval MINUTES] [--overwrite]` downloads intraday CASH-segment candles from the Groww Trade API and writes `candles.csv` (the R02 format) plus `fetch-manifest.json` to DIR.

- **Read-only boundary.** The client may only issue HTTP GET to `https://api.groww.in/v1/historical/candles`. Any other method or path is refused in code before a request is made. No order, portfolio, login or token endpoint is called.
- **Credentials.** The access token is read only from the `GROWW_ACCESS_TOKEN` environment variable, never from arguments or files. It is never printed, logged or written, and error messages redact it. A missing token exits 2 and writes nothing.
- **Request contract (Groww docs as of 2026-12-02).** Headers `Authorization: Bearer <token>`, `Accept: application/json`, `X-API-VERSION: 1.0`. Query `exchange`, `segment=CASH`, `groww_symbol=<EXCHANGE>-<SYMBOL>`, `start_time`/`end_time` as `yyyy-MM-dd HH:mm:ss`, `candle_interval` (1, 2, 3, 5, 10, 15, 30, 60 or 240 minutes). Date ranges are split into non-overlapping whole-day chunks within the documented maximum span (30 days for 1–5 minute candles, 90 for 10–30, 180 for 60–240).
- **Response mapping.** A `SUCCESS` payload's `candles` rows `[time, open, high, low, close, volume, oi?]` become `symbol,time,open,high,low,close,volume` with the plain trading symbol. Open interest is dropped. A null volume stays blank (unknown). Timestamps may be `yyyy-MM-ddTHH:mm:ss`, `yyyy-MM-dd HH:mm:ss` or epoch seconds. Naive strings are interpreted as Asia/Kolkata (assumption: the docs state no timezone) and written with an explicit `+05:30` offset.
- **Candle labelling.** The tool treats Groww timestamps as candle START times (assumption: not stated in the docs). As a guard, if any day has a candle stamped at the 15:30 session close but none at the 09:15 open, the data looks end-labelled: fetch fails and writes nothing, rather than shifting times.
- **Fail closed.** A `FAILURE` response, HTTP error, malformed row, non-finite or non-positive price, OHLC violation, or duplicate (symbol, time) aborts the fetch with a message naming the symbol and request window, and nothing is written. Fetched rows are passed through the R02 candle validator before writing. Missing bars are never invented. Transient errors (HTTP 429/5xx, `GA003`) are retried up to 3 times with backoff. Requests are spaced at least 0.25 s apart.
- **Output.** Same overwrite and atomic-write rules as R10. `fetch-manifest.json` records the source, endpoint, symbols, range, interval, chunk windows, row counts per symbol, `fetched_at` (UTC), the stated assumptions and the SHA-256 of `candles.csv`. It never records the token.
- **Testing.** All tests use an injected fake transport with fabricated responses. The offline harness still blocks real network access. A live check needs the user's own token and is manual.

Fetched market data is the user's. It belongs in a gitignored location such as `local-validation/` and is never committed or redistributed (R12).

### R14 — Local web app

In a source checkout the local landing page at `/` uses the R16 Simple/Pro interface. The script-free R14 form below is available at `/classic` and remains the fallback for installations without web assets. The local guided shell serves only its own scripts, icon and three synthetic examples. Its protected multipart POST routes `/guided/preview` and `/guided/run` reuse the R15 input processing on loopback with manifest runtime `local`. Only the shell allows same-origin scripts, same-origin requests and sandboxed report frames. It does not load Pyodide or send files off-device. The hosted R15 app keeps its browser runtime.


`python -m ai_trading_report_card serve [--port N] [--host 127.0.0.1|localhost|::1] [--no-browser]` starts a local HTTP server and opens the browser. It is a front end to the same loader, replay, metrics and report. It adds no financial behaviour.

- **Workflow.** The form takes a decisions file (required). Candles come from either an uploaded CSV, or a Groww fetch (R13) for every symbol in the BUY/SHORT decisions over the first to last local decision date. The config comes from either an uploaded JSON file, or form fields (currency, timezone, session open/close, bar minutes, entry/exit slippage bps, flat fee, fee bps, and a fixed-stop and/or breakeven rule with optional target R). The form defaults are NSE hours (09:15–15:30 Asia/Kolkata, 5-minute bars, INR) with zero slippage and zero fees, shown explicitly so the user sets them deliberately. Form values pass the same R02 config validation as a file.
- **Results.** A valid submission redirects to `/runs/<id>/`: the R10 report with links to download `ledger.json`, `summary.json`, `manifest.json`, `config.json`, `decisions.jsonl` and `candles.csv`. These are the same contents `evaluate` would produce for those inputs, and `manifest.json` adds `candles_source` (`upload` or `groww`). Invalid input re-shows the form with HTTP 400 and the escaped R02 error list, and creates no run. Runs are kept in memory only (at most 20, oldest dropped). Nothing is written to disk outside a temporary directory, which is removed after each evaluation.
- **Security.** It binds to loopback only; any other host is refused before binding (exit 2). Requests whose `Host` header is not the bound loopback address are refused with 403 (DNS-rebinding guard). POSTs need the per-server random form token and a same-origin `Origin` when one is sent (CSRF guard). Request bodies are limited to 64 MiB (413). Local forms use `Referrer-Policy: same-origin` to preserve Origin on form submissions. Other local pages use `Referrer-Policy: no-referrer`. Except for the guided shell, every page sends `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'`, `X-Content-Type-Options: nosniff` and `Cache-Control: no-store`. Pages contain no scripts or remote assets, and all user text is escaped. R19a adds local GET and POST /explore. The script-free routes are `GET /classic`, `GET /health`, `POST /evaluate`, and `GET /runs/<id>/` plus the run's named files. Anything else is 404, and a wrong method is 405.
- **Credentials.** The Groww token is read only from the server process's `GROWW_ACCESS_TOKEN` environment variable. The page shows whether it is set and never asks for it, displays it or stores it.
- **Testing.** Tests drive the request handler directly, with no sockets, and fake the Groww transport.

### R15 — Hosted browser app (static, client-side)

`python scripts/build_web.py [--out DIR]` builds a static site (default `web-dist/`) that can be hosted on any static host; `vercel.json` configures Vercel. Visitors evaluate decisions entirely in their own browser: Pyodide (CPython compiled to WebAssembly) runs the unmodified loader, engine, metrics and report modules.

- **Privacy.** Uploaded files are read by the browser and passed to Python in memory. They are never sent to any server. The only network requests are for the site's own files and the pinned Pyodide runtime (code, not user data). The page says so.
- **Python boundary.** `browser.evaluate_texts(decisions, candles, config=None, form=None) -> dict` takes file contents as text (config from a file, or from form values via the R14 form rules) and returns `{"ok": true, "files": {name: text}, "summary": {...}}`, where `files` holds `report.html`, `ledger.json`, `summary.json`, `manifest.json`, `config.json`, `decisions.jsonl` and `candles.csv`. These are the same contents `evaluate` produces for the same inputs, and the manifest adds `candles_source: "upload"` and `runtime: "browser"`. On invalid input it returns `{"ok": false, "error": "<R02 error text>"}`. It writes only to a private temporary directory, which it removes.
- **Build.** The site contains `index.html`, `app.js`, `py/manifest.json` (the shipped Python files and their SHA-256), exactly the modules the browser needs (`__init__`, `contracts`, `numeric`, `engine`, `metrics`, `report`, `webapp`, `browser`, `development-stage.json`) and the synthetic example inputs. It never ships `sources/` (Groww, network code), tests, `local-validation/` or `artifacts/`. The build is deterministic.
- **Runtime.** Pyodide v0.29.0 is loaded from its versioned npm files at `https://cdn.jsdelivr.net/npm/pyodide@0.29.0/`. `pyodide.js`, `pyodide.asm.js`, the WebAssembly file, the standard library and the lock file must each match a pinned SHA-384 hash. Packages come from `https://cdn.jsdelivr.net/pyodide/v0.29.0/full/` and must match the hash in that lock file. The page refuses any other cross-site request. The `tzdata` package is loaded for time zones. Before importing, the page checks each Python file against its hash in `py/manifest.json`.
- **Report display.** The report is shown in a sandboxed iframe (`sandbox` with no permissions, `srcdoc`). Downloads are Blob URLs. No user text is inserted as HTML outside the escaped report.
- **Security headers (vercel.json).** `Content-Security-Policy: default-src 'none'; script-src 'self' https://cdn.jsdelivr.net/npm/pyodide@0.29.0/ 'wasm-unsafe-eval'; connect-src 'self' https://cdn.jsdelivr.net/npm/pyodide@0.29.0/ https://cdn.jsdelivr.net/pyodide/v0.29.0/full/; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data: blob:; frame-src 'self' blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`, plus `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and a `Permissions-Policy` denying camera, microphone, geolocation and payment.
- **Not in the hosted app.** Groww fetch (the CORS and token-exposure rule: create `candles.csv` with `fetch-groww` locally), accounts, server storage, analytics.
- **Exception: `/mcp` (R31).** The same Vercel project also serves one server function for AI apps. The pages never call it, uploaded files still never leave the browser, and the static build does not contain it.
- **Testing.** `evaluate_texts` and the build output are tested offline. The in-browser run is verified manually in a headless browser, because it needs the Pyodide download.

## MVP acceptance decision

MVP complete means all cumulative `mvp` tests pass, every requirement has its required evidence, the synthetic evaluation command creates all four artifacts offline, a clean rerun is deterministic, and the README accurately describes supported behavior and omissions. Passing examples is necessary but does not establish real-market realism or trading profitability.

## Platform roadmap

M7–M9 target the R15 browser app first. Keep the R14 local form usable without JavaScript and the R10 download self-contained. Shared report changes apply to all entry points. Both modes use the same Python validation, replay, metrics and exports. Preserve the normalized file path for existing users. These milestones change how people supply and understand data, without changing R02–R09 calculations.

### R16 — M7 · Guided home and Simple / Pro modes

- Start in Simple mode. Lead with the sample and a short explanation of what users need for their own analysis. Review opens data selection. Test opens the same workflow with policy comparison in focus. Until R20, testing means comparing supported exits on saved decisions.
- Guide users through data selection, review, assumptions and results. Show progress, Back and a way to start over. Keep draft inputs in memory when moving between steps. Confirm before discarding a populated draft. Running the sample must preserve that draft and clearly label the sample.
- Simple mode explains terms beside the relevant control. For example, 10 basis points means 0.10%, and 1R represents the initial risk defined by the replay rules. Pro exposes exact field names, units, policy IDs, configuration upload and artifact downloads. A mode change only changes presentation. Summarize every active setting hidden by Simple mode.
- Before running user data, show currency, timezone, session, bar interval, fees, slippage and exit rules, including values from uploaded configuration. Require confirmation of assumptions. Explicitly call out zero fees or zero slippage. Editing assumptions invalidates confirmation. Never infer broker charges.
- Distinguish loading, ready, running, success, invalid input, empty results and runtime failure. On input changes or a new attempt, hide obsolete results, clear the report and revoke old download URLs. Prevent concurrent runs and ignore late responses for superseded inputs. Preserve valid draft fields after errors and offer retry. Explain runtime downloads separately from local file processing.

**Acceptance**

1. Open the example, return to a partially completed draft, change modes twice and go back one step. Files, mappings when available, numbers and rule selections survive. Evaluating identical inputs in both modes yields identical ledger and summary.
2. After a successful example, submit a missing file, then a malformed one. Neither attempt leaves sample totals or downloads available. Correcting the error allows exactly one new run.
3. With zero fees, a visible warning appears before confirmation. Change a fee after confirmation and verify that confirmation is required again.

**Menu.** A row of tools stays at the top of every page: Trades, Calculator, Backtest, IPOs, Replay and Learn. It marks the open tool, works with a keyboard and fits a 360 px screen without scrolling. Moving between tools keeps what was typed. Replay returns to an unfinished draft. The menu, links and Back button work while a calculation runs or the runtime loads. Leaving the page drops that calculation, and its result never appears later. The inputs on the page stay locked until it ends. Opening Trades, Calculator, Backtest or Replay starts the runtime download in the background, unless the device asks to save data. IPOs waits until the form is used.

**Site pages.** The home page opens with a sample report whose figures and chart must equal the R23 review of the shipped sample file. The report starts near the top of the first screen and has three views: overview, findings and brokers. Four tool cards follow. Their figures come from the shipped samples or the calculator, and the replay card is an unscaled illustration with stated prices. Then come one worked trade that must equal the R25 calculator, four links to lessons, and common questions, which hold the method and data handling. **Charge steps.** The site has one chart of its own: a bar for the result before charges, a step down for each kind of charge, and a bar for the result after them. It appears in the trade review, backtest check, calculator, share image, home page and logo. Its figures come from R23 to R25, and the page only places them. A charge of zero has no step. The trade review also draws results by entry time and the three largest wins and losses, or every trade when there are six or fewer. Bars carry their amounts in text, and the same figures stay in tables. About, Privacy and Terms are pages of the same document, and so are the lessons under **Learn**. Lessons use made-up trades and companies only: SEBI allows market prices in education after a 30-day lag, and the site uses none. Every worked figure and rate in a lesson must equal the R23 and R25 results. Lessons name no security and recommend no strategy, and any outside statistic links to its source. Every page has its own address (`#trades`, `#privacy` and so on), so links and the browser's Back button work. Unknown paths show `404.html`. The Simple/Pro switch appears only in Replay, the one tool it changes. **Light and dark.** The site follows the device. A button in the header switches modes. Only a choice that differs from the device is stored, as `theme` in local storage, and switching back removes it. Nothing else is stored. The report on screen matches the site, and its download stays unchanged. The Privacy page must match what the site does: update it with any change to hosting, runtime, storage or outside requests. Fonts are served from the site itself under the SIL Open Font License.

### R17 — M8 · Guided import and manual entry

**File guidance (first increment).** Before file selection, explain where to find the original decision and historical prices, how to prepare each file, and why a fill alone may be insufficient. Provide matching fictional downloads in the browser app and a path to run them without importing anything. The local form should point to bundled examples and its read-only fetch option. Explain how to set assumptions without a JSON file. Test template downloads against the shipped example bytes and verify that reading help preserves a draft. XML and raw broker statements are unsupported.

Support direct R02 inputs, a decisions CSV and manual decisions. All paths require compatible price candles and configuration for replay. Provide downloadable synthetic templates, field help and a preview of normalized values before evaluation. Distinguish decisions from executed orders. Do not reconstruct missing stops or decision times from fills.

- Use UTF-8 CSV with a header. The decisions template uses the R02 decision field names. Map source columns explicitly to canonical decision or candle fields. Suggest exact header matches, flag ambiguous or duplicate mappings and require confirmation for renamed or unused columns. Keep original files unchanged.
- Manual entry collects the R02 fields with action-specific controls. Allow adding, editing and removing draft rows. Require unique IDs and offset-aware timestamps. Explain candle start times with a concrete example. Show symbols, date range, row counts and unknown volume in review.
- Validate the entire normalized bundle with R02 before replay. Show file, source row, field, problem and a correction example where applicable. Preserve mappings for correction. Never discard invalid rows or shift timestamps silently. Distinguish invalid records from valid but incomplete candle paths handled by R03 and R06.
- Export the canonical inputs used for replay. For converted data, specify a versioned provenance extension before implementation recording source hashes, mapping and conversion version separately from canonical hashes. Exclude raw extra columns and local paths.

**Acceptance** — Map a renamed quantity column and compare its replay with equivalent JSONL and manual entry. A duplicate ID on a row beyond the preview blocks evaluation and identifies that row. A naive timestamp requires correction. Blank volume remains unknown. A missing entry bar gives R03 no entry. A missing required bar after entry gives R06 unknown outcome.

### R18 — M9 · Explainable visual reports

- Lead with the data source, period, currency, policy name, completed and excluded counts, gross result, modeled fees and net result. Explain that simulated fills already include slippage. Put the independent-opportunity disclosure beside totals. When nothing completed, lead with “No completed trades”, show reasons and leave undefined rates unavailable.
- Explain outcomes using deterministic text derived from the same result as the ledger. Separate no-entry decisions from unknown outcomes. Show the zero baseline, sample limitations and concentration. Avoid declaring a winning strategy from a sample.
- Provide a gross-to-net comparison, a policy comparison and a price chart with simulated entry and exit markers linked to a selectable ledger row. Label time zone, price units and missing intervals. Offer equivalent tables and printable HTML. Keep interactive controls in the app and retain the sandboxed R15 report and existing exports.
- Pro users can filter the ledger by symbol, side, status and policy and inspect timestamps, reasons, risk, fees and provenance. Clearly distinguish filtered rows from whole-run totals and downloads.

**Acceptance** — With the bundled synthetic example of 5 January 2026, explain that two decisions completed per policy and one HOLD was excluded. At ₹1 per order and zero slippage, four orders cost ₹4. Fixed stop gives ₹0 gross and −₹4 net. Breakeven gives −₹2 gross and −₹6 net. Doing nothing gives ₹0. Each chart and table must reconcile with the same ledger. Test a separate all-unknown fixture and a break-even net outcome.

## Later research extensions

The following scenarios define scope for discovery. Before implementing each milestone, document data availability, schemas, formulas, rounding, missing-data behavior and independently calculated fixtures. Keep optional datasets separate from the existing evaluation bundle. New sources require an explicit acquisition and permitted-use design.

### R19 — M10 · Explore historical stocks

Search loaded instruments by symbol and by company name when metadata exists. Disambiguate exchanges. Offer a session watchlist, line and candlestick views, range selection and comparison against a supplied benchmark. Show source, last observation, timezone, coverage and adjustment status. Explain missing metadata, price gaps and unavailable ranges. Provide price-only exploration without a decisions file.

**Acceptance** — Search two fabricated instruments with the same symbol on different exchanges. Select one, add and remove it from the watchlist and change the date range. Identify both correctly, preserve gaps and suppress comparison when there is no common period. No network request is triggered by search.

#### R19a — Local daily stock explorer

This independently testable part of R19 takes priority over the remaining R17 work. Under R14, GET /explore and the fictional example require no network. A protected POST /explore sends only an explicit ticker fragment or a selected ticker and 1, 2 or 3 months to the official [NSE Bhavcopy MCP](https://www.nse.in/nse-mcp) for personal educational use. No automatic fetch, credentials, persistent cache, redistribution, model calls or connection from the hosted app.

- Search with `search_symbols(query)`. Display matches with last observed dates and never auto-select a partial match. Request `get_stock_history(symbol, months, endDate="today")` on selection. Handle empty matches, provider errors and unavailable data explicitly.
- Validate the returned symbol, count, distinct ISO session dates, one series and finite positive daily OHLC (supported range ₹0.000001 inclusive to ₹10¹⁸ exclusive) with high/low enclosing open/close. Volume may be a nonnegative integer or unknown. Sort by date, retain gaps and show daily candles spaced by calendar date alongside a table. Show actual coverage, source, last observed close in INR and adjustment uncertainty. Never supply daily records to intraday replay.
- Acceptance uses fabricated responses. Verify the selected symbol and period, the latest close for out-of-order rows, empty days and unknown volume. Errors must not produce stale charts. Verify loopback protections, an offline example, and isolation from uploaded data and the hosted build.

### R20 — M11 · Reproducible research

Support saved, portable research settings, historical screeners, indicator definitions and side-by-side strategy experiments. Define lookback, warm-up and signal availability per indicator. Record the universe, evaluation dates, tested variants, costs and baseline. Separate development and untouched evaluation windows. Record any reuse of evaluation data.

**Acceptance** — Reload exported settings against identical inputs and reproduce results. Changing a later candle cannot change an earlier signal. Insufficient history displays “Unavailable”. Flag comparisons with different input periods or assumptions.

### R21 — M12 · Capital-aware portfolio simulation

Provide a separate simulator and output schema for shared cash, position sizing, concurrent positions, exposure and equity. Specify initial capital, event ordering, rejected orders, fees, valuation gaps, short-sale constraints and drawdown conventions before coding. Keep R03–R09 independent replay available and unchanged.

**Acceptance** — Two simultaneous entries each affordable alone exceed the combined cash budget. Apply the documented priority and sizing rule, reconcile cash and positions and show why any order was reduced or rejected. Distinguish closed-trade and marked-to-market drawdown.

### R22 — M13 · Company fundamentals

Show sourced financial statements, historical trends, valuation measures and peer comparisons with period, currency, units, publication time and revision history. Specify ratio definitions and comparability rules. Historical analysis must use the version available at the selected time.

**Acceptance** — A statement published after the selected date stays unavailable. A later restatement cannot alter an earlier view. Missing inputs or an undefined denominator produce an explanation instead of a zero or infinite ratio.

### R23 — M14 · Review actual trades from a Groww or Zerodha file

Answer "what did my trades earn after charges, and where did the money go?" from the stocks order history a user downloads from Groww (Profile, Reports, Transactions, Stocks order history) or the equity tradebook from Zerodha (Console, Reports, Tradebook). The app shows both sets of steps beside the file input. This reads **actual fills**. It never runs the R03–R08 replay, needs no stop, price file or settings, and does not change replay results.

**Input.** One `.xlsx` or UTF-8 `.csv` of at most 16 MiB (64 MiB unpacked). Rows above the header are ignored and never returned, because they hold the client's name and code. Headers match case-insensitively: `Type`, `Quantity`, `Value`, `Execution date and time`, `Order status` and at least one of `Symbol`, `ISIN`, `Stock name` are required. `Exchange` and `Exchange Order Id` are optional. `Value` is the total for the row, so fill price = Value / Quantity. Times without an offset are India time, day first. A time of day is required.

**Zerodha.** Recognize the tradebook by `price` without `value`. Require `trade_type`, `quantity`, `price`, `order_execution_time` and `symbol` or `isin`. `exchange`, `segment` and `order_id` are optional. Each row is one completed fill and value = price × quantity. Any segment other than `EQ` stops the import. Underscores and spaces in headers are equivalent.

**Unusable files.** Explain how to remove a password from a locked Excel file (Groww's help page says its report opens with the PAN) and never ask for that password. Reject order ids that a spreadsheet shortened to scientific notation, since separate orders would merge.

- Only `Executed`, `Complete` or `Completed` rows count. Report every other status with its row count. A malformed executed row stops the import and names the row and field. Never repair or drop it silently. Keep identical rows, because an order can have equal partial fills, and show a warning.
- **Same-day trades.** For one instrument and date, buys and sells pair first in, first out up to the smaller total. These are `intraday`. When the sell came first the trade is a `SHORT`. At the same minute a buy sorts first. The file does not state the product (MIS or CNC), so selling a holding and buying it back the same day also appears as intraday.
- **Delivery.** Remaining sells close the oldest remaining buys from earlier dates. A sell without an earlier buy in the file is `unmatched` and a buy without a later sell is `open`. Show both and leave them out of P&L. Never guess a cost.
- Pairings that share an order form one trade within the same instrument, type and side. Entry and exit are quantity-weighted averages.

**Charges** are estimates at one stated rate card, not a contract note. Groww brokerage per executed order: 0.1% of value, at least ₹5 and at most ₹20. Zerodha: 0.03% intraday, at most ₹20 with no minimum, and nothing on delivery. STT 0.025% on intraday sells and 0.1% on both delivery sides. Stamp duty on buys 0.003% intraday and 0.015% delivery. Exchange 0.00297% NSE and 0.00375% BSE (unknown exchange uses NSE). SEBI 0.0001%. IPFT 0.0001% on NSE only. GST 18% of brokerage, exchange, SEBI and IPFT. DP ₹20 (Groww) or ₹13 (Zerodha) plus 18% GST per instrument and day of delivery sales worth ₹100 or more. Split per-order and per-day amounts by quantity. Rows without an order id are separate orders. Apply the same rates to older trades and say so.

**Results.** Gross, charges, net, win rate (net above zero), average win and loss, profit factor, the win rate needed to break even at those averages, trades that charges turned from a gain into a loss, net without the three best trades, and cumulative net by exit time. Group by entry time, stock, side, type and weekday. Compare trades opened within 30 minutes after a losing exit on the same day with the rest. Findings are deterministic text from these values. A group finding needs at least 5 trades and at most 80% of all trades. Under 20 trades, say the sample is too small to judge. State that separating bad entries from bad exits needs price history, which this review does not use. No recommendation to trade any security.

Flag a delivery trade whose exit is at most 60% of its entry as a possible split or bonus. Unadjusted quantities can make P&L wrong.

**Acceptance** — INFY buy 10 for ₹15,000 at 09:20 and sell 10 for ₹15,100 at 10:05 on NSE gives ₹100 gross. Charges are ₹40.87 rounded (brokerage 30.10, exchange, SEBI and IPFT 0.95, GST 5.59, STT 3.78, stamp duty 0.45), so net is ₹59.13. A sell with no earlier buy stays unmatched. Name and client code above the header never appear in any output. CSV and XLSX of the same rows give the same trades. The same INFY trade in a Zerodha tradebook costs ₹16.01: brokerage 9.03, exchange, SEBI and IPFT 0.95, GST 1.80, STT 3.78 and stamp duty 0.45.

### R24 — M15 · Check whether a backtest deserves trust

Answer "how much should I believe this backtest?" from the closed trades another tool produced. This does not run a strategy, fetch prices or use a model. It cannot prove that a strategy works.

**Input.** One `.csv` or `.xlsx` within the R23 size limits, with one row per closed trade: `Symbol`, `Side` (`BUY`/`LONG` or `SELL`/`SHORT`, the opening side), `Quantity`, `Entry time`, `Entry price`, `Exit time`, `Exit price`. Common header names are accepted and listed in the app. Times may be dates only. Any bad row stops the check and names the row. An exit earlier than its entry is an error. Prices must exclude charges. Indian cash equity only: refuse symbols that look like options or futures, because their charges differ. The user also states how many versions of the strategy they tried (1 to 10,000) and whether to use Groww or Zerodha charges.

**Money.** Gross is price change times quantity. Estimated charges reuse the R23 rate card, with every row as its own two orders. Same-date trades are intraday and the rest are delivery. A short held overnight gets a warning, because cash-market shorts cannot be carried. Extra slippage of `s` per side costs `s × (entry value + exit value)`, shown at 0%, 0.05%, 0.10% and 0.20%.

**Six checks**, each `pass`, `warn` or `fail`. The limits are stated rules of thumb.

| Check | Fail | Warn |
|---|---|---|
| Number of trades | under 30 | under 100 |
| After charges | net at or below 0 | charges take over half of a positive gross |
| Best trades removed (top 5%, at least one) | rest at or below 0 | rest is under half of net |
| Extra slippage | net at or below 0 with 0.05% a side | at or below 0 with 0.10% |
| Later half by exit time | later half at or below 0 | earlier half at or below 0 |
| Luck | chance above 20% | chance above 5% |

**Luck.** Assume no edge: each trade's net result was equally likely to have the opposite sign. The chance is the share of sign patterns with a total at least as large as the real one. Count every pattern up to 15 trades, otherwise use the normal approximation with variance equal to the sum of squared results. With `v` versions tried, report `1 − (1 − p)^v`. This assumes independent trades and versions, so call it rough.

**Verdict**, first match: net at or below 0 "loses money after charges"; under 30 trades "Not enough evidence"; any fail "Fragile"; any warning "Promising, with gaps"; otherwise "Passed these checks". Even a pass says to test new data the strategy has not seen. No recommendation to trade.

**Acceptance** — Five trades netting 2, 3, −6, 1 and 10 (total 10) have a 9 in 32 chance: a pattern counts when its negative amounts add up to 6 or less, which is none, 1, 2, 3, 6, 1+2, 1+3, 2+3 and 1+2+3. Luck is 28.1%. Three versions make it 62.9%. A file with one option contract is refused.

### R25 — M16 · Charges calculator for a planned trade

Answer "what must this trade do to cover its charges?" Inputs: entry price (whole paise), whole quantity, buy or short, same day or overnight, broker, and an optional stop and target. No market price is fetched and no view on the trade is given. Trade value is ₹100 to ₹100 crore. Refuse an overnight short, a stop on the winning side and a target on the losing side.

Use the R23 rate card with one order each way on NSE. Breakeven is the first exit price, moving one paisa at a time in the trade's favour, with net at or above zero. With a stop and a target that is profitable after charges, the win rate needed is `loss / (win + loss)` from those two net results. If the target does not cover charges, say so and give no win rate. The breakeven, stop and target results each carry `costs`: brokerage, taxes and fees, and the DP charge, which add up to `charges`. R31 returns them too.

**On the home page.** Two sliders and two choices show what is left of a gain on ₹250 shares: seven trade values from ₹5,000 to ₹5 lakh, eight rises from 0.2% to 5%, intraday or delivery, and either broker. `scripts/make_keep.py` works out every result with this calculator and writes `web/keep.json`. The page only looks them up, so nothing downloads and no formula is repeated. A test compares the file with the calculator. A gain smaller than its charges is shown as a loss. Without the file, the first example stays and the sliders are hidden.

One bar splits the gain into what is kept and what charges take. When charges are larger, the bar is all charges and a mark shows where the gain ends.

**Acceptance** — Buy 100 at ₹250 and sell at ₹252, same day, at Groww: ₹200.00 before charges, ₹56.13 of charges and ₹143.87 after. ₹5,000 of shares up 0.2% gains ₹10 and loses ₹3.59 after ₹13.59 of charges.

**Acceptance** — Buy 20 at ₹500, same day, stop ₹495, target ₹510. Groww: breakeven ₹501.36, net −₹127.00 at the stop, ₹172.56 at the target, 42.4% needed. Zerodha: ₹500.54, −₹110.56, ₹189.24, 36.9%.

### R26 — M16 · Same trades at the other broker

R23 results also price the same closed trades with each supported rate card, and show brokerage, DP, taxes and other charges, and the total. Nothing else changes: same fills and pairing. State the difference as a fact without recommending a broker. Say that account fees, offers and service are not included. The uploaded file's own broker must equal the R23 charges exactly.

### R27 — M16 · Share card

R23 and R24 results offer an image made on the device. Python supplies every word and number, and JavaScript only draws. Two versions: without rupee amounts (default) and with them, which the user turns on. Neither includes stock names, quantities, prices, order ids, the file name, name or client code. The card says that charges are estimated, shows the site address, and marks the bundled sample "Fictional sample". Nothing is uploaded. Sharing opens the device's share sheet after a tap, or saves a PNG where that is unavailable. Changing results removes the old card.

### R28 — M17 · IPO notes from the offer document

Help a person organize eleven points before an IPO: revenue growth, profit growth, operating cash flow, ROCE and ROE, debt, fresh issue against offer for sale, price against peers, institutional subscription, promoter background, use of funds and business risks. The person types figures from the offer document. Nothing is fetched, and no grey market premium is accepted, shown or linked. SEBI's advisories of 23 November and 16 December 2026 warn against relying on it. There is no score, rating or suggestion to apply.

**Input.** Board (mainboard or SME), broker, issue price (upper end) and lot size are required. Optional company figures are in ₹ crore: revenue and profit for two years, operating cash flow, net worth, borrowings, total issue size and offer for sale. Also ROCE %, shares after the issue in crore, peer P/E, and institutional and individual subscription in times. Three reading points are ticked by the person. A blank stays "open". Never infer it.

**Points** are `open`, `noted` or `look`. `Look` marks are stated rules of thumb: revenue or profit fell; a loss, or a move from loss to profit; profit growth more than double revenue growth and at least 25 points higher; operating cash negative or under half of profit; ROE or ROCE under 10%, or net worth not positive; borrowings above net worth; at least half of the issue is offer for sale; P/E more than 10% above the peer figure, or no profit; institutions under 1 time. ROE uses year-end net worth. P/E = shares after the issue × price / latest profit.

**Application.** Mainboard: one lot, at most ₹2 lakh. SME: two lots, above ₹2 lakh. With final individual subscription of `x` times above 1, the chance is about 1 in `x`. On the mainboard it can be somewhat better, because some people bid for more than one lot.

**Listing table.** Net result for the minimum application at −20%, −10%, 0%, +10% and +20% against the issue price, as examples only. Charges cover one delivery sale at R23 rates. An allotment has no buy order.

**Acceptance** — 105 shares at ₹142 is ₹14,910. Selling at the same price costs ₹56.66 at Groww (brokerage 14.91, exchange, SEBI and IPFT 0.47, GST 2.77, STT 14.91, DP 23.60) and ₹30.81 at Zerodha.

### R29 — M18 · Figures from the person's own prospectus PDF

Fill the R28 financials from an Abridged Prospectus the person downloads and chooses. Reading happens on their device. The app fetches nothing from SEBI and ships no company's figures.

**Figures.** Revenue and profit for the latest full year and the year before. Operating cash flow, net worth, borrowings and ROCE for the latest full year. Convert ₹ million, lakh and crore to ₹ crore exactly. Each figure keeps its page in the PDF.

**Rules for using a figure.** Find the summary table by net worth or borrowings. It has 3 to 5 columns, with part-year columns first and then three full years, newest first. Use a row only when it has one value for each column. Leave a figure blank, with a reason, when it is missing, its unit is unclear, or the document shows it with different values. When the document gives return on net worth, profit and net worth must agree with it on closing or average net worth. Otherwise leave both blank. Refuse a file whose years run oldest first, or whose table is not found. Never guess.

**Limits.** One PDF of up to 20 MB and 80 pages. The full RHP, a locked or damaged file and a file that is not a PDF each get a plain message. Price, lot size, offer split, shares, peers and bids are typed.

**In the notes.** A point shows the PDF page only while every figure behind it is the one read. Tell the person that a computer read the figures and ask them to compare.

**Dependency.** pypdf 7.4.2 (BSD) ships as one pinned wheel. It is checked by SHA-256 before use and loads only when a PDF is chosen.

**Acceptance** — A made-up table in ₹ million with a part-year column first shows revenue 1,200.00 and 900.00, profit 150.00, net worth 750.00 and operating cash (45.00). The form gets 120, 90, 15, 75 and −4.5. If the table's return on net worth says 35% instead of 20%, profit and net worth stay blank.

### R30 — M19 · Open IPO list on the hosted site

Show a board of open and recently closed IPOs. Let a visitor pick one and see its price band, lot size, issue size, dates, total bids and a short summary of the company. Price, lot, issue size and board fill the R28 form. Financials still come from R29 or typing.

**Source.** ipoalerts, whose terms allow showing the data to visitors on a website. The site stays static. `scripts/fetch_ipos.py` runs in the deploy job on weekdays after 10:00 and again after 15:00 India time, writes `data/ipos.json` into the site and never writes it to the repository. A visitor's browser only loads that file. The local app has no list and makes no request.

**Budget.** The free plan allows 25 requests a day, 6 a minute and one IPO per request. The list is fetched once after 10:00 and once after 15:00, with at most 12 pages each. GitHub can start scheduled runs late or drop them, so several are planned, and one that finds a fresh list copies it. A run started by hand follows the same rule. Other deploys copy the live list, unless there is none.

**Calendar.** IPO Guru is a second, optional source, used on its free plan for upcoming and listed IPOs, allotment dates, and open IPOs that the first source misses. One request returns every issue opened in the last two months, and it follows the same two rounds a day, inside the limit of 10. The free plan is for non-commercial use, and its terms ask for a visible link, so the page shows “IPO data by IPO Guru” in small, readable text below the list whenever that data is there. Two entries are the same IPO only when the board, both bidding dates and the start of the name agree. Where both have one, the allotment and listing dates come from IPO Guru, and so do the total bids unless ipoalerts was read later. Everything else comes from ipoalerts. **Upcoming** needs announced dates, and a price or lot can still be missing. **Listed** shows the last 30 days, ten at first, with the listing price, the issue price and the change between them, which is worked out here and not copied. Issues marked withdrawn, trusts and debt are left out, and so are later market prices.

**Keys.** `IPOGURU_KEY` follows the rules below and goes only to `www.ipoguru.in`. `IPOALERTS_KEY` is a repository secret given to that one step. It is sent only to `api.ipoalerts.in`, redirects are refused, and it is never printed, written or shipped.

**Data rules.** Keep only the fields the page shows. Leave out grey market figures, and any sentence that mentions them. Leave out debt issues, logos and media links. An IPO without a usable name, price, lot or dates is skipped, and the page says the list may be incomplete. For an SME issue whose quantity costs above ₹2 lakh, the quantity is the two-lot minimum, so one lot is half. Offer document links are kept only for SEBI and BSE hosts.

**On the page.** Always say that the list may not include every IPO, because the source can miss one. Show when the list was updated and where it came from. When it is older than the latest weekday 10:00 in India, say that it is out of date and point to the broker’s app. Never say that no IPO is open now, only that none was open at the update. Each row shows the company, board, last day, smallest application and total bids. **Open** and **Closed, not listed** are separate, with a filter for mainboard and SME. An IPO moves to closed on its last day at 17:00 in India, or 16:00 for an SME issue (NSE circular NSE/IPO/68604 of 18 June 2025), and leaves after its expected listing day, or after 14 days when none is known. The smallest application, and the results of selling on listing day at both brokers, are worked out by R28 in the deploy job on every deploy, never in JavaScript. They show as soon as an IPO is picked, without the runtime. The rest of the form is in four parts that open and close, each with a count of what is filled. Picking an IPO clears figures from the previous one. Summaries are labelled as the source's own. No rating or suggestion. The R28 form and the R29 PDF reader wait behind one closed line under the list, because most visitors only want the facts. When the list is missing, the box is hidden, that line is open and both work as before.

**Charts.** Upcoming, open and closed IPOs share one date scale for bidding, expected allotment and expected listing, eight at most. Listed ones start with how many listed how far from their issue price. A picked IPO takes the place of the list, with a way back. It opens with its price, smallest application, total bids and issue size, then its dates, the company summary, and the Groww results as bars. A listed IPO’s page shows what the smallest application came to at the listing price, worked out by R28 in the deploy job. Bids are not drawn, because one very large multiple hides the rest and more bids don’t mean a better company. The home page shows up to four open IPOs, or upcoming ones when none is open, with the same credit. It shows none when the list is out of date.

**Closed IPOs.** The free plan lists open IPOs only. A fetch therefore keeps closed ones from the previous list, with the time their bids were last seen. The page shows that time, because those are not final figures. An IPO that leaves the source before its last day is dropped.

**Failure.** If fetching fails, publish the previous list with its original time. Never stop a deploy.

**Acceptance** — A made-up SME issue at ₹102 to ₹108 with a quantity of 2,400 costs ₹2,59,200, so one lot is 1,200. A quantity of 1,200 costs ₹1,29,600, so one lot is 1,200.

### R31 — M20 · Calculators for AI apps

Let Claude, ChatGPT and other AI apps use three read-only calculators at `/mcp`, over the Model Context Protocol. `mcp_server.py` holds all the rules as pure functions, and `api/mcp.py` is a thin Vercel wrapper. There is no login, session, storage, market data, order or advice.

**Tools.** `trade_charges` returns the R25 result for one broker. `compare_brokers` returns it for both brokers, with the difference in charges at the required target. `ipo_listing_result` returns only the R28 application and listing table. Figures come from `plan_trade` and `review_ipo`. The only new arithmetic is one returned charge minus the other. Each result has the existing disclosures and `rates_checked`, the date of the rate card. The whole-rupee sentences and the rate table of R25 are left out.

**Inputs.** The published schemas are strict, and the server holds arguments to them: no unknown fields, no numeric strings, booleans or null, and every number above zero and at most 1,000,000,000. Numbers are read as exact decimals. The calculators keep their own rules, such as whole paise, trade value and stop side. A bad value is a tool result with `isError: true` that names the field and does not repeat the caller's text.

**Summary.** The first text block is plain English with rupees to two decimals. The second is the structured result as JSON.
- A nonzero amount that rounds to zero is "less than ₹0.01". A net result also says whether it is a loss or a profit.
- A target has three cases, decided on the unrounded result: it does not cover the charges, it only just covers them (exactly zero), or it leaves a profit. The first two give no win rate.
- `charges_difference` is not rounded to paise, so it can differ by one paisa from the two displayed amounts. With equal charges it is 0, `lower_charges` is null and the summary says that both charge the same.
- The comparison says that account fees, offers and service are not included, as in R26.

**Transport.** One JSON object per reply, never a stream or a session. Checks run in this order, before the body is read: only POST (405), an `Origin` on the exact allowlist or none (403), then `Content-Length` present (411), plain digits (400) and at most 16 KiB (413). These refusals have code `-32600` and a null id. A body that differs from its declared length is 400. `Content-Type` is not enforced, and there are no CORS headers.

**Protocol.** Revision 2026-07-28 is used when `_meta` names a protocol version or the version header says 2026-07-28. Otherwise the older revisions 2025-11-25, 2025-06-18 and 2025-03-26 apply, starting with `initialize`.

| Problem | HTTP status | Code |
|---|---|---|
| Bad JSON, NaN, Infinity or a repeated key | 400 | `-32700` |
| Not one JSON-RPC 2.0 request, or an unsupported older version header | 400 | `-32600` |
| `params`, `_meta`, tool `name` or `arguments` has the wrong type; modern `_meta` is incomplete | 400 | `-32602` |
| Modern headers are missing or differ from the body | 400 | `-32020` |
| Unsupported modern version | 400 | `-32022` |
| Unknown method | 404 modern, 200 older | `-32601` |
| Unknown tool | 200 | `-32602` |
| Unexpected error, with a generic message only | 500 | `-32603` |

Left-out `arguments` count as empty, so the tool names the missing fields. A notification gets 202 and is never run.

**Page.** `#mcp`, linked from the footer, the home page questions and the Privacy page, shows the address with a copy button, one example question per tool, and how to add it to Claude and ChatGPT.

**Privacy.** This code logs nothing and stores nothing. The hosting provider may still record facts about each request, such as time, path and status.

**Acceptance** — Buy 100 at ₹250, same day, target ₹252. Groww: charges ₹56.13, net ₹143.87, breakeven ₹250.57. Zerodha: ₹26.70, ₹173.30, ₹250.27, so Zerodha costs ₹29.43 less. An IPO at ₹265 with a lot of 56 at Groww needs ₹14,840, leaves ₹1,424.20 at a 10% higher listing and loses ₹56.51 at the issue price. Buying 32 at ₹35,085.69 overnight at Zerodha with target ₹35,164.31 earns ₹2,515.84 and costs the same, so the target only just covers the charges.

### R32 — M21 · Pages for search engines

The app is one page, so a search engine has one address to list. Give each calculator, lesson and IPO its own address, title, description and canonical link, and list them all in `sitemap.xml`. `robots.txt` leaves out only `/py/` and `/examples/`.

**One source.** `scripts/build_pages.py` cuts lessons, styles, the rate table and the sliders out of `web/index.html`, reads amounts from `web/keep.json` and IPO facts from `data/ipos.json`. Nothing is written twice, and the build stops if a piece it needs has changed. Pages are plain HTML and follow the hosted security policy. Only the two broker pages run the sliders.

**Addresses.** `/groww-charges-calculator`, `/zerodha-charges-calculator`, `/groww-vs-zerodha-charges`, `/learn` with seven lessons, `/ipo` and `/ipo/NAME`. An IPO's address comes from its name without “Limited”, so it stays the same when the source changes after listing. A tool opens on the home page.

**IPO pages.** The deploy job writes them after the IPO list, on every deploy, for open, upcoming and closed IPOs and those listed in the last 30 days. They show the same facts, credit and time as R30, with dates and never “today”, because a page can be read later. They also show the company summary, strengths and risks from ipoalerts, named as theirs. These stay with an IPO after it lists. No grey market figure, rating or suggestion. A page disappears when its IPO leaves the list. Without a list, `/ipo` says so. A problem here never stops a deploy.

**Limits.** No page is made for a search phrase alone: each has its own content. The local app has none of these pages.

**Acceptance** — The Zerodha page opens at ₹173.30 kept of ₹200.00, with ₹26.70 of charges (13%). “A & B (India) Limited” becomes `/ipo/a-and-b`.

## Platform release checks

- At 360 px and 1280 px viewport widths, complete the main journey without page-level horizontal scrolling. Wide tables may scroll in labelled regions. Verify keyboard operation, visible focus, labelled fields, announced errors, reduced motion and meaningful text alongside color.
- Exercise actual browser behavior with synthetic data, including failed runtime loading and recovery. Record browser, viewport, steps and outcome. Keep network-dependent checks separate from the offline gate. Verify that user data stays in memory unless explicitly exported.
- For M9, observe a first-time user opening the example without coaching. Target two minutes from a ready homepage to correctly explaining the ₹4 loss, the HOLD and why these figures are simulated. Record elapsed time and misunderstandings separately from automated test results.
- For professional use, reproduce an exported canonical run via the CLI and compare ledger and summary. Document runtime-specific manifest differences. Publish support claims only for verified journeys.
