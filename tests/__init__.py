"""
WasteDash Test Suite
"""
import sys
from pathlib import Path

_ROOT_DIR = Path(__file__).resolve().parent.parent
_BACKEND_DIR = _ROOT_DIR / "backend"
_FRONTEND_DIR = _ROOT_DIR / "frontend"
_TESTS_DIR = Path(__file__).resolve().parent

for _p in (str(_ROOT_DIR), str(_BACKEND_DIR), str(_FRONTEND_DIR), str(_TESTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
