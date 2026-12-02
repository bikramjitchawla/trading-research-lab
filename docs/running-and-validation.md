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
python3 scripts/check.py                  # full cumulative gate (active stage: mvp)
python3 scripts/check.py --stage inputs   # or a single earlier gate: scaffold | inputs | replay
python3 scripts/validate_dataset.py examples/synthetic   # hand-checked example outcomes
```

`check.py` blocks network access while the tests run. It fails if any test is skipped. On success it ends with `OK`.

## 3. Evaluate decisions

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
