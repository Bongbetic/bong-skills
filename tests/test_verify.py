"""Regression checks for the repository verification entry point."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'verify.py'
spec = importlib.util.spec_from_file_location('verify', SCRIPT)
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


class VerifyTests(unittest.TestCase):
    def test_failed_standard_check_returns_failure(self):
        with mock.patch.object(sys, 'argv', ['verify', '--group', 'standard']):
            with mock.patch.object(verify, 'run', side_effect=subprocess.CalledProcessError(1, 'check')):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(verify.main(), 1)

    def test_standard_checks_include_exactly_the_four_public_help_commands(self):
        with mock.patch.object(sys, 'argv', ['verify', '--group', 'standard']):
            with mock.patch.object(verify, 'run') as run:
                self.assertEqual(verify.main(), 0)
        help_calls = [call.args for call in run.call_args_list if call.args[-1] == '--help']
        self.assertEqual(
            {Path(call[1]).name for call in help_calls},
            {'bong_flow.py', 'bong_tracker.py', 'bong_runtime.py', 'bong_worktree.py'},
        )
        self.assertEqual(len(help_calls), 4)

    def test_missing_development_tools_gives_guidance(self):
        env = os.environ.copy()
        env.pop('PYTHONPATH', None)
        result = subprocess.run([sys.executable, '-S', str(SCRIPT), '--group', 'dev'],
                                capture_output=True, text=True, env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('pip install -r requirements-dev.txt', result.stderr)


if __name__ == '__main__':
    unittest.main()
