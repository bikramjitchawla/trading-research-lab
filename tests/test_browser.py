"""R15: hosted static browser app. Python entry point and build output are tested offline;
the in-browser Pyodide run is checked manually (it needs the runtime download)."""

import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

from ai_trading_report_card import mcp_server
from ai_trading_report_card.__main__ import main
from ai_trading_report_card.browser import evaluate_paths, evaluate_texts
from ai_trading_report_card.webapp import FORM_DEFAULTS
from support import EXAMPLES, ROOT

SPEC_CSP = ("default-src 'none'; script-src 'self' https://cdn.jsdelivr.net/npm/pyodide@0.29.0/ 'wasm-unsafe-eval'; "
            "connect-src 'self' https://cdn.jsdelivr.net/npm/pyodide@0.29.0/ https://cdn.jsdelivr.net/pyodide/v0.29.0/full/; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data: blob:; "
            "frame-src 'self' blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
SHIPPED_PY = {'__init__.py', 'contracts.py', 'numeric.py', 'engine.py', 'metrics.py', 'report.py', 'webapp.py',
              'browser.py', 'trades.py', 'trust.py', 'plan.py', 'ipo.py', 'ipo_pdf.py',
              'vendor/pypdf-7.4.2-py3-none-any.whl', 'development-stage.json'}


def example(name):
    return (EXAMPLES / name).read_bytes()


def cli_outputs():
    with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
        out = Path(temp) / 'o'
        assert main(['evaluate', '--decisions', str(EXAMPLES / 'decisions.jsonl'), '--candles',
                     str(EXAMPLES / 'candles.csv'), '--config', str(EXAMPLES / 'config.json'),
                     '--output', str(out)]) == 0
        return {name: (out / name).read_text() for name in ('ledger.json', 'summary.json', 'manifest.json')}


class BrowserEntryPointTests(unittest.TestCase):
    def test_same_results_as_cli(self):
        result = evaluate_texts(example('decisions.jsonl'), example('candles.csv'), example('config.json'))
        self.assertTrue(result['ok'], result.get('error'))
        cli = cli_outputs()
        self.assertEqual(result['files']['ledger.json'], cli['ledger.json'])
        self.assertEqual(result['files']['summary.json'], cli['summary.json'])
        manifest, cli_manifest = json.loads(result['files']['manifest.json']), json.loads(cli['manifest.json'])
        self.assertEqual(manifest['input_sha256'], cli_manifest['input_sha256'])
        self.assertEqual((manifest['runtime'], manifest['candles_source']), ('browser', 'upload'))
        self.assertEqual(set(result['files']), {'report.html', 'ledger.json', 'summary.json', 'manifest.json',
                                                'config.json', 'decisions.jsonl', 'candles.csv'})
        self.assertIn('Report Card', result['files']['report.html'])
        self.assertEqual(result['summary']['by_rule']['fixed'], {'decisions': 3, 'completed': 2, 'net_pnl': -4,
                                                                 'win_rate': 0})
        json.dumps(result)  # the whole result must cross into JavaScript as plain data

    def test_text_input_and_form_config(self):
        form = {**FORM_DEFAULTS, 'session_close': '09:30', 'flat_per_order': '1', 'rule_fixed': 'on',
                'rule_breakeven': ''}
        result = evaluate_texts(example('decisions.jsonl').decode(), example('candles.csv').decode(), form=form)
        self.assertTrue(result['ok'], result.get('error'))
        self.assertEqual(list(result['summary']['by_rule']), ['fixed'])
        self.assertEqual(result['summary']['by_rule']['fixed']['net_pnl'], -4)

    def test_errors_are_returned_not_raised(self):
        bad = example('decisions.jsonl').replace(b'"stop": 98', b'"stop": -1')
        cases = {
            'invalid stop': (bad, example('candles.csv'), example('config.json'), None, "'stop'"),
            'empty decisions': (b'', example('candles.csv'), example('config.json'), None, 'decisions file'),
            'empty candles': (example('decisions.jsonl'), b'  ', example('config.json'), None, 'candles'),
            'no config': (example('decisions.jsonl'), example('candles.csv'), None, None, 'config'),
            'bad form': (example('decisions.jsonl'), example('candles.csv'), None,
                         {**FORM_DEFAULTS, 'bar_minutes': 'x', 'rule_fixed': 'on'}, 'Bar size'),
            'wrong type': (123, example('candles.csv'), example('config.json'), None, 'expected file contents'),
        }
        for label, (d, c, cfg, form, needle) in cases.items():
            with self.subTest(label):
                result = evaluate_texts(d, c, cfg, form)
                self.assertFalse(result['ok'])
                self.assertIn(needle, result['error'])
                self.assertNotIn('files', result)

    def test_temp_directory_removed_even_on_error(self):
        made = []
        real = tempfile.mkdtemp
        with mock.patch('ai_trading_report_card.browser.tempfile.mkdtemp',
                        side_effect=lambda **kw: made.append(real(**kw)) or made[-1]):
            evaluate_texts(example('decisions.jsonl'), example('candles.csv'), example('config.json'))
            evaluate_texts(example('decisions.jsonl'), b'symbol,time\nbad', example('config.json'))
        self.assertEqual(len(made), 2)
        for path in made:
            self.assertFalse(Path(path).exists(), path)

    def test_evaluate_paths_reads_files_and_reports_missing(self):
        result = evaluate_paths(EXAMPLES / 'decisions.jsonl', EXAMPLES / 'candles.csv', EXAMPLES / 'config.json')
        self.assertTrue(result['ok'])
        missing = evaluate_paths(EXAMPLES / 'nope.jsonl', EXAMPLES / 'candles.csv', EXAMPLES / 'config.json')
        self.assertFalse(missing['ok'])
        self.assertIn('Could not read', missing['error'])

    def test_browser_module_has_no_network_imports(self):
        import ast
        tree = ast.parse((ROOT / 'src/ai_trading_report_card/browser.py').read_text())
        names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {n.module or '' for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        for forbidden in ('urllib', 'http', 'socket', 'ssl', 'sources'):
            self.assertFalse(any(forbidden in name for name in names), names)


class BuildTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('build_web', ROOT / 'scripts/build_web.py')
        self.build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.build)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / 'site'

    def run_build(self, out=None):
        with contextlib.redirect_stdout(io.StringIO()):
            return self.build.main(['--out', str(out or self.out)])

    def tree(self, root):
        return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob('*')) if p.is_file()}

    def test_ships_exactly_the_expected_files(self):
        self.assertEqual(self.run_build(), 0)
        files = set(self.tree(self.out))
        expected = {'index.html', '404.html', 'app.js', 'theme.js', 'try.js', 'keep.json', 'icon.svg', 'og.png', 'fonts/ibm-plex-sans-latin.woff2',
                    'fonts/ibm-plex-sans-latin-ext.woff2', 'fonts/OFL.txt', 'py/manifest.json', self.build.MARKER}
        expected |= {f'py/ai_trading_report_card/{n}' for n in SHIPPED_PY}
        expected |= {f'examples/{n}' for n in ('decisions.jsonl', 'candles.csv', 'config.json', 'order-history.csv',
                                               'strategy-trades.csv')}
        expected |= {'try.js', 'page.css', 'robots.txt', 'sitemap.xml', 'ipo.html', 'learn.html', 'groww-charges-calculator.html', 'zerodha-charges-calculator.html',
                     'groww-vs-zerodha-charges.html'}
        expected |= {f'learn/{name}.html' for name in ('what-a-share-trade-costs', 'breakeven-and-trade-size', 'win-rate-and-average-win',
                     'stop-loss-gaps-and-slippage', 'how-to-read-a-backtest', 'how-to-read-an-ipo-document', 'glossary')}
        self.assertEqual(files, expected)
        self.assertFalse(any('sources' in f or 'groww' in f.lower() or 'test' in f for f in files if not f.endswith('.html')))  # page names may contain these words

    def test_home_sliders_match_the_calculator(self):
        spec = importlib.util.spec_from_file_location('make_keep', ROOT / 'scripts/make_keep.py')
        keep = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(keep)
        text = (ROOT / 'web/keep.json').read_text()
        self.assertEqual(text, keep.text(), 'run python3 scripts/make_keep.py')
        table = json.loads(text)
        cells = table['results']['groww']['intraday']
        # Hand-checked: 100 shares, 250 to 252. Then 20 shares, 250 to 250.50.
        self.assertEqual((table['values'][2], table['rises'][2]), (25000, 0.8))
        self.assertEqual([cells[2][2][k] for k in ('gross', 'charges', 'net', 'share')], [200, 56.13, 143.87, 28])
        self.assertEqual([cells[0][0][k] for k in ('gross', 'charges', 'net')], [10, 13.59, -3.59])
        page = (ROOT / 'web/index.html').read_text()
        self.assertIn('max="6" value="2"', page)
        self.assertIn('max="7" value="2"', page)
        self.assertEqual((len(table['values']), len(table['rises'])), (7, 8))

    def test_manifest_hashes_match_shipped_files(self):
        self.run_build()
        manifest = json.loads((self.out / 'py/manifest.json').read_text())
        self.assertEqual({f['path'].removeprefix('ai_trading_report_card/') for f in manifest['files']}, SHIPPED_PY)
        for entry in manifest['files']:
            data = (self.out / 'py' / entry['path']).read_bytes()
            self.assertEqual(entry['sha256'], hashlib.sha256(data).hexdigest(), entry['path'])
            self.assertEqual(data, (ROOT / 'src' / entry['path']).read_bytes())

    def test_build_is_deterministic_and_rebuildable(self):
        self.run_build()
        first = self.tree(self.out)
        self.run_build()
        self.assertEqual(first, self.tree(self.out))

    def test_refuses_to_clobber_foreign_or_source_directories(self):
        foreign = Path(self.temp.name) / 'mine'
        foreign.mkdir()
        (foreign / 'keep.txt').write_text('important')
        for target in (foreign, ROOT, ROOT / 'web', ROOT / 'src'):
            with self.subTest(target=str(target)):
                with self.assertRaises(SystemExit):
                    self.run_build(target)
        self.assertEqual((foreign / 'keep.txt').read_text(), 'important')

    def test_page_runtime_pin_integrity_and_csp(self):
        self.run_build()
        page = (self.out / 'index.html').read_text()
        app = (self.out / 'app.js').read_text()
        scripts = re.findall(r'<script\b[^>]*>', page)
        self.assertEqual(len(scripts), 4)
        self.assertEqual(scripts.pop(0), '<script src="theme.js">')  # before the styles, so nothing flashes
        self.assertLess(page.index('src="theme.js"'), page.index('<style>'))
        self.assertRegex(scripts[0], r'src="https://cdn\.jsdelivr\.net/npm/pyodide@0\.29\.0/pyodide\.js"')
        self.assertRegex(scripts[0], r'integrity="sha384-[A-Za-z0-9+/=]{64}"')
        self.assertIn('crossorigin="anonymous"', scripts[0])
        self.assertEqual(scripts[1:], ['<script src="try.js">', '<script src="app.js">'])  # app.js uses try.js's helpers
        self.assertNotRegex(page, r'<script>\s*\S')  # no inline script
        self.assertIn('https://cdn.jsdelivr.net/npm/pyodide@0.29.0/', app)
        # Every runtime file is pinned, and anything else from another site is refused.
        self.assertEqual(set(re.findall(r'"(py[\w.-]+)": "sha384-[A-Za-z0-9+/]{64}"', app)),
                         {'pyodide.asm.js', 'pyodide.asm.wasm', 'python_stdlib.zip', 'pyodide-lock.json'})
        self.assertIn('Refusing to load an unverified file', app)
        meta_csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', page).group(1)
        self.assertEqual(meta_csp + "; frame-ancestors 'none'", SPEC_CSP)  # meta cannot carry frame-ancestors
        self.assertIn('sandbox', re.search(r'<iframe[^>]*>', page).group(0))
        self.assertNotRegex(re.search(r'<iframe[^>]*>', page).group(0), r'allow-')

    def test_home_page_example_matches_the_calculator(self):
        """The opening claim is fixed text, so it must equal what the calculator says."""
        from decimal import Decimal
        from ai_trading_report_card.plan import plan_trade
        page = (ROOT / 'web/index.html').read_text()
        target = plan_trade({'side': 'BUY', 'kind': 'intraday', 'broker': 'groww', 'entry': '250', 'quantity': '100',
                             'target': '252'})['target']
        self.assertEqual(Decimal(str(target['net'])).quantize(Decimal('0.01')), Decimal('143.87'))
        share = 100 * Decimal(str(target['charges'])) / Decimal(str(target['gross']))
        bar = page[page.index('id="try-chart"'):page.index('<form id="try-form"')]
        for width, part in zip(re.findall(r'width:([\d.]+)%', bar), (100 - share, share), strict=True):
            self.assertAlmostEqual(float(width), float(part), 2)
        self.assertIn('You keep ₹143.87. Charges take ₹56.13.', bar)
        for text in ('class="pos">₹143.87</b>', 'Charges take 28% of your ₹200 gain.', 'Brokerage ₹40.00, taxes and fees ₹16.13.'):
            self.assertIn(text, page)

    def assert_steps(self, part, total, digits=0):
        """The drawn steps start at the result before charges, lose each charge and end at the result after them."""
        money = lambda n: ('−' if n < 0 else '') + f'₹{abs(n):,.{digits}f}'
        costs = [total['costs'][k] for k in ('brokerage', 'taxes', 'dp') if total['costs'][k] > 0]
        amounts = [total['gross'], *(-c for c in costs), total['net']]
        self.assertEqual(re.findall(r'</div><b[^>]*>(.*?)</b><small>', part), [money(n) for n in amounts])
        levels = [total['gross']]
        for cost in costs:
            levels.append(levels[-1] - cost)
        self.assertAlmostEqual(levels[-1], total['net'], 5)
        spans = [(0, levels[0]), *zip(levels, levels[1:]), (0, levels[-1])]
        high, low = max(0, *levels), min(0, *levels)
        drawn = [(float(a), float(b)) for a, b in re.findall(r'<i class="\w+" style="top:([\d.]+)%;height:([\d.]+)%"', part)]
        self.assertEqual(len(drawn), len(spans))
        for (top, height), (a, b) in zip(drawn, spans):
            self.assertAlmostEqual(top, (high - max(a, b)) * 100 / (high - low), delta=.06)
            self.assertAlmostEqual(height, abs(a - b) * 100 / (high - low), delta=.06)

    def test_home_page_sample_report_matches_the_sample_file(self):
        from ai_trading_report_card.trades import review_orders
        page = (ROOT / 'web/index.html').read_text()
        sheet = page[page.index('<div class="overview">'):page.index('<div class="insights">')]
        review = review_orders((ROOT / 'examples/groww/order-history.csv').read_bytes())
        total = review['total']
        money = lambda n: ('−' if round(n) < 0 else '') + f'₹{abs(round(n)):,}'
        self.assert_steps(sheet[:sheet.index('Running total')], total)
        slots, across = review['groups']['Entry time'], sheet[sheet.index('<div class="across">'):]
        self.assertEqual(re.findall(r'<span>(.*?)</span>', across), [g['label'] for g in slots])
        self.assertEqual(re.findall(r'<b class="\w+">(.*?)</b>', across), [money(g['net']) for g in slots])
        widths = [float(w) for w in re.findall(r'width:([\d.]+)%', across)]
        reach = max(0, *(g['net'] for g in slots)) - min(0, *(g['net'] for g in slots))
        for width, g in zip(widths, slots, strict=True):
            self.assertAlmostEqual(width, abs(g['net']) * 100 / reach, delta=.06)
        # The line has one point per trade and falls as far as the result does on the printed scale.
        heights = [float(y) for y in re.findall(r'[ML][\d.]+ ([\d.]+)', re.search(r'class="line" d="([^"]+)"', sheet).group(1))]
        self.assertEqual(len(heights), total['trades'] + 1)
        insights = page[page.index('<div class="insights">'):page.index('<div class="brokers">')]
        self.assertEqual(re.findall(r'<h3>(.*?)</h3><p>(.*?)</p>', insights), [(f['title'], f['text']) for f in review['findings']])
        brokers = page[page.index('<div class="brokers">'):page.index('</figure>')]
        rows = review['comparison']['rows']
        self.assertIn(review['comparison']['text'], brokers)
        self.assertEqual(re.findall(r'<td>(.*?)</td>', brokers), [cell for row in rows for cell in (
            row['broker'], money(row['total']), money(row['brokerage']), money(row['dp']), money(row['taxes']))])
        self.assertEqual(re.findall(r'<b>(.*?)</b>', brokers), [money(row['total']) for row in rows])
        zero, five = (float(y) for y in re.findall(r'<span style="top:([\d.]+)%', sheet)[:2])
        for height, point in zip(heights[1:], review['curve']):
            self.assertAlmostEqual(-500 * (height - zero) / (five - zero), point['net'], delta=2)

    def test_home_page_tool_cards_match_the_tools(self):
        from ai_trading_report_card.plan import plan_trade
        from ai_trading_report_card.trust import check_trades
        page = (ROOT / 'web/index.html').read_text()
        plan = plan_trade({'side': 'BUY', 'kind': 'intraday', 'broker': 'groww', 'entry': '500', 'quantity': '20',
                           'stop': '495', 'target': '510'})
        rail = page[page.index('<div class="rail"'):page.index('id="my-plan"')]
        self.assertEqual(re.findall(r'<b>₹(.*?)</b>', rail), ['495', '500', f"{plan['breakeven']['price']:.2f}", '510'])
        self.assertIn(f"Stop: −₹{-plan['stop']['net']:.0f}<", rail)
        self.assertIn(f"Target: ₹{plan['target']['net']:.0f}<", rail)
        result = check_trades((ROOT / 'examples/strategy/strategy-trades.csv').read_bytes(), '1', 'groww')
        words = {'pass': 'Passed', 'warn': 'Caution', 'fail': 'Failed'}
        listed = page[page.index('<ul class="checks">'):page.index('id="my-backtest"')]
        self.assertEqual(re.findall(r'<li>(.*?)<b class="\w+">(.*?)</b>', listed),
                         [(c['title'], words[c['status']]) for c in result['checks']])
        points = re.findall(r'<li>(.*?)</li>', page[page.index('<ul class="points">'):page.index('id="my-ipo"')])
        # Each fact on the card is one that a picked IPO, or the list of listed ones, really shows.
        shown = {'Price and lot size': '["Price"', 'Smallest application': '["Smallest application"', 'Total bids': '["Total bids"',
                 'Bidding dates': '["Opens"', 'Allotment date': '["Allotment"', 'Listing date': '["Listing"',
                 'Result after charges': 'If you get shares and sell on listing day', 'Strengths and risks': '["Strengths"',
                 'Recent listings': 'listed above the issue price'}
        self.assertEqual(points, list(shown))
        app = (ROOT / 'web/app.js').read_text()
        for label in shown.values():
            self.assertIn(label, app)

    def test_lesson_figures_match_the_tools(self):
        from decimal import Decimal as D
        from ai_trading_report_card.plan import plan_trade
        from ai_trading_report_card.trades import rate_card
        page = (ROOT / 'web/index.html').read_text()
        part = lambda key: page[page.index(f'id="{key}" hidden'):page.index('</section>', page.index(f'id="{key}" hidden'))]
        rows = lambda key: [re.findall(r'<td>(.*?)</td>', row) for row in re.findall(r'<tr>(<td>.*?)</tr>', part(key))]
        plan = lambda broker, kind, quantity: plan_trade({'side': 'BUY', 'kind': kind, 'broker': broker, 'entry': '250',
                                                          'quantity': str(quantity), 'target': '252'})
        charges = {row[0]: row[1:] for row in rows('learn-charges')}
        for broker in ('groww', 'zerodha'):
            for kind in ('intraday', 'delivery'):
                target = plan(broker, kind, 100)['target']
                self.assertEqual(charges[f'{broker.title()}, {kind}'], [f"₹{target['charges']:.2f}", f"₹{target['net']:.2f}"])
        rate = {k: D(v) for k, v in rate_card('groww').items()}
        zerodha = {k: D(v) for k, v in rate_card('zerodha').items()}
        percent = lambda value: f'{(value * 100).normalize():f}%'
        for label, values in {
                'Securities transaction tax': (rate['stt_intraday_sell'], rate['stt_delivery']),
                'Stamp duty': (rate['stamp_intraday_buy'], rate['stamp_delivery_buy']),
                'NSE transaction charge': (rate['exchange_nse'],) * 2,
                'Brokerage, Groww': (rate['intraday_rate'], rate['delivery_rate']),
                'GST': (rate['gst'],) * 2}.items():
            for cell, value in zip(charges[label], values):
                self.assertIn(percent(value), cell, label)
        self.assertIn(percent(zerodha['intraday_rate']), charges['Brokerage, Zerodha'][0])
        self.assertEqual((zerodha['delivery_rate'], zerodha['delivery_min']), (0, 0))
        self.assertEqual({rate['sebi'], rate['ipft_nse']}, {D(10) / D(10) ** 7})
        self.assertIn(f"₹{rate['dp_per_stock_day']} at Groww, ₹{zerodha['dp_per_stock_day']} at Zerodha",
                      charges['DP charge when you sell'][1])
        self.assertEqual((rate['delivery_min'], rate['brokerage_max'], rate['dp_minimum_value']), (5, 20, 100))
        self.assertEqual((25000 + 25200) * rate['stt_delivery'], D('50.2'))
        self.assertEqual(25200 * rate['stt_intraday_sell'], D('6.3'))
        for value, *shown in rows('learn-breakeven'):
            quantity = int(value.replace('₹', '').replace(',', '')) // 250
            moves = [D(str(plan(b, 'intraday', quantity)['breakeven']['price'])) - 250 for b in ('groww', 'zerodha')]
            self.assertEqual(shown, [f'{move * 100 / 250:.2f}%' for move in moves])
        for win, loss, needed in rows('learn-winrate'):
            win, loss = (int(n[1:]) for n in (win, loss))
            self.assertEqual(needed, f'{round(loss * 100 / (win + loss))}%')
        self.assertEqual(round((1 - .95 ** 20) * 100), 64)

    def test_site_pages_and_links(self):
        page = (ROOT / 'web/index.html').read_text()
        self.assertNotIn('github.com', page)
        ids = set(re.findall(r'\bid="([^"]+)"', page))
        targets = set(re.findall(r'href="#([^"]+)"', page))
        self.assertLessEqual({'mcp', 'about', 'privacy', 'terms', 'trades', 'plan', 'backtest', 'ipo', 'replay'}, targets)
        self.assertLessEqual(targets - {'replay'}, ids)  # replay opens the current step of the draft
        self.assertNotIn('<script', (ROOT / 'web/404.html').read_text())

    def test_ai_app_page_matches_the_server(self):
        page = (ROOT / 'web/index.html').read_text()
        section = page.split('id="mcp" hidden')[1].split('</section>')[0]
        self.assertIn(f'value="{mcp_server.ORIGINS[0]}/mcp" readonly', section)
        self.assertEqual(section.count('<dt>'), len(mcp_server.TOOLS))
        privacy = page.split('id="privacy" hidden')[1].split('</section>')[0]
        self.assertIn('Our server works out the result', privacy)
        self.assertNotIn('trades are never sent', privacy)

    def test_only_the_colour_choice_is_stored(self):
        app, theme = ((ROOT / 'web' / name).read_text() for name in ('app.js', 'theme.js'))
        for store in ('localStorage', 'sessionStorage', 'indexedDB', 'document.cookie'):
            self.assertNotIn(store, app)
        self.assertEqual(re.findall(r'localStorage\.\w+\((.*?)\)', theme), ['"theme"', '"theme", choice', '"theme"'])
        self.assertNotIn('fetch', theme)
        self.assertIn('your browser remembers that choice', (ROOT / 'web/index.html').read_text())
        report = (ROOT / 'src/ai_trading_report_card/report.py').read_text()  # app.js swaps exactly these two rules
        self.assertEqual((report.count('@media (prefers-color-scheme:dark)'), report.count('color-scheme:light dark')), (1, 1))

    def test_app_js_never_injects_html(self):
        app = (ROOT / 'web/app.js').read_text() + (ROOT / 'web/try.js').read_text()
        for sink in ('innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write', 'eval(', 'new Function'):
            self.assertNotIn(sink, app, sink)
        self.assertIn('textContent', app)
        self.assertIn('Integrity check failed', app)
        self.assertNotRegex(app, r'fetch\((?!["`]py/|`examples/|`py/|"data/ipos\.json"|"keep\.json")')  # only the site's own files

    def test_vercel_config_matches_spec(self):
        config = json.loads((ROOT / 'vercel.json').read_text())
        self.assertEqual(config['buildCommand'], 'python3 scripts/build_web.py')
        self.assertEqual(config['outputDirectory'], 'web-dist')
        self.assertIsNone(config['framework'])
        headers = {h['key']: h['value'] for h in config['headers'][0]['headers']}
        self.assertEqual(config['headers'][0]['source'], '/(.*)')
        self.assertEqual(headers['Content-Security-Policy'], SPEC_CSP)
        self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(headers['Referrer-Policy'], 'no-referrer')
        for feature in ('camera', 'microphone', 'geolocation', 'payment'):
            self.assertIn(f'{feature}=()', headers['Permissions-Policy'])
        self.assertIn('web-dist/', (ROOT / '.gitignore').read_text())
        # Deploys come only from the GitHub Actions workflow, never Vercel's own Git hook.
        self.assertEqual(config['git'], {'deploymentEnabled': False})

    def test_deploy_workflow_runs_only_after_the_gate(self):
        workflow = (ROOT / '.github/workflows/deploy.yml').read_text()
        self.assertIn('branches: [main]', workflow)
        self.assertIn('needs: check', workflow)
        self.assertIn('python scripts/check.py', workflow)
        self.assertIn('vercel deploy --prebuilt --prod', workflow)
        self.assertRegex(workflow, r'vercel@\d+\.\d+\.\d+')  # pinned CLI
        for secret in ('VERCEL_TOKEN', 'VERCEL_ORG_ID', 'VERCEL_PROJECT_ID'):
            self.assertIn(f'secrets.{secret}', workflow)
        self.assertNotRegex(workflow, r'GROWW|pull_request')  # no broker secrets, no deploys from forks
