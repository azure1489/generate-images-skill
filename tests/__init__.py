"""Test package init — ensures the tests/ directory is on sys.path so that
`import conftest_path` resolves correctly when running via
`python -m unittest tests.test_generate_image`."""
import sys
from pathlib import Path

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
