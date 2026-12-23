"""R24: trust checks on a backtest trade list. Expected values are worked by hand."""
import json
import unittest
from decimal import Decimal

from ai_trading_report_card.browser import check_backtest
from ai_trading_report_card.trust import _checks, _priced, _verdict, check_trades, luck, read_trades
from ai_trading_report_card.trades import _stats
from ai_trading_report_card.webapp import App
from support import ROOT
from test_trades import as_xlsx

HEAD = 'Symbol,Side,Quantity,Entry time,Entry price,Exit time,Exit price'
ONE = 'INFY,BUY,10,2026-11-02 09:20,1500,2026-11-02 10:05,1510'


def sheet(*rows, head=HEAD):
    return '\n'.join((head, *rows)).encode()


def judge(nets, turnover=0):
    """Checks for known net results, bypassing prices."""
    trades = [{'net': Decimal(n), 'gross': Decimal(n), 'charges': Decimal(0), 'turnover': Decimal(turnover)} for n in nets]
    total = _stats(trades)
    checks = _checks(trades, total, 1)[0]
    return {c['id']: c['status'] for c in checks}, _verdict(checks, total)[1]


class TrustTests(unittest.TestCase):
    def test_money_matches_the_order_review_rate_card(self):
        """Same trade and hand calculation as test_trades.test_same_day_trade_by_hand."""
        trade, = check_trades(sheet(ONE))['trades']
        self.assertEqual((trade['gross'], trade['charges'], trade['net'], trade['kind']),
                         (100, 40.8689206, 59.1310794, 'intraday'))

    def test_zerodha_charges_option(self):
        """Same hand calculation as test_trades.test_zerodha_tradebook_by_hand."""
        result = check_trades(sheet(ONE), 1, 'zerodha')
        self.assertEqual((result['broker'], result['trades'][0]['charges']), ('Zerodha', 16.0063206))
        self.assertIn('Choose Groww or Zerodha', check_backtest(sheet(ONE), 1, 'other')['error'])

    def test_short_dates_only_and_overnight_warning(self):
        """Short 10 from 100 to 90 earns 100. A day apart it is delivery and cannot be carried."""
        result = check_trades(sheet('INFY,SHORT,10,02/11/2026,100,03/11/2026,90'))
        self.assertEqual((result['trades'][0]['gross'], result['trades'][0]['kind']), (100, 'delivery'))
        self.assertIn('1 short trade stayed open overnight', result['warnings'][0])
        self.assertEqual(check_trades(sheet(ONE))['warnings'], [])

    def test_luck_by_hand(self):
        """9 of 32 sign patterns reach 10 (listed in R24). Three versions: 1 - 0.71875^3."""
        nets = [Decimal(n) for n in (2, 3, -6, 1, 10)]
        self.assertEqual(luck(nets), 9 / 32)
        self.assertAlmostEqual(luck(nets, 3), 1 - 0.71875 ** 3, 12)
        self.assertEqual(luck([Decimal(1)]), 0.5)
        self.assertEqual(luck([Decimal(0)] * 20), 1.0)
        # 16 trades: total 8, root of summed squares 4, so z = 2 and the upper tail is 2.275%.
        self.assertAlmostEqual(luck([Decimal(1)] * 12 + [Decimal(-1)] * 4), 0.0227501, 6)

    def test_slippage_by_hand(self):
        """Traded value 15,000 + 15,100 = 30,100, so 0.05% a side costs 15.05 and 0.10% costs 30.10."""
        rows = check_trades(sheet(ONE))['slippage']
        self.assertEqual([r['net'] for r in rows], [59.1310794, 44.0810794, 29.0310794, -1.0689206])

    def test_thresholds(self):
        steady = [10, -5] * 50
        checks, verdict = judge(steady)
        self.assertEqual((set(checks.values()), verdict), ({'pass'}, 'Passed these checks.'))
        self.assertEqual([judge([10, -5] * n)[0]['sample'] for n in (14, 15, 49, 50)], ['fail', 'warn', 'warn', 'pass'])
        self.assertEqual(judge([10, -5] * 20)[1], 'Promising, with gaps.')
        self.assertEqual(judge([10, -5] * 5)[1], 'Not enough evidence.')
        checks, verdict = judge([1000] + [-1] * 60)
        self.assertEqual((checks['concentration'], checks['time'], verdict), ('fail', 'fail', 'Fragile.'))
        self.assertEqual(judge([-10] * 20 + [30] * 20)[0]['time'], 'warn')
        self.assertIn('loses money', judge([-1] * 40)[1])
        # Net 250 over 100 trades. Turnover 6,000 each: 0.05% costs 300. Turnover 3,000: 150, then 300 at 0.10%.
        self.assertEqual([judge(steady, t)[0]['slippage'] for t in (6000, 3000, 2000)], ['fail', 'warn', 'pass'])

    def test_five_percent_rounds_up(self):
        """41 trades: 5% is 2.05, so three best trades are removed."""
        rows = [ONE] * 41
        self.assertEqual(check_trades(sheet(*rows))['without_best']['removed'], 3)
        self.assertEqual(check_trades(sheet(*rows[:20]))['without_best']['removed'], 1)

    def test_common_headers_xlsx_and_order_do_not_matter(self):
        expected = check_trades(sheet(ONE))
        renamed = 'Stock,Direction,Qty,Entry Date,Entry,Exit Date,Exit'
        self.assertEqual(check_trades(sheet(ONE.replace('BUY', 'Long'), head=renamed))['total'], expected['total'])
        two = ONE.replace('11-02', '11-03')
        self.assertEqual(check_trades(sheet(ONE, two))['total'], check_trades(sheet(two, ONE))['total'])
        self.assertIn('Missing columns', check_backtest(as_xlsx([]))['error'])  # a Groww order file, not a trade list

    def test_bad_input_is_explained(self):
        cases = {
            'option or future': sheet(ONE, 'NIFTY 24150CE,BUY,65,2026-11-02,10,2026-11-02,11'),
            'Row 2: exit is before entry': sheet('INFY,BUY,1,2026-11-02 10:00,10,2026-11-02 09:00,11'),
            'side must be': sheet('INFY,HOLD,1,2026-11-02,10,2026-11-02,11'),
            'quantity must be a whole': sheet('INFY,BUY,1.5,2026-11-02,10,2026-11-02,11'),
            'exit price must be': sheet('INFY,BUY,1,2026-11-02,10,2026-11-02,-1'),
            'entry time must look': sheet('INFY,BUY,1,soon,10,2026-11-02,11'),
            'Missing columns: exit price': sheet('INFY,BUY,1,2026-11-02,10,2026-11-02', head=HEAD.rsplit(',', 1)[0]),
            'Two columns': sheet(ONE + ',1', head=HEAD + ',Exit'),
            'no trades': sheet(),
            'No trade list': b'hello\nworld',
            'Choose your backtest': b'',
        }
        for message, data in cases.items():
            with self.subTest(message):
                self.assertIn(message, check_backtest(data)['error'])
        for versions in ('0', 'x', '10001', '-1', '1.5'):
            self.assertIn('Versions tried', check_backtest(sheet(ONE), versions)['error'])

    def test_stock_names_are_not_mistaken_for_options(self):
        rows = [ONE.replace('INFY', name) for name in ('RELIANCE', 'PEL', 'CEATLTD', 'FINCABLES', '3MINDIA', 'M&M')]
        self.assertEqual(len(read_trades(sheet(*rows))), 6)

    def test_example_reconciles(self):
        data = (ROOT / 'examples/strategy/strategy-trades.csv').read_bytes()
        result = check_trades(data)
        self.assertEqual(result, check_trades(data))
        self.assertEqual(len(result['checks']), 6)
        self.assertEqual(result['slippage'][0]['net'], result['total']['net'])
        self.assertAlmostEqual(result['curve'][-1]['net'], result['total']['net'], 6)
        self.assertGreater(check_trades(data, 20)['luck'], result['luck'])

    def test_local_route(self):
        app = App(port=8765, form_token='secret')
        headers = {'Host': '127.0.0.1:8765', 'Content-Type': 'multipart/form-data; boundary=b'}
        part = lambda name, data, extra='': (f'--b\r\nContent-Disposition: form-data; name="{name}"{extra}\r\n\r\n'
                                             .encode() + data + b'\r\n')
        body = part('form_token', b'secret') + part('versions', b'3') + part('orders', sheet(ONE), '; filename="t.csv"')
        reply = app.handle('POST', '/guided/backtest', headers, body + b'--b--\r\n')
        self.assertEqual(json.loads(reply[2]), check_backtest(sheet(ONE), 3))


if __name__ == '__main__':
    unittest.main()
