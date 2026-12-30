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

## M5 local web app — 2026-12-09 (R14)

- **Standard library `http.server`, no framework.** This keeps the zero-dependency rule. The request handler is a pure function (`App.handle`), so all 11 web-app tests run without sockets inside the offline harness.
- **No JavaScript.** Plain HTML forms and server-side validation mean a strict CSP (`default-src 'none'`) costs nothing. Form fields go through the same R02 config validation as a file.
- **Threat model: a browser on the same computer.** Loopback binding stops other computers reaching the app. The Host-header allowlist stops DNS rebinding. The per-server form token and same-origin `Origin` check stop other websites submitting the form or using the Groww token in the server's environment.
- **Groww token via environment only**, never through the page, so it never travels over HTTP or sits in browser history.
- **Form defaults are zero costs**, shown in the form and the report's assumptions. Inventing a broker tariff would break R07's "user-supplied" rule.
- **Runs in memory, capped at 20.** No disk writes except a temporary directory, removed after each evaluation.

## M6 hosted browser app — 2026-12-09 (R15)

- **Static site, Python in the browser.** Pyodide (pinned v0.29.0) runs the unchanged engine client-side, so the host serves files only. There is no backend, no upload, no storage and nothing to scale or secure server-side. This keeps R01's "evaluation never opens a network connection" true for the user's data.
- **Runtime integrity.** Every Pyodide core file is pinned by version and SHA-384 hash, and packages by the hashes in the pinned lock file (extended 2026-12-23; earlier only the loader was checked). The project's own Python modules are SHA-256-checked against `py/manifest.json` before they run, and a mismatch stops the app.
- **No Groww in the hosted app.** A broker token must never be typed into a public web page, and the browser cannot call the Groww API (CORS) anyway. Users create the candles CSV locally with `fetch-groww`; the page says so.
- **Report isolation.** The report renders in a fully sandboxed `iframe` via `srcdoc`, so even a mis-escaped string could not run script or reach the page. `app.js` never writes HTML (no `innerHTML`, `eval` or `new Function`), and this is tested.
- **Headers.** `vercel.json` sets the CSP (`default-src 'none'`, scripts only from the site and jsDelivr, `frame-ancestors 'none'`), `nosniff`, `no-referrer`, a restrictive Permissions-Policy and COOP. The page repeats the CSP in a meta tag so a host that drops the headers still gets it.
- **Build.** `scripts/build_web.py` is deterministic and ships only the evaluation modules (never `sources/`, tests or local data). It only replaces a directory it created itself.
- **Deployment via GitHub Actions.** At the owner's request, `.github/workflows/deploy.yml` deploys to Vercel production on each push to `main`, only after the full gate passes. It uses a pinned Vercel CLI and three repository secrets, and skips cleanly until they are set. Vercel's own Git hook is disabled so there is one deploy path. Pull requests do not deploy, so the token is never exposed to forks.

## Public release — 2026-12-02 (R12)

- **License:** MIT, chosen by the user ([LICENSE](../LICENSE)).
- **Name:** Trading Research Lab everywhere (repo and distribution `trading-research-lab`); the report is its "report card". The import package stays `ai_trading_report_card`.
- **Data:** every bundled instrument, price and decision is fabricated. Fetched market data stays in the gitignored `local-validation/`.
- Package publication (e.g. PyPI) has not been requested and is not done.

## How to change a decision

Record date, affected requirement IDs, the ambiguity/problem, chosen semantics and alternatives, with the corresponding test change. Keep empirical trading findings separate from software contract decisions. Do not infer behavior from another implementation when it conflicts with the written contract here.

## 2026-12-01 — Project name

The user selected **Trading Research Lab** as the broader project name. The existing offline evaluation requirements remain the current MVP; future capabilities need corresponding specs. Keep the existing folder, Python import name and CLI entry point stable while implementation is in progress.

## 2026-12-13 — R16 browser review

Review uses the same R02 loader as evaluation. The browser holds the reviewed bytes and form values until an edit or reset. Both modes submit this snapshot. A separate sample run retains the draft but replaces any displayed result. Zero costs remain legal and require visible confirmation. No change to fills, fees or rounding.

The optional browser smoke test uses Playwright in an isolated temporary installation so real Chrome can exercise Pyodide and artifact downloads. The offline harness and shipped app have no dependency on Node or Playwright.

## 2026-12-13 — R19a daily history

Use the official NSE Bhavcopy MCP for user-initiated personal learning in the local app only. NSE describes informational, noncommercial use at https://www.nse.in/nse-mcp. No public data relay. Search by ticker fragment because matching company names is unreliable. Use a single history chunk of at most three months. Show as-received daily prices without claiming adjustment, completeness or current quotes. No extrapolation or conversion to intraday bars.

## 2026-12-13 — Local form POST compatibility (R14, R19a)

Headless Chrome sent Origin null on an ordinary loopback form submission under no-referrer. The existing origin guard correctly rejected it with HTTP 403. Use same-origin referrer policy on local form pages so Chrome includes the real origin for same-origin requests and withholds referrers elsewhere. Keep rejecting null and cross-site origins. Keep no-referrer for local reports and hosted R15 pages.

## 2026-12-13 — Restore the guided homepage (R14, R16, R19a)

The source checkout serves the existing Simple/Pro layout at / and keeps the script-free R14 form at /classic. The local shell uses same-origin JavaScript and the existing protected loopback processor. Hosted builds exclude local.js and retain Pyodide. The header links to the separate NSE lookup. No financial rules changed.

## 2026-12-23 — Review actual fills (R23)

The owner chose a Groww order-history review as the first trader-facing feature. It uses actual fills, so it needs no stop and does not touch R02–R09. The file omits the product, so same-day quantity pairs first as intraday and the rest closes the oldest lots. Charges use one dated rate card instead of guessing historical tariffs. The homepage leads with this review, and the replay buttons are renamed to say what they do. Column names come from public descriptions of the export, not a real file.

## 2026-12-23 — Backtest trust checks (R24) and Zerodha (R23)

Check another tool's trade list instead of running strategies, which would need licensed price data. The luck estimate flips the sign of each result because it needs no return model and handles one huge trade honestly. It is exact up to 15 trades and approximate above that. Limits such as 30 and 100 trades are rules of thumb and the app says so. Options are refused rather than priced with stock charges.

Groww's help page says report files open with the PAN. The app explains how to save an unlocked copy and never accepts the password. Zerodha columns and both rate cards come from public descriptions, not a real export or contract note.

## 2026-12-23 — Calculator, comparison and share card (R25–R27)

The calculator runs in Python like everything else, so its first use also downloads the runtime. That keeps one set of charge formulas. Breakeven searches in whole paise because brokerage minimums and caps rule out a single formula. The comparison states a cost difference without recommending a broker. Share cards default to no rupee amounts and exclude stock names, since the images are meant for public groups. No telemetry was added.

## 2026-12-23 — IPO notes (R28)

The person types the figures because the site has no licensed IPO feed and stays offline. Points say "look into", never "apply" or "avoid", so the page organizes research without giving a rating. SEBI's December advisory addresses regulated entities. Grey market premium is still left out, because it is unofficial and unverifiable.

## 2026-12-23 — Security review fixes (R13, R15, R23)

- Deployment secrets are set per step, so CLI installation and setup actions cannot read them. Actions are pinned to commits, and only `main` can deploy.
- All Pyodide core files must match pinned hashes, the page refuses other cross-site requests, and the CSP names the exact runtime paths. A mismatch shows an error.
- The Groww client treats a redirect as an error, because `urllib` would resend the access token to the new address. Responses are size-limited.
- Spreadsheets are limited to 256 columns and two million cells, and non-UTF-8 XML is refused.

## 2026-12-24 — Read the person's PDF instead of publishing figures (R29)

SEBI's website policy asks for permission before its material is reproduced, so the site ships no figures from it. The person downloads the document and it is read on their device.

Reading PDF text needs a parser, and the standard library has none. pypdf is pure Python, so one file works in the browser and in the local app. It is pinned, checked by hash and shipped with the site, so no new host is contacted.

The reader was tried on the 20 Abridged Prospectuses on SEBI's list on 24 December 2026. It filled 110 of 120 figures. Those documents are not kept in the repository. The tests use made-up companies.

## 2026-12-24 — A scheduled file, not a server (R30)

The first idea was a server function that holds the key. A scheduled deploy that writes one file is simpler. The site stays static, visitors cannot use up the 25 daily requests, and the key stays in GitHub's secrets.

The page test allows one more exact path, `data/ipos.json`, which is on the site itself. The list is not committed, because ipoalerts does not allow offering its data for reuse.

GitHub pauses scheduled jobs in a public repository after 60 days without a commit. If the update time on the page stops moving, enable the workflow again.

## 2026-12-26 — Site pages, menu and font (R16)

- The home page shows the shipped sample's report and one worked trade as fixed text, so it needs no runtime. Tests compare both with the Python results.
- The home page puts the product first: a centred heading, a dark stage with a three-view sample report, then four tool cards in two groups. The colours stay navy on cool grey, with green and red for results. There are no testimonials, partner logos or sign-up, because none exist.
- About, Privacy and Terms are sections of `index.html` with their own addresses. This keeps one document and one security policy.
- IBM Plex Sans (SIL Open Font License 1.1), chosen for its clear figures, is served unmodified from the site, with `font-src 'self'`. No font service is contacted. The licence ships beside it.
- The Privacy page describes current behaviour. Adding analytics, storage or another outside request requires changing it first.
- Lessons use invented trades, so SEBI's 30-day limit on price data in education (circular of 8 May 2026) isn't reached. A test compares their rates and worked figures with the tools.
- The light and dark choice is the first thing the site stores on a device. `theme.js` runs before the styles so the page never flashes, and it is a separate file because the security policy blocks inline scripts.

## 2026-12-29 — A server function for AI apps (R31, exception to R01 and R15)

AI apps call tools from their own servers, so the calculators need an address. This is the first server code in the project. It handles only the numbers sent to `/mcp`, in memory. Uploaded files still never leave the browser.

**Before and after deploying**

- **Rate limit: the owner must set it.** The protocol asks servers to limit calls. Without storage this code cannot count them reliably. Add a rate-limit rule for `/mcp` and `/api/mcp` in the Vercel Firewall. Until then anyone can use up the project's function quota.
- **Privacy page.** It says that numbers sent through an AI app are processed on the server, and that uploaded files still stay in the browser. The `#mcp` page shows the address and how to add it.
- **Logging.** This code logs no inputs, results or bodies. Vercel may keep its own request records, such as time, path and status, so do not promise that nothing at all is recorded.
- **Checked on 29 December 2026:** the Vercel build and deployment, the three tools at the live address, across both protocol eras, and the MCP Inspector against a local server. `vercel build` needs `uv`, so `deploy.yml` installs it. **Not checked yet:** a real AI app.
- Besides installing `uv`, `deploy.yml` only adds a file under `.vercel/output/static` between build and deploy, which leaves functions alone.

**Protocol choices**

- Both protocol eras share one address. `supportedVersions` lists only 2026-07-28, because the older versions are reached through `initialize`.
- The protocol facts leave some HTTP statuses open. A malformed request shape is 400, an unknown tool is 200 and an unexpected error is 500. A client that expects otherwise can still rely on the JSON-RPC code.
- Refusals before the body is read use code `-32600` with a null id.
- A request without `Content-Length`, such as a chunked one, gets 411. The size limit is decided before reading. Check this with a real client.
- There is no CORS, and OPTIONS gets 405. A script in a web page cannot call the endpoint directly. `Content-Type` is not enforced.

**Number choices**

- Every number is limited to 1,000,000,000 and checked before any calculation, because extreme values can overflow in the calculators. This is stricter than the web calculator, which has no limit on a short's stop and accepts more than 100 crore shares at ₹1 or less.
- An optional price must be left out, not sent as null or 0. The calculators would read either as blank without a message.
- Summaries use two decimals instead of the whole rupees of the web pages, where a loss of ₹0.09 shows as ₹0. An amount below one paisa is "less than ₹0.01".
- A target can lose, exactly cover the charges or make a profit. Exactly zero gets its own sentence, because calling it a loss is wrong.
- The difference in charges is taken before rounding to paise, so a real difference is never called equal. It can differ by one paisa from the displayed amounts, and two amounts that look the same can have a difference of less than ₹0.01.
- The calculators return eight decimals. A smaller difference counts as equal, and a smaller net result counts as zero.
- The disclosures keep their written date. `RATES_CHECKED` stands beside the rate card, and a test compares the two.

## 2026-12-30 — IPO board (R30)

- Rows replace the drop-down, so a visitor can compare dates, smallest application and bids without opening each IPO.
- Closed IPOs come from our own previous list. This needs no extra request. An IPO that closed while updates were down for its whole bidding period never appears.
- Upcoming IPOs, retail bids, listing gains and new filings are left out because the free plan has none of them. Grey market figures stay out.
- Listing-day results for listed IPOs are worked out in the deploy job with R28, so picking an IPO needs no 10 MB download.

## 2026-12-30 — Menu, charts and home page

- The menu used to be locked during every calculation, which included the first runtime download. Now leaving a page drops its calculation. The runtime itself keeps loading, so the wait isn't repeated. It still runs on the main thread, because the security policy has no safe way to load the pinned runtime with integrity checks inside a worker.
- The charge steps are the site's identity: they show its one idea, what is left after charges. The logo is the same chart with three bars. Amber means a charge and is used for nothing else.
- The home page lost its closing banner, its method section and three lesson links, because each repeated something else on the page.
- IPO Guru's free calendar was added as a second source, because ipoalerts missed an open SME issue and has no upcoming or listed ones on its free plan. If the site ever earns money, IPO Guru needs a paid plan.

## 2026-12-30 — Home page sliders and IPO charts

- The home page opens with something to move instead of a picture. The results are worked out beforehand, because the calculator needs a 10 MB download and asking `/mcp` would send a visitor's choices to a server.
- The fixed ₹200 example further down the page was removed, because it is now the sliders' starting point.
- Open IPOs sit second on the home page, because they change daily and give people a reason to return.

## 2026-12-30 — Pages for search engines (R32)

- Pages are written by the build instead of a site framework, so the site stays static and has no new dependency.
- IPO pages are written after `vercel build`, because the list needs secrets that the build must not see. Their addresses without `.html` are added to Vercel's output settings.
- Old IPO pages are not kept. An archive would store another service's data for longer than the site shows it.
- The site has no visitor counting. Google Search Console can show searches and clicks without adding anything to the pages except a proof of ownership.

## 2026-12-30 — The prospectus form is folded away (R30)

- The page kept raising the question “why must I add a PDF?”. It was always optional, but its size said otherwise. It now sits behind one closed line, and a picked IPO shows its summary without it.
- Company financials stay out of the list. No free source we may show has them. IPO Guru's Basic plan lists financials, but its documented sample shows only assets, so its figures need checking before any switch.

## 2026-12-30 — Lighter layout and fuller IPO details

- The first screen used three large blocks for one split. One thin bar says the same and leaves room for the controls.
- Choices with two options are switches instead of radio buttons, because they are changed often and compared at once.
- An IPO's letters stand in for a logo. Company logos are not ours to show.
- Company summaries are shown on IPO pages after all. People asked for them, and the source's terms allow showing its data to visitors.
