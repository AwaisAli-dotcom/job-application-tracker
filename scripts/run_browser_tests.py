"""Run the existing journeys; CI never publishes raw traces, mail logs or cookies."""

import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.ci_test_runner import SafeTextTestRunner


if __name__ == '__main__':
    runner = SafeTextTestRunner if os.getenv('GITHUB_ACTIONS') == 'true' else unittest.TextTestRunner
    result = runner(verbosity=2, buffer=True).run(
        unittest.defaultTestLoader.discover(str(ROOT / 'tests' / 'e2e')),
    )
    raise SystemExit(not result.wasSuccessful())
