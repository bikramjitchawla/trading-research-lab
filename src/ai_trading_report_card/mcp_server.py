"""Read-only MCP calculators for AI apps (R31). Pure request handling: no sockets, storage, logging or outside calls.

Every figure comes from plan_trade and review_ipo. The only arithmetic here is the difference between two charges.
"""

import base64
from decimal import Decimal
import json

from . import __version__
from .contracts import InputError, _reject_constant, _unique_object
from .ipo import review_ipo
from .numeric import to_json
from .plan import PAISA, plan_trade
from .trades import BROKERS, RATES_CHECKED, rupees

BODY_LIMIT = 16384
ORIGINS = ("https://trading-research-lab-jade.vercel.app", "https://claude.ai", "https://chatgpt.com")
MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")  # newest first
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CLIENT = "io.modelcontextprotocol/clientCapabilities"
META_SERVER = "io.modelcontextprotocol/serverInfo"
SERVER = {"name": "trading-research-lab", "version": __version__}
CAPABILITIES = {"tools": {}}
CACHE = {"ttlMs": 3600000, "cacheScope": "public"}
INSTRUCTIONS = ("Calculators for Indian stock trading charges and IPO listing results. They are estimates from the numbers "
                "you send, not advice, and they use no market prices.")

PARSE_ERROR, INVALID_REQUEST, UNKNOWN_METHOD, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603
HEADER_MISMATCH, UNSUPPORTED_VERSION = -32020, -32022


class _Problem(Exception):
    """A request that gets a JSON-RPC error instead of a result."""

    def __init__(self, status, code, message, **extra):
        self.status, self.error = status, {"code": code, "message": message, **extra}


# -- summaries -------------------------------------------------------------------------


def _money(value):
    """Rupees to two decimals. A nonzero amount is never shown as zero."""
    amount = abs(Decimal(str(value)))
    shown = amount.quantize(PAISA)
    if amount and not shown:
        return "less than ₹0.01"
    whole, paise = str(shown).split(".")
    return f"{'−' if value < 0 else ''}{rupees(Decimal(whole))}.{paise}"


def _net(value):
    shown = _money(value)
    if shown.startswith("less"):
        return f"a {'loss' if value < 0 else 'profit'} of {shown}"
    return shown


def _after_charges(result):
    return f"{_net(result['net'])} after {_money(result['charges'])} in charges"


def _target_text(target, subject):
    if target["net"] < 0:
        return f"{subject} does not cover the charges: it gives {_after_charges(target)}."
    if target["net"] == 0:
        return f"{subject} only just covers the charges of {_money(target['charges'])}."
    return f"{subject} gives {_after_charges(target)}."


# -- tools -----------------------------------------------------------------------------


def _plan(form):
    """plan_trade without its whole-rupee sentences and the rate table."""
    return {k: v for k, v in plan_trade(form).items() if k not in ("text", "rates")}


def _trade_charges(form):
    plan = _plan(form)
    text = [f"Breakeven is {_money(plan['breakeven']['price'])} at {plan['broker']}."]
    if plan["stop"]:
        text.append(f"Your stop gives {_after_charges(plan['stop'])}.")
    if plan["target"]:
        text.append(_target_text(plan["target"], "Your target"))
    return {**plan, "rates_checked": RATES_CHECKED}, " ".join(text)


def _compare_brokers(form):
    plans = {broker: _plan({**form, "broker": broker}) for broker in BROKERS}
    disclosures = list(dict.fromkeys(line for plan in plans.values() for line in plan.pop("disclosures")))
    charges = {broker: Decimal(str(plan["target"]["charges"])) for broker, plan in plans.items()}
    lower = min(charges, key=charges.get)
    difference = max(charges.values()) - charges[lower]
    if difference:
        text = [f"{BROKERS[lower]} costs {_money(difference)} less in charges at this target."]
    else:
        text = [f"Both brokers charge the same for this trade: {_money(charges[lower])}."]
    text += [_target_text(plan["target"], f"At {plan['broker']}, your target") for plan in plans.values()]
    text.append("Account fees, offers and service are not included.")
    return {"plans": plans, "charges_difference": to_json(difference), "lower_charges": BROKERS[lower] if difference else None,
            "rates_checked": RATES_CHECKED, "disclosures": disclosures}, " ".join(text)


def _ipo_listing_result(form):
    review = review_ipo(form)
    application, rows = review["application"], []
    for row in review["listing"]:
        move = row["move"]
        place = f"{abs(move)}% {'above' if move > 0 else 'below'} the issue price" if move else "the issue price"
        rows.append(f"{_net(row['net'])} at {place}")
    text = (f"The smallest application is {application['quantity']} shares for {_money(application['amount'])}. "
            f"The result of selling them all, after charges: {'; '.join(rows)}. These listing prices are examples, not predictions.")
    return {"application": application, "listing": review["listing"], "rates_checked": RATES_CHECKED,
            "disclosures": review["disclosures"]}, text


def _choice(description, *values):
    return {"type": "string", "description": description, "enum": list(values)}


def _above_zero(description, kind="number"):
    return {"type": kind, "description": description, "exclusiveMinimum": 0, "maximum": 1000000000}


def _tool(name, description, properties, optional=()):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties,
                            "required": [field for field in properties if field not in optional],
                            "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}}


_BROKER = {"broker": _choice("Broker whose charges apply", *BROKERS)}
_TRADE = {
    "side": _choice("BUY, or SHORT to sell first", "BUY", "SHORT"),
    "kind": _choice("intraday closes the same day, delivery is held overnight", "intraday", "delivery"),
    "entry": _above_zero("Entry price in rupees, with at most two decimals"),
    "quantity": _above_zero("Whole number of shares", "integer"),
    "stop": _above_zero("Stop price in rupees, on the losing side of the entry"),
    "target": _above_zero("Target price in rupees, on the winning side of the entry"),
}
TOOLS = [
    _tool("trade_charges", "Work out the breakeven price of one planned Indian stock trade, and the result after estimated "
          "charges at an optional stop and target. Arithmetic only, not advice.", {**_BROKER, **_TRADE}, ("stop", "target")),
    _tool("compare_brokers", "Compare the estimated charges of the same planned Indian stock trade at Groww and Zerodha. "
          "It states the difference and recommends no broker.", _TRADE, ("stop",)),
    _tool("ipo_listing_result", "Work out the smallest application for an Indian IPO, and the result after selling charges at "
          "example listing prices. No prediction, rating or advice.",
          {"price": _above_zero("Upper end of the price band in rupees"),
           "lot": _above_zero("Shares in one lot", "integer"),
           "board": _choice("Type of IPO", "mainboard", "sme"), **_BROKER}),
]
_SCHEMAS = {tool["name"]: tool["inputSchema"] for tool in TOOLS}
_RUN = {"trade_charges": _trade_charges, "compare_brokers": _compare_brokers, "ipo_listing_result": _ipo_listing_result}


def _check(schema, arguments):
    """Hold arguments to the published schema. Messages name our fields and never repeat the caller's text."""
    properties, problems = schema["properties"], []
    if set(arguments) - set(properties):
        problems.append(f"Use only these fields: {', '.join(properties)}.")
    missing = [field for field in schema["required"] if field not in arguments]
    if missing:
        problems.append(f"Missing: {', '.join(missing)}.")
    for field, rule in properties.items():
        if field not in arguments:
            continue
        value = arguments[field]
        if "enum" in rule:
            if value not in rule["enum"]:
                problems.append(f"{field} must be one of: {', '.join(rule['enum'])}.")
        elif (isinstance(value, bool) or not isinstance(value, (int, Decimal))
              or not rule["exclusiveMinimum"] < value <= rule["maximum"]):
            problems.append(f"{field} must be a number above zero and at most {rule['maximum']:,}.")
    if problems:
        raise InputError(" ".join(problems))


def _call(params):
    name, arguments = params["name"], params.get("arguments", {})
    if name not in _RUN:
        raise _Problem(200, INVALID_PARAMS, "Unknown tool.")
    try:
        _check(_SCHEMAS[name], arguments)
        data, summary = _RUN[name]({field: str(value) for field, value in arguments.items()})
    except InputError as error:
        return {"content": [{"type": "text", "text": str(error)}], "isError": True}
    return {"content": [{"type": "text", "text": summary}, {"type": "text", "text": json.dumps(data)}],
            "structuredContent": data}


# -- protocol --------------------------------------------------------------------------


def _parse(body):
    try:
        message = json.loads(body.decode("utf-8"), parse_float=Decimal, parse_constant=_reject_constant,
                             object_pairs_hook=_unique_object)
    except (ValueError, ArithmeticError, RecursionError):
        raise _Problem(400, PARSE_ERROR, "The body is not valid JSON.") from None
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        raise _Problem(400, INVALID_REQUEST, "Send one JSON-RPC 2.0 request object.")
    if "id" in message and (isinstance(message["id"], bool) or not isinstance(message["id"], (int, str))):
        raise _Problem(400, INVALID_REQUEST, "id must be a string or a whole number.")
    return message


def _check_call(params):
    if not isinstance(params.get("name"), str):
        raise _Problem(400, INVALID_PARAMS, "name must be a string.")
    if not isinstance(params.get("arguments", {}), dict):
        raise _Problem(400, INVALID_PARAMS, "arguments must be an object.")


def _header_text(value):
    """A header value, decoded when it is sent as =?base64?...?=. None when that is broken."""
    if value and value.startswith("=?base64?") and value.endswith("?="):
        try:
            return base64.b64decode(value[9:-2], validate=True).decode("utf-8")
        except ValueError:
            return None
    return value


def _modern(method, params, meta, headers):
    version = meta.get(META_VERSION)
    if not isinstance(version, str) or not isinstance(meta.get(META_CLIENT), dict):
        raise _Problem(400, INVALID_PARAMS, f"_meta needs {META_VERSION} (a string) and {META_CLIENT} (an object).")
    sent = [(headers.get("mcp-protocol-version"), version), (headers.get("mcp-method"), method)]
    if method == "tools/call":
        _check_call(params)
        sent.append((_header_text(headers.get("mcp-name")), params["name"]))
    if any(header != value for header, value in sent):
        raise _Problem(400, HEADER_MISMATCH, "MCP-Protocol-Version, Mcp-Method and, for tools/call, Mcp-Name must equal the body.")
    if version != MODERN:
        raise _Problem(400, UNSUPPORTED_VERSION, "Unsupported protocol version.",
                       data={"supported": [MODERN], "requested": version})
    if method == "server/discover":
        result = {"supportedVersions": [MODERN], "capabilities": CAPABILITIES, "instructions": INSTRUCTIONS, **CACHE}
    elif method == "tools/list":
        result = {"tools": TOOLS, **CACHE}
    elif method == "tools/call":
        result = _call(params)
    else:
        raise _Problem(404, UNKNOWN_METHOD, "Unknown method.")
    return {"resultType": "complete", **result, "_meta": {META_SERVER: SERVER}}


def _legacy(method, params, headers):
    if method == "initialize":
        requested = params.get("protocolVersion")
        return {"protocolVersion": requested if requested in LEGACY else LEGACY[0], "capabilities": CAPABILITIES,
                "serverInfo": SERVER}
    if headers.get("mcp-protocol-version", "2025-03-26") not in LEGACY:
        raise _Problem(400, INVALID_REQUEST, "Unsupported MCP-Protocol-Version.")
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        _check_call(params)
        return _call(params)
    raise _Problem(200, UNKNOWN_METHOD, "Unknown method.")


def _answer(message, headers):
    method, params = message["method"], message.get("params", {})
    if not isinstance(params, dict):
        raise _Problem(400, INVALID_PARAMS, "params must be an object.")
    meta = params.get("_meta", {})
    if not isinstance(meta, dict):
        raise _Problem(400, INVALID_PARAMS, "_meta must be an object.")
    if META_VERSION in meta or headers.get("mcp-protocol-version") == MODERN:
        return _modern(method, params, meta, headers)
    return _legacy(method, params, headers)


# -- transport -------------------------------------------------------------------------


def _headers(headers):
    """Lower-case names from a mapping or pairs. Repeats are joined, so a second value fails its check."""
    found = {}
    for name, value in headers.items() if hasattr(headers, "items") else headers:
        name = name.lower()
        found[name] = f"{found[name]}, {value}" if name in found else value
    return found


def _reply(status, request_id, answer, **headers):
    body = json.dumps({"jsonrpc": "2.0", "id": request_id, **answer}).encode()
    return status, {"Content-Type": "application/json", **headers}, body


def refuse(method, headers):
    """An early (status, headers, body) decided without reading the body, or None to go on."""
    def no(status, message, **extra):
        return _reply(status, None, {"error": {"code": INVALID_REQUEST, "message": message}}, **extra)

    headers = _headers(headers)
    if method != "POST":
        return no(405, "Use POST.", Allow="POST")
    if "origin" in headers and headers["origin"] not in ORIGINS:
        return no(403, "This origin is not allowed.")
    length = headers.get("content-length")
    if length is None:
        return no(411, "Content-Length is required.")
    if not (length.isascii() and length.isdigit()):
        return no(400, "Content-Length must be a whole number.")
    if len(length) > len(str(BODY_LIMIT)) or int(length) > BODY_LIMIT:  # int() refuses thousands of digits
        return no(413, "The request is larger than 16 KiB.")
    return None


def handle(method, headers, body):
    """Answer one HTTP request as (status, headers, body)."""
    headers = _headers(headers)
    refused = refuse(method, headers)
    if refused:
        return refused
    request_id = None
    try:
        if len(body) != int(headers["content-length"]):
            raise _Problem(400, INVALID_REQUEST, "The body does not match Content-Length.")
        message = _parse(body)
        if "id" not in message:
            return 202, {}, b""  # a notification is accepted and never run
        request_id = message["id"]
        return _reply(200, request_id, {"result": _answer(message, headers)})
    except _Problem as problem:
        return _reply(problem.status, request_id, {"error": problem.error})
    except Exception:  # never let details of an unexpected error out
        return _reply(500, request_id, {"error": {"code": INTERNAL_ERROR, "message": "Something went wrong."}})
