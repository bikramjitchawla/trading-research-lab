# Acceptance harness

`manifest.json` maps stable requirements to evidence and selects the current gate. Gates run cumulatively: scaffold → inputs → replay → mvp. The active stage is `mvp` (all milestones verified).

`cases.json` is static acceptance data, separate from product code. Each case lists requirements, a hand calculation, the decision, candles, config, chosen rule and expected result fields. It covers entry availability, gaps for both directions, intrabar ambiguity, next-bar breakeven, fixed stops, missing candles, session cutoff, abstention, target limits, percentage fees and slippage. These are fabricated scenarios, not historical trades.

Run `python3 scripts/check.py` from the project directory, or pass the absolute script path from anywhere. No install or dependency download is required. The runner prevents Python socket connections/name resolution, imports each cumulative test stage and fails on skips or expected failures. This guard covers the test process; it is not an operating-system sandbox for arbitrary subprocesses. Product modules must remain free of subprocess/network integration.

All cumulative gates pass. Do not disable those failures, return fixture expectations from implementation or copy a private evaluator to make the gate green.

Tests are a starting acceptance contract, not exhaustive proof. Implementers must add boundary/regression cases as they resolve details. Product changes that affect outcomes require an explained spec and fixture change. Corrections to golden values must include independent arithmetic in `docs/decisions.md`.
