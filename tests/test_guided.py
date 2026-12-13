"""R16 preflight must validate exactly what will run, without trading."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ai_trading_report_card import browser
from ai_trading_report_card.webapp import FORM_DEFAULTS
from support import EXAMPLES


class GuidedTests(unittest.TestCase):
    def setUp(self):
        self.inputs = [EXAMPLES / name for name in ('decisions.jsonl', 'candles.csv')]
        self.config = EXAMPLES / 'config.json'

    def test_uploaded_review_has_no_replay_or_downloads(self):
        with patch.object(browser, 'evaluate_bundle', side_effect=AssertionError('premature replay')):
            review = browser.preview_paths(*self.inputs, self.config)
        self.assertEqual(review['config'], json.loads(self.config.read_text()))
        self.assertEqual(review['decisions'], 3)
        self.assertEqual(review['candles'], len(self.inputs[1].read_text().splitlines()) - 1)
        self.assertEqual(review['warnings'], ['Zero entry and exit slippage'])
        self.assertNotIn('files', review)
        json.dumps(review)

    def test_form_and_upload_reproduce_identical_results(self):
        form = dict(FORM_DEFAULTS, rule_fixed='on', rule_breakeven='on',
                    session_close='09:30', flat_per_order='1')
        preview = browser.preview_paths(*self.inputs, form=form)
        # The bundled example calls this rule 'be'. Use the form's ID for identical inputs.
        expected = json.loads(self.config.read_text())
        expected['exit_rules'][1]['rule_id'] = 'breakeven'
        self.assertEqual(preview['config'], expected)
        via_form = browser.evaluate_paths(*self.inputs, form=form)
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / 'config.json'
            config.write_text(json.dumps(expected))
            uploaded = browser.evaluate_paths(*self.inputs, config)
        for name in ('ledger.json', 'summary.json'):
            self.assertEqual(via_form['files'][name], uploaded['files'][name])

    def test_zero_warnings_and_invalid_inputs(self):
        form = dict(FORM_DEFAULTS, rule_fixed='on', entry_slippage_bps='2')
        preview = browser.preview_paths(*self.inputs, form=form)
        self.assertEqual(preview['warnings'], ['Zero fees', 'Zero exit slippage'])
        for bad in (browser.preview_paths(*self.inputs, form=dict(form, bar_minutes='0')),
                    browser.preview_paths(self.config, self.inputs[1], self.config)):
            self.assertFalse(bad['ok'])
            self.assertIn('error', bad)
            self.assertNotIn('config', bad)
