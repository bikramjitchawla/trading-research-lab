"""CLI: `status`, `evaluate` (R10) and the optional `fetch-groww` (R13).

Exit 0 success, 2 invalid input/arguments, 1 remote or unexpected failure.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

from . import __version__, development_stage

ARTIFACTS = ("manifest.json", "ledger.json", "summary.json", "report.html")
FETCH_ARTIFACTS = ("candles.csv", "fetch-manifest.json")


class UsageError(Exception):
    """Invalid arguments or unsafe output location (exit 2)."""


def _canonical_json(value):
    return json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _check_output(output, inputs, overwrite, artifacts=ARTIFACTS):
    out = Path(output).resolve()
    for name, path in inputs.items():
        resolved = Path(path).resolve()
        if out == resolved or out == resolved.parent:
            raise UsageError(f"--output {output!r} would place results beside or over the {name} input "
                             f"({path}); choose a separate directory")
    if out.exists() and not out.is_dir():
        raise UsageError(f"--output {output!r} exists and is not a directory")
    existing = [name for name in artifacts if (out / name).exists()]
    if existing and not overwrite:
        raise UsageError(f"--output {output!r} already contains {', '.join(existing)}; "
                         "pass --overwrite to replace them")
    return out


def _write_atomic(directory, name, text):
    # Write to a temporary file then rename: a crash never leaves a half-written artifact,
    # and replacing a hard-linked file never writes through to the link target.
    fd, temp = tempfile.mkstemp(prefix=f".{name}.", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(temp, directory / name)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def evaluate(args):
    from .contracts import InputError, load_bundle
    from .engine import evaluate_bundle
    from .report import render_report

    inputs = {"decisions": args.decisions, "candles": args.candles, "config": args.config}
    out = _check_output(args.output, inputs, args.overwrite)
    try:
        hashes_before = {name: _sha256(path) for name, path in inputs.items()}
    except OSError:
        hashes_before = None  # load_bundle reports the unreadable file with context
    bundle = load_bundle(args.decisions, args.candles, args.config)
    if hashes_before is None:
        raise InputError("an input file could not be read")
    results = evaluate_bundle(bundle)
    if {name: _sha256(path) for name, path in inputs.items()} != hashes_before:
        raise RuntimeError("an input file changed while it was being evaluated; rerun on stable inputs")
    results["manifest"]["input_sha256"] = hashes_before
    results["manifest"]["input_hash_scope"] = "SHA-256 of original input bytes, not normalized records"

    rendered = {
        "manifest.json": _canonical_json(results["manifest"]),
        "ledger.json": _canonical_json(results["ledger"]),
        "summary.json": _canonical_json(results["summary"]),
        "report.html": render_report(results),
    }
    out.mkdir(parents=True, exist_ok=True)
    for name, text in rendered.items():
        _write_atomic(out, name, text)
    by_rule = results["summary"]["by_rule"]
    print(f"Wrote {', '.join(ARTIFACTS)} to {out}")
    for rule_id, m in by_rule.items():
        print(f"  {rule_id}: {m['completed']} completed of {m['decisions']} decisions, "
              f"net {m['net_pnl']} {results['summary']['currency']} (simulated, independent opportunities)")
    return 0


def fetch_groww(args):
    from .contracts import InputError, _Errors, _validate_candles
    from .sources import groww

    token = os.environ.get(groww.TOKEN_ENV, "").strip()
    if not token:
        raise UsageError(f"set the {groww.TOKEN_ENV} environment variable to your Groww access token "
                         "(Groww > Trading APIs; tokens expire daily at 6:00 AM IST)")
    symbols = []
    for raw in args.symbols.split(","):
        symbol = raw.strip().upper()
        if symbol and symbol not in symbols:
            symbols.append(symbol)
    if not symbols:
        raise UsageError("--symbols needs at least one trading symbol, e.g. RELIANCE,TCS")
    out = _check_output(args.output, {}, args.overwrite, FETCH_ARTIFACTS)
    try:
        client = groww.GrowwClient(token, exchange=args.exchange, interval=args.interval)
        for symbol in symbols:  # validate every argument before the first request
            if not groww.SYMBOL_RE.match(symbol):
                raise ValueError(f"symbol must be an exchange trading symbol such as RELIANCE, got {symbol!r}")
        first, last = groww._parse_day(args.start, "--from"), groww._parse_day(args.end, "--to")
        if last < first:
            raise ValueError(f"--to {args.end} is before --from {args.start}")
    except ValueError as exc:
        raise UsageError(str(exc)) from None

    rows, per_symbol = [], {}
    for symbol in symbols:
        print(f"Fetching {symbol} {args.start}..{args.end} ({args.interval}-minute) from Groww...", flush=True)
        fetched = client.fetch_candles(symbol, args.start, args.end)
        per_symbol[symbol] = len(fetched)
        rows.extend(fetched)
    text = groww.candles_csv(rows)
    errors = _Errors()
    _validate_candles(errors, "candles.csv", text)  # the same R02 rules evaluate applies
    try:
        errors.raise_if_any()
    except InputError as exc:
        raise groww.GrowwError(f"fetched data failed candle validation; nothing was written.\n{exc}") from None

    manifest = {
        "source": "groww",
        "endpoint": f"GET {groww.BASE_URL}{groww.CANDLES_PATH}",
        "exchange": args.exchange,
        "segment": "CASH",
        "symbols": symbols,
        "from": args.start,
        "to": args.end,
        "interval_minutes": args.interval,
        "windows": [[str(a), str(b)] for a, b in groww.chunk_days(first, last, groww.MAX_SPAN_DAYS[args.interval])],
        "rows_per_symbol": per_symbol,
        "fetched_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "assumptions": list(groww.ASSUMPTIONS),
        "candles_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "note": "Market data fetched with the user's own Groww access. Keep it local; do not commit or redistribute.",
    }
    out.mkdir(parents=True, exist_ok=True)
    _write_atomic(out, "candles.csv", text)
    _write_atomic(out, "fetch-manifest.json", _canonical_json(manifest))
    print(f"Wrote {len(rows)} candles for {', '.join(f'{s} ({n})' for s, n in per_symbol.items())} to {out}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ai_trading_report_card",
                                     description="Trading Research Lab: replay saved trading decisions offline and grade them")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="Show implementation status")
    ev = sub.add_parser("evaluate", help="Validate, replay and export a report for local input files")
    ev.add_argument("--decisions", required=True, help="decision JSONL file")
    ev.add_argument("--candles", required=True, help="OHLCV candle CSV file")
    ev.add_argument("--config", required=True, help="execution config JSON file")
    ev.add_argument("--output", required=True, help="output directory (not an input file's directory)")
    ev.add_argument("--overwrite", action="store_true", help="replace existing report artifacts in --output")
    fg = sub.add_parser("fetch-groww", help="Download intraday candles from Groww (read-only; needs GROWW_ACCESS_TOKEN)")
    fg.add_argument("--symbols", required=True, help="comma-separated trading symbols, e.g. RELIANCE,TCS")
    fg.add_argument("--from", dest="start", required=True, help="first date YYYY-MM-DD")
    fg.add_argument("--to", dest="end", required=True, help="last date YYYY-MM-DD")
    fg.add_argument("--output", required=True, help="directory for candles.csv and fetch-manifest.json")
    fg.add_argument("--exchange", default="NSE", choices=("NSE", "BSE"))
    fg.add_argument("--interval", type=int, default=5, help="candle minutes: 1,2,3,5,10,15,30,60,240 (default 5)")
    fg.add_argument("--overwrite", action="store_true", help="replace existing candles.csv / fetch-manifest.json")
    sv = sub.add_parser("serve", help="Start the local web app (this computer only) and open the browser")
    sv.add_argument("--host", default="127.0.0.1", help="loopback address: 127.0.0.1 (default), localhost or ::1")
    sv.add_argument("--port", type=int, default=8765, help="port (default 8765)")
    sv.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    argv = list(sys.argv[1:] if argv is None else argv)
    if any(a == "--token" or a.startswith("--token=") for a in argv):
        print("error: tokens are not accepted as arguments (they leak into shell history); "
              "set the GROWW_ACCESS_TOKEN environment variable instead", file=sys.stderr)
        return 2
    args = parser.parse_args(argv)

    if args.command == "status":
        print(json.dumps({"version": __version__, **development_stage()}, sort_keys=True))
        return 0

    from .contracts import InputError
    if args.command == "serve":
        from .webapp import LOOPBACK_HOSTS, serve
        if args.host not in LOOPBACK_HOSTS:
            print(f"error: refusing to serve on {args.host!r}; only {', '.join(LOOPBACK_HOSTS)} are allowed "
                  "(the app has no login and must not be reachable from other computers)", file=sys.stderr)
            return 2
        if not 1 <= args.port <= 65535:
            print("error: --port must be between 1 and 65535", file=sys.stderr)
            return 2
        try:
            return serve(host=args.host, port=args.port, open_browser=not args.no_browser)
        except OSError as exc:
            print(f"error: could not start on port {args.port}: {exc.strerror or exc}. Try --port 8766.",
                  file=sys.stderr)
            return 2
    if args.command == "fetch-groww":
        from .sources.groww import GrowwError
        try:
            return fetch_groww(args)
        except UsageError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        except GrowwError as exc:
            print(f"fetch failed: {exc}", file=sys.stderr)
            return 1
    try:
        return evaluate(args)
    except (InputError, UsageError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # reported, never swallowed: exit 1 signals an unexpected failure
        print(f"unexpected failure: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
