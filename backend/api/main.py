"""
WasteDash Standalone FastAPI Backend (Live Collector GPS Tracking).

Run independently alongside Streamlit:
    .venv\\Scripts\\python -m uvicorn api.main:app --host 127.0.0.1 --port 8001 --reload
"""

from contextlib import asynccontextmanager
import os

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api import database
from api.routes import auth as auth_routes
from api.routes import gps as gps_routes
from api.schemas import HealthResponse

load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    del app
    database.ensure_gps_indexes()
    yield


app = FastAPI(
    title="WasteDash Live GPS API",
    version="1.0.0",
    description="Authenticated FastAPI backend for live waste collector GPS tracking.",
    lifespan=lifespan,
)

_default_origins = [
    "http://localhost:8501",
    "http://localhost:8502",
    "http://127.0.0.1:8501",
    "http://127.0.0.1:8502",
]
_extra_origins = [
    o.strip()
    for o in (os.getenv("API_CORS_ORIGINS") or "").split(",")
    if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_default_origins + _extra_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth_routes.router)
app.include_router(gps_routes.router)


@app.get("/api/v1/health", response_model=HealthResponse, tags=["Health"])
def health_check() -> HealthResponse:
    ok, _ = database.check_connection()
    return HealthResponse(
        status="ok" if ok else "degraded",
        service="wastedash-gps-fastapi",
        database_connected=ok,
    )
