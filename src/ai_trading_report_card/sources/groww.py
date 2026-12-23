"""Read-only Groww Trade API candle fetch (R13), standard library only.

The client can only GET the historical-candles endpoint; every other method or
path is refused before any request is made. The access token comes from the
GROWW_ACCESS_TOKEN environment variable and never appears in output or errors.

Request/response contract from https://groww.in/trade-api/docs/curl/backtesting
(read 2026-12-02). Assumptions the docs do not state are listed in ASSUMPTIONS.
"""

from datetime import date, datetime, time as clock, timedelta, timezone
import json
import math
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

BASE_URL = "https://api.groww.in"
CANDLES_PATH = "/v1/historical/candles"
ALLOWED = frozenset({("GET", CANDLES_PATH)})  # the complete list of calls this module may make
TOKEN_ENV = "GROWW_ACCESS_TOKEN"
API_VERSION = "1.0"
IST = ZoneInfo("Asia/Kolkata")
SESSION_OPEN, SESSION_CLOSE = clock(9, 15), clock(15, 30)

INTERVALS = {1: "1minute", 2: "2minute", 3: "3minute", 5: "5minute", 10: "10minute", 15: "15minute",
             30: "30minute", 60: "1hour", 240: "4hour"}
MAX_SPAN_DAYS = {1: 30, 2: 30, 3: 30, 5: 30, 10: 90, 15: 90, 30: 90, 60: 180, 240: 180}
EXCHANGES = ("NSE", "BSE")
MIN_REQUEST_SPACING = 0.25  # seconds; the docs state no limit for historical data
MAX_RETRIES = 3
TIMEOUT = 30
MAX_RESPONSE = 32 * 1024 * 1024
TRANSIENT_STATUS = {429, 500, 502, 503, 504}
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9&_.-]*$")

ASSUMPTIONS = (
    "Groww candle timestamps without an offset are Asia/Kolkata local time (the docs state no timezone).",
    "Groww candle timestamps label the candle START (not stated in the docs); data that looks end-labelled "
    "(a 15:30 candle with no 09:15 candle on the same day) is refused.",
    "Prices are rupees as returned by Groww; no adjustment for splits, bonuses or dividends is applied.",
    "Open interest is dropped; a null volume is kept as unknown (blank), never zero.",
    "Missing bars are left missing; the evaluator reports affected trades as unreplayable.",
)


class GrowwError(RuntimeError):
    """A Groww request or response problem. Messages never contain the access token."""


class _NoRedirect(HTTPRedirectHandler):
    """urllib would resend the Authorization header to the new address, so a redirect is an error."""

    def redirect_request(self, *args, **kwargs):
        return None


def default_transport(method, url, headers, timeout):
    """Perform one HTTP request; return (status, body bytes)."""
    request = Request(url, headers=headers, method=method)
    try:
        with build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise GrowwError("Groww's response was larger than expected; nothing was written")
            return response.status, body
    except HTTPError as exc:
        return exc.code, exc.read() or b""
    except URLError as exc:
        raise GrowwError(f"network error contacting Groww: {exc.reason}") from None


class GrowwClient:
    def __init__(self, token, *, exchange="NSE", interval=5, transport=None, sleep=None):
        if not isinstance(token, str) or not token.strip():
            raise ValueError(f"a Groww access token is required (set {TOKEN_ENV})")
        if exchange not in EXCHANGES:
            raise ValueError(f"exchange must be one of {', '.join(EXCHANGES)}, got {exchange!r}")
        if interval not in INTERVALS:
            raise ValueError(f"interval must be one of {sorted(INTERVALS)} minutes, got {interval!r}")
        self._token = token.strip()
        self.exchange = exchange
        self.interval = interval
        self._transport = transport
        self._sleep = sleep
        self._last_request = None

    # -- safety boundary -------------------------------------------------------------

    def _redact(self, text):
        return str(text).replace(self._token, "[redacted]")

    def _request(self, method, path, params):
        if (method, path) not in ALLOWED:
            raise GrowwError(f"refused {method} {path}: this client may only GET {CANDLES_PATH} (read-only)")
        url = f"{BASE_URL}{path}?{urlencode(params, quote_via=quote)}"
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json",
                   "X-API-VERSION": API_VERSION}
        transport = self._transport or default_transport
        sleep = self._sleep or time.sleep
        for attempt in range(MAX_RETRIES + 1):
            if self._last_request is not None:
                sleep(MIN_REQUEST_SPACING)  # space every request after the first
            if attempt:
                sleep(2 ** (attempt - 1))  # backoff before a retry: 1, 2, 4 s
            self._last_request = True
            status, body = transport(method, url, headers, TIMEOUT)
            payload = _json_or_none(body)
            code = ((payload or {}).get("error") or {}).get("code") if isinstance(payload, dict) else None
            if (status in TRANSIENT_STATUS or code == "GA003") and attempt < MAX_RETRIES:
                continue
            return status, payload
        return status, payload  # pragma: no cover - loop always returns

    # -- public API ------------------------------------------------------------------

    def fetch_candles(self, symbol, start, end, *, allow_empty=False):
        """Return validated R02-shaped candle dicts for one trading symbol, sorted by time."""
        if not isinstance(symbol, str) or not SYMBOL_RE.match(symbol):
            raise ValueError(f"symbol must be an exchange trading symbol such as RELIANCE, got {symbol!r}")
        first, last = _parse_day(start, "--from"), _parse_day(end, "--to")
        if last < first:
            raise ValueError(f"--to {end} is before --from {start}")
        rows = []
        seen = {}
        for window_start, window_end in chunk_days(first, last, MAX_SPAN_DAYS[self.interval]):
            where = f"{symbol} {window_start}..{window_end}"
            params = {
                "exchange": self.exchange, "segment": "CASH", "groww_symbol": f"{self.exchange}-{symbol}",
                "start_time": f"{window_start} 00:00:00", "end_time": f"{window_end} 23:59:59",
                "candle_interval": INTERVALS[self.interval],
            }
            status, payload = self._request("GET", CANDLES_PATH, params)
            candles = self._candles_from(status, payload, where)
            for index, raw in enumerate(candles):
                row = self._map_row(raw, symbol, f"{where} candle {index}")
                if row["time"] in seen:
                    raise GrowwError(f"{where}: duplicate candle at {row['time']} (also in {seen[row['time']]})")
                seen[row["time"]] = where
                rows.append(row)
        rows.sort(key=lambda r: r["time"])
        if not rows and not allow_empty:
            raise GrowwError(f"{symbol} {first}..{last}: no candles returned (holiday range, wrong symbol, "
                             "or data not available)")
        _refuse_end_labelled(rows, symbol, self.interval)
        return rows

    # -- response handling -----------------------------------------------------------

    def _candles_from(self, status, payload, where):
        if status == 401 or status == 403:
            raise GrowwError(f"{where}: Groww rejected the access token (HTTP {status}). Tokens expire daily at "
                             f"6:00 AM IST; generate a new one and set {TOKEN_ENV}.")
        if not isinstance(payload, dict):
            raise GrowwError(f"{where}: unexpected non-JSON response (HTTP {status})")
        if payload.get("status") != "SUCCESS":
            error = payload.get("error") or {}
            code = error.get("code", "unknown") if isinstance(error, dict) else "unknown"
            message = error.get("message", "") if isinstance(error, dict) else ""
            raise GrowwError(self._redact(f"{where}: Groww error {code} (HTTP {status}): {message}".rstrip(": ")))
        if status != 200:
            raise GrowwError(f"{where}: unexpected HTTP {status}")
        candles = (payload.get("payload") or {}).get("candles") if isinstance(payload.get("payload"), dict) else None
        if not isinstance(candles, list):
            raise GrowwError(f"{where}: response has no payload.candles list")
        return candles

    def _map_row(self, raw, symbol, where):
        if not isinstance(raw, list) or len(raw) < 6:
            raise GrowwError(f"{where}: expected [time, open, high, low, close, volume, ...], got {raw!r}")
        stamp = _parse_stamp(raw[0], where)
        prices = {}
        for name, value in zip(("open", "high", "low", "close"), raw[1:5]):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise GrowwError(f"{where}: {name} must be a finite positive number, got {value!r}")
            prices[name] = value
        o, h, l, c = prices["open"], prices["high"], prices["low"], prices["close"]
        if h < max(o, l, c) or l > min(o, h, c):
            raise GrowwError(f"{where}: OHLC bounds violated (open={o}, high={h}, low={l}, close={c})")
        volume = raw[5]
        if volume is not None and (isinstance(volume, bool) or not isinstance(volume, (int, float))
                                   or not math.isfinite(volume) or volume < 0):
            raise GrowwError(f"{where}: volume must be a nonnegative number or null, got {volume!r}")
        return {"symbol": symbol, "time": stamp.isoformat(), **prices, "volume": volume}


def candles_csv(rows):
    """Serialize R02-shaped candle dicts to candles.csv text, sorted by (symbol, time)."""
    import csv
    import io
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["symbol", "time", "open", "high", "low", "close", "volume"])
    for r in sorted(rows, key=lambda r: (r["symbol"], r["time"])):
        writer.writerow([r["symbol"], r["time"], r["open"], r["high"], r["low"], r["close"],
                         "" if r["volume"] is None else r["volume"]])
    return buffer.getvalue()


def chunk_days(first, last, span):
    """Split [first, last] into consecutive, non-overlapping windows of at most `span` days."""
    windows = []
    cursor = first
    while cursor <= last:
        window_end = min(cursor + timedelta(days=span - 1), last)
        windows.append((cursor, window_end))
        cursor = window_end + timedelta(days=1)
    return windows


def _parse_day(text, flag):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise ValueError(f"{flag} must be a date YYYY-MM-DD, got {text!r}") from None


def _parse_stamp(value, where):
    if isinstance(value, bool):
        raise GrowwError(f"{where}: invalid timestamp {value!r}")
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise GrowwError(f"{where}: invalid timestamp {value!r}")
        return datetime.fromtimestamp(value, timezone.utc).astimezone(IST)
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}", value):
        try:
            return datetime.fromisoformat(value.replace(" ", "T")).replace(tzinfo=IST)
        except ValueError:
            pass
    raise GrowwError(f"{where}: unrecognised timestamp {value!r} (expected yyyy-MM-dd HH:mm:ss or epoch seconds)")


def _refuse_end_labelled(rows, symbol, interval):
    if interval >= 60:
        return  # hourly bars need not align with 09:15/15:30; the guard applies to intraday minute bars
    by_day = {}
    for r in rows:
        moment = datetime.fromisoformat(r["time"])
        by_day.setdefault(moment.date(), set()).add(moment.time())
    for day, times in sorted(by_day.items()):
        if SESSION_CLOSE in times and SESSION_OPEN not in times:
            raise GrowwError(f"{symbol} {day}: a candle is stamped at the 15:30 close but none at the 09:15 open, so "
                             "timestamps look like candle END times. Refusing to guess; nothing was written.")


def _json_or_none(body):
    try:
        return json.loads(body.decode("utf-8")) if body else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
