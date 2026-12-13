"""Read-only, stateless NSE Bhavcopy MCP adapter for local research (R19a)."""
from datetime import date
from decimal import Decimal
from http.client import HTTPSConnection, HTTPException
import json
import re

HOST = "mcp.nseindia.in"
PATH = "/bhavcopy/cm/mcp"
VERSION = "2025-03-26"
LIMIT = 1_048_576
TICKER = re.compile(r"[A-Z0-9][A-Z0-9&.\-_'()]{0,39}")


class DataError(ValueError):
    """The service or its response could not be used."""


def _post(message):
    conn = HTTPSConnection(HOST, timeout=10)
    try:
        conn.request("POST", PATH, json.dumps(message).encode(), {
            "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": VERSION, "User-Agent": "TradingResearchLab/0.1",
        })
        response = conn.getresponse()
        if "id" not in message and response.status in (200, 202, 204):
            return None
        if response.status != 200:
            raise DataError(f"NSE returned HTTP {response.status}. Try again later.")
        body = response.read(LIMIT + 1)
        if len(body) > LIMIT:
            raise DataError("NSE response exceeded the size limit.")
        return json.loads(body)
    finally:
        conn.close()


def _call(name, arguments):
    if name not in ("search_symbols", "get_stock_history"):
        raise ValueError("Unsupported NSE tool")
    try:
        hello = _post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": VERSION, "capabilities": {},
            "clientInfo": {"name": "trading-research-lab", "version": "0.1"}}})
        if hello["id"] != 1 or hello["result"]["protocolVersion"] != VERSION:
            raise DataError("NSE protocol version mismatch.")
        _post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        response = _post({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": name, "arguments": arguments}})
        if response["id"] != 2 or response["jsonrpc"] != "2.0" or "error" in response:
            raise DataError("NSE could not process this request.")
        result = response["result"]
        if result.get("isError"):
            raise DataError("NSE could not find this data. Check the ticker and try again.")
        part, = result["content"]
        if part["type"] != "text":
            raise DataError("Unexpected NSE response type.")
        data = json.loads(part["text"], parse_float=Decimal)
        if not isinstance(data, dict):
            raise DataError("Unexpected NSE result.")
        return data
    except DataError:
        raise
    except (HTTPException, OSError) as exc:
        raise DataError("Cannot reach NSE. Check your connection and try again.") from exc
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise DataError("Unexpected NSE response. Try again later.") from exc


def _day(value):
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except (TypeError, ValueError):
        pass
    raise DataError("Invalid NSE session date.")


def _records(data, key, count):
    rows = data.get(key)
    if (not isinstance(rows, list) or type(data.get(count)) is not int or data[count] != len(rows)
            or not all(isinstance(row, dict) for row in rows)):
        raise DataError("Incomplete NSE results.")
    return rows


def search(query):
    if not TICKER.fullmatch(query):
        raise ValueError("Enter a ticker or ticker fragment, for example INFY.")
    rows = _records(_call("search_symbols", {"query": query}), "results", "count")
    matches = []
    for row in rows:
        symbol = row.get("symbol")
        if not isinstance(symbol, str) or not TICKER.fullmatch(symbol):
            raise DataError("Invalid symbol in NSE search results.")
        matches.append((symbol, _day(row.get("last_date"))))
    return matches


def validate_history(symbol, data):
    rows = _records(data, "data", "trading_days")
    if data.get("symbol") != symbol or len(rows) > 100:
        raise DataError("Unexpected symbol or history length.")
    if not rows:
        raise DataError("No daily prices available for this period.")
    days = set()
    series = rows[0].get("series")
    for row in rows:
        day = _day(row.get("date"))
        if (day in days or row.get("symbol") != symbol or not isinstance(series, str)
                or not series or row.get("series") != series):
            raise DataError("Duplicate dates or inconsistent instruments in NSE history.")
        days.add(day)
        prices = [row.get(key) for key in ("open", "high", "low", "close")]
        if any(type(v) not in (int, Decimal) or not Decimal(v).is_finite() or not Decimal("0.000001") <= v < 10**18
               for v in prices):
            raise DataError("Invalid daily price.")
        opening, high, low, close = prices
        if not low <= min(opening, close) <= max(opening, close) <= high:
            raise DataError("Daily prices fall outside the reported range.")
        volume = row.get("volume")
        if volume is not None and (type(volume) is not int or volume < 0):
            raise DataError("Invalid daily volume.")
    ordered = sorted(rows, key=lambda row: row["date"])
    if data.get("from_date") != ordered[0]["date"] or data.get("to_date") != ordered[-1]["date"]:
        raise DataError("NSE coverage dates do not match the supplied prices.")
    return ordered


def history(symbol, months):
    if not TICKER.fullmatch(symbol) or months not in ("1", "2", "3"):
        raise ValueError("Choose a ticker and a period of one to three months.")
    return validate_history(symbol, _call("get_stock_history",
                                         {"symbol": symbol, "months": int(months), "endDate": "today"}))
