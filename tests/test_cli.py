import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from ai_trading_report_card.__main__ import main
from support import EXAMPLES


class CLITests(unittest.TestCase):
    def invoke(self, args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                return main(args)
            except SystemExit as exc:
                return exc.code

    def args(self, output):
        return ['evaluate', '--decisions', str(EXAMPLES / 'decisions.jsonl'),
                '--candles', str(EXAMPLES / 'candles.csv'), '--config', str(EXAMPLES / 'config.json'),
                '--output', str(output)]

    def test_offline_export_hashes_repeatability_and_overwrite(self):
        paths = [EXAMPLES / n for n in ('decisions.jsonl', 'candles.csv', 'config.json')]
        before = {p.name:p.read_bytes() for p in paths}
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / 'report'
            args = self.args(output)
            self.assertEqual(self.invoke(args), 0)
            files = {'manifest.json','ledger.json','summary.json','report.html'}
            self.assertTrue(files <= {p.name for p in output.iterdir()})
            ledger = json.loads((output / 'ledger.json').read_text())
            summary = json.loads((output / 'summary.json').read_text())
            manifest = json.loads((output / 'manifest.json').read_text())
            self.assertEqual(len(ledger), 6)
            for path in paths:
                self.assertEqual(manifest['input_sha256'][path.stem], hashlib.sha256(before[path.name]).hexdigest())
            self.assertEqual(self.invoke(args), 2)
            self.assertEqual(self.invoke(args + ['--overwrite']), 0)
            self.assertEqual(ledger, json.loads((output / 'ledger.json').read_text()))
            self.assertEqual(summary, json.loads((output / 'summary.json').read_text()))
            other = Path(temp) / 'other'
            self.assertEqual(self.invoke(self.args(other)), 0)
            self.assertEqual(ledger, json.loads((other / 'ledger.json').read_text()))
        self.assertEqual(before, {p.name:p.read_bytes() for p in paths})

    def test_bad_input_produces_no_success_artifacts(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / 'report'
            args = self.args(output)
            args[args.index('--decisions')+1] = str(Path(temp) / 'absent.jsonl')
            self.assertEqual(self.invoke(args), 2)
            self.assertFalse(output.exists() and any(output.iterdir()))

    def test_input_directory_is_not_an_output_target(self):
        # Never pass the shared example directory as output: use only a temporary copy.
        import shutil
        with tempfile.TemporaryDirectory() as temp:
            for source in EXAMPLES.iterdir():
                shutil.copyfile(source, Path(temp) / source.name)
            args = ['evaluate', '--decisions', str(Path(temp)/'decisions.jsonl'),
                    '--candles', str(Path(temp)/'candles.csv'), '--config', str(Path(temp)/'config.json'),
                    '--output', temp, '--overwrite']
            before = {p.name:p.read_bytes() for p in Path(temp).iterdir()}
            self.assertEqual(self.invoke(args), 2)
            self.assertEqual(before, {p.name:p.read_bytes() for p in Path(temp).iterdir()})


class CLISafetyAndDeterminismTests(unittest.TestCase):
    def setUp(self):
        import shutil
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inputs = self.root / 'inputs'
        self.inputs.mkdir()
        for source in EXAMPLES.iterdir():
            shutil.copyfile(source, self.inputs / source.name)

    def invoke(self, args):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            try:
                code = main(args)
            except SystemExit as exc:
                code = exc.code
        self.stderr = err.getvalue()
        return code

    def args(self, output, inputs=None):
        d = inputs or self.inputs
        return ['evaluate', '--decisions', str(d / 'decisions.jsonl'), '--candles', str(d / 'candles.csv'),
                '--config', str(d / 'config.json'), '--output', str(output)]

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.inputs.iterdir()}

    def test_unsafe_outputs_rejected_even_with_overwrite(self):
        alias = self.root / 'alias'
        alias.symlink_to(self.inputs, target_is_directory=True)
        before = self.snapshot()
        for output in (self.inputs, self.inputs / 'config.json', alias, self.inputs / '.' ):
            with self.subTest(output=str(output)):
                self.assertEqual(self.invoke(self.args(output) + ['--overwrite']), 2)
                self.assertIn('input', self.stderr)
        self.assertEqual(before, self.snapshot())

    def test_output_that_is_a_file_is_rejected(self):
        target = self.root / 'file.txt'
        target.write_text('keep')
        self.assertEqual(self.invoke(self.args(target)), 2)
        self.assertEqual(target.read_text(), 'keep')

    def test_missing_argument_is_usage_error(self):
        self.assertEqual(self.invoke(['evaluate', '--decisions', 'x']), 2)

    def test_invalid_config_creates_nothing(self):
        config = json.loads((self.inputs / 'config.json').read_text())
        config['bar_minutes'] = 7
        (self.inputs / 'config.json').write_text(json.dumps(config))
        output = self.root / 'out'
        self.assertEqual(self.invoke(self.args(output)), 2)
        self.assertIn('bar_minutes', self.stderr)
        self.assertFalse(output.exists())

    def test_reordered_inputs_give_identical_results(self):
        first = self.root / 'first'
        self.assertEqual(self.invoke(self.args(first)), 0)
        shuffled = self.root / 'shuffled'
        shuffled.mkdir()
        lines = (self.inputs / 'decisions.jsonl').read_text().splitlines()
        (shuffled / 'decisions.jsonl').write_text('\n'.join(reversed(lines)) + '\n')
        rows = (self.inputs / 'candles.csv').read_text().splitlines()
        (shuffled / 'candles.csv').write_text('\n'.join([rows[0]] + rows[:0:-1]) + '\n')
        (shuffled / 'config.json').write_bytes((self.inputs / 'config.json').read_bytes())
        second = self.root / 'second'
        self.assertEqual(self.invoke(self.args(second, shuffled)), 0)
        for name in ('ledger.json', 'summary.json'):
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes(), name)
        m1 = json.loads((first / 'manifest.json').read_text())
        m2 = json.loads((second / 'manifest.json').read_text())
        self.assertNotEqual(m1['input_sha256']['decisions'], m2['input_sha256']['decisions'])
        m1.pop('input_sha256'); m2.pop('input_sha256')
        self.assertEqual(m1, m2)

    def test_manifest_provenance_and_no_wall_clock(self):
        output = self.root / 'out'
        self.assertEqual(self.invoke(self.args(output)), 0)
        manifest = json.loads((output / 'manifest.json').read_text())
        for key in ('tool_version', 'schema_version', 'development_stage', 'config', 'assumptions', 'input_sha256'):
            self.assertIn(key, manifest)
        self.assertEqual(set(manifest['input_sha256']), {'decisions', 'candles', 'config'})
        text = (output / 'manifest.json').read_text().lower()
        self.assertNotIn('generated', text)
        self.assertIn('not a capital-constrained portfolio', text)
        ledger = json.loads((output / 'ledger.json').read_text())
        schema = json.loads((Path(__file__).resolve().parents[1] / 'schemas/result.schema.json').read_text())
        for row in ledger:
            self.assertEqual(set(row), set(schema['properties']))
        self.assertEqual([(r['decision_id'], r['rule_id']) for r in ledger],
                         [('synthetic-01', 'be'), ('synthetic-01', 'fixed'), ('synthetic-03', 'be'),
                          ('synthetic-03', 'fixed'), ('synthetic-02', 'be'), ('synthetic-02', 'fixed')])


class DatasetValidatorTests(unittest.TestCase):
    """scripts/validate_dataset.py must fail loudly, not just pass."""

    def setUp(self):
        import importlib.util, shutil
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location('validate_dataset', root / 'scripts/validate_dataset.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        for source in EXAMPLES.iterdir():
            shutil.copyfile(source, self.dir / source.name)
        self.expected = json.loads((self.dir / 'expected.json').read_text())

    def run_validator(self):
        (self.dir / 'expected.json').write_text(json.dumps(self.expected))
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            code = self.module.main([str(self.dir)])
        return code, out.getvalue()

    def test_template_matches(self):
        self.assertEqual(self.run_validator()[0], 0)

    def test_wrong_number_is_reported(self):
        self.expected['outcomes'][0]['expected']['net_pnl'] = 0.01
        code, out = self.run_validator()
        self.assertEqual(code, 1)
        self.assertIn('net_pnl expected 0.01', out)

    def test_missing_outcome_is_reported(self):
        self.expected['outcomes'].pop()
        code, out = self.run_validator()
        self.assertEqual(code, 1)
        self.assertIn('no independently checked outcome', out)

    def test_hand_calculation_required(self):
        self.expected['outcomes'][0]['hand_calculation'] = ' '
        self.assertEqual(self.run_validator()[0], 2)

    def test_dataset_files_unchanged(self):
        self.run_validator()  # writes expected.json once, then validates
        before = {p.name: p.read_bytes() for p in self.dir.iterdir()}
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.module.main([str(self.dir)]), 0)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.dir.iterdir()})
