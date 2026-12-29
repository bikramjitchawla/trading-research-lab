"""R31 read-only MCP server. Expected money is worked by hand from the R23 rate card, never by the server.

BUY 250 x 100, sold at 252, same day. Turnover 50,200. Stamp 0.75, STT 6.30, venue 50,200 x 0.0000317 = 1.59134.
Groww: brokerage 40, GST 18% of 41.59134 = 7.4864412, total 56.1277812.
Zerodha: brokerage 7.50 + 7.56 = 15.06, GST 18% of 16.65134 = 2.9972412, total 26.6985812. The gap is 29.4292.
"""
import ast
import base64
import contextlib
from datetime import date
from decimal import Decimal, Overflow
import importlib
import importlib.util
import io
import json
import logging
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from ai_trading_report_card import ipo, plan, trades, trust
from ai_trading_report_card.contracts import InputError
from support import ROOT, read_json

MODERN, LEGACY = '2026-07-28', '2025-11-25'
ERAS = (MODERN, LEGACY)
OLD_VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26')
VERSION = 'io.modelcontextprotocol/protocolVersion'
CLIENT = 'io.modelcontextprotocol/clientCapabilities'
SERVER = 'io.modelcontextprotocol/serverInfo'
META = {VERSION: MODERN, CLIENT: {}}
LIMIT = 16384
TOOLS = ['trade_charges', 'compare_brokers', 'ipo_listing_result']
SECRET = 'SECRET-MARKER'
LEFT_OUT = object()

TRADE = {'side': 'BUY', 'kind': 'intraday', 'broker': 'groww', 'entry': 250, 'quantity': 100, 'target': 252}
BOTH = {k: v for k, v in TRADE.items() if k != 'broker'}
ISSUE = {'price': 265, 'lot': 56, 'board': 'mainboard', 'broker': 'groww'}
EXACT = {'side': 'BUY', 'kind': 'delivery', 'entry': 35085.69, 'quantity': 32, 'target': 35164.31}
GOOD = {'trade_charges': TRADE, 'compare_brokers': BOTH, 'ipo_listing_result': ISSUE}


def server():
    """Imported per test, so each test reports the missing server by itself."""
    return importlib.import_module('ai_trading_report_card.mcp_server')


def without(source, *keys):
    return {k: v for k, v in source.items() if k not in keys}


def form(arguments):
    return {k: str(v) for k, v in arguments.items()}


def raw(arguments, field, number):
    """Arguments as JSON text, with one number written exactly as given."""
    return json.dumps({**arguments, field: '@RAW@'}).replace('"@RAW@"', number)


def message(method, params=None, era=LEGACY, **change):
    params = dict(params or {})
    if era == MODERN:
        params.setdefault('_meta', META)
    return {'jsonrpc': '2.0', 'id': 7, 'method': method, **({'params': params} if params else {}), **change}


def headers_for(era, method='tools/list', name=None):
    if era == LEGACY:
        return {'MCP-Protocol-Version': LEGACY}
    return {'MCP-Protocol-Version': MODERN, 'Mcp-Method': method, **({'Mcp-Name': name} if name else {})}


@contextlib.contextmanager
def calculator(name, **options):
    """Watch or replace plan_trade or review_ipo, wherever the server looks it up."""
    home = plan if name == 'plan_trade' else ipo
    fake = mock.Mock(**(options or {'wraps': getattr(home, name)}))
    with mock.patch.object(server(), name, fake, create=True), mock.patch.object(home, name, fake):
        yield fake


@contextlib.contextmanager
def recorded():
    """Collect everything written to stdout, stderr or any logger."""
    out = io.StringIO()
    root, handler = logging.getLogger(), logging.StreamHandler(out)
    level = root.level
    root.addHandler(handler)
    root.setLevel(1)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            yield out
    finally:
        root.setLevel(level)
        root.removeHandler(handler)


class Case(unittest.TestCase):
    def post(self, body, headers=None, method='POST'):
        """Send one body with its true length. Headers may be a mapping or a list of pairs."""
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers = {} if headers is None else headers
        length = str(len(body))
        sent = headers + [('Content-Length', length)] if isinstance(headers, list) else {**headers, 'Content-Length': length}
        return self.reply(server().handle(method, sent, body))

    def reply(self, answer):
        status, headers, body = answer
        headers = {name.lower(): value for name, value in dict(headers).items()}
        self.assertNotIn('mcp-session-id', headers)
        self.assertIsInstance(body, bytes)
        if body:
            self.assertTrue(headers['content-type'].startswith('application/json'), headers)
        return SimpleNamespace(status=status, headers=headers, body=body, data=json.loads(body) if body else None)

    def ask(self, method, params=None, era=LEGACY, **change):
        name = (params or {}).get('name')
        return self.post(message(method, params, era, **change), headers_for(era, method, name))

    def call(self, tool, arguments=LEFT_OUT, era=LEGACY):
        """tools/call. Arguments may be a value or ready JSON text."""
        params = {'name': tool}
        if arguments is not LEFT_OUT:
            params['arguments'] = '@ARGS@'
        text = json.dumps(message('tools/call', params, era))
        if arguments is not LEFT_OUT:
            text = text.replace('"@ARGS@"', arguments if isinstance(arguments, str) else json.dumps(arguments))
        return self.post(text.encode(), headers_for(era, 'tools/call', tool))

    def result(self, tool, arguments, era=LEGACY):
        reply = self.call(tool, arguments, era)
        self.assertEqual(reply.status, 200, reply.body)
        self.assertFalse(reply.data['result'].get('isError', False), reply.body)
        return reply.data['result']

    def figures(self, tool, arguments):
        """(structured result, plain-English summary)"""
        result = self.result(tool, arguments)
        return result['structuredContent'], result['content'][0]['text']

    def refusal(self, tool, arguments=LEFT_OUT, era=LEGACY):
        """The message of a tool result with isError."""
        reply = self.call(tool, arguments, era)
        self.assertEqual(reply.status, 200, reply.body)
        self.assertNotIn('error', reply.data)
        self.assertIs(reply.data['result']['isError'], True)
        return reply.data['result']['content'][0]['text']

    def assertError(self, reply, status, code):
        self.assertEqual((reply.status, reply.data['error']['code']), (status, code), reply.body)
        self.assertEqual(reply.data['jsonrpc'], '2.0')
        self.assertNotIn('result', reply.data)
        self.assertTrue(reply.data['error']['message'])

    def sentences(self, summary, words):
        return [s for s in re.split(r'(?<=[.!?])\s+', summary) if words in s]


class TradeChargesTests(Case):
    def test_done_when_figures_for_each_broker(self):
        for broker, charges, net, breakeven, shown in (
                ('groww', 56.1277812, 143.8722188, 250.57, ('₹56.13', '₹143.87', '₹250.57')),
                ('zerodha', 26.6985812, 173.3014188, 250.27, ('₹26.70', '₹173.30', '₹250.27'))):
            with self.subTest(broker):
                data, summary = self.figures('trade_charges', {**TRADE, 'broker': broker})
                self.assertEqual((data['target']['charges'], data['target']['net'], data['breakeven']['price']),
                                 (charges, net, breakeven))
                for amount in shown:
                    self.assertIn(amount, summary)

    def test_stop_result_is_a_signed_loss_in_the_summary(self):
        """At 248: 40 + 0.75 + 6.2 + 1.57866 + 7.4841588 = 56.0128188 on top of a 200 loss."""
        data, summary = self.figures('trade_charges', {**TRADE, 'stop': 248})
        self.assertEqual((data['stop']['charges'], data['stop']['net']), (56.0128188, -256.0128188))
        self.assertIn('₹56.01', summary)
        self.assertIn('−₹256.01', summary)

    def test_equals_a_direct_call(self):
        for change in ({}, {'stop': 248}, {'side': 'SHORT', 'stop': 252, 'target': 246}, {'kind': 'delivery'},
                       {'broker': 'zerodha', 'kind': 'delivery', 'stop': 240.5}, {'entry': 250.10}):
            for drop in ((), ('target',)):
                arguments = without({**TRADE, **change}, *drop)
                with self.subTest(arguments):
                    data, _ = self.figures('trade_charges', arguments)
                    direct = without(plan.plan_trade(form(arguments)), 'text', 'rates')
                    self.assertEqual(data, {**direct, 'rates_checked': '2026-12-23'})

    def test_target_below_the_charges_is_a_warned_loss(self):
        """At 250.56: gross 56, charges 40 + 0.75 + 6.264 + 1.5867752 + 7.485619536 = 56.086394736."""
        data, summary = self.figures('trade_charges', {**TRADE, 'target': 250.56, 'stop': 249})
        self.assertEqual(data['target']['net'], -0.08639474)
        self.assertIsNone(data['win_rate_needed'])
        self.assertIn('Your target does not cover the charges', summary)
        self.assertIn('−₹0.09', summary)

    def test_target_exactly_equal_to_the_charges(self):
        """Gross 78.62 x 32 = 2515.84. Charges 2248 + 168.411312 + 71.2616 + 12.827088 + 15.34 = 2515.84."""
        arguments = {**EXACT, 'broker': 'zerodha'}
        data, summary = self.figures('trade_charges', {**arguments, 'stop': 35000})
        self.assertEqual((data['target']['gross'], data['target']['charges'], data['target']['net']), (2515.84, 2515.84, 0))
        self.assertEqual((data['breakeven']['price'], data['win_rate_needed']), (35164.31, None))
        self.assertIn('Your target only just covers the charges', summary)
        self.assertNotIn('does not cover', summary)
        _, summary = self.figures('trade_charges', arguments)  # with no stop, no result is left to describe
        self.assertIn('Your target only just covers the charges', summary)
        self.assertNotRegex(summary, r'(?i)\b(profit|loss|lose)')

    def test_loss_below_one_paisa_is_not_shown_as_zero(self):
        """103.44 to 103.55: gross 0.11, charges 0.11000782794."""
        data, summary = self.figures('trade_charges', {**TRADE, 'broker': 'zerodha', 'entry': 103.44, 'quantity': 1,
                                                       'target': 103.55})
        self.assertEqual(data['target']['net'], -0.00000783)
        self.assertIn('does not cover the charges', summary)
        self.assertIn('a loss of less than ₹0.01', summary)
        self.assertNotIn('₹0.00', summary)

    def test_profit_below_one_paisa_is_not_shown_as_zero(self):
        """103.43 to 103.54: gross 0.11, charges 0.10999719982."""
        data, summary = self.figures('trade_charges', {**TRADE, 'broker': 'zerodha', 'entry': 103.43, 'quantity': 1,
                                                       'target': 103.54})
        self.assertEqual(data['target']['net'], 0.0000028)
        self.assertIn('a profit of less than ₹0.01', summary)
        self.assertNotIn('does not cover', summary)
        self.assertNotIn('₹0.00', summary)

    def test_large_amounts_use_indian_grouping_with_paise(self):
        """Exact-zero trade: its charges of 2515.84 show both digits after the point."""
        _, summary = self.figures('trade_charges', {**EXACT, 'broker': 'zerodha'})
        self.assertIn('₹2,515.84', summary)
        self.assertIn('₹35,164.31', summary)


class CompareBrokersTests(Case):
    def test_done_when_difference(self):
        data, summary = self.figures('compare_brokers', BOTH)
        self.assertEqual((data['charges_difference'], data['lower_charges']), (29.4292, 'Zerodha'))
        self.assertIn('Zerodha costs ₹29.43 less', summary)
        for amount in ('₹56.13', '₹26.70', '₹143.87', '₹173.30'):
            self.assertIn(amount, summary)

    def test_equals_two_direct_calls(self):
        for change in ({}, {'stop': 248}, {'side': 'SHORT', 'target': 246}, {'kind': 'delivery'}):
            arguments = {**BOTH, **change}
            with self.subTest(change):
                data, _ = self.figures('compare_brokers', arguments)
                direct = {b: plan.plan_trade({**form(arguments), 'broker': b}) for b in ('groww', 'zerodha')}
                self.assertEqual(list(data['plans']), ['groww', 'zerodha'])
                for broker, expected in direct.items():
                    self.assertEqual(without(data['plans'][broker], 'disclosures', 'rates_checked'),
                                     without(expected, 'text', 'rates', 'disclosures'))
                a, b = (Decimal(str(direct[k]['target']['charges'])) for k in ('groww', 'zerodha'))
                self.assertEqual(Decimal(str(data['charges_difference'])), a - b)
                self.assertEqual(data['disclosures'], list(dict.fromkeys(direct['groww']['disclosures']
                                                                         + direct['zerodha']['disclosures'])))
                self.assertEqual(data['rates_checked'], '2026-12-23')

    def test_the_cheaper_broker_comes_from_the_figures(self):
        real = plan.plan_trade
        other = {'groww': 'zerodha', 'zerodha': 'groww'}
        swapped = lambda f: {**real(f), 'target': real({**f, 'broker': other[f['broker']]})['target']}
        with calculator('plan_trade', side_effect=swapped):
            data, summary = self.figures('compare_brokers', BOTH)
        self.assertEqual((data['charges_difference'], data['lower_charges']), (29.4292, 'Groww'))
        self.assertIn('Groww costs ₹29.43 less', summary)

    def test_equal_charges(self):
        """Both reach the 20 cap: 40 + 2.1 + 17.75 + 4.4697 + 8.004546 = 72.324246."""
        data, summary = self.figures('compare_brokers', {**BOTH, 'entry': 700, 'target': 710})
        self.assertEqual((data['charges_difference'], data['lower_charges']), (0, None))
        self.assertIn('charge the same', summary)
        self.assertIn('₹72.32', summary)
        self.assertNotRegex(summary, r'(?i)\b(less|cheaper)\b')

    def test_difference_below_one_paisa_is_not_a_tie(self):
        """Zerodha's buy brokerage is 19.9998, not 20. With GST the gap is 0.0002 x 1.18 = 0.000236."""
        data, summary = self.figures('compare_brokers', {**BOTH, 'entry': 666.66, 'target': 670})
        self.assertEqual((data['charges_difference'], data['lower_charges']), (0.000236, 'Zerodha'))
        self.assertIn('Zerodha costs less than ₹0.01 less', summary)
        self.assertNotIn('₹0.00', summary)
        self.assertNotIn('charge the same', summary)

    def test_warning_names_only_the_losing_broker(self):
        data, summary = self.figures('compare_brokers', {**BOTH, 'target': 250.56})
        self.assertEqual((data['plans']['groww']['target']['net'], data['plans']['zerodha']['target']['net']),
                         (-0.08639474, 29.39378126))
        warnings = self.sentences(summary, 'does not cover the charges')
        self.assertEqual(len(warnings), 1, summary)
        self.assertIn('Groww', warnings[0])
        self.assertNotIn('Zerodha', warnings[0])

    def test_one_broker_ties_while_the_other_loses(self):
        """Groww adds 40 brokerage, 7.20 GST on it and 8.26 more DP: 2515.84 + 55.46 = 2571.30."""
        data, summary = self.figures('compare_brokers', EXACT)
        groww, zerodha = (data['plans'][b]['target'] for b in ('groww', 'zerodha'))
        self.assertEqual((groww['charges'], groww['net'], zerodha['charges'], zerodha['net']), (2571.3, -55.46, 2515.84, 0))
        self.assertEqual(data['charges_difference'], 55.46)
        self.assertIn('Zerodha costs ₹55.46 less', summary)
        for words, named, absent in (('does not cover the charges', 'Groww', 'Zerodha'),
                                     ('only just covers the charges', 'Zerodha', 'Groww')):
            found = self.sentences(summary, words)
            self.assertEqual(len(found), 1, summary)
            self.assertIn(named, found[0])
            self.assertNotIn(absent, found[0])
        self.assertIn('−₹55.46', summary)

    def test_loss_below_one_paisa_at_one_broker(self):
        _, summary = self.figures('compare_brokers', {**BOTH, 'entry': 103.44, 'quantity': 1, 'target': 103.55})
        self.assertIn('a loss of less than ₹0.01', summary)
        self.assertNotIn('₹0.00', summary)
        self.assertEqual(len(self.sentences(summary, 'does not cover the charges')), 2, summary)

    def test_summary_says_what_is_left_out_and_recommends_nothing(self):
        _, summary = self.figures('compare_brokers', BOTH)
        for left_out in ('account fees', 'offers', 'service'):
            self.assertIn(left_out, summary.lower())
        self.assertNotRegex(summary, r'(?i)\brecommend\b|you should|better broker|best broker')


class IpoListingTests(Case):
    def test_done_when_figures(self):
        """At 291.50: gross 1484, charges 16.324 + 16.324 + 0.5174708 + 3.031464744 + 23.6 = 59.796935544.
        At 265: 14.84 + 14.84 + 0.470428 + 2.75587704 + 23.6 = 56.50630504."""
        data, summary = self.figures('ipo_listing_result', ISSUE)
        self.assertEqual(data['application'], {'quantity': 56, 'amount': 14840, 'lots': 1})
        nets = {row['move']: row['net'] for row in data['listing']}
        self.assertEqual((nets[10], nets[0]), (1424.20306446, -56.50630504))
        for amount in ('₹14,840.00', '₹1,424.20', '−₹56.51'):
            self.assertIn(amount, summary)

    def test_returns_only_the_four_parts_and_equals_a_direct_call(self):
        for change in ({}, {'broker': 'zerodha'}, {'price': 200, 'lot': 1000}, {'board': 'sme', 'price': 108, 'lot': 1200}):
            arguments = {**ISSUE, **change}
            with self.subTest(change):
                data, _ = self.figures('ipo_listing_result', arguments)
                direct = ipo.review_ipo(form(arguments))
                self.assertEqual(data, {'application': direct['application'], 'listing': direct['listing'],
                                        'rates_checked': '2026-12-23', 'disclosures': direct['disclosures']})

    def test_results_below_one_paisa_say_which_way(self):
        review = ipo.review_ipo(form(ISSUE))
        for row in review['listing']:
            row['net'] = {10: 0.004, 0: -0.004}.get(row['move'], row['net'])
        with calculator('review_ipo', return_value=review):
            _, summary = self.figures('ipo_listing_result', ISSUE)
        self.assertIn('a profit of less than ₹0.01', summary)
        self.assertIn('a loss of less than ₹0.01', summary)
        self.assertNotIn('₹0.00', summary)


class ResultShapeTests(Case):
    def test_two_text_blocks_and_the_second_is_the_same_result(self):
        for tool, arguments in GOOD.items():
            for era in ERAS:
                with self.subTest(tool=tool, era=era):
                    result = self.result(tool, arguments, era)
                    self.assertEqual([block['type'] for block in result['content']], ['text', 'text'])
                    self.assertRegex(result['content'][0]['text'], r'₹[\d,]+\.\d\d\b')
                    self.assertEqual(json.loads(result['content'][1]['text']), result['structuredContent'])

    def test_whole_summaries(self):
        """IPO, selling 56 shares: charges are 23.60 plus 0.002217406 of the sale value, which is 11872, 13356, 14840,
        16324 or 17808. That is 49.925, 53.216, 56.506, 59.797 and 63.088."""
        cases = (
            ('trade_charges', {**TRADE, 'stop': 248},
             'Breakeven is ₹250.57 at Groww. Your stop gives −₹256.01 after ₹56.01 in charges. '
             'Your target gives ₹143.87 after ₹56.13 in charges.'),
            ('compare_brokers', BOTH,
             'Zerodha costs ₹29.43 less in charges at this target. At Groww, your target gives ₹143.87 after ₹56.13 in charges. '
             'At Zerodha, your target gives ₹173.30 after ₹26.70 in charges. Account fees, offers and service are not included.'),
            ('ipo_listing_result', ISSUE,
             'The smallest application is 56 shares for ₹14,840.00. The result of selling them all, after charges: '
             '−₹3,017.93 at 20% below the issue price; −₹1,537.22 at 10% below the issue price; −₹56.51 at the issue price; '
             '₹1,424.20 at 10% above the issue price; ₹2,904.91 at 20% above the issue price. '
             'These listing prices are examples, not predictions.'))
        for tool, arguments, expected in cases:
            with self.subTest(tool):
                self.assertEqual(self.figures(tool, arguments)[1], expected)

    def test_rates_date_matches_every_disclosure(self):
        checked = date.fromisoformat(trades.RATES_CHECKED)
        sources = {'plan': plan.plan_trade(form(TRADE))['disclosures'], 'ipo': ipo.review_ipo(form(ISSUE))['disclosures'],
                   'trades': trades.DISCLOSURES, 'trust': trust.DISCLOSURES}
        for name, lines in sources.items():
            with self.subTest(name):
                self.assertEqual(re.findall(r'checked on (\d+ \w+ \d{4})', ' '.join(lines)),
                                 [f'{checked.day} {checked:%B %Y}'])


class InputTests(Case):
    def assertRefusedBeforeTheCalculator(self, tool, arguments, field):
        with calculator('plan_trade') as plan_trade, calculator('review_ipo') as review_ipo:
            text = self.refusal(tool, arguments)
        self.assertIn(field, text.lower())
        plan_trade.assert_not_called()
        review_ipo.assert_not_called()

    def test_rules_of_the_calculators_keep_their_own_message(self):
        cases = [('trade_charges', {**TRADE, **change}, plan.plan_trade) for change in (
            {'side': 'SHORT', 'kind': 'delivery', 'target': 246}, {'stop': 251}, {'stop': 250}, {'target': 249},
            {'side': 'SHORT', 'stop': 249, 'target': 246}, {'entry': 250.005}, {'quantity': 1.5},
            {'entry': 99.99, 'quantity': 1, 'target': 110}, {'entry': 100000, 'quantity': 10001, 'target': 100001})]
        cases += [('ipo_listing_result', {**ISSUE, **change}, ipo.review_ipo) for change in (
            {'lot': 1.5}, {'lot': 5000}, {'board': 'sme'}, {'board': 'sme', 'price': 100, 'lot': 1000})]
        for tool, arguments, calculate in cases:
            with self.subTest(tool=tool, arguments=arguments):
                with self.assertRaises(InputError) as raised:
                    calculate(form(arguments))
                self.assertEqual(self.refusal(tool, arguments), str(raised.exception))

    def test_compare_brokers_explains_an_overnight_short_and_a_wrong_stop(self):
        self.assertIn("can't hold a short overnight", self.refusal('compare_brokers', {**BOTH, 'side': 'SHORT',
                                                                                       'kind': 'delivery', 'target': 246}))
        self.assertIn('stop must be below', self.refusal('compare_brokers', {**BOTH, 'stop': 251}))

    def test_each_required_field_is_named_when_missing(self):
        for tool, arguments in GOOD.items():
            optional = 'target' if tool == 'trade_charges' else None
            for field in arguments:
                if field != optional:
                    with self.subTest(tool=tool, field=field):
                        self.assertRefusedBeforeTheCalculator(tool, without(arguments, field), field)

    def test_numbers_must_be_numbers_above_zero(self):
        for tool, field in (('trade_charges', 'entry'), ('trade_charges', 'quantity'), ('trade_charges', 'stop'),
                            ('trade_charges', 'target'), ('compare_brokers', 'stop'), ('compare_brokers', 'target'),
                            ('ipo_listing_result', 'price'), ('ipo_listing_result', 'lot')):
            for value in (True, False, '250', '', None, [250], {}, 0, 0.0, -1, -0.01):
                with self.subTest(tool=tool, field=field, value=value):
                    self.assertRefusedBeforeTheCalculator(tool, {**GOOD[tool], field: value}, field)

    def test_choices_must_be_one_of_the_listed_words(self):
        for tool, field in (('trade_charges', 'side'), ('trade_charges', 'kind'), ('trade_charges', 'broker'),
                            ('compare_brokers', 'side'), ('ipo_listing_result', 'board'), ('ipo_listing_result', 'broker')):
            for value in ('other', '', str(GOOD[tool][field]).swapcase(), [GOOD[tool][field]], {}, 1, True, None):
                with self.subTest(tool=tool, field=field, value=value):
                    self.assertRefusedBeforeTheCalculator(tool, {**GOOD[tool], field: value}, field)

    def test_every_problem_is_reported_at_once(self):
        self.assertEqual(self.refusal('trade_charges', {'gmp': 5, 'side': 'buy', 'entry': 0}),
                         'Use only these fields: broker, side, kind, entry, quantity, stop, target. '
                         'Missing: broker, kind, quantity. side must be one of: BUY, SHORT. '
                         'entry must be a number above zero and at most 1,000,000,000.')

    def test_unknown_fields_are_refused(self):
        for tool in TOOLS:
            with self.subTest(tool), calculator('plan_trade') as plan_trade, calculator('review_ipo') as review_ipo:
                self.refusal(tool, {**GOOD[tool], 'gmp': 5})
                plan_trade.assert_not_called()
                review_ipo.assert_not_called()
        self.refusal('compare_brokers', TRADE)  # it takes no broker

    def test_messages_do_not_repeat_the_callers_text(self):
        for change in ({SECRET: 1}, {'broker': SECRET}, {'entry': SECRET}):
            with self.subTest(change):
                self.assertNotIn(SECRET, self.refusal('trade_charges', {**TRADE, **change}))

    def test_extreme_numbers_name_the_field(self):
        for tool, field in (('trade_charges', 'entry'), ('trade_charges', 'quantity'), ('trade_charges', 'stop'),
                            ('trade_charges', 'target'), ('ipo_listing_result', 'price'), ('ipo_listing_result', 'lot')):
            for number in ('1e1000000', '1e999', '1000000001', '1000000000.01', '1e-1000000', '-1e1000000'):
                with self.subTest(tool=tool, field=field, number=number):
                    self.assertIn(field, self.refusal(tool, raw(GOOD[tool], field, number)).lower())
        self.assertIn('stop', self.refusal('trade_charges', raw({**TRADE, 'side': 'SHORT', 'target': 246}, 'stop', '1e20')))

    def test_largest_number_is_accepted(self):
        for arguments in ({**TRADE, 'side': 'SHORT', 'target': 246, 'stop': 1000000000},
                          {**without(TRADE, 'target'), 'entry': 1000000000, 'quantity': 1}):
            with self.subTest(arguments):
                data, _ = self.figures('trade_charges', arguments)
                self.assertEqual(without(data, 'rates_checked'), without(plan.plan_trade(form(arguments)), 'text', 'rates'))

    def test_numbers_reach_the_calculator_without_binary_rounding(self):
        with calculator('plan_trade') as plan_trade:
            self.result('trade_charges', raw(TRADE, 'entry', '250.10'))
        self.assertEqual(plan_trade.call_args.args[0]['entry'], '250.10')
        # A binary float would turn this into 250.1 and accept it.
        self.assertIn('rupees and paise', self.refusal('trade_charges', raw(TRADE, 'entry', '250.1000000000000000001')))

    def test_whole_quantity_may_be_written_with_a_point_or_exponent(self):
        expected, _ = self.figures('trade_charges', TRADE)
        for number in ('100.0', '1e2'):
            self.assertEqual(self.figures('trade_charges', raw(TRADE, 'quantity', number))[0], expected)


class ShapeTests(Case):
    def assertNothingRuns(self, body, headers, status, code):
        with calculator('plan_trade') as plan_trade, calculator('review_ipo') as review_ipo:
            reply = self.post(body, headers)
        self.assertError(reply, status, code)
        plan_trade.assert_not_called()
        review_ipo.assert_not_called()
        return reply

    def test_arguments_of_the_wrong_shape(self):
        for era in ERAS:
            for value in (None, [], [1], 'x', '', 1, 0, True, False):
                with self.subTest(era=era, value=value):
                    body = message('tools/call', {'name': 'trade_charges', 'arguments': value}, era)
                    reply = self.assertNothingRuns(body, headers_for(era, 'tools/call', 'trade_charges'), 400, -32602)
                    self.assertIn('arguments', reply.data['error']['message'])

    def test_arguments_left_out_name_the_missing_fields(self):
        for era in ERAS:
            with self.subTest(era), calculator('plan_trade') as plan_trade:
                text = self.refusal('compare_brokers', era=era)
                for field in ('side', 'kind', 'entry', 'quantity', 'target'):
                    self.assertIn(field, text)
                plan_trade.assert_not_called()

    def test_tool_name_of_the_wrong_shape(self):
        for era in ERAS:
            for params in ({}, *({'name': value} for value in (None, 1, True, ['trade_charges'], {}))):
                with self.subTest(era=era, params=params):
                    body = message('tools/call', {**params, 'arguments': TRADE}, era)
                    self.assertNothingRuns(body, headers_for(era, 'tools/call', 'trade_charges'), 400, -32602)
        self.assertNothingRuns(message('tools/call'), headers_for(LEGACY), 400, -32602)  # no params at all

    def test_method_of_the_wrong_shape(self):
        for era in ERAS:
            for method in (None, 1, True, ['tools/list'], {}):
                with self.subTest(era=era, method=method):
                    self.assertError(self.post(message(method, era=era), headers_for(era)), 400, -32600)

    def test_params_and_meta_of_the_wrong_shape(self):
        for era in ERAS:
            for value in (None, [], 'x', 1, False):
                for params in (value, {'_meta': value}):
                    with self.subTest(era=era, params=params):
                        body = {'jsonrpc': '2.0', 'id': 7, 'method': 'tools/list', 'params': params}
                        self.assertError(self.post(body, headers_for(era)), 400, -32602)

    def test_bad_json(self):
        call = b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"x":%s}}'
        for body in (b'', b'{', b'{"jsonrpc":"2.0",}', b'\xff\xfe', call % b'"\xff"', call % b'NaN', call % b'Infinity',
                     call % b'-Infinity', call % b'{"a":1,"a":2}', call % b'1e99999999999999999999', call % (b'9' * 5000)):
            with self.subTest(body[:80]):
                reply = self.post(body)
                self.assertError(reply, 400, -32700)
                self.assertIsNone(reply.data['id'])

    def test_very_deep_nesting_is_refused(self):
        # Some Python versions can read this and find a batch. Others run out of depth. Both are a 400.
        reply = self.post(b'[' * 8000 + b']' * 8000)
        self.assertEqual(reply.status, 400)
        self.assertIn(reply.data['error']['code'], (-32700, -32600))

    def test_running_out_of_depth_is_bad_json(self):
        body = json.dumps(message('ping')).encode()
        module = server()
        with mock.patch.object(module.json, 'loads', side_effect=RecursionError):
            answer = module.handle('POST', {'Content-Length': str(len(body))}, body)
        self.assertError(self.reply(answer), 400, -32700)

    def test_only_one_json_rpc_object_is_a_request(self):
        good = message('ping')
        bodies = [[good], [], 'ping', 1, None, True, {}, {**good, 'jsonrpc': '1.0'}, {**good, 'jsonrpc': 2.0},
                  without(good, 'jsonrpc'), without(good, 'method')]
        bodies += [{**good, 'id': value} for value in (None, True, False, 1.5, [], {})]
        for body in bodies:
            with self.subTest(body):
                self.assertError(self.post(body), 400, -32600)

    def test_request_id_is_returned_unchanged(self):
        for value in (0, -3, 'abc', '', 12345678901234567890):
            with self.subTest(value):
                self.assertEqual(self.ask('ping', id=value).data, {'jsonrpc': '2.0', 'id': value, 'result': {}})
                self.assertEqual(self.ask('nope', id=value).data['id'], value)

    def test_notifications_are_accepted_and_never_run(self):
        for era in ERAS:
            for method, params in (('notifications/initialized', {}), ('notifications/other', {}),
                                   ('tools/call', {'name': 'trade_charges', 'arguments': TRADE})):
                with self.subTest(era=era, method=method), calculator('plan_trade') as plan_trade:
                    body = without(message(method, params, era), 'id')
                    reply = self.post(body, headers_for(era, method, params.get('name')))
                    self.assertEqual((reply.status, reply.body), (202, b''))
                    plan_trade.assert_not_called()


class ToolListTests(Case):
    def tools(self):
        return {tool['name']: tool for tool in self.ask('tools/list').data['result']['tools']}

    def test_same_fixed_order_in_both_eras(self):
        old, new = (self.ask('tools/list', era=era).data['result']['tools'] for era in (LEGACY, MODERN))
        self.assertEqual([tool['name'] for tool in old], TOOLS)
        self.assertEqual(old, new)

    def test_schemas_are_strict(self):
        choices = {'side': ['BUY', 'SHORT'], 'kind': ['intraday', 'delivery'], 'broker': ['groww', 'zerodha'],
                   'board': ['mainboard', 'sme']}
        fields = {'trade_charges': ({'side', 'kind', 'broker', 'entry', 'quantity'}, {'stop', 'target'}),
                  'compare_brokers': ({'side', 'kind', 'entry', 'quantity', 'target'}, {'stop'}),
                  'ipo_listing_result': ({'price', 'lot', 'board', 'broker'}, set())}
        tools = self.tools()
        for name, (required, optional) in fields.items():
            schema = tools[name]['inputSchema']
            self.assertEqual((schema['type'], schema['additionalProperties']), ('object', False))
            self.assertEqual(set(schema['required']), required)
            self.assertEqual(set(schema['properties']), required | optional)
            for field, rule in schema['properties'].items():
                with self.subTest(tool=name, field=field):
                    if field in choices:
                        self.assertEqual((rule['type'], sorted(rule['enum'])), ('string', sorted(choices[field])))
                    else:
                        self.assertEqual((rule['type'], rule['exclusiveMinimum'], rule['maximum']),
                                         ('integer' if field in ('quantity', 'lot') else 'number', 0, 1000000000))

    def test_every_tool_is_described_and_marked_read_only(self):
        for name, tool in self.tools().items():
            with self.subTest(name):
                self.assertTrue(tool['description'].strip())
                for field, rule in tool['inputSchema']['properties'].items():
                    self.assertTrue(rule['description'].strip(), field)
                hints = {k: v for k, v in tool['annotations'].items() if k.endswith('Hint')}
                self.assertEqual(hints, {'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True,
                                         'openWorldHint': False})

    def test_unknown_tool_is_a_protocol_error(self):
        for era in ERAS:
            for name in ('nope', 'Trade_Charges'):
                with self.subTest(era=era, name=name):
                    headers = {**headers_for(era, 'tools/call'), 'Mcp-Name': name}
                    reply = self.post(message('tools/call', {'name': name, 'arguments': TRADE}, era), headers)
                    self.assertError(reply, 200, -32602)
                    self.assertEqual(reply.data['id'], 7)


class ModernTests(Case):
    def test_discover(self):
        reply = self.ask('server/discover', era=MODERN)
        result = reply.data['result']
        self.assertEqual((reply.status, reply.data['id']), (200, 7))
        self.assertEqual((result['supportedVersions'], result['capabilities'], result['ttlMs'], result['cacheScope']),
                         ([MODERN], {'tools': {}}, 3600000, 'public'))
        self.assertTrue(result['instructions'].strip())

    def test_every_result_is_complete_and_names_the_server(self):
        replies = [self.ask('server/discover', era=MODERN), self.ask('tools/list', era=MODERN),
                   self.call('trade_charges', TRADE, MODERN), self.call('trade_charges', {}, MODERN)]
        for reply in replies:
            result = reply.data['result']
            self.assertEqual(result['resultType'], 'complete')
            info = result['_meta'][SERVER]
            self.assertTrue(info['name'] and info['version'])

    def test_tool_list_can_be_cached(self):
        result = self.ask('tools/list', era=MODERN).data['result']
        self.assertEqual((result['ttlMs'], result['cacheScope']), (3600000, 'public'))

    def test_meta_needs_version_and_capabilities(self):
        for meta in ({}, {VERSION: MODERN}, {CLIENT: {}}, *({**META, VERSION: v} for v in (None, 20260728, [MODERN], {})),
                     *({**META, CLIENT: v} for v in (None, [], 'x', True))):
            with self.subTest(meta):
                reply = self.post(message('tools/list', {'_meta': meta}), headers_for(MODERN))
                self.assertError(reply, 400, -32602)
        # Only the version header marks this one as modern.
        self.assertError(self.post(message('tools/list'), headers_for(MODERN)), 400, -32602)

    def test_headers_must_equal_the_body(self):
        body = message('tools/call', {'name': 'trade_charges', 'arguments': TRADE}, MODERN)
        good = headers_for(MODERN, 'tools/call', 'trade_charges')
        self.assertEqual(self.post(body, good).status, 200)
        for name, wrong in (('MCP-Protocol-Version', LEGACY), ('Mcp-Method', 'tools/list'), ('Mcp-Method', 'Tools/Call'),
                            ('Mcp-Name', 'compare_brokers'), ('Mcp-Name', 'TRADE_CHARGES'), ('Mcp-Name', '')):
            with self.subTest(name=name, wrong=wrong):
                self.assertError(self.post(body, {**good, name: wrong}), 400, -32020)
        for name in good:
            with self.subTest(missing=name):
                self.assertError(self.post(body, without(good, name)), 400, -32020)
            with self.subTest(twice=name):
                self.assertError(self.post(body, [*good.items(), (name, good[name])]), 400, -32020)

    def test_header_names_ignore_case(self):
        body = message('tools/call', {'name': 'trade_charges', 'arguments': TRADE}, MODERN)
        good = headers_for(MODERN, 'tools/call', 'trade_charges')
        for change in (str.upper, str.lower):
            self.assertEqual(self.post(body, {change(k): v for k, v in good.items()}).status, 200)

    def test_tool_name_header_may_be_base64(self):
        body = message('tools/call', {'name': 'trade_charges', 'arguments': TRADE}, MODERN)
        encode = lambda data: base64.b64encode(data).decode()
        name = encode(b'trade_charges')
        for text, status in ((name, 200), (encode(b'compare_brokers'), 400), (name.rstrip('='), 400), ('!!!!', 400),
                             (name[:4] + '!' + name[4:], 400), (encode(b'\xff'), 400), ('', 400)):
            with self.subTest(text):
                reply = self.post(body, headers_for(MODERN, 'tools/call', f'=?base64?{text}?='))
                if status == 200:
                    self.assertEqual(reply.status, 200)
                else:
                    self.assertError(reply, 400, -32020)

    def test_unsupported_version_lists_the_supported_one(self):
        for version in ('2099-01-01', LEGACY):
            with self.subTest(version):
                body = message('tools/list', {'_meta': {**META, VERSION: version}})
                reply = self.post(body, {**headers_for(MODERN), 'MCP-Protocol-Version': version})
                self.assertError(reply, 400, -32022)
                self.assertEqual(reply.data['error']['data'], {'supported': [MODERN], 'requested': version})

    def test_unknown_method_is_not_found(self):
        for method in ('initialize', 'ping', 'resources/list', 'Tools/List'):
            with self.subTest(method):
                self.assertError(self.ask(method, era=MODERN), 404, -32601)


class LegacyTests(Case):
    def test_initialize_echoes_a_known_version(self):
        for version in OLD_VERSIONS:
            result = self.post(message('initialize', {'protocolVersion': version})).data['result']
            self.assertEqual((result['protocolVersion'], result['capabilities']), (version, {'tools': {}}))
            self.assertTrue(result['serverInfo']['name'] and result['serverInfo']['version'])

    def test_initialize_offers_the_newest_old_version_otherwise(self):
        for params in ({}, *({'protocolVersion': v} for v in ('2024-11-05', MODERN, '', None, 1, [LEGACY], {}))):
            with self.subTest(params):
                reply = self.post(message('initialize', params))
                self.assertEqual((reply.status, reply.data['result']['protocolVersion']), (200, LEGACY))

    def test_initialize_ignores_the_version_header(self):
        reply = self.post(message('initialize', {'protocolVersion': '2025-06-18'}), {'MCP-Protocol-Version': '1999-01-01'})
        self.assertEqual(reply.data['result']['protocolVersion'], '2025-06-18')

    def test_other_requests_need_no_session_or_version(self):
        for headers in ({}, *({'mcp-protocol-version': v} for v in OLD_VERSIONS)):
            with self.subTest(headers):
                self.assertEqual(self.post(message('ping'), headers).data, {'jsonrpc': '2.0', 'id': 7, 'result': {}})
                self.assertEqual(len(self.post(message('tools/list'), headers).data['result']['tools']), 3)
                reply = self.post(message('tools/call', {'name': 'trade_charges', 'arguments': TRADE}), headers)
                self.assertEqual(reply.data['result']['structuredContent']['breakeven']['price'], 250.57)

    def test_unrelated_meta_does_not_make_a_request_modern(self):
        reply = self.post(message('tools/list', {'_meta': {'progressToken': 1}}))
        self.assertEqual((reply.status, len(reply.data['result']['tools'])), (200, 3))

    def test_unsupported_version_header(self):
        for headers in ({'MCP-Protocol-Version': '2024-11-05'}, {'MCP-Protocol-Version': '2099-01-01'},
                        [('MCP-Protocol-Version', LEGACY), ('mcp-protocol-version', LEGACY)]):
            with self.subTest(headers):
                self.assertError(self.post(message('tools/list'), headers), 400, -32600)

    def test_unknown_method_keeps_status_200(self):
        for method in ('nope', 'server/discover', 'Ping', ''):
            with self.subTest(method):
                self.assertError(self.ask(method), 200, -32601)


class TransportTests(Case):
    def assertRefused(self, status, headers, method='POST'):
        """refuse() answers from the method and headers alone, and handle() gives the same answer."""
        reply = self.reply(server().refuse(method, headers))
        self.assertError(reply, status, -32600)
        self.assertIsNone(reply.data['id'])
        again = self.reply(server().handle(method, headers, b''))
        self.assertEqual((again.status, again.body), (status, reply.body))
        return reply

    def test_only_post(self):
        for method in ('GET', 'DELETE', 'PUT', 'OPTIONS', 'HEAD', 'PATCH', 'post'):
            for headers in ({}, {'Content-Length': '5'}, {'Origin': 'https://evil.example'}):
                with self.subTest(method=method, headers=headers):
                    self.assertEqual(self.assertRefused(405, headers, method).headers['allow'], 'POST')

    def test_allowed_and_missing_origins(self):
        for origin in ('https://trading-research-lab-jade.vercel.app', 'https://claude.ai', 'https://chatgpt.com', None):
            with self.subTest(origin):
                headers = {'origin': origin} if origin else {}
                self.assertIsNone(server().refuse('POST', {**headers, 'Content-Length': '5'}))
                reply = self.post(message('ping'), headers)
                self.assertEqual(reply.status, 200)
                self.assertFalse([name for name in reply.headers if name.startswith('access-control-')])

    def test_other_origins(self):
        for origin in ('null', '', '*', 'http://claude.ai', 'https://claude.ai/', 'https://www.claude.ai', 'https://Claude.ai',
                       'https://claude.ai:443', 'https://claude.ai.example.com', 'https://evil.example'):
            with self.subTest(origin):
                self.assertRefused(403, {'Origin': origin, 'Content-Length': '5'})
        self.assertRefused(403, {'Origin': 'null'})  # decided before the length
        self.assertRefused(403, [('Origin', 'https://claude.ai'), ('origin', 'https://claude.ai'), ('Content-Length', '5')])

    def test_size_limit(self):
        body = json.dumps(message('ping')).encode()
        self.assertEqual(self.post(body.ljust(LIMIT)).status, 200)
        self.assertEqual(self.post(body.ljust(LIMIT + 1)).status, 413)
        for length in (str(LIMIT + 1), '9' * 5000):
            with self.subTest(length[:10]):
                self.assertRefused(413, {'Content-Length': length})
        self.assertIsNone(server().refuse('POST', {'Content-Length': str(LIMIT)}))

    def test_missing_or_bad_length(self):
        self.assertRefused(411, {})
        for length in ('-1', '+5', '5.0', 'abc', '1_0', '0x5', '5, 5', '٥', '²'):
            with self.subTest(length):
                self.assertRefused(400, {'Content-Length': length})
        self.assertRefused(400, [('Content-Length', '5'), ('content-length', '5')])

    def test_body_must_have_the_declared_length(self):
        body = json.dumps(message('ping')).encode()
        for length in (len(body) - 1, len(body) + 1, 0):
            with self.subTest(length):
                reply = self.reply(server().handle('POST', {'Content-Length': str(length)}, body))
                self.assertError(reply, 400, -32600)


class UnexpectedErrorTests(Case):
    def test_nothing_about_the_error_is_returned(self):
        errors = (RuntimeError(SECRET), ValueError(SECRET), Overflow(SECRET), KeyError(SECRET))
        for era in ERAS:
            for tool in TOOLS:
                for error in errors:
                    name = 'review_ipo' if tool == 'ipo_listing_result' else 'plan_trade'
                    with self.subTest(era=era, tool=tool, error=type(error).__name__):
                        with calculator(name, side_effect=error), recorded() as log:
                            reply = self.call(tool, GOOD[tool], era)
                        self.assertError(reply, 500, -32603)
                        self.assertEqual((reply.data['id'], set(reply.data['error'])), (7, {'code', 'message'}))
                        self.assertIn('Something went wrong', reply.data['error']['message'])
                        for leak in (SECRET, type(error).__name__, 'Traceback', '.py'):
                            self.assertNotIn(leak, reply.body.decode())
                        self.assertEqual(log.getvalue(), '')

    def test_success_and_input_errors_log_nothing(self):
        with recorded() as log:
            for tool, arguments in GOOD.items():
                self.result(tool, arguments)
                self.refusal(tool, {})
            self.post(b'{')
            self.post(message('ping'), {'Origin': 'null'})
        self.assertEqual(log.getvalue(), '')


class Stream(io.BytesIO):
    def close(self):
        """Stay open, so a test can see how much was read."""


class FakeSocket:
    """The part of a socket that http.server uses, held in memory."""

    def __init__(self, data, fail=None):
        self.stream, self.sent, self.fail = Stream(data), b'', fail

    def makefile(self, *args, **kwargs):
        return self.stream

    def sendall(self, data):
        if self.fail:
            raise self.fail
        self.sent += data

    def settimeout(self, value):
        pass


class HandlerTests(Case):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('api_mcp', ROOT / 'api/mcp.py')
        self.module = importlib.util.module_from_spec(spec)
        elsewhere = [p for p in sys.path if Path(p).resolve() != ROOT / 'src']
        with mock.patch.object(sys, 'path', elsewhere):
            spec.loader.exec_module(self.module)
            self.path = list(sys.path)

    def head(self, method, headers):
        lines = [f'{method} /api/mcp HTTP/1.1', 'Host: example.test', *(f'{k}: {v}' for k, v in headers)]
        return ('\r\n'.join(lines) + '\r\n\r\n').encode()

    def run_handler(self, data, fail=None):
        connection = FakeSocket(data, fail)
        with recorded() as log:
            self.module.handler(connection, ('127.0.0.1', 0), None)
        self.assertEqual(log.getvalue(), '')
        return connection

    def answer(self, connection):
        head, _, body = connection.sent.partition(b'\r\n\r\n')
        first, *lines = head.decode().split('\r\n')
        headers = {k.lower(): v for k, v in (line.split(': ', 1) for line in lines)}
        return int(first.split()[1]), headers, body

    def test_it_finds_the_source_folder_itself(self):
        self.assertIn(ROOT / 'src', [Path(p).resolve() for p in self.path])

    def test_same_reply_as_the_pure_function(self):
        body = json.dumps(message('tools/call', {'name': 'trade_charges', 'arguments': TRADE}, MODERN)).encode()
        headers = {**headers_for(MODERN, 'tools/call', 'trade_charges'), 'Content-Length': str(len(body))}
        expected = self.reply(server().handle('POST', headers, body))
        status, got, sent = self.answer(self.run_handler(self.head('POST', headers.items()) + body))
        self.assertEqual((status, sent), (200, expected.body))
        self.assertEqual(got['content-type'], expected.headers['content-type'])
        self.assertEqual(got['content-length'], str(len(expected.body)))

    def test_only_http_methods_are_made_up(self):
        with self.assertRaises(AttributeError):
            self.module.handler.__new__(self.module.handler).missing

    def test_notification_has_no_body(self):
        body = json.dumps(without(message('notifications/initialized'), 'id')).encode()
        connection = self.run_handler(self.head('POST', [('Content-Length', len(body))]) + body)
        status, _, sent = self.answer(connection)
        self.assertEqual((status, sent), (202, b''))

    def test_refusals_leave_the_body_unread(self):
        allowed = ('Origin', 'https://claude.ai')
        for status, headers in ((413, [('Content-Length', LIMIT + 1)]), (403, [('Origin', 'null'), ('Content-Length', 9)]),
                                (403, [allowed, allowed, ('Content-Length', 9)]), (411, []),
                                (400, [('Content-Length', 9), ('Content-Length', 9)])):
            with self.subTest(status=status, headers=headers):
                head = self.head('POST', headers)
                connection = self.run_handler(head + b'x' * (LIMIT + 1))
                self.assertEqual(self.answer(connection)[0], status)
                self.assertEqual(connection.stream.tell(), len(head))

    def test_every_other_http_method_is_refused(self):
        for method in ('GET', 'DELETE', 'OPTIONS', 'BREW', 'HEAD'):
            with self.subTest(method):
                status, headers, body = self.answer(self.run_handler(self.head(method, [])))
                self.assertEqual((status, headers['allow']), (405, 'POST'))
                self.assertEqual(body == b'', method == 'HEAD')

    def test_unexpected_error_is_generic_and_silent(self):
        body = json.dumps(message('tools/call', {'name': 'trade_charges', 'arguments': TRADE})).encode()
        with calculator('plan_trade', side_effect=RuntimeError(SECRET)):
            connection = self.run_handler(self.head('POST', [('Content-Length', len(body))]) + body)
        self.assertEqual(self.answer(connection)[0], 500)
        self.assertNotIn(SECRET.encode(), connection.sent)

    def test_malformed_request_line_is_silent(self):
        self.assertIn(b'400', self.run_handler(b'nonsense\r\n\r\n').sent)

    def test_dropped_connection_is_silent(self):
        body = json.dumps(message('ping')).encode()
        good = self.head('POST', [('Content-Length', len(body))]) + body
        for data in (good, self.head('GET', [])):
            for error in (BrokenPipeError(), ConnectionResetError()):
                self.assertEqual(self.run_handler(data, error).sent, b'')
        cut = self.run_handler(good[:-5])  # the caller stopped halfway through the body
        self.assertNotIn(b' 200 ', cut.sent)


class HostingTests(unittest.TestCase):
    def test_rewrite_and_function_settings(self):
        config = read_json(ROOT / 'vercel.json')
        self.assertEqual(config['rewrites'], [{'source': '/mcp', 'destination': '/api/mcp'}])
        self.assertEqual(list(config['functions']), ['api/mcp.py'])
        left_out = config['functions']['api/mcp.py']['excludeFiles'].strip('{}').split(',')
        self.assertEqual(sorted(left_out), ['docs/**', 'examples/**', 'harness/**', 'tests/**', 'web-dist/**', 'web/**'])

    def test_other_hosting_settings_stay_as_they_were(self):
        config = read_json(ROOT / 'vercel.json')
        self.assertEqual(set(config) - {'rewrites', 'functions'},
                         {'$schema', 'framework', 'installCommand', 'buildCommand', 'outputDirectory', 'cleanUrls', 'git',
                          'headers'})
        self.assertIs(config['cleanUrls'], True)
        self.assertEqual(config['installCommand'], "echo 'No dependencies to install'")
        self.assertEqual([rule['source'] for rule in config['headers']], ['/(.*)', '/py/(.*)'])
        self.assertEqual(len(config['headers'][0]['headers']), 5)

    def test_static_site_does_not_ship_the_server(self):
        self.assertTrue((ROOT / 'src/ai_trading_report_card/mcp_server.py').is_file())
        spec = importlib.util.spec_from_file_location('build_web', ROOT / 'scripts/build_web.py')
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        with tempfile.TemporaryDirectory() as folder:
            out = build.build(Path(folder) / 'site')
            files = [str(path.relative_to(out)) for path in out.rglob('*')]
        self.assertFalse([name for name in files if 'mcp' in name or name.startswith('api')])

    def test_only_the_standard_library_and_no_logging_or_network(self):
        for name in ('src/ai_trading_report_card/mcp_server.py', 'api/mcp.py'):
            tree = ast.parse((ROOT / name).read_text(encoding='utf-8'))
            used = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
            used |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and not node.level}
            roots = {module.split('.')[0] for module in used}
            with self.subTest(name):
                self.assertLessEqual(roots, set(sys.stdlib_module_names) | {'ai_trading_report_card'})
                self.assertFalse(roots & {'logging', 'socket', 'urllib', 'sqlite3', 'ssl', 'subprocess'})
                self.assertNotIn('http.client', used)


if __name__ == '__main__':
    unittest.main()
