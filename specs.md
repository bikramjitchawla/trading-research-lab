# Product specification: Trading Research Lab

Version: 0.1 draft. Current implementation: MVP (M1–M3) complete, plus the optional Groww fetch (R13). `--stage connectors` passes; a live Groww check needs the user's token. Requirement IDs are stable; implementation status lives in `harness/manifest.json` and `docs/implementation-plan.md`.

## Problem and intended user

An agent can produce convincing trading explanations while its decisions lose after costs. Researchers need an offline, reproducible way to replay saved decisions, compare exit policies and simple baselines, and distinguish simulated outcomes from actual execution.

The MVP serves a developer with normalized decision JSONL, OHLCV CSV and an explicit execution configuration. It requires no model account or broker subscription. It is not a trading bot and does not decide what to buy.

## MVP scope

- Load and validate normalized decisions, candles and configuration.
- Replay independent long/short decisions with fixed quantity under fixed-stop and breakeven exit policies, optionally with a target in R.
- Include explicit slippage and configurable, labelled fees.
- Calculate per-policy results, annual/side/confidence groups, concentration and the no-trade baseline.
- Export a reproducible manifest, ledger, summary JSON and a self-contained HTML report.

Deferred: live trading, model/API calls, automatic fetching, broker-specific importers, historical news reconstruction, order-book simulation, portfolio allocation/margin, tax advice, statistical significance claims, learned filters and optimization. Frozen breakout-entry queues and a candidate-selection/random baseline require separate later specs; do not pretend immediate-entry replay implements the private bot's trigger rules.

## Requirements and contracts

### R01 — Standalone and offline

The package runs without the private bot, secrets or network access. It only consumes explicit local inputs. Standard-library tests and the example evaluation must work offline after Python is installed. No telemetry, external assets or broker/model SDKs are required.

The one exception is the optional, separately invoked data-fetch command of R13. `evaluate`, the loader, replay, metrics and report never open a network connection. Fetching writes local files, and evaluation reads only those files.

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

All included examples use fabricated instruments and prices. This project has no dependency on the private bot or its runtime. Design lessons are documented in [docs/design-lessons.md](docs/design-lessons.md). The project is released under the MIT license ([LICENSE](LICENSE)). Package publication still requires a separate user request.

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

## Acceptance decision

MVP complete means all cumulative `mvp` tests pass, every requirement has its required evidence, the synthetic evaluation command creates all four artifacts offline, a clean rerun is deterministic, and the README accurately describes supported behavior and omissions. Passing examples is necessary but does not establish real-market realism or trading profitability.
