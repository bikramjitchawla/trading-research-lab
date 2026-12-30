# Agent instructions

## Product and source of truth

Build Trading Research Lab for beginners, self-directed traders and professional analysts. Use [specs.md](specs.md) for product contracts and cite requirement IDs in plans, tests and reports. Preserve the offline Python evaluator. Follow [the implementation plan](docs/implementation-plan.md) for M0–M7 and [the architecture](docs/architecture.md) for module boundaries. The platform roadmap in the spec extends the plan.

| Work | Requirements | Scope |
|---|---|---|
| M1–M6 | R01–R15 | Maintain existing replay, CLI, reports, optional fetch and web interfaces |
| M7 | R16 | Guided browser workflow, mode parity and result freshness |
| M8 | R17 | CSV mapping, manual decisions and validation |
| M9 | R18 | Understandable reports, chart and ledger parity |
| M10 increment | R19a | Maintain local daily NSE exploration separately from replay |
| M14 | R23 | Groww and Zerodha review of actual fills, separate from replay |
| M15 | R24 | Trust checks on a backtest trade list, with no strategy runs |
| M16 | R25–R27 | Charges calculator, broker comparison and on-device share card |
| M17 | R28 | IPO notes from the offer document. No grey market data, rating or live feed |
| M18 | R29 | IPO financials read from the person’s own PDF, on device. Blank when unsure |
| M19 | R30 | Open IPO list fetched by the deploy job only. No fetching in the app |
| M20 | R31 | Read-only MCP calculators at `/mcp`, the only server code. No logging, storage, market data or advice |
| M21 | R32 | Static pages for search engines, built from the site's own lessons, calculators and IPO list |
| Remaining M10–M13 | R19–R22 | Proposed research extensions |

Read the active stage from the manifest each time. For a request to implement the next milestone after M7, start with R17. A roadmap entry alone does not authorize implementation. For review or documentation requests, stay within that scope.

This is a standalone implementation project. Requested milestone implementation is authorized; do not ask for approval after every routine step. Ambiguous changes to financial semantics must first be made concrete in the spec and tests. Do not silently change a requirement to make an implementation pass.

## Spec-driven loop

1. Inspect Git status, `harness/manifest.json`, packaged stage metadata, relevant code, requirements, schemas, tests and [decision notes](docs/decisions.md). Preserve unrelated work. Never print secrets from files, diffs or failing tests.
2. State scope and acceptance examples. For a new milestone, add its implementation plan, resolve open contracts and document consequential decisions before coding. Make financial behavior concrete with independent examples. Flag unresolved choices that affect outcomes.
3. Run `python3 scripts/check.py` for a baseline. Record pre-existing failures separately. For documentation-only work, check references, requirement IDs, `git diff --check` and the scaffold gate. Leave stages unchanged.
4. For implementation, run the target gate against the existing code first. If absent, add focused failing tests and a cumulative stage in `harness/manifest.json`. Register the new requirement and evidence, extend the exact ID set in `tests/test_scaffold.py` and keep the active stage unchanged. Never register speculative roadmap items as passing.
5. Implement the requested milestone with a small dependency footprint. Exercise error recovery and regression cases. Run the target gate and all earlier tests. For browser changes, perform the relevant platform release checks from the spec and report any checks that could not run.
6. Advance `active_stage` only after the gate passes. Synchronize `src/ai_trading_report_card/development-stage.json`, rerun the active gate and update the plan, README and decision notes as applicable. An MVP pass only covers the MVP.
7. Report requirement IDs, changes, commands and outcomes, unverified assumptions and the next milestone. Distinguish local tests, manual observations and deployed behavior.

## Browser and research workflow

- Edit source in `web/` and `src/ai_trading_report_card/`. Build into a fresh temporary directory with `python3 scripts/build_web.py --out DIR`. Treat `web-dist/` as generated. Preserve the R15 shipping allowlist, integrity checks, sandbox and browser-only data handling. Keep R14 script-free.
- Simple and Pro share one draft and one calculation path. Use plain labels with units and examples. Keep advanced settings discoverable and active assumptions visible. Never duplicate financial formulas in JavaScript. Source summaries, explanations and charts from validated data and canonical results.
- Exercise the synthetic example, a user draft, mode switches, invalid resubmission, retry and downloads. Verify accessibility at desktop and phone widths. Check that old totals and downloads cannot be mistaken for a new run. Record actual browser evidence separately from build tests.
- Keep imports local and immutable. Validate normalized inputs through R02. Explain missing observations and preserve unknown values. Require explicit export for persistence. Do not add telemetry, credential fields, live feeds or unsolicited network calls.
- For R19–R22 define provenance, time availability, missing-data rules and synthetic fixtures before implementation. Keep any shared-capital simulation separate from independent replay. Do not imply predictive accuracy from historical outcomes.

## Harness rules

- `python3 scripts/check.py` runs the active cumulative stage. Use `python3 scripts/check.py --stage NAME` for a specific gate. Existing stages are `scaffold`, `inputs`, `replay`, `mvp`, `connectors`, `webapp`, `hosted`, `guided`, `explore`, `trades`, `backtest`, `share`, `ipo`, `ipopdf`, `ipolive`, `mcp` and `pages`. The manifest is authoritative.
- Keep all acceptance tests enabled in their stage. Do not use blanket skips, expected failures, swallowed exceptions, weakened assertions or a fake result to make the MVP appear implemented.
- Keep `harness/cases.json` independent of the evaluator. Expected values are hand-calculated; never regenerate them from the engine under test. Document and justify any correction before editing an expected outcome.
- Requirements, executable cases and implementation must agree. Add contract coverage alongside a new financial behavior; a source-text assertion is not a replay test.
- Determinism, adverse gap fills, timestamp availability and fees are correctness requirements. Use exact decimal calculations internally where useful; round only at the documented boundary.
- The offline harness blocks network access. Run tests without broker credentials, paid model calls or real trading data.

## Boundaries

- Do not import, execute or modify any other trading project. The design lessons are summarized in [docs/design-lessons.md](docs/design-lessons.md). Do not copy another project's configuration, journals, prompts, market-data caches, server details, keys or Git history.
- Keep all inputs immutable. Write only to an explicitly requested output directory or temporary test directories. Never silently discard invalid data, invent missing bars or fill missing volume with zero.
- Evaluate saved decisions from people or models. Model calls, broker order handling, automatic execution and financial recommendations are outside the MVP.
- Independent counterfactual trades are not a capital-constrained portfolio. Keep this distinction visible in outputs.
- Describe facts, simulations and uncertainty accurately. Zero or negative net P&L is not a successful trade. A fixed number of trades is not proof of an edge.
- Local creation does not authorize public repositories, uploads, package publication, announcements or deployment. Preserve unrelated work. Do not commit unless requested.

## Engineering conventions

Use Python 3.11+, `src/ai_trading_report_card/`, standard-library tests under `tests/`, and JSON/CSV fixtures under `examples/` and `harness/`. Keep the Python core standard-library only, except the pinned pypdf wheel for R29. Preserve the pinned browser runtime under R15. Record any justified dependency addition in `docs/decisions.md` and `pyproject.toml`.

`schemas/` are machine-readable input/output contracts. The MVP CLI and Python APIs are specified in `specs.md`; keep their actual interfaces in sync. Reports must be self-contained HTML with escaped user-provided strings and no remote scripts, fonts or telemetry.

This project's tests must pass without any other project present.
