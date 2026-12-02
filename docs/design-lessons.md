# Design lessons

These lessons come from experience running an AI-driven intraday trading agent. They shape the rules in [specs.md](../specs.md). This project contains no code, configuration, prompts, journals or market data from any other project, and it does not depend on one.

| Idea carried over | How this project applies it |
|---|---|
| Keep evidence for each decision and compare exit policies | Explicit, versioned exit rules; every rule replays the same entries |
| Group results by confidence label | Confidence is shown as a label, never treated as a probability |
| Stop-first replay and next-bar breakeven | Gap fills, continuous expected candles, session cutoff and costs are handled explicitly; no hidden defaults |
| Separate gross P&L from charges | A generic user-supplied fee model; no assumption that any broker's tariff is current |
| Separate decisions from fills, and order checks conservatively | A small standalone evaluator with no strategy engine or broker runtime |
| Readable evidence and assumptions | A self-contained, escaped HTML report with explicit limitations |

## Lessons that shape the spec

- Paper and live exits can diverge.
- An exit policy must be explicit, not inferred from a trading agent's label.
- Five-minute OHLC data cannot prove what happened inside a bar.
- A later high does not justify moving a stop earlier in the same bar.
- A gap through a stop cannot fill at the unavailable stop price.
- A confident model response is not a measured probability.
- Overlapping signals are not independent portfolio returns.
- Fees can turn a gross gain into a net loss.
- Missing records mean unknown evidence, not zero loss or successful execution.

The tool is useful even when the strategy it grades is unprofitable: it measures outcomes under transparent assumptions. It does not promise profitable trading or broker protection.
