import contextlib
import csv
import io
import json
from pathlib import Path
import re
import socket
import unittest

from ai_trading_report_card.__main__ import main
from support import ROOT, EXAMPLES, cases, read_json


class ScaffoldTests(unittest.TestCase):
    def test_instruction_and_spec_links(self):
        self.assertIn('@AGENTS.md', (ROOT / 'CLAUDE.md').read_text())
        for path in ROOT.rglob('*.md'):
            for target in re.findall(r'\]\(([^)#]+)(?:#[^)]*)?\)', path.read_text()):
                if '://' not in target:
                    self.assertTrue((path.parent / target).exists(), (path, target))

    def test_requirement_traceability_and_stage(self):
        manifest = read_json(ROOT / 'harness/manifest.json')
        metadata = read_json(ROOT / 'src/ai_trading_report_card/development-stage.json')
        self.assertEqual(metadata['active_stage'], manifest['active_stage'])
        self.assertIn(manifest['active_stage'], manifest['stages'])
        self.assertEqual(set(manifest['requirements']), {f'R{i:02}' for i in range(1, 17)} | {'R19a', 'R23', 'R24', 'R25', 'R26', 'R27', 'R28', 'R29', 'R30', 'R31', 'R32'})
        spec = (ROOT / 'specs.md').read_text()
        for key, entry in manifest['requirements'].items():
            self.assertIn(key, spec)
            self.assertTrue(entry['evidence'], key)
            for path in entry['evidence']:
                self.assertTrue((ROOT / path).exists(), path)
        for entry in manifest['stages'].values():
            for filename in entry['tests']:
                self.assertTrue((ROOT / 'tests' / filename).is_file())

    def test_synthetic_assets_and_contracts_parse(self):
        decisions = [json.loads(line) for line in (EXAMPLES / 'decisions.jsonl').read_text().splitlines()]
        self.assertEqual(len({d['decision_id'] for d in decisions}), len(decisions))
        with (EXAMPLES / 'candles.csv').open() as stream:
            candles = list(csv.DictReader(stream))
        self.assertTrue(candles)
        self.assertEqual({row['symbol'] for row in candles}, {'SYNTH'})
        for filename in ('decisions', 'candle', 'config', 'result'):
            schema = read_json(ROOT / f'schemas/{filename}.schema.json')
            self.assertTrue(schema['required'])
            self.assertIn('$schema', schema)

    def test_golden_cases_are_explained_and_cover_execution(self):
        fixtures = cases()
        self.assertEqual(len({c['id'] for c in fixtures}), len(fixtures))
        self.assertGreaterEqual(len(fixtures), 19)
        for fixture in fixtures:
            self.assertTrue(fixture['hand_calculation'])
            self.assertTrue(fixture['requirements'])
            self.assertIn(fixture['expected']['status'], {'completed', 'not_entered', 'unreplayable'})
        self.assertEqual(fixtures[10]['expected']['net_pnl'], 1.596)
        self.assertEqual(fixtures[17]['expected']['fees'], 2.202)

    def test_status_is_truthful(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(['status']), 0)
        payload = json.loads(out.getvalue())
        manifest = read_json(ROOT / 'harness/manifest.json')
        self.assertEqual(payload['active_stage'], manifest['active_stage'])
        stages = list(manifest['stages'])
        self.assertEqual(payload['evaluation_available'], stages.index(manifest['active_stage']) >= stages.index('mvp'))

    def test_network_is_blocked_by_runner(self):
        with self.assertRaisesRegex(AssertionError, 'Network'):
            socket.create_connection(('example.invalid', 443))
