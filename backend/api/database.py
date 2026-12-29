"""
Standalone MongoDB Atlas connection helper for the WasteDash FastAPI backend.

Connects to the same MongoDB database defined in `.env` (`MONGODB_URI` / `MONGODB_DB_NAME`)
without importing Streamlit, and manages indexes for the `collector_locations` collection
including a MongoDB TTL expiry index so stale GPS coordinates are automatically purged.
"""

import os
from pathlib import Path
import pymongo
from dotenv import load_dotenv

_ROOT_DIR = Path(__file__).resolve().parent.parent.parent
_ENV_PATH = _ROOT_DIR / ".env"
if _ENV_PATH.exists():
    load_dotenv(dotenv_path=_ENV_PATH)
load_dotenv()

_client = None
_db = None
_indexes_initialized = False

ACTIVE_BOOKING_STATUSES = ("in_progress", "Accepted", "Picked up")
COMPLETED_BOOKING_STATUSES = ("completed", "Completed")
CANCELLED_BOOKING_STATUSES = ("Cancelled", "cancelled")


def get_client():
    global _client
    if _client is None:
        if _ENV_PATH.exists():
            load_dotenv(dotenv_path=_ENV_PATH)
        load_dotenv()
        uri = (os.getenv("MONGODB_URI") or "").strip()
        if not uri:
            raise RuntimeError("MONGODB_URI is not set in environment or .env file.")

        client_kwargs = {
            "serverSelectionTimeoutMS": 5000,
            "connectTimeoutMS": 5000,
        }
        try:
            import certifi
            client_kwargs["tlsCAFile"] = certifi.where()
        except ImportError:
            pass

        _client = pymongo.MongoClient(uri, **client_kwargs)
    return _client


def get_db():
    global _db
    if _db is None:
        client = get_client()
        db_name = (os.getenv("MONGODB_DB_NAME") or "wastedash").strip() or "wastedash"
        try:
            default_db = client.get_default_database()
            _db = default_db if default_db is not None else client[db_name]
        except Exception:
            _db = client[db_name]
    return _db


def ensure_gps_indexes(force: bool = False) -> bool:
    """Create indexes on `collector_locations` (including TTL expiry on `expires_at`)."""
    global _indexes_initialized
    if _indexes_initialized and not force:
        return True
    try:
        database = get_db()
        database.collector_locations.create_index("pickup_id", unique=True)
        database.collector_locations.create_index("collector_id")
        database.collector_locations.create_index("updated_at")
        # Automatic MongoDB TTL purge once expires_at is reached
        database.collector_locations.create_index("expires_at", expireAfterSeconds=0)
        _indexes_initialized = True
        return True
    except Exception:
        return False


def check_connection():
    try:
        client = get_client()
        client.admin.command("ping")
        return True, None
    except Exception as exc:
        return False, str(exc)
