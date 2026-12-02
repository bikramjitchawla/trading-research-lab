import html
import re
import unittest

from ai_trading_report_card.metrics import summarize
from ai_trading_report_card.report import render_report
from support import EXAMPLES, read_json
from test_metrics import ledger_fixture


class ReportTests(unittest.TestCase):
    def test_escaped_self_contained_report_with_assumptions(self):
        rows = ledger_fixture()
        malicious = '<img src=x onerror=alert(1)>'
        rows[0]['symbol'] = malicious
        config = read_json(EXAMPLES / 'config.json')
        results = {'ledger': rows, 'summary': summarize(rows, config),
                   'manifest': {'schema_version':1, 'config':config, 'assumptions':['synthetic independent opportunities']}}
        rendered = render_report(results)
        self.assertIn(html.escape(malicious), rendered)
        self.assertNotIn(malicious, rendered)
        self.assertNotRegex(rendered.lower(), r'<script|<iframe|(?:src|href)=[\'\"](?:https?:)?//')
        for word in ('gross', 'net', 'assumptions', 'baseline', 'concentration', 'confidence', 'unreplayable'):
            self.assertIn(word, rendered.lower())
        self.assertIn('synthetic independent opportunities', rendered)


class ReportEscapingTests(unittest.TestCase):
    def test_every_user_text_field_is_escaped(self):
        bad = '"><b>x</b><script>alert(1)</script>'
        rows = ledger_fixture()
        for row in rows:
            row['decision_id'] = row['decision_id'] + bad
            row['confidence'] = bad
            row['rule_id'] = bad
        config = read_json(EXAMPLES / 'config.json')
        config['currency'] = bad
        config['exit_rules'][0]['rule_id'] = bad
        results = {'ledger': rows, 'summary': summarize(rows, config),
                   'manifest': {'config': config, 'assumptions': [bad], 'input_sha256': {'config': bad}}}
        rendered = render_report(results)
        self.assertNotIn('<script', rendered.lower())
        self.assertNotIn('<b>x</b>', rendered)
        self.assertIn(html.escape(bad), rendered)

    def test_unknown_values_are_not_shown_as_zero(self):
        rows = ledger_fixture()
        config = read_json(EXAMPLES / 'config.json')
        rendered = render_report({'ledger': rows, 'summary': summarize(rows, config), 'manifest': {'config': config}})
        unreplayable_row = next(r for r in re.findall(r'<tr>.*?</tr>', rendered) if '>u<' in r)
        self.assertIn('—', unreplayable_row)
        self.assertIn('missing_candle', rendered)
