"""R28 IPO notes and the 2026-12-23 security fixes. Expected money is worked by hand."""
import io
import json
import unittest
from unittest import mock
from urllib.request import Request
import zipfile

from ai_trading_report_card.browser import check_ipo, review_trades
from ai_trading_report_card.ipo import review_ipo
from ai_trading_report_card.sources import groww
from ai_trading_report_card.webapp import App
from support import ROOT

FULL = dict(board='mainboard', broker='groww', price='142', lot='105', revenue='500', revenue_before='400', profit='50',
            profit_before='30', cash='20', net_worth='250', roce='18', debt='300', issue='600', ofs='350', shares='5',
            peer_pe='12', qib='0.8', individual='6.5', funds='on')


def points(**change):
    return {p['id']: p for p in review_ipo({**FULL, **change})['points']}


class IpoTests(unittest.TestCase):
    def test_worked_example(self):
        """P/E = 5 crore x 142 / 50 crore = 14.2, 18% above 12. ROE = 50/250 = 20%. OFS = 350/600 = 58%."""
        review = review_ipo(FULL)
        got = {p['id']: p['status'] for p in review['points']}
        self.assertEqual(got, dict(revenue='noted', profit='look', cash='look', returns='noted', debt='look', ofs='look',
                                   valuation='look', qib='look', promoters='open', funds='noted', risks='open'))
        self.assertEqual((review['pe'], review['company_value_crore']), (14.2, 710))
        self.assertEqual(review['headline'], '9 of 11 points covered. 6 to look into.')
        text = {p['id']: p['text'] for p in review['points']}
        for key, part in (('revenue', 'grew 25%'), ('profit', 'grew 67%'), ('cash', '40% of profit'), ('returns', 'about 20%'),
                          ('debt', '1.20 times'), ('ofs', '58%'), ('valuation', '18% above')):
            self.assertIn(part, text[key])

    def test_selling_charges_by_hand(self):
        """Sell 105 at 142 = 14,910. Brokerage 14.91, venue 0.472647, GST 2.76887646, STT 14.91, DP 23.60."""
        rows = {r['move']: r for r in review_ipo(FULL)['listing']}
        self.assertEqual(rows[0]['charges'], 56.66152346)
        self.assertEqual((rows[-20]['gross'], rows[10]['gross']), (-2982, 1491))
        # Zerodha: no brokerage. Venue 0.472647, GST 0.08507646, STT 14.91, DP 15.34.
        self.assertEqual({r['move']: r for r in review_ipo({**FULL, 'broker': 'zerodha'})['listing']}[0]['charges'], 30.80772346)

    def test_nothing_is_assumed_when_numbers_are_missing(self):
        review = review_ipo(dict(board='mainboard', broker='groww', price='142', lot='105'))
        self.assertEqual(review['counts'], {'look': 0, 'noted': 0, 'open': 11})
        self.assertEqual((review['pe'], review['chance'], review['headline']), (None, None, '0 of 11 points covered.'))

    def test_losses_and_edges(self):
        loss = points(profit='-5')
        self.assertIn('no P/E', loss['valuation']['text'])
        self.assertEqual(loss['profit']['status'], 'look')
        self.assertIn('from a loss to a profit', points(profit_before='-3')['profit']['text'])
        self.assertIn('not positive', points(net_worth='-10')['returns']['text'])
        self.assertIn('no positive net worth', points(net_worth='-10')['debt']['text'])
        self.assertIn('used up cash', points(cash='-1')['cash']['text'])
        self.assertIn('All the money goes to the company', points(ofs='0')['ofs']['text'])
        self.assertIn('None of the money', points(ofs='600')['ofs']['text'])
        self.assertEqual(points(debt='0')['debt']['status'], 'noted')

    def test_application_size_and_chance(self):
        self.assertEqual(review_ipo(FULL)['application'], {'quantity': 105, 'amount': 14910, 'lots': 1})
        sme = review_ipo({**FULL, 'board': 'sme', 'price': '108', 'lot': '1200'})
        self.assertEqual(sme['application'], {'quantity': 2400, 'amount': 259200, 'lots': 2})
        self.assertIn('about 1 in 6.5 for each', sme['chance'])
        self.assertIn('somewhat better', review_ipo(FULL)['chance'])
        self.assertIn('Not oversubscribed', review_ipo({**FULL, 'individual': '0.4'})['chance'])

    def test_bad_input_is_explained(self):
        for message, change in {'Enter the issue price': {'price': ''}, 'Lot size must be a whole': {'lot': '1.5'},
                                'larger than the total': {'ofs': '601'}, 'more than ₹2 lakh. Check': {'board': 'sme'},
                                "can't cost more than": {'lot': '5000'}, 'Latest profit must be': {'profit': 'NaN'},
                                'Net worth must be': {'net_worth': '1e99'}, 'Borrowings must be': {'debt': '-1'},
                                'Choose the type': {'board': 'x'}}.items():
            with self.subTest(message):
                self.assertIn(message, check_ipo({**FULL, **change})['error'])

    def test_no_grey_market_figure_or_verdict(self):
        review = review_ipo({**FULL, 'gmp': '50'})
        self.assertEqual(review, review_ipo(FULL))
        words = json.dumps([review['headline'], review['points'], review['chance']]).lower()
        for banned in ('gmp', 'grey', 'subscribe', 'avoid', 'recommend', 'apply for this'):
            self.assertNotIn(banned, words)
        self.assertIn('not a rating or advice', review['disclosures'][0])

    def test_local_route(self):
        app = App(port=8765, form_token='secret')
        body = ''.join(f'--b\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                       for k, v in {**FULL, 'form_token': 'secret'}.items()) + '--b--\r\n'
        reply = app.handle('POST', '/guided/ipo', {'Host': '127.0.0.1:8765', 'Content-Type':
                                                   'multipart/form-data; boundary=b'}, body.encode())
        self.assertEqual(json.loads(reply[2]), check_ipo(FULL))


def workbook(sheet):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('xl/worksheets/sheet1.xml', sheet)
    return out.getvalue()


class SecurityFixTests(unittest.TestCase):
    def test_groww_token_never_follows_a_redirect(self):
        request = Request(groww.BASE_URL, headers={'Authorization': 'Bearer secret'})
        self.assertIsNone(groww._NoRedirect().redirect_request(request, None, 302, 'Found', {}, 'https://elsewhere.example/'))
        opener = mock.MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = b'x' * (groww.MAX_RESPONSE + 1)
        with mock.patch.object(groww, 'build_opener', return_value=opener) as build:
            with self.assertRaisesRegex(groww.GrowwError, 'larger than expected'):
                groww.default_transport('GET', groww.BASE_URL, {}, 1)
        build.assert_called_once_with(groww._NoRedirect)

    def test_small_spreadsheets_cannot_demand_huge_tables(self):
        self.assertIn('far outside', review_trades(workbook('<worksheet><row><c r="XFD1"><v>1</v></c></row></worksheet>'))['error'])
        with mock.patch('ai_trading_report_card.trades.MAX_CELLS', 100):
            self.assertIn('too many cells', review_trades(workbook('<worksheet>' + '<row><c r="Z1"><v>1</v></c></row>' * 5
                                                                   + '</worksheet>'))['error'])

    def test_other_encodings_cannot_hide_a_doctype(self):
        self.assertIn('unsupported content', review_trades(workbook('<!DOCTYPE a><worksheet/>'.encode('utf-16')))['error'])

    def test_deploy_key_is_only_given_to_steps_that_use_it(self):
        text = (ROOT / '.github/workflows/deploy.yml').read_text()
        job, steps = text.split('  deploy:\n')[1].split('    steps:\n')
        self.assertNotIn('${{ secrets.', job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        for step in steps.split('      - ')[1:]:
            if step.startswith('uses:') or 'npm install' in step:
                self.assertNotIn('${{ secrets.', step)
        for name in ('ci.yml', 'deploy.yml'):
            for line in (ROOT / '.github/workflows' / name).read_text().splitlines():
                if 'uses:' in line:
                    self.assertRegex(line, r'uses: actions/[a-z-]+@[0-9a-f]{40} # v\d+')


if __name__ == '__main__':
    unittest.main()
