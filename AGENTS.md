# Agent instructions

## Product and source of truth

Build the offline Trading Research Lab described in [specs.md](specs.md). Use its requirement IDs when planning, implementing and reporting. Follow [docs/implementation-plan.md](docs/implementation-plan.md); [docs/architecture.md](docs/architecture.md) defines module boundaries.

This is a standalone implementation project. Requested milestone implementation is authorized; do not ask for approval after every routine step. Ambiguous changes to financial semantics must first be made concrete in the spec and tests. Do not silently change a requirement to make an implementation pass.

## Spec-driven loop

1. Read the active stage in `harness/manifest.json`, repository status if Git is initialized, and the relevant requirements/tests.
2. State the milestone scope and acceptance examples. Resolve contradictions in `specs.md` and `docs/decisions.md` before implementing a guessed contract.
3. Run the existing gate to establish the baseline, then the next-stage gate to see the intended failures.
4. Implement one milestone with a small dependency footprint. Replace the relevant explicit stubs; do not build unrelated adapters, live trading, dashboards or model integrations.
5. Run that gate and every earlier gate. Add meaningful regression cases when the current examples do not cover the behavior.
6. Advance `active_stage` only after the new gate passes, keeping packaged `development-stage.json` in sync. Update milestone status and decision notes. Do not call the product complete until `--stage mvp` passes.
7. Report implemented requirement IDs, test outcomes, unresolved assumptions and the next milestone.

## Harness rules

- `python3 scripts/check.py` runs the active stage; explicit stages are `scaffold`, `inputs`, `replay`, `mvp`.
- Product acceptance tests intentionally fail against the starter. Keep them enabled in their stage. Do not use blanket skips, expected failures, swallowed exceptions, weakened assertions or a fake result to make the MVP appear implemented.
- Keep `harness/cases.json` independent of the evaluator. Expected values are hand-calculated; never regenerate them from the engine under test. Document and justify any correction before editing an expected outcome.
- Requirements, executable cases and implementation must agree. Add contract coverage alongside a new financial behavior; a source-text assertion is not a replay test.
- Determinism, adverse gap fills, timestamp availability and fees are correctness requirements. Use exact decimal calculations internally where useful; round only at the documented boundary.
- The offline harness blocks network access. Run tests without broker credentials, paid model calls or real trading data.

## Boundaries

- Do not import, execute or modify any private trading-bot project. The design lessons are summarized in [docs/design-lessons.md](docs/design-lessons.md). Do not copy another project's configuration, journals, prompts, market-data caches, server details, keys or Git history.
- Keep all inputs immutable. Write only to an explicitly requested output directory or temporary test directories. Never silently discard invalid data, invent missing bars or fill missing volume with zero.
- Models produce decisions; this program evaluates saved decisions. Model calls, broker order handling, automatic execution and financial recommendations are outside the MVP.
- Independent counterfactual trades are not a capital-constrained portfolio. Keep this distinction visible in outputs.
- Describe facts, simulations and uncertainty accurately. Zero or negative net P&L is not a successful trade. A fixed number of trades is not proof of an edge.
- Local creation does not authorize public repositories, uploads, package publication, announcements or deployment. Preserve unrelated work. Do not commit unless requested.

## Starter conventions

Use Python 3.11+, `src/ai_trading_report_card/`, standard-library tests under `tests/`, and JSON/CSV fixtures under `examples/` and `harness/`. Keep the initial runtime dependency-free. Record any justified dependency addition in `docs/decisions.md` and `pyproject.toml`.

`schemas/` are machine-readable input/output contracts. The MVP CLI and Python APIs are specified in `specs.md`; keep their actual interfaces in sync. Reports must be self-contained HTML with escaped user-provided strings and no remote scripts, fonts or telemetry.

Do not edit the evaluator in the private bot as a shortcut. This project's tests must pass when the private project is absent.
