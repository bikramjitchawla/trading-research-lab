# Trading Research Lab

**Your trading AI sounds confident. Did it actually make money, after costs?**

Trading Research Lab replays saved trading decisions (from an AI agent, a strategy or a person) against real price bars under strict, stated rules. You get an honest report card: net P&L after slippage and fees, which exit rule worked, whether "high confidence" meant anything, and whether doing nothing would have been better.

[![Offline acceptance](https://github.com/bikramjitchawla/trading-research-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/bikramjitchawla/trading-research-lab/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

<p align="center">
  <img src="docs/images/report.png" alt="Report card showing gross vs net P&L, fees, win rate and the no-trade baseline for two exit policies" width="820">
</p>

## Why this exists

An agent can explain every trade convincingly and still lose money. Losses hide in the details a quick backtest skips:

- **Fees and slippage** turn a +₹2 trade into ₹0 or worse. Here, a trade only counts as a win when its **net** P&L is above zero.
- **Gaps** blow past stops. If the price opens below your stop, you're filled at the open, not at the stop.
- **Candles hide order.** When one 5-minute bar touches both your stop and your target, you can't know which came first, so the stop wins.
- **Hindsight leaks in.** A decision made at 09:17 can't use the 09:15 open. It waits for the next bar.
- **Missing data is not a result.** A gap in the candles makes that trade *unknown*, never zero.
- **One lucky trade** can carry a whole strategy. The report shows results with the best trades and stocks removed.

## Features

| | |
|---|---|
| **Realistic replay** | Bar-by-bar entry and exit with adverse slippage, gap fills, stop-first ordering, session close and per-order fees |
| **Exit-rule comparison** | The same entries under a fixed stop, breakeven-after-*N*R, and optional R-multiple targets |
| **Honest metrics** | Net win rate, mean/median net, net R, profit factor, gross vs net, and exclusions with reasons |
| **No-trade baseline** | Every result sits next to "do nothing" (₹0) |
| **Confidence check** | Results grouped by the decision's confidence label, plus year and side |
| **Concentration check** | Net P&L without the top 1% of winning trades and without the top 3 stocks |
| **Self-contained report** | One HTML file: no scripts, no trackers, all text escaped |
| **Reproducible** | Exact decimal maths, deterministic output and SHA-256 fingerprints of your inputs |
| **Browser app** | A static page that runs the same Python engine in your browser (Pyodide); deployable to Vercel, nothing uploaded |
| **Local web app** | `serve` opens a browser form: upload, evaluate and download, on this computer only |
| **Groww data fetch** | Optional, read-only download of real intraday candles |
| **Zero dependencies** | Python 3.11+ standard library only |

## Review your trades (Groww or Zerodha)

Choose **Review my trades** and add your order file. You see your result before and after estimated charges, trades that charges turned into losses, and your weakest and strongest times, stocks and sides. No stop prices, price file or account needed. The file stays on your device, and your name and client code are skipped.

- **Groww:** Profile → Reports → Transactions → Stocks order history. If the file is locked, save a copy without the password.
- **Zerodha:** [Console](https://console.zerodha.com/reports/tradebook) → Reports → Tradebook → Equity.

Same-day buys and sells count as intraday because the files don't name the product. Neither import has been checked against a real export yet. Rules: R23 in [specs.md](specs.md).

Results also show what the same trades would have cost at the other broker (R26), and can make a share image on your device. Rupee amounts are hidden unless you turn them on, and stock names never appear (R27).

## Will a trade cover its charges?

**Open the calculator** and enter price, quantity, side and broker. It shows the breakeven price and, with a stop and target, the result after charges and the win rate you would need. It is arithmetic, not advice. Rules: R25 in [specs.md](specs.md).

## Research an IPO

**Start IPO notes** walks through 11 points from the offer document, such as growth, cash flow, debt, who gets the money and price against similar companies. Choose the company’s Abridged Prospectus PDF to fill in the financials, or type them. It marks what to look into, estimates your chance of getting shares and shows what you would keep after selling charges. It gives no rating and leaves out grey market premium. The PDF is read on your device, and unclear figures stay blank. On the hosted site you can also pick an open IPO to fill in its price and lot size. Rules: R28 to R30 in [specs.md](specs.md).

## Check a backtest

Choose **Check my backtest** and add one row per closed trade: `Symbol, Side, Quantity, Entry time, Entry price, Exit time, Exit price`. Six checks cover the number of trades, charges, dependence on the best trades, slightly worse prices, the later half and luck. Stocks only. It cannot prove that a strategy works. Rules: R24 in [specs.md](specs.md).

## Use the calculators in an AI app

The hosted project has a read-only MCP endpoint at `https://trading-research-lab-jade.vercel.app/mcp`. It offers three tools: trade charges and breakeven, the same trade at Groww and Zerodha, and the result of selling an IPO at different listing prices. It needs no login and gives no advice.

Unlike the web pages, this runs on a server: the numbers your AI app sends are processed in memory. This code does not store or log them. It has not been checked with a real AI app yet. Rules: R31 in [specs.md](specs.md).

## Quick start

### Option A: the web app (easiest)

```bash
git clone https://github.com/bikramjitchawla/trading-research-lab.git
cd trading-research-lab
PYTHONPATH=src python3 -m ai_trading_report_card serve
```

Your browser opens at `http://127.0.0.1:8765`.

**Explore a stock without files** — Open [the local stock explorer](http://127.0.0.1:8765/explore), search for a ticker such as INFY, choose one to three months and select a match. View daily candles and a price table. Try the fictional example offline. Search and selection contact the [official NSE Bhavcopy MCP](https://www.nse.in/nse-mcp) for personal educational use. No API key, broker login or decision file is needed. Check the last observed date. These prices may have gaps and cannot be used as intraday replay inputs. This feature is local only.

**Replay saved decisions** — In a source checkout the Simple/Pro homepage opens by default. Use **Replay saved decisions** or **Learn with an example**. Local guided runs use the Python process on this computer, without a runtime download. The hosted version continues to run entirely in the browser.

**Groww import and classic form** — Open [the script-free form](http://127.0.0.1:8765/classic) for the optional read-only fetch and local run history. Installations without the frontend assets open this form by default. Upload a decisions file, pick candles (upload a CSV or fetch from Groww), set your costs and exit rules, and click **Evaluate**. The report card opens with download links for every result file. The app runs only on your computer: it listens on `127.0.0.1`, has no scripts and refuses cross-site requests. Stop it with Ctrl+C.

To try it straight away, upload the three files in `examples/synthetic/`.

### Option A2: guided browser analysis (Simple and Pro)

Choose **Learn with an example** for a fictional simulation. For your own data, choose **Replay saved decisions** or **Compare exit rules**. Select decisions JSONL and a price CSV, review the files, set costs and exit rules or upload a configuration, then check and confirm the assumptions. Switch to **Pro** for exact field names and expanded market settings. Your draft stays in memory while you switch views or run the example. Download results before leaving the page.


```bash
python3 scripts/build_web.py                                    # builds web-dist/
python3 -m http.server 8800 --bind 127.0.0.1 --directory web-dist
```

Open `http://127.0.0.1:8800/` (add `?example=1` to run the bundled example). The page loads a pinned, integrity-checked Python runtime and evaluates your files **inside your browser**: nothing is uploaded. To host it, create a [Vercel](https://vercel.com) project for this repo; `vercel.json` sets the build, output directory and security headers. Every push to `main` that passes the tests is deployed by [.github/workflows/deploy.yml](.github/workflows/deploy.yml) once the `VERCEL_TOKEN`, `VERCEL_ORG_ID` and `VERCEL_PROJECT_ID` repository secrets are set (see [docs/running-and-validation.md](docs/running-and-validation.md#3a-the-hosted-browser-only-version)). The hosted page never asks for broker tokens, so fetch Groww candles locally first.

### Option B: the command line

```bash
python3 scripts/check.py            # run the full test suite (offline)

PYTHONPATH=src python3 -m ai_trading_report_card evaluate \
  --decisions examples/synthetic/decisions.jsonl \
  --candles   examples/synthetic/candles.csv \
  --config    examples/synthetic/config.json \
  --output    artifacts/demo

open artifacts/demo/report.html     # or open it in any browser
```

The output folder holds `report.html`, `ledger.json` (every decision under every rule), `summary.json` and `manifest.json` (settings, assumptions and input hashes). Prefer a command? Run `pip install -e .` and use `trade-report evaluate ...`.

## Your inputs

In **Choose your data**, expand the guides beside each file to download matching fictional examples. Choose **Run the example** to skip file preparation. For a manual practice run use all three files from [examples/synthetic](examples/synthetic/), including its shortened session settings.

- **Your decision** comes from a trading journal or saved strategy signal. A broker trade book may show when an order filled but omit the original decision time or stop. Do not infer missing values. Broker statements and XML cannot be imported directly.
- **Your prices** come from your market-data provider. For example, [download chart data from TradingView](https://www.tradingview.com/support/solutions/43000537255-how-to-export-chart-data/) and arrange it in the candle format below, or use the local Groww fetch described later. Match symbols, trading dates, session hours and bar interval.
- **Settings** can be entered in the form. A config file is optional for the web interfaces.

**Decisions** (`decisions.jsonl`, one per line). Record what you or your strategy decided and when:

```json
{"decision_id": "d-001", "decision_time": "2026-11-27T10:02:00+05:30", "action": "BUY", "symbol": "RELIANCE", "quantity": 10, "stop": 1268.5, "confidence": "high", "reason": "Opening-range breakout"}
```

`action` is `BUY`, `SHORT` or `HOLD`. Times must include their UTC offset.

**Candles** (`candles.csv`). Each row's time is when the bar **starts**:

```csv
symbol,time,open,high,low,close,volume
RELIANCE,2026-11-27T10:05:00+05:30,1272.1,1274.0,1270.6,1273.4,48210
```

**Config** (`config.json`) sets session hours, bar size, slippage, your fee assumption and the exit rules to compare. See [`examples/synthetic/config.json`](examples/synthetic/config.json).

Invalid input is rejected with the exact file, row and field. Nothing is guessed or silently fixed.

## How a trade is replayed

```mermaid
flowchart LR
    D[Decision at 10:02] --> E[Enter at the 10:05 bar open<br/>+ adverse slippage]
    E --> B{Each bar, in order}
    B -->|opens through stop| G[Exit at open: gap]
    B -->|touches stop| S[Exit at stop]
    B -->|touches target| T[Exit at target limit]
    B -->|last bar of session| C[Exit at close]
    B -->|none of these| N[Next bar<br/>breakeven may arm]
    N --> B
```

Fees are charged on both sides: `flat + notional × bps`. You supply these numbers; the tool doesn't assume any broker's current pricing. Full rules: [specs.md](specs.md).

## Fetch real candles from Groww (optional)

`evaluate` never touches the network. If you have a [Groww Trade API](https://groww.in/trade-api/docs/curl) subscription, the separate `fetch-groww` command downloads real candles:

```bash
export GROWW_ACCESS_TOKEN='...'     # Groww → Trading APIs (expires daily at 6:00 AM IST)
PYTHONPATH=src python3 -m ai_trading_report_card fetch-groww \
  --symbols RELIANCE,TCS --from 2026-11-24 --to 2026-11-28 \
  --output local-validation/nov-week
```

- **Read-only by design:** the client can only call the historical-candles endpoint; anything else is refused in code.
- **The token stays private:** it is read only from the environment and never printed or saved.
- **Fails closed:** an API error, malformed row or suspicious timestamp aborts the fetch with nothing written.

> First live run: compare a few rows with the Groww chart. Groww's docs don't state the candle timezone or labelling; the tool assumes IST bar-start times and refuses data that looks end-labelled.

## Check it against real data yourself

Don't trust any backtester blindly, including this one. `scripts/validate_dataset.py` compares the tool with outcomes **you** calculate by hand:

```bash
python3 scripts/validate_dataset.py examples/synthetic   # 6 outcomes, 41 fields: all match
```

The step-by-step method is in [docs/running-and-validation.md](docs/running-and-validation.md).

## What it is not

- ❌ Not a trading bot. It never places orders.
- ❌ Not investment advice. It doesn't pick stocks or predict prices.
- ❌ Not a portfolio simulator. Each decision is an independent opportunity, so summed P&L isn't an account return.
- ❌ Not proof of an edge. A positive total over a few trades proves nothing; there's no significance testing.

Not modelled: partial fills, circuit limits, order-book depth, taxes beyond your fee assumption, exchange holidays, margin.

## Project layout

```text
src/ai_trading_report_card/
  contracts.py   validate and normalize inputs
  engine.py      bar-by-bar replay (pure, no I/O)
  metrics.py     cost-aware aggregation
  report.py      escaped, self-contained HTML
  webapp.py      local web app (loopback only)
  browser.py     entry point for the in-browser app
  mcp_server.py  read-only calculators for AI apps (pure, no sockets)
  sources/       optional Groww fetch (outbound network code)
api/mcp.py           Vercel function for /mcp, a thin wrapper
web/                 hosted page (index.html, app.js); scripts/build_web.py builds web-dist/
harness/cases.json   27 hand-calculated replay scenarios
schemas/             JSON Schemas for inputs and ledger rows
tests/               106 standard-library tests
```

## Development

Built spec-first: every behaviour traces to a requirement in [specs.md](specs.md) (R01–R16 and R19a) and a test. Replay correctness is pinned by hand-calculated cases that are never regenerated from the engine. `python3 scripts/check.py` runs the cumulative gates offline (network access is blocked), and CI runs them on Python 3.11 and 3.12.

| Doc | What's in it |
|---|---|
| [specs.md](specs.md) | The contract: every rule and requirement |
| [docs/architecture.md](docs/architecture.md) | Module boundaries |
| [docs/decisions.md](docs/decisions.md) | Every judgment call and why |
| [docs/running-and-validation.md](docs/running-and-validation.md) | Running, checks and real-data validation |
| [docs/design-lessons.md](docs/design-lessons.md) | Lessons that shaped the rules |

Contributions are welcome. Please keep to the spec-first loop: change the spec and tests together, and never edit a hand-calculated expectation to match the code.

## License and disclaimer

[MIT](LICENSE). All bundled instruments, prices and decisions are fabricated. This software evaluates stated simulations for research and education. It is not financial advice, does not guarantee any broker's execution, and past simulated results do not predict future returns.
