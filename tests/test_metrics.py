import copy
import unittest

from ai_trading_report_card.metrics import summarize
from support import EXAMPLES, read_json


def ledger_fixture():
    base = dict(rule_id='fixed', symbol='SYNTH-A', decision_time='2026-01-05T09:15:00+05:30',
                confidence='medium', direction=1, status='completed', reason='session_close',
                quantity=1, entry_time='2026-01-05T09:15:00+05:30',
                exit_time='2026-01-05T09:30:00+05:30', entry_price=100, exit_price=105,
                gross_pnl=5, fees=1, net_pnl=4, initial_risk=2, net_r=2)
    a = dict(base, decision_id='a', decision_time='2025-01-05T09:15:00+05:30',
             entry_time='2025-01-05T09:15:00+05:30', exit_time='2025-01-05T09:30:00+05:30')
    b = dict(base, decision_id='b', symbol='SYNTH-B', direction=-1, exit_price=101, gross_pnl=-1, net_pnl=-2, net_r=-1)
    z = dict(base, decision_id='z', symbol='SYNTH-C', confidence=None, exit_price=102, gross_pnl=2, fees=2, net_pnl=0, net_r=0)
    n = dict(base, decision_id='n', symbol=None, direction=0, quantity=0, status='not_entered', reason='abstained',
             entry_time=None, exit_time=None, entry_price=None, exit_price=None,
             gross_pnl=0, fees=0, net_pnl=0, net_r=None, initial_risk=None)
    u = dict(base, decision_id='u', status='unreplayable', reason='missing_candle', exit_time=None, exit_price=None,
             gross_pnl=None, fees=None, net_pnl=None, net_r=None, initial_risk=None)
    return [a, b, z, n, u]


class MetricsTests(unittest.TestCase):
    def test_denominators_costs_and_zero_is_not_success(self):
        rows = ledger_fixture(); before = copy.deepcopy(rows)
        summary = summarize(rows, read_json(EXAMPLES / 'config.json'))
        fixed = summary['by_rule']['fixed']
        for key, value in dict(decisions=5, completed=3, not_entered=1, unreplayable=1,
                               gross_pnl=6, fees=4, net_pnl=2, median_net=0, profit_factor=2).items():
            self.assertEqual(fixed[key], value, key)
        self.assertAlmostEqual(fixed['win_rate'], 1/3)
        self.assertAlmostEqual(fixed['mean_net'], 2/3)
        self.assertAlmostEqual(fixed['mean_net_r'], 1/3)
        self.assertEqual(summary['baseline'], {'name':'no_trade', 'trades':0, 'net_pnl':0, 'win_rate':None})
        self.assertEqual(rows, before)

    def test_groups_and_concentration(self):
        summary = summarize(ledger_fixture(), read_json(EXAMPLES / 'config.json'))
        self.assertEqual(summary['groups']['year']['2025']['fixed']['net_pnl'], 4)
        self.assertEqual(summary['groups']['year']['2026']['fixed']['net_pnl'], -2)
        self.assertEqual(summary['groups']['side']['SHORT']['fixed']['completed'], 1)
        self.assertEqual(summary['groups']['confidence']['unknown']['fixed']['completed'], 1)
        drop = summary['concentration']['fixed']
        self.assertEqual(drop['without_top_trades'], {'removed_count':1, 'remaining_count':2, 'net_pnl':-2})
        self.assertEqual(drop['without_top_stocks']['remaining_count'], 0)
        self.assertEqual(drop['without_top_stocks']['net_pnl'], 0)

    def test_empty_samples_and_no_losses(self):
        config = read_json(EXAMPLES / 'config.json')
        summary = summarize([], config)['by_rule']['fixed']
        for key in ('decisions','completed','not_entered','unreplayable','gross_pnl','net_pnl','fees'):
            self.assertEqual(summary[key], 0)
        for key in ('mean_net','median_net','mean_net_r','win_rate','profit_factor'):
            self.assertIsNone(summary[key])
        positive = summarize(ledger_fixture()[:1], config)['by_rule']['fixed']
        self.assertIsNone(positive['profit_factor'])


def completed(decision_id, symbol, net, rule_id='fixed'):
    return dict(ledger_fixture()[0], decision_id=decision_id, symbol=symbol, rule_id=rule_id,
                decision_time='2026-01-05T09:15:00+05:30', exit_time='2026-01-05T09:30:00+05:30',
                gross_pnl=net + 1, fees=1, net_pnl=net, net_r=net / 2)


class MetricsEdgeTests(unittest.TestCase):
    def config(self):
        return read_json(EXAMPLES / 'config.json')

    def test_every_rule_in_every_group_label(self):
        summary = summarize(ledger_fixture(), self.config())
        for name, labels in summary['groups'].items():
            for label, per_rule in labels.items():
                self.assertEqual(set(per_rule), {'fixed', 'be'}, (name, label))
        self.assertEqual(summary['by_rule']['be']['decisions'], 0)
        self.assertEqual(summary['groups']['side']['HOLD']['fixed']['not_entered'], 1)

    def test_top_one_percent_uses_ceiling_and_only_positive_trades(self):
        rows = [completed(f'd{i:03}', f'S{i % 7}', 1) for i in range(99)]
        rows += [completed('big1', 'S1', 50), completed('big2', 'S2', 40)]
        summary = summarize(rows, self.config())['concentration']['fixed']
        # ceil(101 * 0.01) = 2 removals: the two largest positive trades.
        self.assertEqual(summary['without_top_trades'], {'removed_count': 2, 'remaining_count': 99, 'net_pnl': 99})
        self.assertEqual(summary['removed_top_trade_ids'], ['big1', 'big2'])
        losers = summarize([completed('a', 'A', -1), completed('b', 'B', -2)], self.config())['concentration']['fixed']
        self.assertEqual(losers['without_top_trades'], {'removed_count': 0, 'remaining_count': 2, 'net_pnl': -3})

    def test_top_stocks_ranked_by_contribution_with_symbol_tiebreak(self):
        rows = [completed('a', 'AAA', 5), completed('b', 'BBB', 5), completed('c', 'CCC', -1),
                completed('d', 'DDD', -4), completed('e', 'AAA', -2)]
        summary = summarize(rows, self.config())['concentration']['fixed']
        self.assertEqual([s['symbol'] for s in summary['stock_contributions']], ['BBB', 'AAA', 'CCC', 'DDD'])
        self.assertEqual(summary['removed_top_stocks'], ['BBB', 'AAA', 'CCC'])
        self.assertEqual(summary['without_top_stocks'], {'removed_count': 4, 'remaining_count': 1, 'net_pnl': -4})

    def test_drawdown_starts_at_zero_and_is_labelled(self):
        rows = [completed('a', 'A', -3), completed('b', 'B', 5), completed('c', 'C', -4)]
        for i, row in enumerate(rows):
            row['exit_time'] = f'2026-01-05T09:{20 + i * 5}:00+05:30'
        dd = summarize(rows, self.config())['drawdown']['fixed']
        # path 0 -> -3 -> 2 -> -2: worst drop is 4 (peak 2 to -2); first drop from 0 to -3 is 3.
        self.assertEqual(dd['max_drawdown'], 4)
        self.assertEqual(dd['ending_pnl'], -2)
        self.assertEqual(dd['label'], 'closed-trade cumulative P&L of independent opportunities')

    def test_unknown_outcomes_never_counted_as_zero(self):
        rows = [completed('a', 'A', 2), dict(ledger_fixture()[4])]
        fixed = summarize(rows, self.config())['by_rule']['fixed']
        self.assertEqual((fixed['completed'], fixed['unreplayable'], fixed['win_rate'], fixed['mean_net']), (1, 1, 1, 2))
        self.assertEqual(fixed['reasons']['unreplayable'], {'missing_candle': 1})
