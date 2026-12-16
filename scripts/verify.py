#!/usr/bin/env python3
"""Run repository checks locally or one group in CI."""
import argparse
import importlib.util
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent


def run(*command):
    print('+', ' '.join(map(str, command)), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--group', choices=('all', 'standard', 'dev'), default='all')
    args = parser.parse_args()
    if args.group in ('all', 'dev') and any(
            importlib.util.find_spec(name) is None for name in ('hypothesis', 'ruff')):
        print('Development tools missing. Create a Python 3.13 venv at .venv and run '
              '.venv/bin/python -m pip install -r requirements-dev.txt; '
              'then run .venv/bin/python scripts/verify.py.', file=sys.stderr)
        return 1
    try:
        if args.group in ('all', 'standard'):
            run(sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v')
            run(sys.executable, 'tests/check_skill.py', '--self-test')
            run(sys.executable, 'tests/check_skill.py', '--all')
            for name in ('flow', 'tracker', 'runtime', 'worktree'):
                run(sys.executable, f'skills/setup-bong-skills/scripts/bong_{name}.py', '--help')
        if args.group in ('all', 'dev'):
            run(sys.executable, '-m', 'ruff', 'check', 'skills', 'tests', 'scripts')
            run(sys.executable, '-m', 'unittest', 'tests.properties', '-v')
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f'Verification failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
