"""Prepend the skill's scripts/ directory to sys.path so tests can import generate_image."""
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "generate-images" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
