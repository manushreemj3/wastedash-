"""
WasteDash Frontend Package
Contains Streamlit application views, CSS design system, and Leaflet GPS UI.
"""
import sys
from pathlib import Path

_ROOT_DIR = Path(__file__).resolve().parent.parent
_FRONTEND_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _ROOT_DIR / "backend"

for _p in (str(_ROOT_DIR), str(_FRONTEND_DIR), str(_BACKEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
