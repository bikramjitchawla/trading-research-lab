# Architecture

The product boundary is local files in, deterministic analysis and a report out. The evaluator never connects to a broker or requests a model response. Optional acquisition lives under `sources/`. Groww (R13) retrieves intraday candles on explicit request. The loopback app lazily loads `explore.py` for R19a. It requests daily history via `sources/nse.py` only after a protected form submission. Daily rows remain in memory for display, outside the replay engine. The hosted R15 build excludes these adapters.

```text
decision JSONL + candle CSV + config JSON
                 |
       contracts.load_bundle       M1: validate and normalize
                 |
       engine.evaluate_bundle      M2: replay each independent decision/rule
                 |
       metrics.summarize           M3: counts, costs, groups, baseline, concentration
                 |
       report.render_report        M3: escaped self-contained HTML
                 |
       CLI export                  M3: explicit output directory + provenance
```

The initial modules contain explicit unimplemented boundaries. They are intentionally small so Claude can implement one milestone without untangling live-bot dependencies.

## Data boundary

See `schemas/` and R02 for representation. Normalize timestamps to timezone-aware instants; session grouping uses the configured timezone. The input loader owns structural/data validation. The replay engine owns execution ordering and incomplete-path detection. Metrics consume outcomes and must not silently turn unknown outcomes into zeros.

Use Decimal or equivalent controlled decimal arithmetic for replay/cost calculations. Convert to JSON-safe finite numbers at a documented boundary. Treat price units and currency as input facts; do not back-adjust data or infer broker fees automatically.

## Replay boundary

Keep one pure replay function with no file writes or network imports. Policies share entries and sizing. A result represents a counterfactual independent opportunity, not an actual broker order. No real-money flags, order creation, login helpers, Telegram, account balance or static IP logic belongs here.

`harness/cases.json` contains inputs and independently calculated expected fields. `examples/synthetic/` is the user-facing batch example. Acceptance tests may adapt normalized fixture values, but must not derive expected P&L from engine code.

## Report boundary

Only the CLI writes files, under its explicit output directory, after validation. Hash original input bytes for provenance. Sort outputs for stable diffs. The report renderer returns a string and escapes text; it does not fetch resources or write files.

## MCP boundary

`/mcp` (R31) is the only server code on the hosted site. `api/mcp.py` turns an HTTP request into a call to `mcp_server.refuse`, which decides from the method and headers alone, and then `mcp_server.handle`. Both are pure: `(method, headers, body)` in, `(status, headers, body)` out. The tools call `plan.plan_trade` and `ipo.review_ipo` and hold no charge formula. The replay engine, the web pages and the static build do not use this module.

## Later extension points

Normalized import adapters, broker-specific cost schedules, frozen breakout queues, model selection baselines and portfolio accounting can be added under separate specs. They must not be retroactively described as existing MVP functionality.
