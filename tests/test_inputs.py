import copy
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from ai_trading_report_card.contracts import InputError, load_bundle
from support import EXAMPLES, read_json


class InputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.paths = [Path(self.temp.name) / n for n in ('decisions.jsonl', 'candles.csv', 'config.json')]
        for path in self.paths:
            path.write_bytes((EXAMPLES / path.name).read_bytes())

    def load(self):
        return load_bundle(*self.paths)

    def decisions(self, edit):
        rows = [json.loads(x) for x in self.paths[0].read_text().splitlines()]
        edit(rows)
        self.paths[0].write_text(''.join(json.dumps(x) + '\n' for x in rows))

    def config(self, edit):
        obj = read_json(self.paths[2]); edit(obj)
        self.paths[2].write_text(json.dumps(obj))

    def test_valid_bundle_is_immutable(self):
        before = [p.read_bytes() for p in self.paths]
        result = self.load()
        self.assertEqual(set(result), {'decisions', 'candles', 'config'})
        self.assertEqual(len(result['decisions']), 3)
        self.assertEqual(result['candles'][0]['open'], 100)
        self.assertEqual(result['config']['timezone'], 'Asia/Kolkata')
        self.assertEqual(before, [p.read_bytes() for p in self.paths])

    def test_bad_decisions_rejected_with_context(self):
        mutations = [
            lambda r: r.append(copy.deepcopy(r[0])),
            lambda r: r[0].update(decision_time='2026-01-05T09:15:00'),
            lambda r: r[0].update(quantity=1.5),
            lambda r: r[0].update(quantity=True),
            lambda r: r[0].update(stop=float('nan')),
            lambda r: r[0].update(action='MAYBE'),
            lambda r: r[0].update(symbol=''),
            lambda r: r[2].update(quantity=1),
        ]
        original = self.paths[0].read_bytes()
        for edit in mutations:
            with self.subTest(edit=edit):
                self.paths[0].write_bytes(original)
                self.decisions(edit)
                before = self.paths[0].read_bytes()
                with self.assertRaisesRegex(InputError, '(?i)(decision|line|row|field)'):
                    self.load()
                self.assertEqual(before, self.paths[0].read_bytes())

    def test_candle_validation_and_unknown_volume(self):
        original = self.paths[1].read_text()
        bad = [original + original.splitlines()[1] + '\n',
               original.replace('100,101,99,100', '100,98,99,100', 1),
               original.replace('+05:30', '', 1),
               original.replace(',volume', ',missing', 1),
               original.replace(',1000', ',-1', 1)]
        for text in bad:
            with self.subTest(text=text):
                self.paths[1].write_text(text)
                with self.assertRaises(InputError):
                    self.load()
        self.paths[1].write_text(original.replace(',1000', ',', 1))
        self.assertIsNone(self.load()['candles'][0]['volume'])

    def test_config_validation(self):
        edits = [lambda c: c.update(timezone='MadeUp/Zone'),
                 lambda c: c.update(entry_slippage_bps=-1),
                 lambda c: c.update(exit_slippage_bps=10000),
                 lambda c: c.update(session_close='09:29'),
                 lambda c: c.update(session_close='09:10'),
                 lambda c: c['exit_rules'].append(copy.deepcopy(c['exit_rules'][0])),
                 lambda c: c['exit_rules'][1].pop('breakeven_r'),
                 lambda c: c['fees'].update(rate_bps=float('inf'))]
        original = self.paths[2].read_bytes()
        for edit in edits:
            with self.subTest(edit=edit):
                self.paths[2].write_bytes(original); self.config(edit)
                with self.assertRaises(InputError):
                    self.load()

    def test_missing_file_is_input_error(self):
        self.paths[0].unlink()
        with self.assertRaises(InputError):
            self.load()


class InputEdgeCaseTests(unittest.TestCase):
    """Regression cases beyond the supplied minimum (R02)."""

    HEADER = 'symbol,time,open,high,low,close,volume\n'
    ROW = 'SYNTH,2026-01-05T09:15:00+05:30,100,101,99,100,1000\n'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.paths = [self.dir / n for n in ('decisions.jsonl', 'candles.csv', 'config.json')]
        for path in self.paths:
            path.write_bytes((EXAMPLES / path.name).read_bytes())
        self.decision_rows = [json.loads(x) for x in self.paths[0].read_text().splitlines()]
        self.config_obj = read_json(self.paths[2])

    def load(self):
        return load_bundle(*self.paths)

    def write_decisions(self, rows):
        self.paths[0].write_text(''.join(json.dumps(x) + '\n' for x in rows))

    def write_config(self, obj):
        self.paths[2].write_text(json.dumps(obj))

    def assert_rejected(self, pattern=None):
        before = [p.read_bytes() if p.is_file() else None for p in self.paths]
        with self.assertRaises(InputError) as ctx:
            self.load()
        if pattern:
            self.assertRegex(str(ctx.exception), pattern)
        self.assertEqual(before, [p.read_bytes() if p.is_file() else None for p in self.paths])
        return str(ctx.exception)

    def test_golden_fixtures_are_valid_inputs_and_round_trip(self):
        from support import cases
        for case in cases():
            with self.subTest(case=case['id']):
                self.write_decisions([case['decision']])
                with self.paths[1].open('w', newline='') as stream:
                    writer = csv.writer(stream)
                    writer.writerow(['symbol', 'time', 'open', 'high', 'low', 'close', 'volume'])
                    for c in case['candles']:
                        writer.writerow([c['symbol'], c['time'], c['open'], c['high'], c['low'], c['close'],
                                         '' if c['volume'] is None else c['volume']])
                self.write_config(case['config'])
                bundle = self.load()
                self.assertEqual(bundle['decisions'], [case['decision']])
                self.assertEqual(bundle['config'], case['config'])
                key = lambda c: (c['symbol'], c['time'])
                self.assertEqual(sorted(bundle['candles'], key=key), sorted(case['candles'], key=key))

    def test_errors_name_file_line_and_field(self):
        self.decision_rows[1]['stop'] = -3
        self.write_decisions(self.decision_rows)
        message = self.assert_rejected()
        self.assertIn('decisions.jsonl line 2', message)
        self.assertIn("synthetic-02", message)
        self.assertIn("'stop'", message)

    def test_all_problems_reported_together(self):
        self.decision_rows[0]['quantity'] = 0
        self.write_decisions(self.decision_rows)
        self.paths[1].write_text(self.HEADER + self.ROW.replace(',101,', ',98,'))
        self.config_obj['bar_minutes'] = 0
        self.write_config(self.config_obj)
        message = self.assert_rejected()
        self.assertIn('decisions.jsonl line 1', message)
        self.assertIn('candles.csv row 2', message)
        self.assertIn("'bar_minutes'", message)
        self.assertIn('3 problems', message)

    def test_more_bad_decisions(self):
        cases = {
            'unknown field': lambda r: r[0].update(extra=1),
            'missing stop': lambda r: r[0].pop('stop'),
            'buy null symbol': lambda r: r[0].update(symbol=None),
            'buy null stop': lambda r: r[0].update(stop=None),
            'zero stop': lambda r: r[0].update(stop=0),
            'boolean stop': lambda r: r[0].update(stop=True),
            'string stop': lambda r: r[0].update(stop='98'),
            'hold with stop': lambda r: r[2].update(stop=97),
            'hold bool quantity': lambda r: r[2].update(quantity=False),
            'empty confidence': lambda r: r[0].update(confidence=''),
            'numeric reason': lambda r: r[0].update(reason=5),
            'padded symbol': lambda r: r[0].update(symbol=' SYNTH'),
            'empty id': lambda r: r[0].update(decision_id=''),
            'lowercase action': lambda r: r[0].update(action='buy'),
            'date only': lambda r: r[0].update(decision_time='2026-01-05'),
            'no seconds': lambda r: r[0].update(decision_time='2026-01-05T09:15+05:30'),
            'invalid date': lambda r: r[0].update(decision_time='2026-02-30T09:15:00+05:30'),
            'infinite stop': lambda r: r[0].update(stop=float('inf')),
        }
        for label, edit in cases.items():
            with self.subTest(label):
                rows = copy.deepcopy(self.decision_rows)
                edit(rows)
                self.write_decisions(rows)
                self.assert_rejected('decisions.jsonl line')

    def test_naive_timestamp_message_is_actionable(self):
        self.decision_rows[0]['decision_time'] = '2026-01-05T09:15:00'
        self.write_decisions(self.decision_rows)
        self.assert_rejected('naive timestamp.*offset')

    def test_decision_file_structure(self):
        good = self.paths[0].read_text()
        bad = {
            'blank line': good.replace('\n', '\n\n', 1),
            'not json': good + '{"decision_id": \n',
            'array row': good + '[1, 2]\n',
            'duplicate key': good.splitlines()[0][:-1] + ', "quantity": 2}\n',
            'empty file': '',
        }
        for label, text in bad.items():
            with self.subTest(label):
                self.paths[0].write_text(text)
                self.assert_rejected('decisions')

    def test_hold_may_name_symbol_and_utc_z_is_preserved_as_instant(self):
        self.decision_rows[2]['symbol'] = 'SYNTH'
        self.decision_rows[0]['decision_time'] = '2026-01-05T03:45:00Z'
        self.write_decisions(self.decision_rows)
        decisions = self.load()['decisions']
        self.assertEqual(decisions[2]['symbol'], 'SYNTH')
        self.assertEqual(decisions[0]['decision_time'], '2026-01-05T03:45:00+00:00')
        self.assertEqual([d['decision_id'] for d in decisions], ['synthetic-01', 'synthetic-02', 'synthetic-03'])

    def test_optional_fields_absent_and_decimal_stop(self):
        for row in self.decision_rows:
            row.pop('confidence'); row.pop('reason')
        self.decision_rows[0]['stop'] = 98.25
        self.write_decisions(self.decision_rows)
        decisions = self.load()['decisions']
        self.assertNotIn('confidence', decisions[0])
        self.assertEqual(decisions[0]['stop'], 98.25)

    def test_more_bad_candles(self):
        row = self.ROW
        bad = {
            'zero price': row.replace(',100,101,99,100,', ',0,101,99,100,'),
            'negative price': row.replace(',99,', ',-99,'),
            'nan price': row.replace(',100,101,', ',nan,101,'),
            'inf price': row.replace(',101,', ',inf,'),
            'text price': row.replace(',101,', ',abc,'),
            'low above close': row.replace(',99,100,', ',100.5,100,'),
            'nan volume': row.replace(',1000', ',nan'),
            'text volume': row.replace(',1000', ',many'),
            'too few fields': row.replace(',1000', ''),
            'too many fields': row.replace(',1000', ',1000,7'),
            'empty symbol': row.replace('SYNTH', ''),
            'z-less naive': row.replace('+05:30', ''),
            'same instant other offset': row + row.replace('2026-01-05T09:15:00+05:30', '2026-01-05T03:45:00Z'),
            'blank row': row + '\n' + row.replace('09:15', '09:20'),
        }
        for label, body in bad.items():
            with self.subTest(label):
                self.paths[1].write_text(self.HEADER + body)
                self.assert_rejected('candles.csv')

    def test_candle_file_structure(self):
        bad = {
            'empty': '',
            'header only': self.HEADER,
            'extra column': self.HEADER.replace('\n', ',vwap\n') + self.ROW.replace('\n', ',100\n'),
            'duplicate column': 'symbol,time,open,high,low,close,volume,open\n' + self.ROW.replace('\n', ',100\n'),
            'no header': self.ROW,
        }
        for label, text in bad.items():
            with self.subTest(label):
                self.paths[1].write_text(text)
                self.assert_rejected('candles')

    def test_candles_sorted_deterministically_and_volume_unknown(self):
        lines = self.paths[1].read_text().splitlines()
        reordered = 'close,volume,symbol,time,open,high,low\n'
        for line in reversed(lines[1:]):
            s, t, o, h, l, c, v = line.split(',')
            reordered += ','.join([c, 'null' if t.endswith('09:20:00+05:30') else v, s, t, o, h, l]) + '\n'
        original = self.load()['candles']
        self.paths[1].write_text(reordered)
        shuffled = self.load()['candles']
        self.assertEqual([c['time'] for c in shuffled], [c['time'] for c in original])
        self.assertIsNone(shuffled[1]['volume'])
        self.assertEqual(shuffled[1]['open'], 100)
        self.assertEqual(shuffled[0], original[0])

    def test_more_bad_config(self):
        edits = {
            'unknown field': lambda c: c.update(broker='x'),
            'missing fees': lambda c: c.pop('fees'),
            'schema version 2': lambda c: c.update(schema_version=2),
            'schema version bool': lambda c: c.update(schema_version=True),
            'empty currency': lambda c: c.update(currency=''),
            'bad clock': lambda c: c.update(session_open='9:15'),
            'equal open close': lambda c: c.update(session_close='09:15'),
            'bar minutes zero': lambda c: c.update(bar_minutes=0),
            'bar minutes bool': lambda c: c.update(bar_minutes=True),
            'bar minutes float': lambda c: c.update(bar_minutes=5.0),
            'off-grid bar size': lambda c: c.update(bar_minutes=7),
            'slippage bool': lambda c: c.update(entry_slippage_bps=False),
            'slippage string': lambda c: c.update(entry_slippage_bps='0'),
            'negative flat fee': lambda c: c['fees'].update(flat_per_order=-1),
            'unknown fee field': lambda c: c['fees'].update(gst=18),
            'empty rules': lambda c: c.update(exit_rules=[]),
            'bad kind': lambda c: c['exit_rules'][0].update(kind='trailing'),
            'zero target': lambda c: c['exit_rules'][0].update(target_r=0),
            'missing target key': lambda c: c['exit_rules'][0].pop('target_r'),
            'fixed with breakeven_r': lambda c: c['exit_rules'][0].update(breakeven_r=1),
            'zero breakeven_r': lambda c: c['exit_rules'][1].update(breakeven_r=0),
            'path-like timezone': lambda c: c.update(timezone='../etc/passwd'),
            'blank rule id': lambda c: c['exit_rules'][0].update(rule_id=' '),
        }
        for label, edit in edits.items():
            with self.subTest(label):
                obj = copy.deepcopy(self.config_obj)
                edit(obj)
                self.write_config(obj)
                self.assert_rejected('config')

    def test_config_json_structure(self):
        for label, text in {'nan literal': self.paths[2].read_text().replace('"bar_minutes": 5', '"bar_minutes": NaN'),
                            'array': '[]', 'truncated': '{"schema_version": 1'}.items():
            with self.subTest(label):
                self.paths[2].write_text(text)
                self.assert_rejected('config')

    def test_valid_config_variants_accepted(self):
        obj = self.config_obj
        obj['exit_rules'][0]['target_r'] = 1.5
        obj['entry_slippage_bps'] = 9999.5
        obj['fees']['rate_bps'] = 3.25
        obj['timezone'] = 'America/New_York'
        obj['session_open'], obj['session_close'] = '09:30', '16:00'
        self.write_config(obj)
        self.assertEqual(self.load()['config'], obj)

    def test_directory_path_is_input_error(self):
        self.paths[1] = self.dir
        self.assert_rejected('directory')

    def test_result_is_fresh_and_independent(self):
        first = self.load()
        first['decisions'][0]['quantity'] = 99
        first['config']['exit_rules'].clear()
        second = self.load()
        self.assertEqual(second['decisions'][0]['quantity'], 1)
        self.assertEqual(len(second['config']['exit_rules']), 2)
