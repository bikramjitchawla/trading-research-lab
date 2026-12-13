"""R19a. All MCP exchanges are synthetic."""
import json
import unittest
from unittest.mock import patch

from ai_trading_report_card.sources import nse
from ai_trading_report_card.webapp import App
from test_webapp import HOST, multipart


def reply(data):
    text = json.dumps(data)
    return {"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": text}]}}


def history():
    def bar(day, close):
        return dict(symbol="MOCK", series="EQ", date=day, open=100, high=106, low=98, close=close, volume=None)
    return dict(symbol="MOCK", trading_days=2, from_date="2026-01-02", to_date="2026-01-05",
                data=[bar("2026-01-05", 104), bar("2026-01-02", 99)])


class ExploreTests(unittest.TestCase):
    def setUp(self):
        self.app = App(form_token="tok")
        self.send = self.enterContext(patch.object(nse, "_post"))
        self.send.side_effect = [{"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-03-26"}},
                                 None, reply(history())]

    def post(self, action="history", token="tok", origin="http://127.0.0.1:8765", **fields):
        headers, data = multipart(dict(form_token=token, action=action, **fields), {})
        status, _, body = self.app.handle("POST", "/explore", {**HOST, **headers, "Origin": origin}, data)
        return status, body.decode()

    def test_local_forms_preserve_post_origin(self):
        for route in ("/", "/explore"):
            self.assertEqual(self.app.handle("GET", route, HOST)[1]["Referrer-Policy"], "same-origin")
        self.assertEqual(self.post("demo", origin="null")[0], 403)

    def test_offline_and_guards(self):
        self.assertEqual(self.app.handle("GET", "/explore", HOST)[0], 200)
        self.assertIn("<svg", self.post("demo")[1])
        self.assertEqual(self.post("search", token="wrong", query="MOCK")[0], 403)
        self.assertEqual(self.post("search", origin="https://example.org", query="MOCK")[0], 403)
        self.assertEqual(self.post(symbol="MOCK", months="4")[0], 400)
        self.assertEqual(self.post("search", query="<script>")[0], 400)
        self.send.assert_not_called()

    def test_history(self):
        status, page = self.post(symbol="MOCK", months="2")
        self.assertEqual(status, 200)
        self.assertIn("104", page)
        self.assertIn("Unknown", page)
        self.assertIn("<svg", page)
        self.assertNotIn("2026-01-03", page)
        self.assertEqual(self.send.call_args.args[0]["params"],
                         {"name": "get_stock_history", "arguments": {"symbol": "MOCK", "months": 2, "endDate": "today"}})
        self.assertFalse(self.app.runs)

    def test_search_and_empty(self):
        for matches in ([], [{"symbol": "MOCK", "last_date": "2026-01-05"}]):
            self.send.side_effect = [dict(jsonrpc="2.0", id=1, result=dict(protocolVersion="2025-03-26")),
                                     None, reply(dict(results=matches, count=len(matches)))]
            status, page = self.post("search", query="moc")
            self.assertEqual(status, 200)
            self.assertIn("MOCK" if matches else "No matches", page)
            self.assertEqual(self.send.call_args.args[0]["params"],
                             {"name": "search_symbols", "arguments": {"query": "MOC"}})

    def test_reject_bad_data(self):
        for change in [dict(date="2026-01-02"), dict(open=120), dict(low=0), dict(close=float("nan")),
                       dict(volume=-1), dict(symbol="OTHER"), dict(series="OTHER")]:
            payload = history()
            payload["data"][0].update(change)
            with self.subTest(change=change), self.assertRaises(nse.DataError):
                nse.validate_history("MOCK", payload)
        rows = nse.validate_history("MOCK", history())
        self.assertEqual([row["close"] for row in rows], [99, 104])

    def test_invalid_provider_envelope_and_unsafe_search(self):
        for response in ({"error": {}}, reply({"count": 1, "results": [
                {"symbol": "<script>", "last_date": "2026-01-05"}]})):
            self.send.side_effect = [dict(id=1, result=dict(protocolVersion="2025-03-26")), None, response]
            status, page = self.post("search", query="MOCK")
            self.assertEqual(status, 502)
            self.assertNotIn("<script>", page)

    def test_missing_volume_and_bad_coverage(self):
        data = history()
        del data["data"][0]["volume"]
        self.assertNotIn("volume", nse.validate_history("MOCK", data)[1])
        for change in (dict(trading_days=1), dict(to_date="2026-01-06"), dict(symbol="OTHER")):
            with self.assertRaises(nse.DataError):
                nse.validate_history("MOCK", {**data, **change})

    def test_outage(self):
        self.send.side_effect = TimeoutError()
        status, page = self.post(symbol="MOCK", months="1")
        self.assertEqual(status, 502)
        self.assertNotIn("<svg", page)
