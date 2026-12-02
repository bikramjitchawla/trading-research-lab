"""R13: optional read-only Groww candle fetch. Fake transport only; real network is blocked by the harness."""

import contextlib
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from ai_trading_report_card.__main__ import main
from ai_trading_report_card.contracts import load_bundle
from ai_trading_report_card.sources import groww
from support import EXAMPLES

TOKEN = 'fake-token-ab12cd34ef'


def day_rows(day, *, start_hour=9, start_minute=15, count=75, base=100.0, volume=1000, time_format='T'):
    """Fabricated 5-minute session: 09:15 .. 15:25 start times (75 bars)."""
    rows = []
    minutes = start_hour * 60 + start_minute
    for i in range(count):
        m = minutes + 5 * i
        stamp = f'{day}{time_format}{m // 60:02}:{m % 60:02}:00'
        o = base + i * 0.1
        rows.append([stamp, round(o, 2), round(o + 0.5, 2), round(o - 0.5, 2), round(o + 0.1, 2), volume, None])
    return rows


def ok(candles):
    return 200, json.dumps({'status': 'SUCCESS', 'payload': {'candles': candles}}).encode()


class FakeTransport:
    """Records requests; answers from a function of the parsed query."""

    def __init__(self, respond):
        self.respond = respond
        self.calls = []

    def __call__(self, method, url, headers, timeout):
        parts = urlsplit(url)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.calls.append({'method': method, 'url': url, 'path': parts.path, 'query': query, 'headers': headers})
        return self.respond(query)


def by_day(table):
    """Respond with rows for every day in the requested window, from a {day: rows} table."""
    def respond(query):
        start, end = query['start_time'][:10], query['end_time'][:10]
        return ok([r for d, rows in sorted(table.items()) if start <= d <= end for r in rows])
    return respond


class GrowwClientTests(unittest.TestCase):
    def client(self, respond, **kw):
        self.transport = FakeTransport(respond)
        self.sleeps = []
        return groww.GrowwClient(TOKEN, transport=self.transport, sleep=self.sleeps.append, **kw)

    def test_request_contract_headers_and_query(self):
        client = self.client(by_day({'2026-11-27': day_rows('2026-11-27')}))
        rows = client.fetch_candles('RELIANCE', '2026-11-27', '2026-11-27')
        self.assertEqual(len(rows), 75)
        call = self.transport.calls[0]
        self.assertEqual(call['method'], 'GET')
        self.assertTrue(call['url'].startswith('https://api.groww.in/v1/historical/candles?'))
        self.assertEqual(call['headers']['Authorization'], f'Bearer {TOKEN}')
        self.assertEqual(call['headers']['X-API-VERSION'], '1.0')
        self.assertEqual(call['headers']['Accept'], 'application/json')
        self.assertEqual(call['query'], {
            'exchange': 'NSE', 'segment': 'CASH', 'groww_symbol': 'NSE-RELIANCE',
            'start_time': '2026-11-27 00:00:00', 'end_time': '2026-11-27 23:59:59', 'candle_interval': '5minute'})

    def test_mapping_timestamps_offset_symbol_and_open_interest(self):
        rows = day_rows('2026-11-27', count=3)
        rows[1][0] = '2026-11-27 09:20:00'      # space form
        rows[2][0] = 1795751700                 # epoch seconds = 2026-11-27T09:25:00+05:30
        rows[2][5] = None                       # unknown volume stays unknown
        client = self.client(lambda q: ok(rows))
        out = client.fetch_candles('TCS', '2026-11-27', '2026-11-27')
        self.assertEqual([r['time'] for r in out],
                         ['2026-11-27T09:15:00+05:30', '2026-11-27T09:20:00+05:30', '2026-11-27T09:25:00+05:30'])
        self.assertEqual({r['symbol'] for r in out}, {'TCS'})
        self.assertIsNone(out[2]['volume'])
        self.assertEqual(set(out[0]), {'symbol', 'time', 'open', 'high', 'low', 'close', 'volume'})

    def test_range_split_into_non_overlapping_chunks_within_max_span(self):
        client = self.client(lambda q: ok([]))
        client.fetch_candles('INFY', '2026-09-01', '2026-11-15', allow_empty=True)
        windows = [(c['query']['start_time'][:10], c['query']['end_time'][:10]) for c in self.transport.calls]
        self.assertEqual(windows, [('2026-09-01', '2026-09-30'), ('2026-10-01', '2026-10-30'), ('2026-10-31', '2026-11-15')])
        self.assertEqual(self.sleeps.count(groww.MIN_REQUEST_SPACING), 2)
        client = self.client(lambda q: ok([]), interval=15)
        client.fetch_candles('INFY', '2026-09-01', '2026-11-15', allow_empty=True)
        self.assertEqual(len(self.transport.calls), 1)
        self.assertEqual(self.transport.calls[0]['query']['candle_interval'], '15minute')

    def test_only_get_on_the_candles_endpoint_is_possible(self):
        client = self.client(lambda q: ok([]))
        for method, path in (('POST', '/v1/order/create'), ('GET', '/v1/order/list'),
                             ('POST', '/v1/historical/candles'), ('GET', '/v1/token/api/access')):
            with self.subTest(method=method, path=path):
                with self.assertRaises(groww.GrowwError):
                    client._request(method, path, {})
        self.assertEqual(self.transport.calls, [])

    def test_failure_response_is_an_error_with_code_and_no_token(self):
        body = json.dumps({'status': 'FAILURE', 'error': {'code': 'GA001', 'message': f'Invalid trading symbol {TOKEN}', 'metadata': None}})
        client = self.client(lambda q: (400, body.encode()))
        with self.assertRaises(groww.GrowwError) as ctx:
            client.fetch_candles('NOPE', '2026-11-27', '2026-11-27')
        self.assertIn('GA001', str(ctx.exception))
        self.assertIn('NOPE', str(ctx.exception))
        self.assertNotIn(TOKEN, str(ctx.exception))

    def test_unauthorised_explains_daily_token(self):
        client = self.client(lambda q: (401, b'{"status":"FAILURE","error":{"code":"GA005","message":"unauthorised"}}'))
        with self.assertRaisesRegex(groww.GrowwError, '(?i)token.*(expired|6:00)'):
            client.fetch_candles('TCS', '2026-11-27', '2026-11-27')

    def test_transient_errors_retry_then_fail(self):
        answers = iter([(429, b''), (503, b''), ok(day_rows('2026-11-27', count=2))])
        client = self.client(lambda q: next(answers))
        self.assertEqual(len(client.fetch_candles('TCS', '2026-11-27', '2026-11-27')), 2)
        self.assertEqual(len(self.transport.calls), 3)
        client = self.client(lambda q: (503, b''))
        with self.assertRaises(groww.GrowwError):
            client.fetch_candles('TCS', '2026-11-27', '2026-11-27')
        self.assertEqual(len(self.transport.calls), 1 + groww.MAX_RETRIES)

    def test_malformed_rows_fail_closed(self):
        bad = {
            'short row': ['2026-11-27T09:15:00', 100, 101, 99, 100],
            'string price': ['2026-11-27T09:15:00', '100', 101, 99, 100, 5, None],
            'zero price': ['2026-11-27T09:15:00', 0, 101, 99, 100, 5, None],
            'ohlc violation': ['2026-11-27T09:15:00', 100, 99, 98, 100, 5, None],
            'bad time': ['27/11/2026 09:15', 100, 101, 99, 100, 5, None],
            'bool volume': ['2026-11-27T09:15:00', 100, 101, 99, 100, True, None],
        }
        for label, row in bad.items():
            with self.subTest(label):
                client = self.client(lambda q, row=row: ok([row]))
                with self.assertRaises(groww.GrowwError):
                    client.fetch_candles('TCS', '2026-11-27', '2026-11-27')
        for label, body in {'not json': b'<html>', 'no payload': b'{"status":"SUCCESS"}'}.items():
            with self.subTest(label):
                client = self.client(lambda q, body=body: (200, body))
                with self.assertRaises(groww.GrowwError):
                    client.fetch_candles('TCS', '2026-11-27', '2026-11-27')

    def test_duplicates_rejected(self):
        rows = day_rows('2026-11-27', count=2)
        client = self.client(lambda q: ok(rows + rows[:1]))
        with self.assertRaisesRegex(groww.GrowwError, '(?i)duplicate'):
            client.fetch_candles('TCS', '2026-11-27', '2026-11-27')

    def test_end_labelled_data_refused(self):
        rows = day_rows('2026-11-27', start_minute=20)  # 09:20 .. 15:30
        self.assertTrue(rows[-1][0].endswith('15:30:00'))
        client = self.client(lambda q: ok(rows))
        with self.assertRaisesRegex(groww.GrowwError, '(?i)end'):
            client.fetch_candles('TCS', '2026-11-27', '2026-11-27')

    def test_empty_result_is_an_error_by_default(self):
        client = self.client(lambda q: ok([]))
        with self.assertRaisesRegex(groww.GrowwError, '(?i)no candles'):
            client.fetch_candles('TCS', '2026-11-29', '2026-11-29')

    def test_argument_validation(self):
        with self.assertRaises(ValueError):
            groww.GrowwClient(TOKEN, interval=7)
        with self.assertRaises(ValueError):
            groww.GrowwClient(TOKEN, exchange='MCX')
        with self.assertRaises(ValueError):
            groww.GrowwClient('')
        client = self.client(lambda q: ok([]))
        for args in (('TCS', '2026-11-28', '2026-11-27'), ('TCS', '2026-11-xx', '2026-11-28'), ('bad sym', '2026-11-27', '2026-11-27')):
            with self.subTest(args=args), self.assertRaises(ValueError):
                client.fetch_candles(*args)


class FetchCommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / 'data'
        self.table = {'2026-11-26': day_rows('2026-11-26'), '2026-11-27': day_rows('2026-11-27', base=110)}

    def invoke(self, args, token=TOKEN, respond=None):
        transport = FakeTransport(respond or by_day(self.table))
        env = {k: v for k, v in os.environ.items() if k != groww.TOKEN_ENV}
        if token is not None:
            env[groww.TOKEN_ENV] = token
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(groww, 'default_transport', transport), \
             mock.patch.object(groww.time, 'sleep', lambda s: None), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(args)
            except SystemExit as exc:
                code = exc.code
        self.stdout, self.stderr, self.transport = out.getvalue(), err.getvalue(), transport
        return code

    def args(self, *extra):
        return ['fetch-groww', '--symbols', 'SYNTHA,SYNTHB', '--from', '2026-11-26', '--to', '2026-11-27',
                '--output', str(self.out), *extra]

    def test_writes_valid_candles_and_manifest_without_token(self):
        self.assertEqual(self.invoke(self.args()), 0, self.stderr)
        text = (self.out / 'candles.csv').read_text()
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(rows), 2 * 2 * 75)
        self.assertEqual(rows[0]['time'], '2026-11-26T09:15:00+05:30')
        manifest = json.loads((self.out / 'fetch-manifest.json').read_text())
        self.assertEqual(manifest['source'], 'groww')
        self.assertEqual(manifest['rows_per_symbol'], {'SYNTHA': 150, 'SYNTHB': 150})
        self.assertEqual(manifest['candles_sha256'], hashlib.sha256((self.out / 'candles.csv').read_bytes()).hexdigest())
        self.assertTrue(manifest['assumptions'])
        for path in self.out.iterdir():
            self.assertNotIn(TOKEN, path.read_text())
        self.assertNotIn(TOKEN, self.stdout + self.stderr)

    def test_fetched_candles_evaluate_end_to_end(self):
        self.assertEqual(self.invoke(self.args()), 0, self.stderr)
        decisions = Path(self.temp.name) / 'in' / 'decisions.jsonl'
        decisions.parent.mkdir()
        decisions.write_text(json.dumps({'decision_id': 'd1', 'decision_time': '2026-11-27T10:02:00+05:30',
                                         'action': 'BUY', 'symbol': 'SYNTHA', 'quantity': 1, 'stop': 100}) + '\n')
        config = json.loads((EXAMPLES / 'config.json').read_text())
        config.update(session_close='15:30')
        (decisions.parent / 'config.json').write_text(json.dumps(config))
        bundle = load_bundle(decisions, self.out / 'candles.csv', decisions.parent / 'config.json')
        self.assertEqual(len(bundle['candles']), 300)
        report = Path(self.temp.name) / 'report'
        with contextlib.redirect_stdout(io.StringIO()):
            code = main(['evaluate', '--decisions', str(decisions), '--candles', str(self.out / 'candles.csv'),
                         '--config', str(decisions.parent / 'config.json'), '--output', str(report)])
        self.assertEqual(code, 0)
        row = next(r for r in json.loads((report / 'ledger.json').read_text()) if r['rule_id'] == 'fixed')
        # 10:02 waits for the 10:05 bar: index 10 of the 110-based day, open 110 + 10*0.1 = 111.0
        self.assertEqual((row['entry_time'], row['entry_price']), ('2026-11-27T10:05:00+05:30', 111))

    def test_missing_token_exits_2_and_writes_nothing(self):
        self.assertEqual(self.invoke(self.args(), token=None), 2)
        self.assertIn(groww.TOKEN_ENV, self.stderr)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.transport.calls, [])

    def test_api_failure_exits_1_and_writes_nothing(self):
        failing = lambda q: (200, b'{"status":"FAILURE","error":{"code":"GA004","message":"not found"}}')
        self.assertEqual(self.invoke(self.args(), respond=failing), 1)
        self.assertIn('GA004', self.stderr)
        self.assertFalse(self.out.exists())

    def test_existing_output_needs_overwrite(self):
        self.assertEqual(self.invoke(self.args()), 0)
        first = (self.out / 'candles.csv').read_bytes()
        self.assertEqual(self.invoke(self.args()), 2)
        self.assertEqual(self.transport.calls, [])
        self.assertEqual(self.invoke(self.args('--overwrite')), 0)
        self.assertEqual(first, (self.out / 'candles.csv').read_bytes())

    def test_token_not_accepted_as_argument(self):
        self.assertEqual(self.invoke(self.args('--token', TOKEN)), 2)


class OfflineBoundaryTests(unittest.TestCase):
    def test_evaluator_modules_never_import_network_code(self):
        import ast
        package = Path(__file__).resolve().parents[1] / 'src/ai_trading_report_card'
        forbidden = ('urllib', 'http', 'socket', 'ssl', 'requests', 'sources', 'ai_trading_report_card.sources')
        for name in ('contracts.py', 'engine.py', 'metrics.py', 'report.py', 'numeric.py', '__init__.py'):
            tree = ast.parse((package / name).read_text())
            for node in ast.walk(tree):
                modules = []
                if isinstance(node, ast.Import):
                    modules = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [node.module or ''] + [a.name for a in node.names if node.level]
                for module in modules:
                    with self.subTest(file=name, module=module):
                        self.assertFalse(module.split('.')[0] in forbidden or module.startswith('sources'),
                                         f'{name} imports {module}')

    def test_client_module_lists_exactly_one_allowed_call(self):
        self.assertEqual(groww.ALLOWED, frozenset({('GET', '/v1/historical/candles')}))
