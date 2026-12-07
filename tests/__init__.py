"""Test package for bong-skills.

Adds this directory to sys.path so that `import helpers` also works when the
tests are named as a package, for example `python3 -m unittest tests.test_common`
run from the repository root.
"""

import sys
from pathlib import Path

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)
