# Design decisions

## Accepted for the starter

- The working name is Trading Research Lab; package/repository name availability has not been researched for public release.
- Python 3.11+ and standard-library tests keep the base runnable without dependency downloads. Setuptools is needed only for optional packaging/install, not direct source/harness execution.
- Inputs are normalized saved decisions, not prompts sent to a model. Re-running models is out of scope.
- Evaluations are independent opportunities with fixed quantities. Portfolio capital allocation is a later product.
- Present fees are explicit user assumptions; the starter carries no unmaintained broker tariff table.
- Fixed-stop and next-bar breakeven policies are distinct. Their results are not described as actual broker fills.
- The current stage is mvp: M1–M3 are implemented and every cumulative gate passes.

## M1 input validation choices — 2026-12-01 (R02)

These make R02 concrete where it was silent. None changes a financial outcome or a golden case; `tests/test_inputs.py` covers each one.

- **All problems reported together.** The loader validates all three files and raises one `InputError` listing every problem (the first 25 are shown) with file name, line/row, decision ID where known, and field. No bundle is returned while any problem exists.
- **Timestamps.** RFC 3339 form with seconds and an explicit offset (`Z` or `±HH:MM`) is required, matching the schema's `date-time` format. Naive timestamps get a specific message. Normalized strings keep the source offset (`Z` is written as `+00:00`), so neither the instant nor its local reading changes. Candle duplicates are detected by instant, so the same bar written with two offsets is rejected.
- **Order.** Decisions keep file order; R08 output ordering belongs to the engine. Candles are returned sorted by `(symbol, UTC instant)`, so the order of CSV rows cannot affect results.
- **Numbers.** JSON booleans, numeric strings, `NaN`/`Infinity` literals and duplicate object keys are rejected. CSV numbers must be plain decimals. Integers stay `int` and decimals become `float`. M2 should convert with `Decimal(str(x))` for exact arithmetic.
- **Volume.** A blank cell or the literal `null` means unknown and is preserved as `null`. Anything else must be a finite number >= 0.
- **CSV structure.** The header must contain exactly the seven columns, in any order, with no duplicates or extras. Rows with the wrong field count and blank rows are rejected, not skipped. UTF-8 with an optional BOM and LF or CRLF line endings are accepted.
- **JSONL structure.** Blank lines, including interior ones, are rejected rather than skipped. An empty decisions or candles file is an error.
- **Identifiers.** `decision_id`, `symbol`, `confidence`, `rule_id` and `currency` must be nonempty and must not have leading or trailing whitespace. They are never trimmed silently. A HOLD may name a symbol or use null.
- **Out of scope for the loader.** Stop placement relative to price (`entry_beyond_stop`), symbols missing from candles, off-grid candle times and missing bars are replay outcomes (R03/R06), not input errors. Whether session times exist on DST-transition dates is also left to replay.

## M2/M3 replay, metrics and export choices — 2026-12-01 (R03–R10)

Each item is covered by a hand-calculated case or test. G20–G27 were appended to `harness/cases.json` with independent arithmetic; G01–G19 are unchanged.

- **Late decisions (R03, G22).** A decision before the close whose next grid bar would start at or after the close returns `after_session`, not `missing_entry_bar`. No eligible bar exists, and nothing is missing from the data. The spec text was updated.
- **Touch equality (R04, G26).** An open exactly at the current stop is a gap exit (`stop_gap`/`breakeven_gap`; the price is the same either way). A low/high exactly equal to the stop or target counts as reached. This matches the "at/beyond" wording used for entry.
- **Notional (R07, G21).** Fee notional = slipped fill price × quantity for each side. The spec text was updated.
- **Non-trading days.** A decision dated on a day without candles returns `missing_entry_bar`. The tool has no exchange calendar and does not roll forward (G27).
- **Rounding.** Arithmetic is Decimal. Ledger values are rounded half-even to 8 places when a row is produced. Summary metrics are computed from those exported ledger values, so totals equal what a reader sums from `ledger.json`.
- **Metrics extras.** Besides the R09 keys, `by_rule` carries `wins` and `reasons` (counts by status and reason). `concentration` carries `removed_top_trade_ids` and `removed_top_stocks` beside the exact three-key removal summaries. `drawdown` gives the closed-trade max drawdown from a 0 start with the required label. Profit factor is 0 (not null) when losses exist but no wins do.
- **Manifest.** No wall-clock timestamp is written, so reruns are byte-identical. `input_sha256` covers the original bytes and is checked again after evaluation; if an input changes mid-run, the CLI exits 1 without writing.
- **Output safety (R10).** The output directory is rejected (exit 2, even with `--overwrite`) when its resolved path is an input file or any input's parent directory; symlink aliases resolve first. Artifacts are written via temp file + rename, so a replaced hard link never writes through to its target. Nothing is created until inputs validate.
- **Report.** A single HTML file with inline CSS, a `default-src 'none'` Content-Security-Policy, no scripts, links or remote assets, and light/dark styling. All values pass through `html.escape`.
- **Distribution name (confirmed by the user, 2026-12-01).** The package distribution and the manifest `tool` field are `trading-research-lab`. The import package stays `ai_trading_report_card`, and the CLI script stays `trade-report`.

## M4 Groww fetch — 2026-12-02 (R01 amended, R13)

- **Why the network is allowed here, and only here.** The user asked for a standalone tool that connects to Groww directly. R01 now allows exactly one optional, separately invoked network command. A structural test checks that the loader, engine, metrics and report import no network code, and the offline harness still blocks sockets.
- **Standard library, no Groww SDK.** `urllib` keeps the project dependency-free and lets the code enforce a one-entry allowlist (`GET /v1/historical/candles`). An SDK would also carry order-placement code.
- **Token handling.** Only a ready-made access token is accepted, from `GROWW_ACCESS_TOKEN`. The API-key + TOTP/secret token flows were left out on purpose, so the tool never holds a long-lived secret. `--token` is refused without echoing its value.
- **Unverified API facts, recorded as assumptions.** The docs do not state the candle timezone or whether timestamps mark the candle start. The tool assumes IST start-labelled data and refuses data that looks end-labelled. The docs' example response uses `T` while its text says `yyyy-MM-dd HH:mm:ss`, so both forms and epoch seconds are accepted. No historical-data rate limit is documented, so requests are spaced 0.25 s apart. **A live run with the user's token must confirm these before real results are trusted.**
- **Fail closed.** Any malformed row, duplicate, API error or validation failure aborts with nothing written, because a partial `candles.csv` would quietly become `unreplayable` or wrong trades later.

## Public release — 2026-12-02 (R12)

- **License:** MIT, chosen by the user ([LICENSE](../LICENSE)).
- **Name:** Trading Research Lab everywhere (repo and distribution `trading-research-lab`); the report is its "report card". The import package stays `ai_trading_report_card`.
- **Privacy review:** design notes were rewritten without the private trading project's name or file paths (now [design-lessons.md](design-lessons.md)). The public repository starts from a single fresh commit authored with the owner's GitHub noreply address, so earlier private-era history and the personal email are not published.
- **Data:** every bundled instrument, price and decision is fabricated. Fetched market data stays in the gitignored `local-validation/`.
- Package publication (e.g. PyPI) has not been requested and is not done.

## How to change a decision

Record date, affected requirement IDs, the ambiguity/problem, chosen semantics and alternatives, with the corresponding test change. Keep empirical trading findings separate from software contract decisions. Do not silently infer behavior from the private bot when its implementation conflicts with the written contract here.

## 2026-12-01 — Project name

The user selected **Trading Research Lab** as the broader project name. The existing offline evaluation requirements remain the current MVP; future capabilities need corresponding specs. Keep the existing folder, Python import name and CLI entry point stable while implementation is in progress.
