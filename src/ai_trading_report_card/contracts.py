"""M1: validate local input files, with no writes or external calls (R01, R02).

The loader reads each file once, validates every record against the contracts in
``schemas/`` plus the cross-field rules of R02, and only then returns a bundle.
All problems found are reported together in one ``InputError`` with file, line or
row, and field context. Input files are opened read-only and never modified.
"""

import csv
from datetime import datetime, timezone
import io
import json
import math
from pathlib import Path
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_REPORTED_ERRORS = 25

ACTIONS = ("BUY", "SHORT", "HOLD")
RULE_KINDS = ("fixed_stop", "breakeven")
CANDLE_COLUMNS = ("symbol", "time", "open", "high", "low", "close", "volume")
DECISION_FIELDS = {"decision_id", "decision_time", "action", "symbol", "quantity", "stop", "confidence", "reason"}
DECISION_REQUIRED = ("decision_id", "decision_time", "action", "symbol", "quantity", "stop")
CONFIG_FIELDS = (
    "schema_version", "currency", "timezone", "session_open", "session_close", "bar_minutes",
    "entry_slippage_bps", "exit_slippage_bps", "fees", "exit_rules",
)
FEE_FIELDS = ("flat_per_order", "rate_bps")
RULE_FIELDS = {"rule_id", "kind", "target_r", "breakeven_r"}

# RFC 3339 date-time with mandatory seconds and an explicit offset (schema format date-time).
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})$")
CLOCK_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
CSV_NUMBER_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


class InputError(ValueError):
    """An invalid input, with path/row/field context in the error message."""


class _Errors:
    """Collects located problems so one run reports everything that is wrong."""

    def __init__(self):
        self.items = []

    def add(self, location, message):
        self.items.append(f"{location}: {message}")

    def raise_if_any(self):
        if not self.items:
            return
        shown = self.items[:MAX_REPORTED_ERRORS]
        more = len(self.items) - len(shown)
        lines = [f"Invalid input ({len(self.items)} problem{'s' if len(self.items) != 1 else ''}):"]
        lines += ["  - " + item for item in shown]
        if more:
            lines.append(f"  ... and {more} more")
        raise InputError("\n".join(lines))


# ---------------------------------------------------------------------------
# Generic value checks. Each returns True when valid and records an error otherwise.


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_number(errors, where, field, value, *, minimum=None, exclusive_min=None, exclusive_max=None):
    if not _is_number(value):
        errors.add(where, f"field '{field}' must be a number, got {_describe(value)}")
        return False
    if not math.isfinite(value):
        errors.add(where, f"field '{field}' must be finite, got {value!r}")
        return False
    if minimum is not None and value < minimum:
        errors.add(where, f"field '{field}' must be >= {minimum}, got {value!r}")
        return False
    if exclusive_min is not None and value <= exclusive_min:
        errors.add(where, f"field '{field}' must be > {exclusive_min}, got {value!r}")
        return False
    if exclusive_max is not None and value >= exclusive_max:
        errors.add(where, f"field '{field}' must be < {exclusive_max}, got {value!r}")
        return False
    return True


def _check_int(errors, where, field, value, *, minimum):
    if isinstance(value, bool) or not isinstance(value, int):
        errors.add(where, f"field '{field}' must be an integer, got {_describe(value)}")
        return False
    if value < minimum:
        errors.add(where, f"field '{field}' must be >= {minimum}, got {value!r}")
        return False
    return True


def _check_text(errors, where, field, value):
    """A nonempty string without surrounding whitespace (identifiers, symbols, labels)."""
    if not isinstance(value, str):
        errors.add(where, f"field '{field}' must be a string, got {_describe(value)}")
        return False
    if not value:
        errors.add(where, f"field '{field}' must be a nonempty string")
        return False
    if value != value.strip():
        errors.add(where, f"field '{field}' must not have leading or trailing whitespace: {value!r}")
        return False
    return True


def _parse_timestamp(errors, where, field, value):
    """Return an offset-aware datetime, or None after recording an error."""
    if not isinstance(value, str):
        errors.add(where, f"field '{field}' must be an ISO 8601 timestamp string, got {_describe(value)}")
        return None
    if not TIMESTAMP_RE.match(value):
        if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$", value):
            errors.add(where, f"field '{field}' is a naive timestamp {value!r}; include an explicit offset such as +05:30 or Z")
        else:
            errors.add(where, f"field '{field}' must look like YYYY-MM-DDTHH:MM:SS+HH:MM, got {value!r}")
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00") if value.endswith("Z") else value)
    except ValueError as exc:
        errors.add(where, f"field '{field}' is not a valid timestamp {value!r}: {exc}")
        return None
    return parsed


def _format_timestamp(moment):
    # Keeps the source offset, so the instant and its local reading are unchanged.
    return moment.isoformat()


def _check_fields(errors, where, obj, allowed, required):
    ok = True
    for key in sorted(set(obj) - set(allowed)):
        errors.add(where, f"unknown field '{key}'")
        ok = False
    for key in required:
        if key not in obj:
            errors.add(where, f"missing required field '{key}'")
            ok = False
    return ok


def _describe(value):
    if isinstance(value, bool):
        return f"boolean {str(value).lower()}"
    if value is None:
        return "null"
    return f"{type(value).__name__} {value!r}"


# ---------------------------------------------------------------------------
# File reading


def _read_text(errors, label, path):
    path = Path(path)
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        errors.add(f"{label} file {str(path)!r}", "file not found")
        return None
    except IsADirectoryError:
        errors.add(f"{label} file {str(path)!r}", "path is a directory, expected a file")
        return None
    except OSError as exc:
        errors.add(f"{label} file {str(path)!r}", f"cannot be read: {exc.strerror or exc}")
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        errors.add(f"{label} file {str(path)!r}", f"is not valid UTF-8 (byte {exc.start})")
        return None


def _reject_constant(name):
    raise ValueError(f"non-finite number {name} is not allowed")


def _unique_object(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError(f"duplicate key '{key}' in JSON object")
        seen[key] = value
    return seen


def _parse_json(text):
    return json.loads(text, parse_constant=_reject_constant, object_pairs_hook=_unique_object)


# ---------------------------------------------------------------------------
# Config


def _validate_config(errors, path, text):
    where = Path(path).name
    try:
        raw = _parse_json(text)
    except ValueError as exc:
        errors.add(where, f"invalid JSON: {exc}")
        return None
    if not isinstance(raw, dict):
        errors.add(where, "top level must be a JSON object")
        return None
    start = len(errors.items)
    _check_fields(errors, where, raw, CONFIG_FIELDS, CONFIG_FIELDS)

    if "schema_version" in raw and (isinstance(raw["schema_version"], bool) or raw["schema_version"] != 1):
        errors.add(where, f"field 'schema_version' must be 1, got {_describe(raw['schema_version'])}")
    if "currency" in raw:
        _check_text(errors, where, "currency", raw["currency"])
    if "timezone" in raw and _check_text(errors, where, "timezone", raw["timezone"]):
        try:
            ZoneInfo(raw["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            errors.add(where, f"field 'timezone' is not a known IANA timezone: {raw['timezone']!r}")

    minutes = {}
    for field in ("session_open", "session_close"):
        if field not in raw:
            continue
        value = raw[field]
        if not isinstance(value, str) or not CLOCK_RE.match(value):
            errors.add(where, f"field '{field}' must be a local time HH:MM, got {_describe(value)}")
        else:
            minutes[field] = int(value[:2]) * 60 + int(value[3:])
    bar_ok = "bar_minutes" in raw and _check_int(errors, where, "bar_minutes", raw["bar_minutes"], minimum=1)
    if len(minutes) == 2:
        length = minutes["session_close"] - minutes["session_open"]
        if length <= 0:
            errors.add(where, f"field 'session_close' {raw['session_close']} must be later than session_open "
                              f"{raw['session_open']} on the same day (overnight sessions are unsupported)")
        elif bar_ok and length % raw["bar_minutes"]:
            errors.add(where, f"field 'session_close': session length of {length} minutes is not divisible by "
                              f"bar_minutes {raw['bar_minutes']}, so the close is off the bar grid")

    for field in ("entry_slippage_bps", "exit_slippage_bps"):
        if field in raw:
            _check_number(errors, where, field, raw[field], minimum=0, exclusive_max=10000)

    if "fees" in raw:
        fees = raw["fees"]
        fwhere = f"{where} fees"
        if not isinstance(fees, dict):
            errors.add(fwhere, f"must be an object, got {_describe(fees)}")
        else:
            _check_fields(errors, fwhere, fees, FEE_FIELDS, FEE_FIELDS)
            for field in FEE_FIELDS:
                if field in fees:
                    _check_number(errors, fwhere, field, fees[field], minimum=0)

    if "exit_rules" in raw:
        _validate_rules(errors, where, raw["exit_rules"])

    if len(errors.items) > start:
        return None
    return {
        "schema_version": 1,
        "currency": raw["currency"],
        "timezone": raw["timezone"],
        "session_open": raw["session_open"],
        "session_close": raw["session_close"],
        "bar_minutes": raw["bar_minutes"],
        "entry_slippage_bps": raw["entry_slippage_bps"],
        "exit_slippage_bps": raw["exit_slippage_bps"],
        "fees": {field: raw["fees"][field] for field in FEE_FIELDS},
        "exit_rules": [dict(rule) for rule in raw["exit_rules"]],
    }


def _validate_rules(errors, where, rules):
    if not isinstance(rules, list):
        errors.add(where, f"field 'exit_rules' must be a list, got {_describe(rules)}")
        return
    if not rules:
        errors.add(where, "field 'exit_rules' must contain at least one rule")
        return
    seen = {}
    for index, rule in enumerate(rules):
        rwhere = f"{where} exit_rules[{index}]"
        if not isinstance(rule, dict):
            errors.add(rwhere, f"must be an object, got {_describe(rule)}")
            continue
        _check_fields(errors, rwhere, rule, RULE_FIELDS, ("rule_id", "kind", "target_r"))
        if "rule_id" in rule and _check_text(errors, rwhere, "rule_id", rule["rule_id"]):
            if rule["rule_id"] in seen:
                errors.add(rwhere, f"duplicate rule_id '{rule['rule_id']}' (first used by exit_rules[{seen[rule['rule_id']]}])")
            else:
                seen[rule["rule_id"]] = index
        kind = rule.get("kind")
        if "kind" in rule and kind not in RULE_KINDS:
            errors.add(rwhere, f"field 'kind' must be one of {', '.join(RULE_KINDS)}, got {_describe(kind)}")
        if "target_r" in rule and rule["target_r"] is not None:
            _check_number(errors, rwhere, "target_r", rule["target_r"], exclusive_min=0)
        if kind == "breakeven":
            if "breakeven_r" not in rule:
                errors.add(rwhere, "field 'breakeven_r' is required for kind 'breakeven'")
            else:
                _check_number(errors, rwhere, "breakeven_r", rule["breakeven_r"], exclusive_min=0)
        elif kind == "fixed_stop" and "breakeven_r" in rule:
            errors.add(rwhere, "field 'breakeven_r' is only allowed for kind 'breakeven'")


# ---------------------------------------------------------------------------
# Decisions


def _validate_decisions(errors, path, text):
    name = Path(path).name
    decisions = []
    first_line_by_id = {}
    start = len(errors.items)
    lines = text.splitlines()
    if not any(line.strip() for line in lines):
        errors.add(f"{name}", "file contains no decision records")
        return None
    for number, line in enumerate(lines, start=1):
        where = f"{name} line {number}"
        if not line.strip():
            errors.add(where, "blank line; JSONL requires one decision object per line")
            continue
        try:
            raw = _parse_json(line)
        except ValueError as exc:
            errors.add(where, f"invalid JSON: {exc}")
            continue
        if not isinstance(raw, dict):
            errors.add(where, f"decision must be a JSON object, got {_describe(raw)}")
            continue
        record = _validate_decision(errors, where, raw)
        decision_id = raw.get("decision_id")
        if isinstance(decision_id, str) and decision_id:
            where_id = f"{where} decision '{decision_id}'"
            if decision_id in first_line_by_id:
                errors.add(where_id, f"duplicate decision_id (first seen on line {first_line_by_id[decision_id]})")
                continue
            first_line_by_id[decision_id] = number
        if record is not None:
            decisions.append(record)
    return decisions if len(errors.items) == start else None


def _validate_decision(errors, where, raw):
    if isinstance(raw.get("decision_id"), str) and raw["decision_id"]:
        where = f"{where} decision '{raw['decision_id']}'"
    start = len(errors.items)
    _check_fields(errors, where, raw, DECISION_FIELDS, DECISION_REQUIRED)
    if "decision_id" in raw:
        _check_text(errors, where, "decision_id", raw["decision_id"])
    moment = _parse_timestamp(errors, where, "decision_time", raw["decision_time"]) if "decision_time" in raw else None

    action = raw.get("action")
    if "action" in raw and action not in ACTIONS:
        errors.add(where, f"field 'action' must be one of {', '.join(ACTIONS)}, got {_describe(action)}")
        action = None

    if action == "HOLD":
        if "symbol" in raw and raw["symbol"] is not None:
            _check_text(errors, where, "symbol", raw["symbol"])
        if "quantity" in raw and (isinstance(raw["quantity"], bool) or raw["quantity"] != 0
                                  or not isinstance(raw["quantity"], int)):
            errors.add(where, f"field 'quantity' must be 0 for HOLD, got {_describe(raw['quantity'])}")
        if "stop" in raw and raw["stop"] is not None:
            errors.add(where, f"field 'stop' must be null for HOLD, got {_describe(raw['stop'])}")
    elif action in ("BUY", "SHORT"):
        if "symbol" in raw:
            if raw["symbol"] is None:
                errors.add(where, f"field 'symbol' is required for {action}")
            else:
                _check_text(errors, where, "symbol", raw["symbol"])
        if "quantity" in raw:
            _check_int(errors, where, "quantity", raw["quantity"], minimum=1)
        if "stop" in raw:
            if raw["stop"] is None:
                errors.add(where, f"field 'stop' is required for {action}")
            else:
                _check_number(errors, where, "stop", raw["stop"], exclusive_min=0)

    if "confidence" in raw:
        _check_text(errors, where, "confidence", raw["confidence"])
    if "reason" in raw and not isinstance(raw["reason"], str):
        errors.add(where, f"field 'reason' must be a string, got {_describe(raw['reason'])}")

    if len(errors.items) > start or moment is None:
        return None
    record = {
        "decision_id": raw["decision_id"],
        "decision_time": _format_timestamp(moment),
        "action": action,
        "symbol": raw["symbol"],
        "quantity": raw["quantity"],
        "stop": raw["stop"],
    }
    for optional in ("confidence", "reason"):
        if optional in raw:
            record[optional] = raw[optional]
    return record


# ---------------------------------------------------------------------------
# Candles


def _validate_candles(errors, path, text):
    name = Path(path).name
    start = len(errors.items)
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error as exc:
        errors.add(f"{name}", f"malformed CSV: {exc}")
        return None
    if not rows or not any(cell.strip() for cell in rows[0]):
        errors.add(f"{name} row 1", f"missing header; expected {','.join(CANDLE_COLUMNS)}")
        return None
    header = rows[0]
    header_where = f"{name} row 1 (header)"
    stripped = [cell.strip() for cell in header]
    duplicates = sorted({c for c in stripped if stripped.count(c) > 1})
    for column in duplicates:
        errors.add(header_where, f"duplicate column '{column}'")
    for column in sorted(set(stripped) - set(CANDLE_COLUMNS)):
        errors.add(header_where, f"unknown column '{column}'")
    for column in CANDLE_COLUMNS:
        if column not in stripped:
            errors.add(header_where, f"missing required column '{column}'")
    if len(errors.items) > start:
        return None
    index = {column: stripped.index(column) for column in CANDLE_COLUMNS}

    candles = []
    first_row_by_key = {}
    for number, row in enumerate(rows[1:], start=2):
        where = f"{name} row {number}"
        if not row or (len(row) == 1 and not row[0].strip()):
            errors.add(where, "blank row; remove it or supply a complete candle")
            continue
        if len(row) != len(header):
            errors.add(where, f"expected {len(header)} fields, found {len(row)}")
            continue
        record = _validate_candle(errors, where, {column: row[i] for column, i in index.items()})
        if record is None:
            continue
        moment = record.pop("_instant")
        key = (record["symbol"], moment)
        if key in first_row_by_key:
            errors.add(where, f"duplicate candle for symbol '{record['symbol']}' at {record['time']} "
                              f"(same instant as row {first_row_by_key[key]})")
            continue
        first_row_by_key[key] = number
        candles.append((key, record))
    if not candles and len(errors.items) == start:
        errors.add(f"{name}", "file contains no candle rows")
    if len(errors.items) > start:
        return None
    candles.sort(key=lambda item: item[0])
    return [record for _, record in candles]


def _parse_csv_number(errors, where, field, text):
    value = text.strip()
    if not CSV_NUMBER_RE.match(value):
        errors.add(where, f"field '{field}' must be a finite decimal number, got {text!r}")
        return None
    if re.fullmatch(r"[+-]?\d+", value):
        return int(value)
    number = float(value)
    if not math.isfinite(number):
        errors.add(where, f"field '{field}' must be finite, got {text!r}")
        return None
    return number


def _validate_candle(errors, where, cells):
    start = len(errors.items)
    symbol = cells["symbol"]
    _check_text(errors, where, "symbol", symbol)
    moment = _parse_timestamp(errors, where, "time", cells["time"].strip())
    prices = {}
    for field in ("open", "high", "low", "close"):
        value = _parse_csv_number(errors, where, field, cells[field])
        if value is not None and _check_number(errors, where, field, value, exclusive_min=0):
            prices[field] = value
    raw_volume = cells["volume"].strip()
    volume = None
    if raw_volume not in ("", "null"):
        volume = _parse_csv_number(errors, where, "volume", raw_volume)
        if volume is not None:
            _check_number(errors, where, "volume", volume, minimum=0)
    if len(prices) == 4:
        o, h, l, c = prices["open"], prices["high"], prices["low"], prices["close"]
        broken = [field for field, bad in (("high", h < max(o, c, l)), ("low", l > min(o, c, h))) if bad]
        if broken:
            errors.add(where, f"field{'s' if len(broken) > 1 else ''} {'/'.join(broken)} violate OHLC bounds "
                              f"(open={o}, high={h}, low={l}, close={c}; need low <= open,close <= high)")
    if len(errors.items) > start:
        return None
    return {
        "symbol": symbol,
        "time": _format_timestamp(moment),
        **prices,
        "volume": volume,
        "_instant": moment.astimezone(timezone.utc),
    }


# ---------------------------------------------------------------------------
# Public boundary


def load_bundle(decisions_path, candles_path, config_path):
    """Return validated decisions, candles and config; see R02.

    Decisions keep file order. Candles are returned sorted by (symbol, UTC instant)
    so that input row order cannot affect results. Timestamps keep their source
    offset; blank or ``null`` volume stays ``None``. Raises ``InputError`` listing
    every problem found; nothing is returned unless all three inputs are valid.
    """
    errors = _Errors()
    texts = [
        _read_text(errors, "decisions", decisions_path),
        _read_text(errors, "candles", candles_path),
        _read_text(errors, "config", config_path),
    ]
    decisions = _validate_decisions(errors, decisions_path, texts[0]) if texts[0] is not None else None
    candles = _validate_candles(errors, candles_path, texts[1]) if texts[1] is not None else None
    config = _validate_config(errors, config_path, texts[2]) if texts[2] is not None else None
    errors.raise_if_any()
    return {"decisions": decisions, "candles": candles, "config": config}
