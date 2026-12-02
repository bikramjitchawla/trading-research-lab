import copy
import math
import unittest

from ai_trading_report_card.engine import replay_case
from support import ROOT, cases, read_json


class ReplayTests(unittest.TestCase):
    def compare(self, actual, expected):
        for key, value in expected.items():
            self.assertIn(key, actual)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                self.assertIsInstance(actual[key], (int, float))
                self.assertTrue(math.isfinite(actual[key]))
                self.assertAlmostEqual(actual[key], value, places=7, msg=key)
            else:
                self.assertEqual(actual[key], value, key)

    def test_hand_calculated_cases(self):
        required = set(read_json(ROOT / 'schemas/result.schema.json')['required'])
        for fixture in cases():
            with self.subTest(case=fixture['id']):
                original = copy.deepcopy(fixture)
                actual = replay_case(fixture)
                self.compare(actual, fixture['expected'])
                self.assertLessEqual(required, set(actual))
                self.assertEqual(original, fixture, 'Replay mutated caller inputs')

    def test_future_candles_cannot_change_settled_exit(self):
        fixture = copy.deepcopy(cases()[1])
        expected = replay_case(fixture)
        future = copy.deepcopy(fixture['candles'][-1])
        future.update(time='2026-01-05T09:25:00+05:30', open=150, high=200, low=1, close=170)
        fixture['candles'].append(future)
        self.assertEqual(expected, replay_case(fixture))

    def test_candle_input_order_is_irrelevant(self):
        fixture = copy.deepcopy(cases()[0])
        expected = replay_case(fixture)
        fixture['candles'].reverse()
        self.assertEqual(expected, replay_case(fixture))

    def test_entry_and_close_time_conventions(self):
        for index in (0, 15):
            with self.subTest(index=index):
                actual = replay_case(cases()[index])
                self.assertEqual(actual['entry_time'], '2026-01-05T09:20:00+05:30')
                self.assertEqual(actual['exit_time'], '2026-01-05T09:30:00+05:30')


class ReplayContractTests(unittest.TestCase):
    """Ledger-shape and policy-comparison rules not expressible as a single golden expectation."""

    def by_id(self, case_id):
        return copy.deepcopy(next(c for c in cases() if c['id'] == case_id))

    def test_unreplayable_keeps_observed_entry_and_nulls_unknowns(self):
        row = replay_case(self.by_id('G10_missing_path'))
        self.assertEqual(row['entry_time'], '2026-01-05T09:15:00+05:30')
        self.assertEqual(row['entry_price'], 100)
        for key in ('exit_time', 'exit_price', 'gross_pnl', 'fees', 'net_pnl', 'initial_risk', 'net_r'):
            self.assertIsNone(row[key], key)

    def test_not_entered_rows_have_known_zero_cash_and_null_fields(self):
        for case_id in ('G04_entry_beyond_stop', 'G09_missing_entry', 'G13_abstention', 'G17_after_session'):
            with self.subTest(case_id):
                row = replay_case(self.by_id(case_id))
                self.assertEqual((row['gross_pnl'], row['fees'], row['net_pnl']), (0, 0, 0))
                for key in ('entry_time', 'exit_time', 'entry_price', 'exit_price', 'initial_risk', 'net_r'):
                    self.assertIsNone(row[key], key)
        self.assertEqual(replay_case(self.by_id('G13_abstention'))['direction'], 0)

    def test_rules_share_entry_and_quantity(self):
        case = self.by_id('G05_be_next_bar_fees')
        rows = {}
        for rule_id in ('fixed', 'be'):
            case['rule_id'] = rule_id
            rows[rule_id] = replay_case(case)
        for key in ('entry_time', 'entry_price', 'quantity', 'initial_risk', 'direction'):
            self.assertEqual(rows['fixed'][key], rows['be'][key], key)
        # fixed keeps the 98 stop and exits at the 102 close; breakeven exits at 100.
        self.assertEqual((rows['fixed']['reason'], rows['fixed']['net_pnl']), ('session_close', 0))
        self.assertEqual((rows['be']['reason'], rows['be']['net_pnl']), ('breakeven', -2))

    def test_unknown_rule_is_an_error(self):
        case = self.by_id('G01_available_open')
        case['rule_id'] = 'missing'
        with self.assertRaises(ValueError):
            replay_case(case)

    def test_ledger_row_has_exactly_the_schema_keys(self):
        schema = read_json(ROOT / 'schemas/result.schema.json')
        for fixture in cases():
            with self.subTest(fixture['id']):
                self.assertEqual(set(replay_case(fixture)), set(schema['properties']))
