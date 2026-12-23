"""R23: actual fills from a Groww order history. Expected money is worked by hand in each docstring."""
import io
import json
import unittest
import zipfile
from html import escape

from ai_trading_report_card.browser import review_trades
from ai_trading_report_card.contracts import InputError
from ai_trading_report_card.trades import review_orders, rupees, trades_csv
from ai_trading_report_card.webapp import App
from decimal import Decimal
from support import ROOT

HEAD = ['Stock name', 'Symbol', 'ISIN', 'Type', 'Quantity', 'Value', 'Exchange', 'Exchange Order Id',
        'Execution date and time', 'Order status']
PREAMBLE = [['Name', 'Private Person'], ['Unique Client Code', '9876543210'], [], ['Order history for stocks'], []]


def row(side, quantity, value, when, order, symbol='INFY', exchange='NSE', status='Executed'):
    return [f'{symbol} Ltd', symbol, f'ISIN-{symbol}', side, str(quantity), str(value), exchange, order, when, status]


def as_csv(rows, head=HEAD):
    quote = lambda v: '"' + v.replace('"', '""') + '"'
    return '\n'.join(','.join(map(quote, r)) for r in PREAMBLE + [head] + rows).encode()


def as_xlsx(rows, *, shared=True, first_sheet=None):
    strings = []

    def cell(r, c, value):
        ref = f'{chr(65 + c)}{r}'
        if value.replace('.', '', 1).isdigit():
            return f'<c r="{ref}"><v>{value}</v></c>'
        if not shared:
            return f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
        strings.append(value)
        return f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>'

    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    body = ''.join(f'<row r="{i}">' + ''.join(cell(i, c, v) for c, v in enumerate(r) if v) + '</row>'
                   for i, r in enumerate(PREAMBLE + [HEAD] + rows, 1) if r)
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        if first_sheet:
            z.writestr('xl/worksheets/sheet0.xml', first_sheet)
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet {ns}><sheetData>{body}</sheetData></worksheet>')
        z.writestr('xl/sharedStrings.xml', f'<sst {ns}>' + ''.join(f'<si><t>{escape(s)}</t></si>' for s in strings) + '</sst>')
    return out.getvalue()


DAY = [row('BUY', 10, 15000, '02-11-2026 09:20 AM', 'A1'), row('SELL', 10, 15100, '02-11-2026 10:05 AM', 'A2')]

ZERODHA = '''symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,order_execution_time
INFY,INE009A01021,2026-11-02,NSE,EQ,EQ,buy,false,7,1500,101,9001,2026-11-02T09:20:00
INFY,INE009A01021,2026-11-02,NSE,EQ,EQ,buy,false,3,1500,102,9001,2026-11-02T09:20:01
INFY,INE009A01021,2026-11-02,NSE,EQ,EQ,sell,false,10,1510,103,9002,2026-11-02T10:05:00
'''


class TradeReviewTests(unittest.TestCase):
    def test_same_day_trade_by_hand(self):
        """Brokerage 15 + 15.10 = 30.10. Exchange+SEBI+IPFT 0.0000317 x 30100 = 0.95417.
        GST 18% of 31.05417 = 5.5897506. STT 15100 x 0.00025 = 3.775. Stamp 15000 x 0.00003 = 0.45.
        Total 40.8689206."""
        trade, = review_orders(as_csv(DAY))['trades']
        self.assertEqual((trade['kind'], trade['side'], trade['entry_price'], trade['exit_price']),
                         ('intraday', 'LONG', 1500, 1510))
        self.assertEqual(trade['gross'], 100)
        self.assertEqual(trade['charges'], 40.8689206)
        self.assertEqual(trade['net'], 59.1310794)
        self.assertEqual(trade['entry_time'], '2026-11-02T09:20:00+05:30')

    def test_delivery_by_hand_on_bse(self):
        """Brokerage min 5 + 5 = 10. BSE+SEBI 0.0000385 x 2200 = 0.0847. GST 18% of 10.0847 = 1.815246.
        STT 0.1% x 2200 = 2.2. Stamp 1000 x 0.00015 = 0.15. DP 23.60. Total 37.849946."""
        review = review_orders(as_csv([row('BUY', 10, 1000, '02-11-2026 09:20 AM', '1', exchange='BSE'),
                                       row('SELL', 10, 1200, '04-11-2026 09:20 AM', '2', exchange='BSE')]))
        trade, = review['trades']
        self.assertEqual((trade['kind'], trade['gross'], trade['charges']), ('delivery', 200, 37.849946))
        self.assertEqual(trade['costs']['dp'], 23.6)

    def test_brokerage_cap_and_dp_floor(self):
        """0.1% of 50,000 is 50, capped at 20 an order. Delivery sales under 100 rupees pay no DP charge."""
        big = review_orders(as_csv([row('BUY', 10, 50000, '02-11-2026 09:20 AM', '1'),
                                    row('SELL', 10, 50000, '02-11-2026 09:30 AM', '2')]))
        self.assertEqual(big['trades'][0]['costs']['brokerage'], 40)
        tiny = review_orders(as_csv([row('BUY', 1, 90, '02-11-2026 09:20 AM', '1'),
                                     row('SELL', 1, 95, '03-11-2026 09:30 AM', '2')]))
        self.assertEqual(tiny['trades'][0]['costs']['dp'], 0)

    def test_xlsx_csv_and_24_hour_time_agree(self):
        expected = review_orders(as_csv(DAY))
        self.assertEqual(review_orders(as_xlsx(DAY)), expected)
        self.assertEqual(review_orders(as_xlsx(DAY, shared=False)), expected)
        cover = '<worksheet><sheetData><row r="1"><c r="A1"><v>1</v></c></row></sheetData></worksheet>'
        self.assertEqual(review_orders(as_xlsx(DAY, first_sheet=cover)), expected)
        # 2 Nov 2026 is Excel day 46328. 09:20 is 0.388888889 and 10:05 is 0.420138889 of a day.
        serial = [[*DAY[0][:8], '46328.388888889', 'Executed'], [*DAY[1][:8], '2026-11-02 10:05', 'EXECUTED']]
        self.assertEqual(review_orders(as_xlsx(serial))['trades'], expected['trades'])

    def test_short_and_newest_first_file(self):
        rows = [row('BUY', 10, 14800, '02-11-2026 11:00 AM', '2'), row('SELL', 10, 15000, '02-11-2026 09:30 AM', '1')]
        trade, = review_orders(as_csv(rows))['trades']
        self.assertEqual((trade['side'], trade['entry_price'], trade['exit_price'], trade['gross']),
                         ('SHORT', 1500, 1480, 200))

    def test_scaling_out_is_one_trade_and_a_new_round_is_another(self):
        rows = [row('BUY', 10, 1000, '02-11-2026 09:20 AM', '1'), row('SELL', 4, 440, '02-11-2026 09:40 AM', '2'),
                row('SELL', 6, 600, '02-11-2026 10:00 AM', '3'), row('BUY', 5, 500, '02-11-2026 11:00 AM', '4'),
                row('SELL', 5, 505, '02-11-2026 11:30 AM', '5')]
        trades = review_orders(as_csv(rows))['trades']
        self.assertEqual([(t['quantity'], t['gross']) for t in trades], [(10, 40), (5, 5)])

    def test_partial_fills_share_one_order_charge(self):
        """Two fills of one order: value 1,000 in total, so the 5 rupee minimum applies once a side."""
        rows = [row('BUY', 5, 500, '02-11-2026 09:20 AM', '1'), row('BUY', 5, 500, '02-11-2026 09:21 AM', '1'),
                row('SELL', 10, 1000, '02-11-2026 10:00 AM', '2')]
        trade, = review_orders(as_csv(rows))['trades']
        self.assertEqual(trade['costs']['brokerage'], 10)

    def test_same_day_first_then_oldest_delivery_lot(self):
        """Sell 15 against 10 bought today and 10 held from earlier: 10 intraday, 5 delivery, 5 still open."""
        rows = [row('BUY', 10, 900, '02-11-2026 09:20 AM', '1'), row('BUY', 10, 1000, '03-11-2026 09:20 AM', '2'),
                row('SELL', 15, 1650, '03-11-2026 10:00 AM', '3')]
        review = review_orders(as_csv(rows))
        self.assertEqual({t['kind']: (t['quantity'], t['gross']) for t in review['trades']},
                         {'intraday': (10, 100), 'delivery': (5, 100)})
        self.assertEqual(review['open'], [{'symbol': 'INFY', 'quantity': 5, 'value': 450}])
        self.assertEqual(sum(t['costs']['brokerage'] for t in review['trades']), 12.5)  # 5 + 5 + half of 5

    def test_unmatched_open_and_unexecuted_rows_are_visible_not_counted(self):
        rows = DAY + [row('SELL', 3, 900, '02-11-2026 12:00 PM', '7', symbol='TCS'),
                      row('BUY', 2, 200, '02-11-2026 12:00 PM', '8', symbol='ITC'),
                      row('BUY', 2, 'oops', '', '9', status='Cancelled')]
        review = review_orders(as_csv(rows))
        self.assertEqual(review['total']['net'], 59.1310794)
        self.assertEqual([r['symbol'] for r in review['unmatched_sales']], ['TCS'])
        self.assertEqual([r['symbol'] for r in review['open']], ['ITC'])
        self.assertEqual(review['skipped_statuses'], {'Cancelled': 1})
        none = review_orders(as_csv(rows[2:]))
        self.assertEqual((none['trades'], none['findings']), ([], []))
        self.assertIn('No closed trades', none['headline'])

    def test_sale_never_uses_a_later_buy_on_another_day(self):
        rows = [row('SELL', 1, 100, '02-11-2026 09:20 AM', '1'), row('BUY', 1, 90, '03-11-2026 09:20 AM', '2')]
        review = review_orders(as_csv(rows))
        self.assertEqual((review['trades'], len(review['open']), len(review['unmatched_sales'])), ([], 1, 1))

    def test_personal_details_never_leave_the_reader(self):
        result = review_trades(as_xlsx(DAY))
        self.assertNotIn('Private Person', json.dumps(result))
        self.assertNotIn('9876543210', json.dumps(result))
        bad = review_trades(as_csv([row('BUY', 'x', 1, '02-11-2026 09:20 AM', '1')]))
        self.assertNotIn('Private', bad['error'])

    def test_bad_input_is_explained(self):
        cases = {
            'Row 7: Quantity': as_csv([row('BUY', 1.5, 100, '02-11-2026 09:20 AM', '1')]),
            'Row 7: Value': as_csv([row('BUY', 1, 0, '02-11-2026 09:20 AM', '1')]),
            'Execution date': as_csv([row('BUY', 1, 100, '02-11-2026', '1')]),
            'Type must be': as_csv([row('HOLD', 1, 100, '02-11-2026 09:20 AM', '1')]),
            'Missing columns: Value': as_csv(DAY, head=[h if h != 'Value' else 'Amount' for h in HEAD]),
            'No order table': b'a,b\n1,2\n',
            'No executed orders': as_csv([]),
            'Could not read this Excel': b'PK\x03\x04broken',
            '.xlsx or .csv file from your broker': b'\xff\xfe\x00',
            'Choose your Groww or Zerodha': b' ',
            'locked with a password': b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 64,
            'shortened by a spreadsheet': as_csv([row('BUY', 1, 100, '02-11-2026 09:20 AM', '1.1E+15')]),
        }
        for message, data in cases.items():
            with self.subTest(message):
                self.assertIn(message, review_trades(data)['error'])
        hostile = as_xlsx(DAY, first_sheet='<!DOCTYPE x [<!ENTITY a "b">]><worksheet/>')
        with self.assertRaises(InputError):
            review_orders(hostile)

    def test_zerodha_tradebook_by_hand(self):
        """Brokerage 0.03% of 30,100 = 9.03. Exchange+SEBI+IPFT 0.95417. GST 18% of 9.98417 = 1.7971506.
        STT 3.775. Stamp 0.45. Total 16.0063206."""
        review = review_orders(ZERODHA.encode())
        trade, = review['trades']
        self.assertEqual((review['source'], trade['gross'], trade['charges']), ('Zerodha', 100, 16.0063206))
        self.assertIn('Zerodha rates', review['disclosures'][0])
        self.assertIn('Groww rates', review_orders(as_csv(DAY))['disclosures'][0])
        spaced = ZERODHA.replace('trade_type', 'Trade Type').replace('order_execution_time', 'Order Execution Time')
        self.assertEqual(review_orders(('Client ID,AB1234\n\n' + spaced).encode())['trades'], review['trades'])

    def test_zerodha_delivery_by_hand(self):
        """No brokerage. Value 1,000 + 1,200: venue 0.0000317 x 2200 = 0.06974, GST 0.0125532, STT 2.2, stamp 0.15,
        DP 13 + 18% = 15.34. Total 17.7722932."""
        rows = ZERODHA.replace('7,1500,', '7,100,').replace('3,1500,', '3,100,').replace('10,1510,', '10,120,')
        trade, = review_orders(rows.replace('2026-11-02T10:05', '2026-11-04T10:05').encode())['trades']
        self.assertEqual((trade['kind'], trade['costs']['brokerage'], trade['charges']), ('delivery', 0, 17.7722932))

    def test_zerodha_futures_and_options_are_refused(self):
        self.assertIn('not an equity trade', review_trades(ZERODHA.replace(',EQ,EQ,buy', ',FO,,buy', 1).encode())['error'])

    def test_repeated_rows_and_possible_split_warn(self):
        self.assertIn('repeat', review_orders(as_csv(DAY + DAY[:1]))['warnings'][0])
        split = review_orders(as_csv([row('BUY', 1, 1000, '02-11-2026 09:20 AM', '1'),
                                      row('SELL', 1, 500, '04-11-2026 09:20 AM', '2')]))
        self.assertIn('split or bonus', split['warnings'][0])

    def test_example_totals_reconcile(self):
        data = (ROOT / 'examples/groww/order-history.csv').read_bytes()
        review = review_orders(data)
        self.assertEqual(review, review_orders(data))
        total = review['total']
        self.assertGreaterEqual(total['trades'], 20)
        self.assertAlmostEqual(total['gross'] - total['charges'], total['net'], 6)
        self.assertAlmostEqual(sum(total['costs'].values()), total['charges'], 6)
        self.assertAlmostEqual(review['curve'][-1]['net'], total['net'], 6)
        for rows in review['groups'].values():
            self.assertEqual(sum(r['trades'] for r in rows), total['trades'])
            self.assertAlmostEqual(sum(r['net'] for r in rows), total['net'], 5)
        self.assertEqual(len(trades_csv(review).splitlines()), total['trades'] + 1)

    def test_spreadsheet_formula_symbols_are_neutralized(self):
        review = review_orders(as_csv([[*r[:1], '=1+1', *r[2:]] for r in DAY]))
        self.assertIn("\n'=1+1,", trades_csv(review))

    def test_rupee_text(self):
        self.assertEqual([rupees(Decimal(v)) for v in ('0', '-0.4', '999', '-1234567.5', '100000')],
                         ['₹0', '₹0', '₹999', '−₹12,34,568', '₹1,00,000'])

    def test_local_route_uses_the_same_review_and_token(self):
        app = App(port=8765, form_token='secret')
        headers = {'Host': '127.0.0.1:8765', 'Content-Type': 'multipart/form-data; boundary=b'}
        part = lambda name, data, extra='': (f'--b\r\nContent-Disposition: form-data; name="{name}"{extra}\r\n\r\n'
                                             .encode() + data + b'\r\n')
        upload = part('orders', as_xlsx(DAY), '; filename="orders.xlsx"')
        ok = app.handle('POST', '/guided/trades', headers, part('form_token', b'secret') + upload + b'--b--\r\n')
        self.assertEqual(json.loads(ok[2]), review_trades(as_xlsx(DAY)))
        self.assertEqual(app.handle('POST', '/guided/trades', headers, upload + b'--b--\r\n')[0], 403)


if __name__ == '__main__':
    unittest.main()
