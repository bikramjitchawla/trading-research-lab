# Implementation plan

## M0 — Starter scaffold (complete)

Deliver specs, agent instructions, synthetic inputs, schemas, hand-calculated replay cases, explicit Python stubs, CLI status/help, offline cumulative harness and CI. The scaffold gate proves these assets agree structurally. It does not evaluate trades.

## M1 — Validated file inputs (complete, 2026-12-01)

Requirements: R01, R02 and the validation portion of R12.

Implement `InputError` handling and `contracts.load_bundle` against `schemas/` and R02. Reject duplicate IDs/bars, malformed numeric data, invalid OHLC, missing headers, naive timestamps and invalid config. Preserve blank volume as unknown. Validate all records before producing a bundle and never write inputs.

Gate: `python scripts/check.py --stage inputs`.

Exit: scaffold + input tests pass. Add edge-case tests beyond the supplied minimum. Set `active_stage` to `inputs`, record the validation choices and report remaining omissions.

## M2 — Deterministic replay (complete, 2026-12-01)

Requirements: R03–R08, R11 offline guarantees.

Implement `engine.replay_case` and reusable pure replay primitives. Cover BUY/SHORT, adverse entry/exit slippage, stop-first ambiguity, gap fills, next-bar breakeven updates, optional targets, expected-grid entry, missing paths, session cutoff and fees. Use every golden scenario. Do not add predictive models or optimization.

Gate: `python scripts/check.py --stage replay`.

Exit: earlier gates + replay cases + future-append/input-order invariants pass. Promote the active stage only after that result. `evaluate_bundle` may be completed here but the release report remains M3 work.

## M3 — Batch analysis, report and usable demo (complete, 2026-12-01)

Requirements: R08–R12.

Implement `metrics.summarize`, `engine.evaluate_bundle`, `report.render_report` and the CLI evaluation flow. Metrics need cost-aware success definitions, explicit exclusions, per-rule/group counts, concentration and no-trade baseline. Report and ledger must identify the simulation's limits. Include hashes and exact normalized assumptions in the manifest.

Gate: `python scripts/check.py --stage mvp`.

Exit: all gates pass; synthetic CLI creates all four artifacts; input files remain unchanged; repeated results are deterministic; unsafe text is escaped; outputs are local and overwrite is explicit. Update the README to the actual implementation, promote the active stage to `mvp`, and retain limitations. A public release still needs the separate license/release decision.

## M4 — Optional read-only Groww candle fetch (implemented 2026-12-02; live check pending)

Requirements: R13, with R01 amended to isolate network code.

Implement `sources/groww.py` (standard library only) and the `fetch-groww` CLI command. The client can only GET the historical-candles endpoint. The token comes from `GROWW_ACCESS_TOKEN`. Ranges are chunked, rows mapped and validated, end-labelled data is refused, transient errors are retried, and output is atomic with a fetch manifest. Tests use a fake transport only.

Gate: `python scripts/check.py --stage connectors`.

Exit: every earlier gate passes, and fetched output loads through `load_bundle` and evaluates end to end. A manual live check with the user's own token is recorded separately.

## M5 — Local web app (complete, 2026-12-09)

Requirements: R14. Implement `webapp.py`: a request handler with no sockets (for tests), plus a thin standard-library `ThreadingHTTPServer` adapter and the `serve` command. Loopback only, with Host, CSRF and size guards, in-memory runs, and the same loader, engine and report.

Gate: `python scripts/check.py --stage webapp`.

## M6 — Hosted browser app (complete, 2026-12-09)

Requirements: R15. `browser.evaluate_texts`, `scripts/build_web.py`, `web/` (index.html and app.js) and `vercel.json`. Static and client-side: Pyodide runs the unchanged engine in the visitor's browser, and no data is uploaded.

Gate: `python scripts/check.py --stage hosted`, plus a manual headless-browser run.

## Working checklist per milestone

Read requirements → demonstrate the current failures → implement → run cumulative gate → inspect artifacts if any → update stage/docs → report requirement IDs and evidence. Do not relabel a test failure as a deferred feature when it is in the accepted milestone.

Golden case changes require a plain-language hand calculation and justification. A new behavior that changes financial outcomes requires a spec/test update before implementation. Mechanical refactors preserving specified outcomes do not require new user permission.

## M7 — Guided browser workflow (R16, complete 2026-12-13)

Keep the M6 build and Python evaluation boundary. Add a validation-only preview, use one in-memory draft across modes and confirm the reviewed snapshot before evaluation. Invalidate old downloads on navigation or edits. Check the cumulative `guided` gate and run the browser journeys in R16 at desktop and mobile widths. R17 import adapters and R18 charting remain separate.

## M8 — Guided import and manual entry (R17, in progress)

Start with data sourcing guidance, matched templates and a no-file example beside the browser inputs. Cover local setup in the script-free form. Check the guided gate and Chrome journeys. Do not mark R17 complete until CSV mapping, manual entry, preview and provenance meet all R17 scenarios. R19a has an independent gate.

## M10 first increment — Daily stock explorer (R19a, complete 2026-12-13)

Prioritize no-file stock exploration independently of unfinished R17–R18. Add a local-only read-only NSE client, protected search and selection forms, calendar-spaced daily candles and equivalent table. Gate with `python3 scripts/check.py --stage explore` and a separate local smoke check. The remaining R19 work stays proposed.

## M14 — Groww order-history review (R23, complete 2026-12-23 except a real export)

Add `trades.py`: read the order history, pair fills, estimate charges and describe the result. Keep it separate from replay. Gate with `python3 scripts/check.py --stage trades` and the optional `scripts/check_trades.cjs` browser journey. Check one real Groww export before claiming support for it.

## M15 — Backtest trust checks and Zerodha import (R24, R23, complete 2026-12-23 except real exports)

Add `trust.py` for six checks on a closed-trade list, sharing the R23 rate card. Extend R23 to the Zerodha equity tradebook and show the export steps for both brokers. Gate with `python3 scripts/check.py --stage backtest` and `scripts/check_trades.cjs`. Options need their own charges and lot rules before they are accepted.

## M16 — Calculator, broker comparison and share card (R25–R27, complete 2026-12-23)

Add `plan.py` on the R23 rate card, price R23 pairs with each broker's card, and supply share-card text from Python for a canvas to draw. Gate with `python3 scripts/check.py --stage share` and `scripts/check_trades.cjs`.

## M17 — IPO notes and security fixes (R28, R13, R15, R23, complete 2026-12-23)

Add `ipo.py` for eleven points typed from an offer document. Gate with `python3 scripts/check.py --stage ipo` and `scripts/check_trades.cjs`, which also alters each runtime file and expects a refusal.

## M18 — IPO figures from a PDF (R29, complete 2026-12-24)

Add `ipo_pdf.py` and a file box on the IPO form. Gate with `python3 scripts/check.py --stage ipopdf` and `scripts/check_trades.cjs`. A pick-list of IPOs waits for SEBI's permission to reproduce its documents.

## M19 — Open IPO list (R30, complete 2026-12-24)

Add `scripts/fetch_ipos.py`, a scheduled deploy and an IPO box on the form. Gate with `python3 scripts/check.py --stage ipolive` and `scripts/check_trades.cjs`.

## M20 — Calculators for AI apps (R31, live 2026-12-29)

Add `mcp_server.py` on top of `plan.py` and `ipo.py`, the `api/mcp.py` function and the `/mcp` rewrite. Gate with `python3 scripts/check.py --stage mcp`.

The `#mcp` page, footer link and privacy text explain it to visitors. Still to do by the owner: try it in a real AI app, and set the rate limit from [the decision notes](decisions.md).

## M21 — Pages for search engines (R32)

Add `scripts/build_pages.py`, called by `build_web.py` for fixed pages and by the deploy job for IPO pages. Move the sliders to `web/try.js`, shared by the home and broker pages. Gate with `python3 scripts/check.py --stage pages`.
