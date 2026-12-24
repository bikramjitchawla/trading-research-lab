"""Entry point for the hosted browser app (R15), run by Pyodide inside the visitor's browser.

Inputs arrive as file contents, are evaluated by the unchanged loader, engine and
report, and come back as text files. Nothing here uses the network.
"""

import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from .contracts import InputError, load_bundle
from .engine import evaluate_bundle
from .ipo import review_ipo
from .ipo_pdf import read_prospectus
from .plan import plan_trade
from .report import render_report
from .trades import review_orders, trades_csv
from .trust import check_trades
from .webapp import config_from_form

FILE_ORDER = ("report.html", "ledger.json", "summary.json", "manifest.json", "config.json", "decisions.jsonl",
              "candles.csv")


def review_trades(data):
    """R23: review an order history. Returns {"ok": True, "files"} with JSON and CSV text, or an error."""
    try:
        review = review_orders(_bytes(data, "order history"))
    except InputError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "files": {"trade-review.json": _canonical(review), "trades.csv": trades_csv(review)}}


def check_backtest(data, versions=1, broker="groww"):
    """R24: check a backtest's trade list. Same result shape as review_trades."""
    try:
        result = check_trades(_bytes(data, "trade list"), versions, broker)
    except InputError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "files": {"backtest-check.json": _canonical(result), "trades.csv": trades_csv(result)}}


def calculate_plan(form):
    """R25: arithmetic for one planned trade."""
    try:
        return {"ok": True, "files": {"trade-plan.json": _canonical(plan_trade(dict(form)))}}
    except InputError as exc:
        return {"ok": False, "error": str(exc)}


def read_ipo_pdf(data):
    """R29: figures from the person's own Abridged Prospectus."""
    try:
        return {"ok": True, "files": {"ipo-pdf.json": _canonical(read_prospectus(_bytes(data, "PDF")))}}
    except InputError as exc:
        return {"ok": False, "error": str(exc)}


def check_ipo(form):
    """R28: organize one IPO's facts."""
    try:
        return {"ok": True, "files": {"ipo-notes.json": _canonical(review_ipo(dict(form)))}}
    except InputError as exc:
        return {"ok": False, "error": str(exc)}


def _bytes(value, label):
    if isinstance(value, bytes):
        return value
    if isinstance(value, bytearray | memoryview):
        return bytes(value)
    if isinstance(value, str):
        return value.encode("utf-8")
    raise InputError(f"{label}: expected file contents, got {type(value).__name__}")


def _canonical(value):
    return json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def evaluate_texts(decisions, candles, config=None, form=None):
    """Evaluate in-memory inputs. Returns {"ok": True, "files", "summary"} or {"ok": False, "error"}."""
    return _process(decisions, candles, config, form, preview=False)


def _preview(bundle):
    config = bundle["config"]
    warnings = []
    if not any(config["fees"].values()):
        warnings.append("Zero fees")
    zero = [side for side in ("entry", "exit") if config[f"{side}_slippage_bps"] == 0]
    if zero:
        warnings.append(f"Zero {' and '.join(zero)} slippage")
    return {"ok": True, "config": config, "warnings": warnings,
            "decisions": len(bundle["decisions"]), "candles": len(bundle["candles"])}


def _process(decisions, candles, config, form, *, preview, runtime="browser"):
    try:
        decisions_bytes = _bytes(decisions, "decisions")
        candles_bytes = _bytes(candles, "candles")
        if not decisions_bytes.strip():
            raise InputError("Choose a decisions file (JSONL, one decision per line).")
        if not candles_bytes.strip():
            raise InputError("Choose a candles CSV file.")
        if config is not None:
            config_bytes = _bytes(config, "config")
            if not config_bytes.strip():
                raise InputError("The config file is empty.")
        elif form is not None:
            config_bytes = (json.dumps(config_from_form(dict(form)), indent=2) + "\n").encode()
        else:
            raise InputError("Provide a config file or the costs-and-rules form.")

        workdir = Path(tempfile.mkdtemp(prefix="trl-browser-"))
        try:
            paths = {name: workdir / name for name in ("decisions.jsonl", "candles.csv", "config.json")}
            paths["decisions.jsonl"].write_bytes(decisions_bytes)
            paths["candles.csv"].write_bytes(candles_bytes)
            paths["config.json"].write_bytes(config_bytes)
            bundle = load_bundle(paths["decisions.jsonl"], paths["candles.csv"], paths["config.json"])
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
    except InputError as exc:
        return {"ok": False, "error": str(exc)}

    if preview:
        return _preview(bundle)

    results = evaluate_bundle(bundle)
    manifest = results["manifest"]
    manifest["input_sha256"] = {name: hashlib.sha256(data).hexdigest() for name, data in
                                (("decisions", decisions_bytes), ("candles", candles_bytes), ("config", config_bytes))}
    manifest["input_hash_scope"] = "SHA-256 of original input bytes, not normalized records"
    manifest["candles_source"] = "upload"
    manifest["runtime"] = runtime
    decode = lambda data: data.decode("utf-8", errors="replace")
    files = {
        "report.html": render_report(results),
        "ledger.json": _canonical(results["ledger"]),
        "summary.json": _canonical(results["summary"]),
        "manifest.json": _canonical(manifest),
        "config.json": decode(config_bytes),
        "decisions.jsonl": decode(decisions_bytes),
        "candles.csv": decode(candles_bytes),
    }
    brief = {rule_id: {k: m[k] for k in ("decisions", "completed", "net_pnl", "win_rate")}
             for rule_id, m in results["summary"]["by_rule"].items()}
    return {"ok": True, "files": files, "summary": {"currency": results["summary"]["currency"], "by_rule": brief}}


def evaluate_paths(decisions_path, candles_path, config_path=None, form=None):
    """Same as evaluate_texts, reading inputs the page wrote into Pyodide's in-memory filesystem."""
    return _paths(decisions_path, candles_path, config_path, form, preview=False)


def preview_paths(decisions_path, candles_path, config_path=None, form=None):
    """Validate a draft without computing or exposing outcomes."""
    return _paths(decisions_path, candles_path, config_path, form, preview=True)


def _paths(decisions_path, candles_path, config_path, form, *, preview):
    try:
        return _process(Path(decisions_path).read_bytes(), Path(candles_path).read_bytes(),
                        Path(config_path).read_bytes() if config_path else None, form, preview=preview)
    except OSError as exc:
        return {"ok": False, "error": f"Could not read an input: {exc}"}
