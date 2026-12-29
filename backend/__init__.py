"""
WasteDash Backend Package
Contains database persistence, AI services (Gemini Vision, Groq Quiz),
domain inspection logic, and FastAPI endpoints.
"""
import sys
from pathlib import Path

_ROOT_DIR = Path(__file__).resolve().parent.parent
_BACKEND_DIR = Path(__file__).resolve().parent

for _p in (str(_ROOT_DIR), str(_BACKEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
