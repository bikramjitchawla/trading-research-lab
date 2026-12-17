# Running locally and validating against real data

## 1. Set up

You need Python 3.11 or newer. There are no dependencies to install.

```bash
git clone https://github.com/bikramjitchawla/trading-research-lab.git
cd trading-research-lab
python3 --version          # 3.11+
```

Optional: install the `trade-report` command into a virtual environment.

```bash
python3 -m venv .venv && .venv/bin/python -m pip install -e .
.venv/bin/trade-report status
```

## 2. Run the checks

```bash
python3 scripts/check.py                  # full cumulative gate (active stage: hosted)
python3 scripts/check.py --stage inputs   # or a single earlier gate: scaffold | inputs | replay | mvp | connectors | webapp
python3 scripts/validate_dataset.py examples/synthetic   # hand-checked example outcomes
```

`check.py` blocks network access while the tests run. It fails if any test is skipped. On success it ends with `OK`.

## 3. Use the web app

```bash
PYTHONPATH=src python3 -m ai_trading_report_card serve            # opens http://127.0.0.1:8765
PYTHONPATH=src python3 -m ai_trading_report_card serve --port 8766 --no-browser
```

1. **Decisions:** choose your `.jsonl` file.
2. **Candles:** upload a CSV, or choose *Fetch from Groww*. For Groww, start the app from a terminal where `GROWW_ACCESS_TOKEN` is exported; the page tells you whether it found the token. It fetches every symbol in your BUY/SHORT decisions over their date range.
3. **Costs and rules:** fill in the form (defaults: NSE hours, 5-minute bars, zero costs) or upload a `config.json`.
4. Click **Evaluate**. The report opens with downloads for `ledger.json`, `summary.json`, `manifest.json`, `config.json`, `decisions.jsonl` and `candles.csv`.

Errors appear at the top of the form with the exact file, row and field, and the values you entered are kept. Runs live in memory until you stop the app (Ctrl+C). Nothing else on the network can reach it.

## 3a. The hosted (browser-only) version

The same evaluation can run entirely in a web browser with no server-side code (R15). Build and preview it locally:

```bash
python3 scripts/build_web.py                                  # -> web-dist/
python3 -m http.server 8800 --bind 127.0.0.1 --directory web-dist
# open http://127.0.0.1:8800/  (add ?example=1 to run the bundled example)
```

The first run downloads the Pyodide runtime (about 10 MB) from jsDelivr, then the browser caches it. Your files stay in the browser. The hosted page cannot fetch from Groww: create the candles CSV locally with `fetch-groww` and upload it.

**Deploy to Vercel (automatic, via GitHub Actions).** `.github/workflows/deploy.yml` runs the full offline gate on every push to `main`. If it passes, the workflow builds and deploys to production with the Vercel CLI. Vercel's own Git deploys are switched off in `vercel.json`, so each push deploys once. One-time setup:

1. Create the Vercel project: run `npx vercel link` in the repo root (or *Add New → Project* in the Vercel dashboard). This writes `.vercel/project.json` (gitignored), which holds `orgId` and `projectId`.
2. Create a token at vercel.com → Account Settings → Tokens.
3. In GitHub → repo Settings → Secrets and variables → Actions, add `VERCEL_TOKEN`, `VERCEL_ORG_ID` (the `orgId`) and `VERCEL_PROJECT_ID` (the `projectId`).
4. Push to `main` or run the workflow manually (Actions → Deploy to Vercel → Run workflow). The deployed URL appears in the run summary.

Until the secrets exist, the deploy job reports a skip instead of failing. Pull requests never deploy, so forks never see the token.

## 3b. Evaluate from the command line

```bash
PYTHONPATH=src python3 -m ai_trading_report_card evaluate \
  --decisions examples/synthetic/decisions.jsonl \
  --candles examples/synthetic/candles.csv \
  --config examples/synthetic/config.json \
  --output artifacts/demo
open artifacts/demo/report.html            # macOS; or open the file in any browser
```

To run again into the same folder, add `--overwrite`. Exit code 2 means invalid input, and the message names the file, row and field.

## 4. Validate against a small real dataset

Use this to show that the replay matches outcomes someone checked without using the tool. Real market data goes in `local-validation/`, which Git ignores. Never commit it to the repository or put it in `examples/` or `harness/` (R12).

### 4.1 Get the candles

**With Groww (built in).** You need a Groww Trade API subscription. Generate an access token in Groww under Trading APIs. It expires daily at 6:00 AM IST.

```bash
export GROWW_ACCESS_TOKEN='paste-token-here'     # environment only; never a command-line argument
PYTHONPATH=src python3 -m ai_trading_report_card fetch-groww \
  --symbols RELIANCE,TCS --from 2026-11-26 --to 2026-11-27 \
  --output local-validation/groww-check
unset GROWW_ACCESS_TOKEN
```

Options: `--exchange NSE|BSE` (default NSE), `--interval 5` (1, 2, 3, 5, 10, 15, 30, 60 or 240 minutes) and `--overwrite`. Exit 2 means a missing token or bad arguments; exit 1 means Groww returned an error or bad data. Either way, nothing is written.

**First live run: check the two assumptions.** Groww's docs do not state the timezone or whether a timestamp marks the candle start. Open `candles.csv` and compare a few bars with the Groww chart for the same stock and day. The first bar should be `09:15:00+05:30`, the last `15:25:00+05:30` (for 5-minute bars), and their prices should match the chart's 09:15 and 15:25 candles. If they don't, stop and report it; do not adjust the file by hand.

**From any other source.** Export the candles yourself, as described below.

Export 5-minute OHLCV candles for one or two liquid stocks over one or two full sessions. Use your broker's chart export, an exchange download or a charting tool. Take them from one source, and record the source and export date.

Convert them to `candles.csv` with the header `symbol,time,open,high,low,close,volume`:

- `time` is the candle START time with an explicit offset, e.g. `2026-11-27T09:15:00+05:30`.
- Include every bar of each session. Leave the data as exported: do not fill gaps or adjust prices. A missing bar should show up as `unreplayable`.
- If your export uses Unix seconds: `datetime.fromtimestamp(ts, ZoneInfo("Asia/Kolkata")).isoformat()`.

### 4.2 Write config and decisions

Copy `examples/synthetic/config.json`. Set `session_open`/`session_close` to the exchange hours (NSE: `09:15`/`15:30`), your slippage and fee assumptions, and the exit rules to compare.

Write 6–10 decisions in `decisions.jsonl`. Choose them so the set covers different paths: one that hits its stop, one that gaps through it, one that reaches its target, one that triggers breakeven, one held to the session close, a SHORT, a HOLD, and one at an off-grid time (e.g. 10:02). Choose them by reading the chart, not by running the tool.

### 4.3 Work out the expected outcomes independently, before running anything

For each decision and each rule, work through the bars by hand or in a spreadsheet, using only the rules in `specs.md` R03–R07:

1. Find the entry bar (the first bar starting at or after the decision time) and apply entry slippage.
2. Check each bar in order: gap through the stop → stop touch → target → session close. Breakeven applies from the bar after it is earned.
3. Calculate gross, both fees, net, initial risk and net R.

Write each outcome in `expected.json` with a `hand_calculation` that names the bars and prices you used. Ideally a second person checks a few of them. See `examples/synthetic/expected.json` for the format. Fields you leave out are not compared.

### 4.4 Compare

```bash
python3 scripts/validate_dataset.py local-validation/<dataset-name>
```

Each decision/rule pair prints `ok` or `MISMATCH`, followed by every disagreeing field next to your hand calculation. Exit 0 means every checked field matches to within 1e-6. A pair without an expected outcome also counts as a failure.

### 4.5 When something disagrees

Re-check the hand calculation against the spec first. If the tool is wrong, add a fabricated regression case to `harness/cases.json` that reproduces it, with its own arithmetic, then fix the engine. If the spec is ambiguous, settle the meaning in `specs.md` and `docs/decisions.md` before changing code. Never edit `expected.json` to match the tool's output without re-deriving the number.

### What a pass does and does not show

A pass shows that the replay applies its stated rules correctly to real price paths. It does not show that those rules match your broker's fills, that the decisions were good, or that any strategy has an edge.

## Guided workflow (R16)

Run `python3 scripts/check.py --stage guided` for the cumulative offline gate. For the separate browser test use Chrome, Node.js and Playwright (tested with 1.63.0) in a development environment. Playwright is optional test tooling only. It needs access to the pinned runtime CDN. No broker credentials or local market files are used.

```bash
work=$(mktemp -d)
python3 scripts/build_web.py --out "$work/site"
npm install --prefix "$work" --no-audit --no-fund playwright@1.63.0
NODE_PATH="$work/node_modules" node scripts/check_guided.cjs "$work/site"
```

On 2026-12-13 the local headless Chrome run passed at 1280×900 and 360×800. It exercised keyboard launch, simulated manifest failure and retry, draft preservation, reset confirmation, stale output removal, invalid input recovery, zero costs, uploaded settings and identical Simple/Pro ledger and summary downloads. This covers the browser build only. It does not measure first-time user comprehension or verify a public deployment.

The R17 guidance check serves the temporary build on an ephemeral loopback port. It compares all three downloaded templates byte for byte with the shipped examples and opens the mobile help panels, then runs the sample and checks the selected price file survives. Use a generated static site directory for this test.

## Daily stock explorer (R19a)

Run `python3 scripts/check.py --stage explore` offline. Launch the local `serve` app and open /explore. The offline example needs no credentials or network. To verify live integration separately, enter a ticker, choose a period, select a match and check that displayed session count, chart and table agree. The response depends on the provider. Do not store market results in fixtures.

On 2026-12-13 headless Chrome exercised the example and a three-month NSE lookup at desktop width and checked the result layout at 360 px. The Python client also completed a one-month lookup. These checks verify transport and rendering only. They do not certify market data accuracy or uninterrupted availability.

## Accessibility and visual stability (R14, R16, R19a)

The guided Chrome smoke test also switches the system color preference, checks reduced-motion loading, observes unexpected layout shifts through a delayed retry and verifies the discard dialog's focus behavior. It rejects an unexpected shift total of 0.1 or more in that short journey. This conservative sum is a regression check, separate from field CLS.

On 2026-12-13, Chrome 158 at 1280×900 and 360×900 exercised the loopback home, sample results, file selection, Pro settings, discard dialog, offline explorer and classic form in both themes. With a 900 ms delay on the sample run, the Layout Instability API recorded a shift of 0.415 on desktop and 0.870 on mobile before the fixes. Afterward there were no unexpected shifts in these runs. Reduced motion stopped the spinner and used immediate scrolling to the focused error. Keep editing and Escape returned focus to Start over. Discard moved it to the homepage heading.

A separate axe-core pass in a temporary browser environment found no violations in the tested top-level states using tags wcag2a, wcag2aa, wcag21aa and wcag22aa. This does not cover every WCAG criterion, screen reader behavior, other engines, or the full contents of the sandboxed report.
