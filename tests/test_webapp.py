"""R14: loopback-only local web app. The handler is driven directly; no sockets are opened."""

import contextlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

from ai_trading_report_card.__main__ import main
from ai_trading_report_card.sources import groww
from ai_trading_report_card.webapp import App, FORM_DEFAULTS, MAX_BODY
from support import EXAMPLES
from test_groww import FakeTransport, by_day, day_rows

HOST = {'Host': '127.0.0.1:8765'}
BOUNDARY = 'testboundary7MA4YWxkTrZu0gW'


def multipart(fields, files):
    out = io.BytesIO()
    for name, value in fields.items():
        out.write(f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, (filename, data) in files.items():
        out.write(f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                  f'Content-Type: application/octet-stream\r\n\r\n'.encode() + data + b'\r\n')
    out.write(f'--{BOUNDARY}--\r\n'.encode())
    return {'Content-Type': f'multipart/form-data; boundary={BOUNDARY}'}, out.getvalue()


def example(name):
    return (EXAMPLES / name).read_bytes()


def form_matching_example_config():
    """Form fields equal to examples/synthetic/config.json (09:15-09:30, flat fee 1, rules fixed + be at 1R)."""
    return {**FORM_DEFAULTS, 'session_close': '09:30', 'flat_per_order': '1', 'rule_fixed': 'on',
            'rule_breakeven': 'on', 'breakeven_r': '1'}


class WebAppTests(unittest.TestCase):
    def setUp(self):
        self.app = App(port=8765, form_token='tok')

    def post(self, fields, files, extra_headers=None):
        headers, body = multipart({'form_token': 'tok', **fields}, files)
        return self.app.handle('POST', '/evaluate', {**HOST, **headers, **(extra_headers or {})}, body)

    def upload_all(self, **fields):
        return self.post({'candles_source': 'upload', 'config_source': 'upload', **fields},
                         {'decisions': ('decisions.jsonl', example('decisions.jsonl')),
                          'candles': ('candles.csv', example('candles.csv')),
                          'config': ('config.json', example('config.json'))})

    def follow(self, response):
        status, headers, _ = response
        self.assertEqual(status, 303, response[2][:500])
        return headers['Location'], self.app.handle('GET', headers['Location'], HOST)

    def cli_ledger(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            out = Path(temp) / 'o'
            self.assertEqual(main(['evaluate', '--decisions', str(EXAMPLES / 'decisions.jsonl'), '--candles',
                                   str(EXAMPLES / 'candles.csv'), '--config', str(EXAMPLES / 'config.json'),
                                   '--output', str(out)]), 0)
            return (out / 'ledger.json').read_bytes(), (out / 'summary.json').read_bytes()

    def test_guided_home(self):
        status, headers, page = self.app.handle('GET', '/', HOST)
        self.assertEqual(status, 200)
        for marker in (b'id="mode"', b'id="example-top"', b'href="/explore"', b'href="/classic"'):
            self.assertIn(marker, page)
        self.assertNotIn(b'cdn.jsdelivr.net', page)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        for path in ('/app.js', '/local.js', '/examples/candles.csv'):
            self.assertEqual(self.app.handle('GET', path, HOST)[0], 200)
        self.assertEqual(self.app.handle('GET', '/examples/../README.md', HOST)[0], 404)

    def test_local_guided_sample(self):
        files = {k: (name, example(name)) for k, name in
                 [('decisions', 'decisions.jsonl'), ('candles', 'candles.csv'), ('config', 'config.json')]}
        headers, body = multipart({'form_token': 'tok'}, files)
        for step in ('preview', 'run'):
            route = '/guided/' + step
            status, _, data = self.app.handle('POST', route, {**HOST, **headers}, body)
            self.assertEqual(status, 200)
            result = json.loads(data)
            if step == 'preview':
                self.assertEqual(result['decisions'], 3)
                self.assertNotIn('files', result)
            else:
                self.assertEqual(result['summary']['by_rule']['fixed']['net_pnl'], -4)
                self.assertEqual(json.loads(result['files']['manifest.json'])['runtime'], 'local')
            self.assertEqual(self.app.handle('POST', route, {**HOST, **headers, 'Origin': 'null'}, body)[0], 403)

    def test_form_page_is_self_contained_with_security_headers(self):
        status, headers, body = self.app.handle('GET', '/classic', HOST)
        page = body.decode()
        self.assertEqual(status, 200)
        self.assertIn('name="form_token" value="tok"', page)
        self.assertIn("examples/synthetic/decisions.jsonl", page)
        self.assertIn("trading journal", page)
        self.assertIn("candle start", page)
        self.assertNotRegex(page.lower(), r'<script|(?:src|href)=["\'](?:https?:)?//')
        self.assertIn("default-src 'none'", headers['Content-Security-Policy'])
        self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
        self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(self.app.handle('GET', '/health', HOST)[0], 200)

    def test_upload_run_matches_cli_output(self):
        location, (status, _, body) = self.follow(self.upload_all())
        self.assertEqual(status, 200)
        page = body.decode()
        self.assertIn('Report Card', page)
        self.assertIn('New evaluation', page)
        ledger, summary = self.cli_ledger()
        self.assertEqual(self.app.handle('GET', location + 'ledger.json', HOST)[2], ledger)
        self.assertEqual(self.app.handle('GET', location + 'summary.json', HOST)[2], summary)
        status, headers, manifest = self.app.handle('GET', location + 'manifest.json', HOST)
        self.assertIn('attachment', headers['Content-Disposition'])
        manifest = json.loads(manifest)
        self.assertEqual(manifest['candles_source'], 'upload')
        import hashlib
        self.assertEqual(manifest['input_sha256']['candles'], hashlib.sha256(example('candles.csv')).hexdigest())

    def test_form_config_gives_same_ledger_as_equivalent_file(self):
        fields = {**form_matching_example_config(), 'candles_source': 'upload', 'config_source': 'form'}
        response = self.post(fields, {'decisions': ('d.jsonl', example('decisions.jsonl')),
                                      'candles': ('c.csv', example('candles.csv'))})
        location, _ = self.follow(response)
        ledger = json.loads(self.app.handle('GET', location + 'ledger.json', HOST)[2])
        expected = json.loads(self.cli_ledger()[0])
        # Same outcomes; only the breakeven rule's id differs ('breakeven' in the form, 'be' in the example file).
        rename = lambda rows: sorted((r['decision_id'], 'be' if r['rule_id'] == 'breakeven' else r['rule_id'],
                                      r['status'], r['reason'], r['net_pnl']) for r in rows)
        self.assertEqual(rename(ledger), rename(expected))
        config = json.loads(self.app.handle('GET', location + 'config.json', HOST)[2])
        self.assertEqual(config['fees'], {'flat_per_order': 1, 'rate_bps': 0})

    def test_invalid_inputs_show_escaped_errors_and_create_no_run(self):
        bad = example('decisions.jsonl').replace(b'synthetic-01', b'<b>x</b>').replace(b'"stop": 98', b'"stop": -1')
        status, _, body = self.post({'candles_source': 'upload', 'config_source': 'upload'},
                                    {'decisions': ('d.jsonl', bad), 'candles': ('c.csv', example('candles.csv')),
                                     'config': ('c.json', example('config.json'))})
        self.assertEqual(status, 400)
        page = body.decode()
        self.assertIn('Could not evaluate', page)
        self.assertIn('&lt;b&gt;x&lt;/b&gt;', page)
        self.assertNotIn('<b>x</b>', page)
        self.assertEqual(self.app.runs, {})
        for fields, files, needle in (
            ({'config_source': 'form', 'bar_minutes': 'five', 'rule_fixed': 'on'},
             {'decisions': ('d', example('decisions.jsonl')), 'candles': ('c', example('candles.csv'))},
             'Bar size: enter a number'),
            ({'config_source': 'form', 'bar_minutes': '2.5', 'rule_fixed': 'on'},
             {'decisions': ('d', example('decisions.jsonl')), 'candles': ('c', example('candles.csv'))},
             'whole number'),
            ({'config_source': 'form', 'rule_fixed': '', 'rule_breakeven': ''},
             {'decisions': ('d', example('decisions.jsonl')), 'candles': ('c', example('candles.csv'))}, 'exit_rules'),
            ({}, {'candles': ('c', example('candles.csv'))}, 'decisions file'),
            ({'candles_source': 'upload'}, {'decisions': ('d', example('decisions.jsonl'))}, 'candles CSV'),
        ):
            with self.subTest(needle=needle):
                status, _, body = self.post({'candles_source': 'upload', **fields}, files)
                self.assertEqual(status, 400)
                self.assertIn(needle, body.decode())
        self.assertEqual(self.app.runs, {})

    def test_failed_form_keeps_entered_values(self):
        status, _, body = self.post({'config_source': 'form', 'flat_per_order': '20', 'rule_breakeven': ''},
                                    {'decisions': ('d', b'')})
        page = body.decode()
        self.assertEqual(status, 400)
        self.assertIn('name="flat_per_order" value="20"', page)
        self.assertNotIn('name="rule_breakeven" checked', page)

    def test_host_origin_and_token_guards(self):
        self.assertEqual(self.app.handle('GET', '/', {'Host': 'evil.example:8765'})[0], 403)
        self.assertEqual(self.app.handle('GET', '/', {'Host': '127.0.0.1:9999'})[0], 403)
        self.assertEqual(self.app.handle('GET', '/', {})[0], 403)
        self.assertEqual(self.app.handle('GET', '/', {'Host': 'localhost:8765'})[0], 200)
        self.assertEqual(self.upload_all()[0], 303)
        self.assertEqual(self.post({'form_token': 'wrong'}, {'decisions': ('d', example('decisions.jsonl'))})[0], 403)
        headers, body = multipart({}, {'decisions': ('d', example('decisions.jsonl'))})
        self.assertEqual(self.app.handle('POST', '/evaluate', {**HOST, **headers}, body)[0], 403)
        self.assertEqual(self.upload_all(**{})[0], 303)
        status = self.post({'candles_source': 'upload', 'config_source': 'upload'},
                           {'decisions': ('d', example('decisions.jsonl'))},
                           {'Origin': 'https://evil.example'})[0]
        self.assertEqual(status, 403)

    def test_routes_methods_size_and_traversal(self):
        location, _ = self.follow(self.upload_all())
        for path in ('/nope', location + '../../etc/passwd', location + 'report.htm', '/runs/0000000000000000/',
                     location.rstrip('/') + 'x/', '/runs/../', '/runs/' + location.split('/')[2] + '/%2e%2e/x'):
            with self.subTest(path=path):
                self.assertEqual(self.app.handle('GET', path, HOST)[0], 404)
        status, headers, _ = self.app.handle('POST', '/', HOST)
        self.assertEqual((status, headers['Allow']), (405, 'GET'))
        self.assertEqual(self.app.handle('GET', '/evaluate', HOST)[0], 405)
        headers, body = multipart({'form_token': 'tok'}, {})
        self.assertEqual(self.app.handle('POST', '/evaluate', {**HOST, **headers}, body + b'x' * MAX_BODY)[0], 413)
        self.assertEqual(self.app.handle('POST', '/evaluate', {**HOST, 'Content-Type': 'text/plain'}, b'x')[0], 400)

    def test_runs_are_capped_and_listed(self):
        ids = [self.follow(self.upload_all())[0] for _ in range(22)]
        self.assertEqual(len(self.app.runs), 20)
        self.assertEqual(self.app.handle('GET', ids[0], HOST)[0], 404)
        self.assertEqual(self.app.handle('GET', ids[-1], HOST)[0], 200)
        self.assertIn(ids[-1], self.app.handle('GET', '/classic', HOST)[2].decode())

    def test_groww_source_fetches_symbols_and_dates_from_decisions(self):
        decisions = '\n'.join(json.dumps(d) for d in (
            {'decision_id': 'a', 'decision_time': '2026-11-26T10:02:00+05:30', 'action': 'BUY', 'symbol': 'SYNTHA',
             'quantity': 1, 'stop': 100},
            {'decision_id': 'b', 'decision_time': '2026-11-27T11:00:00+05:30', 'action': 'SHORT', 'symbol': 'SYNTHB',
             'quantity': 1, 'stop': 200},
            {'decision_id': 'h', 'decision_time': '2026-11-27T11:00:00+05:30', 'action': 'HOLD', 'symbol': None,
             'quantity': 0, 'stop': None})) + '\n'
        table = {'2026-11-26': day_rows('2026-11-26'), '2026-11-27': day_rows('2026-11-27', base=110)}
        transport = FakeTransport(by_day(table))
        fields = {'candles_source': 'groww', 'config_source': 'form', 'rule_fixed': 'on', 'rule_breakeven': 'on'}
        with mock.patch.dict(os.environ, {groww.TOKEN_ENV: 'fake-token-xyz'}), \
             mock.patch.object(groww, 'default_transport', transport), \
             mock.patch.object(groww.time, 'sleep', lambda s: None):
            location, (status, _, page) = self.follow(self.post(fields, {'decisions': ('d', decisions.encode())}))
        self.assertEqual(status, 200)
        queried = sorted((c['query']['groww_symbol'], c['query']['start_time'][:10], c['query']['end_time'][:10])
                         for c in transport.calls)
        self.assertEqual(queried, [('NSE-SYNTHA', '2026-11-26', '2026-11-27'), ('NSE-SYNTHB', '2026-11-26', '2026-11-27')])
        manifest = json.loads(self.app.handle('GET', location + 'manifest.json', HOST)[2])
        self.assertEqual(manifest['candles_source'], 'groww')
        self.assertEqual(manifest['candles_fetch']['symbols'], ['SYNTHA', 'SYNTHB'])
        for name in ('manifest.json', 'candles.csv', 'report.html'):
            self.assertNotIn('fake-token-xyz', self.app.handle('GET', location + name, HOST)[2].decode())
        ledger = json.loads(self.app.handle('GET', location + 'ledger.json', HOST)[2])
        a = next(r for r in ledger if r['decision_id'] == 'a' and r['rule_id'] == 'fixed')
        # 10:02 waits for the 10:05 bar: index 10 of the 100-based day, open 100 + 10*0.1 = 101.0
        self.assertEqual((a['entry_time'], a['entry_price']), ('2026-11-26T10:05:00+05:30', 101))

    def test_groww_without_token_is_a_clear_form_error(self):
        env = {k: v for k, v in os.environ.items() if k != groww.TOKEN_ENV}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIn('is not set', self.app.handle('GET', '/classic', HOST)[2].decode())
            status, _, body = self.post({'candles_source': 'groww', 'config_source': 'form'},
                                        {'decisions': ('d', example('decisions.jsonl'))})
        self.assertEqual(status, 400)
        self.assertIn(groww.TOKEN_ENV, body.decode())

    def test_serve_refuses_non_loopback_hosts_before_binding(self):
        with mock.patch('ai_trading_report_card.webapp.serve') as serve, \
             contextlib.redirect_stderr(io.StringIO()) as err:
            for host in ('0.0.0.0', '192.168.1.5', '::', 'example.com'):
                with self.subTest(host=host):
                    self.assertEqual(main(['serve', '--host', host, '--no-browser']), 2)
            self.assertEqual(main(['serve', '--port', '0', '--no-browser']), 2)
        serve.assert_not_called()
        self.assertIn('refusing', err.getvalue())
        with self.assertRaises(ValueError):
            App(host='0.0.0.0')
