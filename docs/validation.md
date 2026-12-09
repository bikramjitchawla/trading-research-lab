# Starter validation — 2026-12-01

Verified locally with Python 3.14.2, including invocation from outside the project directory:

| Gate | Result | Meaning |
|---|---|---|
| scaffold | 6 tests pass | Instructions, assets, stage metadata and offline runner are coherent |
| inputs | Fails at explicit M1 stubs | Input loading is not implemented |
| replay | Fails at M1/M2 stubs | Trading calculations are not implemented |
| mvp | Fails at M1–M3 stubs and CLI placeholder | Product is not ready to evaluate decisions |

All Python files parse under Python 3.11 grammar. Python 3.11/3.12 runtime checks are configured in CI; those interpreters were not run locally. Supplied fixture/example structures were checked against the declared contract shapes. The CLI status reports scaffold / evaluation unavailable; its evaluate placeholder exits 2 and creates no output directory.

The harness includes 19 independently specified synthetic replay scenarios. No historical performance was measured. No private bot runtime, broker API, model service, deployment or publication was used. Re-run the gates after implementation; this note only records the initial scaffold.

## M1 validation — 2026-12-01

Verified locally with Python 3.14.2 and 3.12. Python 3.11 was not available locally and remains covered by CI configuration only.

| Gate | Result |
|---|---|
| scaffold | 6 tests pass |
| inputs | 27 tests pass, cumulative with scaffold (11 supplied, 16 added edge-case tests) |
| replay | Fails at the explicit M2 `replay_case` stub (23 errors) |
| mvp | Fails at the M2/M3 stubs and CLI placeholder |

The added tests include round-tripping all 19 golden replay fixtures through the loader, so M2 inputs and the M1 contract agree. `harness/cases.json` was not modified.

## M2/M3 validation — 2026-12-01

Verified locally with Python 3.14.2, 3.12 and 3.11.16 (via `uv`), and in GitHub Actions CI on 3.11 and 3.12. The first CI run caught an f-string that used PEP 701 syntax, which is valid only on 3.12+; it was fixed in `report.py`.

| Gate | Result |
|---|---|
| scaffold | pass |
| inputs | pass |
| replay | pass: 27 hand-calculated cases (G01–G19 supplied, G20–G27 added) plus invariants |
| mvp | 56 tests pass, cumulative |

`evaluate` on the synthetic example writes all four artifacts. Reruns and runs on reordered inputs produce byte-identical ledger and summary files, and the example inputs are unchanged. A mutation check (escaping removed from the report) makes the escaping tests fail. The rendered report was inspected visually in headless Chrome from a local file. No network, broker, model or private-bot access was used.

## Real-data validation kit — 2026-12-01

`scripts/validate_dataset.py` compares the evaluator with independently checked outcomes in a local dataset folder (`expected.json` with a hand calculation per outcome). It passes on the synthetic template (6 outcomes, 41 fields), and tests show it reports wrong values, missing outcomes and missing hand calculations. **No real-market dataset has been validated yet.** It needs a user-supplied export in the gitignored `local-validation/` folder; see [running-and-validation.md](running-and-validation.md).

## M4 Groww fetch — 2026-12-02

`--stage connectors` passes on Python 3.14 and 3.11: 81 tests, including every earlier stage. The Groww client is tested only against a fake transport with fabricated responses. **It has not yet been run against the live Groww API.** The timezone and candle-start assumptions (docs/decisions.md) need a first live run with the user's token.

## M6 hosted browser app — 2026-12-09

`--stage hosted` passes (106 tests, every stage, Python 3.14 and 3.11). Unit tests cover the Python entry point (`browser.evaluate_texts` gives byte-identical ledger and summary to the CLI), the build (exact file list, matching hashes, determinism, refusal to overwrite) and the page (pinned runtime with SRI, CSP equal to the spec's, sandboxed iframe, no HTML sinks). The in-browser Pyodide run cannot run inside the offline harness, so it was checked manually: `web-dist/` served on `127.0.0.1:8800` and driven by headless Chrome over CDP at `/?example=1`. It completed with "Done. Everything ran in your browser; nothing was uploaded.", rule cards `fixed −4.00 INR` and `be −6.00 INR` (same as the CLI), 7 downloads and the report in the iframe, with no console errors. Not yet checked: a real Vercel deployment (needs the owner's account).

## M5 local web app — 2026-12-09

`--stage webapp` passes (92 tests, every stage). Manual live check on macOS: `serve` bound only to `127.0.0.1:8765` (lsof). A curl multipart submission returned 303 to a run page whose report rendered in headless Chrome. A forged `Host` and a cross-site `Origin` POST both returned 403. Groww fetch through the app is covered by fake-transport tests only, like R13.
