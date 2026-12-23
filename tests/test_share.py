"""R25-R27: calculator, broker comparison and share card. Expected money is worked independently in specs.md."""
import json
import unittest
from decimal import Decimal

from ai_trading_report_card.browser import calculate_plan
from ai_trading_report_card.plan import _result, plan_trade
from ai_trading_report_card.trades import review_orders
from ai_trading_report_card.trust import check_trades
from ai_trading_report_card.webapp import App
from support import ROOT
from test_trades import DAY, ZERODHA, as_csv, row
from test_trust import ONE, sheet

BASE = {'entry': '500', 'quantity': '20', 'stop': '495', 'target': '510', 'side': 'BUY', 'kind': 'intraday',
        'broker': 'groww'}


class PlanTests(unittest.TestCase):
    def test_worked_example_for_both_brokers(self):
        for broker, expected in (('groww', (501.36, -127.0013794, 172.5583988, 0.42396005)),
                                 ('zerodha', (500.54, -110.5639794, 189.2435988, 0.36878314))):
            plan = plan_trade({**BASE, 'broker': broker})
            self.assertEqual((plan['breakeven']['price'], plan['stop']['net'], plan['target']['net'],
                              plan['win_rate_needed']), expected)

    def test_breakeven_is_the_first_paisa_that_covers_charges(self):
        for change in ({}, {'side': 'SHORT', 'stop': '505', 'target': '490'}, {'kind': 'delivery'},
                       {'broker': 'zerodha', 'kind': 'delivery'}, {'entry': '3.05', 'quantity': '5000', 'stop': '', 'target': ''},
                       {'entry': '100', 'quantity': '1', 'stop': '', 'target': ''}):
            form = {**BASE, **change}
            plan = plan_trade(form)
            price, entry = (Decimal(str(plan[k]['price'] if k == 'breakeven' else plan[k])) for k in ('breakeven', 'entry'))
            step = Decimal('0.01') if price > entry else Decimal('-0.01')
            self.assertGreaterEqual(plan['breakeven']['net'], 0)
            before = _result(entry, price - step, Decimal(form['quantity']), 1 if step > 0 else -1, form['kind'],
                             form['broker'])
            self.assertLess(before['net'], 0, change)

    def test_agrees_with_the_order_review(self):
        plan = plan_trade({**BASE, 'entry': '1500', 'quantity': '10', 'stop': '', 'target': '1510'})
        self.assertEqual(plan['target']['charges'], review_orders(as_csv(DAY))['trades'][0]['charges'])
        self.assertIsNone(plan['stop'])
        self.assertIsNone(plan['win_rate_needed'])

    def test_target_below_charges_is_called_out(self):
        plan = plan_trade({**BASE, 'target': '501'})
        self.assertIsNone(plan['win_rate_needed'])
        self.assertIn('does not cover the charges', ' '.join(plan['text']))

    def test_bad_plans_are_explained(self):
        cases = {
            "can't hold a short overnight": {'side': 'SHORT', 'kind': 'delivery'},
            'stop must be below': {'stop': '505'}, 'target must be above': {'target': '490'},
            'stop must be above': {'side': 'SHORT', 'target': ''}, 'Quantity must be a whole': {'quantity': '1.5'},
            'Entry price must be': {'entry': ''}, 'rupees and paise': {'entry': '500.005'},
            'Trade value': {'quantity': '1', 'entry': '50', 'stop': '', 'target': ''}, 'Choose a side': {'broker': 'x'},
            'Target must be': {'target': 'NaN'},
        }
        for message, change in cases.items():
            with self.subTest(message):
                self.assertIn(message, calculate_plan({**BASE, **change})['error'])
        self.assertIn('Entry price', calculate_plan({**BASE, 'entry': '1e999999'})['error'])

    def test_local_route(self):
        app = App(port=8765, form_token='secret')
        headers = {'Host': '127.0.0.1:8765', 'Content-Type': 'multipart/form-data; boundary=b'}
        body = ''.join(f'--b\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                       for k, v in {**BASE, 'form_token': 'secret'}.items()) + '--b--\r\n'
        reply = app.handle('POST', '/guided/plan', headers, body.encode())
        self.assertEqual(json.loads(reply[2]), calculate_plan(BASE))


class CompareTests(unittest.TestCase):
    def test_same_trade_at_both_brokers(self):
        """INFY day trade: 40.8689206 at Groww and 16.0063206 at Zerodha (R23), a gap of 24.86."""
        groww, zerodha = review_orders(as_csv(DAY)), review_orders(ZERODHA.encode())
        self.assertEqual([(r['broker'], r['yours'], r['total']) for r in groww['comparison']['rows']],
                         [('Groww', True, 40.8689206), ('Zerodha', False, 16.0063206)])
        self.assertEqual([r['broker'] for r in zerodha['comparison']['rows']], ['Zerodha', 'Groww'])
        self.assertIn('₹25 less at Zerodha: ₹16 instead of ₹41', groww['comparison']['text'])
        self.assertIn('₹25 more at Groww', zerodha['comparison']['text'])
        self.assertEqual(groww['trades'][0]['charges'], 40.8689206)
        self.assertEqual(zerodha['trades'][0]['charges'], 16.0063206)

    def test_own_broker_equals_the_reviewed_charges(self):
        review = review_orders((ROOT / 'examples/groww/order-history.csv').read_bytes())
        self.assertEqual(review['comparison']['rows'][0]['total'], review['total']['charges'])


class ShareTests(unittest.TestCase):
    def test_headlines(self):
        """Gross 100: Groww charges 40.87 are 41%. A 90 loss costs 40.81, so charges are 31% of 130.81."""
        self.assertEqual(review_orders(as_csv(DAY))['share']['private']['headline'],
                         'Charges took 41% of my trading profit.')
        small = [DAY[0], row('SELL', 10, 15010, '02-11-2026 10:05 AM', 'A2')]
        self.assertEqual(review_orders(as_csv(small))['share']['private']['headline'], 'Charges wiped out my trading profit.')
        loss = review_orders(as_csv([DAY[0], row('SELL', 10, 14910, '02-11-2026 10:05 AM', 'A2')]))['share']
        self.assertEqual(loss['private']['headline'], '31% of my trading loss was charges.')
        self.assertEqual(loss['amounts']['headline'], 'I lost ₹131, of which ₹41 was charges.')

    def test_private_cards_hold_no_amounts_or_identifiers(self):
        orders = review_orders((ROOT / 'examples/groww/order-history.csv').read_bytes())
        backtest = check_trades((ROOT / 'examples/strategy/strategy-trades.csv').read_bytes())
        for result in (orders, backtest):
            self.assertNotIn('₹', json.dumps(result['share']['private'], ensure_ascii=False))
            self.assertIn('₹', json.dumps(result['share']['amounts'], ensure_ascii=False))
            for symbol in {t['symbol'] for t in result['trades']}:
                self.assertNotIn(symbol, json.dumps(result['share']))
            self.assertIn('estimated', result['share']['private']['note'])
        self.assertEqual(backtest['share']['private']['headline'], '28 of 40 backtest trades won. Verdict: fragile.')

    def test_losing_backtest_and_empty_review(self):
        card = check_trades(sheet(ONE.replace('1510', '1490')))['share']['private']
        self.assertEqual(card['headline'], '0 of 1 backtest trade won. It still loses money after charges.')
        self.assertNotIn('Loses money after charges', card['lines'])
        nothing = review_orders(as_csv(DAY[:1]))
        self.assertEqual((nothing['share'], nothing['comparison']), (None, None))


if __name__ == '__main__':
    unittest.main()
