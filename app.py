"""
WasteDash — Root Entrypoint Forwarder
Delegates execution to frontend/app.py so you can run:
    streamlit run app.py
or
    streamlit run frontend/app.py
"""
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"

for p in (str(ROOT_DIR), str(BACKEND_DIR), str(FRONTEND_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

frontend_app_path = FRONTEND_DIR / "app.py"
with open(frontend_app_path, "r", encoding="utf-8") as f:
    code = compile(f.read(), str(frontend_app_path), "exec")
    exec(code, globals())
