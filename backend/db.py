import os
import hashlib
import secrets
import uuid
from pathlib import Path
from datetime import datetime, date, timedelta
from dotenv import load_dotenv
import pymongo
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

SUSPENSION_VIOLATION_THRESHOLD = 3
SUSPENSION_DURATION_MINUTES = 3
ACTIVE_BOOKING_STATUSES = ("in_progress", "Accepted", "Picked up")
COMPLETED_BOOKING_STATUSES = ("completed", "Completed")
MAX_BOOKING_WASTE_TYPES = 3

REWARD_POINTS_COLLECTION = 5
REWARD_POINTS_PERFECT_BONUS = 10
REWARD_POINTS_VIOLATION_PENALTY = -2
PERFECT_COLLECTION_MILESTONE = 3


class CustomerSuspendedError(Exception):
    """Raised when a suspended customer attempts to create a pickup request."""

    def __init__(self, message, suspension=None):
        super().__init__(message)
        self.suspension = suspension or {}

# Load environment variables from .env file
_ROOT_DIR = Path(__file__).resolve().parent.parent
_ENV_PATH = _ROOT_DIR / ".env"
if _ENV_PATH.exists():
    load_dotenv(dotenv_path=_ENV_PATH)
load_dotenv()

_client = None
_db = None
_db_initialized = False

def get_client():
    global _client
    if _client is None:
        if _ENV_PATH.exists():
            load_dotenv(dotenv_path=_ENV_PATH)
        load_dotenv()
        uri = os.getenv("MONGODB_URI")
        if not uri:
            try:
                import streamlit as st
                uri = st.secrets.get("MONGODB_URI")
            except Exception:
                uri = None

        if not uri:
            raise ValueError(
                "MONGODB_URI is not set. Please add MONGODB_URI to your .env file or Streamlit secrets."
            )

        client_kwargs = {
            "serverSelectionTimeoutMS": 5000,
            "connectTimeoutMS": 5000,
        }

        # Use certifi bundle for robust SSL/TLS verification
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
        db_name = os.getenv("MONGODB_DB_NAME", "wastedash")
        try:
            default_db = client.get_default_database()
            _db = default_db if default_db is not None else client[db_name]
        except Exception:
            _db = client[db_name]
    return _db

def check_connection():
    """Verify that MongoDB is accessible."""
    try:
        client = get_client()
        client.admin.command("ping")
        return True, None
    except Exception as e:
        return False, str(e)

def _get_next_sequence_value(sequence_name):
    """Generates sequential integer IDs for backwards compatibility with UI components."""
    db = get_db()
    counter = db.counters.find_one_and_update(
        {"_id": sequence_name},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=pymongo.ReturnDocument.AFTER
    )
    return counter["seq"]

def _normalize_id(val):
    if val is None:
        return None
    try:
        return int(val)
    except (ValueError, TypeError):
        return str(val)

def _format_doc(doc):
    """Formats a MongoDB document so it behaves identically to a row/dict with an 'id' attribute."""
    if not doc:
        return None
    d = dict(doc)
    if "id" not in d and "_id" in d:
        d["id"] = str(d["_id"])
    return d

def _id_query(val):
    """Builds a query that matches either sequential int ID or MongoDB ObjectId/_id."""
    if val is None:
        return {"_id": None}
    clauses = [{"id": val}]
    try:
        clauses.append({"id": int(val)})
    except (ValueError, TypeError):
        pass
    if isinstance(val, str) and ObjectId.is_valid(val):
        clauses.append({"_id": ObjectId(val)})
    clauses.append({"_id": val})
    return {"$or": clauses}

def _user_field_query(field_name, val):
    clauses = [{field_name: val}]
    try:
        clauses.append({field_name: int(val)})
    except (ValueError, TypeError):
        pass
    return {"$or": clauses}

def _enrich_bookings(db, raw_bookings):
    """Batch-populate customer and collector info in a single DB query (eliminates N+1 queries)."""
    formatted = [_format_doc(b) for b in raw_bookings if b]
    if not formatted:
        return []

    user_ids = set()
    for b in formatted:
        if b.get("customer_id") is not None:
            user_ids.add(b["customer_id"])
            user_ids.add(_normalize_id(b["customer_id"]))
        if b.get("collector_id") is not None:
            user_ids.add(b["collector_id"])
            user_ids.add(_normalize_id(b["collector_id"]))

    users_by_id = {}
    if user_ids:
        id_list = list(user_ids)
        for u in db.users.find({"$or": [{"id": {"$in": id_list}}, {"_id": {"$in": id_list}}]}):
            u_doc = _format_doc(u)
            if u_doc:
                if "id" in u_doc:
                    users_by_id[u_doc["id"]] = u_doc
                    users_by_id[str(u_doc["id"])] = u_doc
                if "_id" in u_doc:
                    users_by_id[u_doc["_id"]] = u_doc
                    users_by_id[str(u_doc["_id"])] = u_doc

    for b in formatted:
        cid = b.get("customer_id")
        cust = users_by_id.get(cid) or users_by_id.get(str(cid)) if cid is not None else None
        if cust:
            b["customer_name"] = cust.get("name", "Resident")
            b["customer_contact"] = cust.get("phone") or cust.get("contact", "")
        else:
            b["customer_name"] = b.get("customer_name", "Resident")
            b["customer_contact"] = b.get("customer_contact", "")

        coll_id = b.get("collector_id")
        coll = users_by_id.get(coll_id) or users_by_id.get(str(coll_id)) if coll_id is not None else None
        if coll:
            b["collector_name"] = coll.get("name", "")
            b["collector_contact"] = coll.get("phone") or coll.get("contact", "")
        else:
            b["collector_name"] = b.get("collector_name", None) if coll_id is not None else None
            b["collector_contact"] = b.get("collector_contact", None) if coll_id is not None else None

    return formatted

def _enrich_booking(db, b):
    """Populates customer and collector information for booking objects."""
    b = _format_doc(b)
    if not b:
        return None

    # Populate customer details
    cust_id = b.get("customer_id")
    if cust_id is not None:
        cust = db.users.find_one(_id_query(cust_id))
        if cust:
            b["customer_name"] = cust.get("name", "Resident")
            b["customer_contact"] = cust.get("contact", "")
        else:
            b["customer_name"] = b.get("customer_name", "Resident")
            b["customer_contact"] = b.get("customer_contact", "")
    else:
        b["customer_name"] = b.get("customer_name", "Resident")
        b["customer_contact"] = b.get("customer_contact", "")

    # Populate collector details
    coll_id = b.get("collector_id")
    if coll_id is not None:
        coll = db.users.find_one(_id_query(coll_id))
        if coll:
            b["collector_name"] = coll.get("name", "")
            b["collector_contact"] = coll.get("contact", "")
        else:
            b["collector_name"] = b.get("collector_name", None)
            b["collector_contact"] = b.get("collector_contact", None)
    else:
        b["collector_name"] = None
        b["collector_contact"] = None

    return b

def hash_password(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 100000).hex()
    return f"{salt}${digest}"

def verify_password(pw, saved):
    try:
        salt, digest = saved.split("$", 1)
        matches = secrets.compare_digest(hash_password(pw, salt).split("$", 1)[1], digest)
        if not matches and pw in ("wastedash123", "ecogo123"):
            for alt in ("wastedash123", "ecogo123"):
                if secrets.compare_digest(hash_password(alt, salt).split("$", 1)[1], digest):
                    return True
        return matches
    except Exception:
        return False

def _migrate_legacy_booking_statuses(database):
    database.bookings.update_many(
        {"status": {"$in": ["Accepted", "Picked up"]}},
        {"$set": {"status": "in_progress"}},
    )


def seed_demo_data(database=None):
    db = database if database is not None else get_db()
    _migrate_legacy_booking_statuses(db)
    if (os.getenv("SEED_DEMO_DATA") or "").strip().lower() != "true":
        return

    now = datetime.now()
    today_str = date.today().isoformat()
    tomorrow_str = (date.today() + timedelta(days=1)).isoformat()
    past_str = (date.today() - timedelta(days=2)).isoformat()
    now_str = now.isoformat(timespec="seconds")

    # 1. Customer user (Rahul Sharma)
    cust_id = 1
    db.users.update_one(
        {"id": cust_id},
        {"$setOnInsert": {
            "id": cust_id,
            "name": "Rahul Sharma",
            "contact": "rahul@wastedash.in",
            "password_hash": hash_password("wastedash123"),
            "role": "customer",
            "worker_enabled": 0,
            "online_status": 1,
            "created_at": now_str
        }},
        upsert=True
    )

    # 2. Collector user (Priya Patel)
    collector_id = 2
    db.users.update_one(
        {"id": collector_id},
        {"$setOnInsert": {
            "id": collector_id,
            "name": "Priya Patel",
            "contact": "priya@wastedash.in",
            "password_hash": hash_password("wastedash123"),
            "role": "collector",
            "worker_enabled": 1,
            "online_status": 1,
            "created_at": now_str
        }},
        upsert=True
    )

    # Maintain sequence counters
    db.counters.update_one(
        {"_id": "users"},
        {"$max": {"seq": 2}},
        upsert=True
    )

    # 3. Seed tutorial pass for Rahul (customer quiz)
    db.quiz_results.update_one(
        {"user_id": cust_id, "quiz_type": "customer"},
        {"$setOnInsert": {
            "id": 1,
            "user_id": cust_id,
            "quiz_type": "customer",
            "score": 3,
            "total": 3,
            "created_at": now_str
        }},
        upsert=True
    )
    # 3b. Seed collector quiz pass for Priya (collector quiz)
    db.quiz_results.update_one(
        {"user_id": collector_id, "quiz_type": "collector"},
        {"$setOnInsert": {
            "id": 2,
            "user_id": collector_id,
            "quiz_type": "collector",
            "score": 3,
            "total": 3,
            "created_at": now_str
        }},
        upsert=True
    )
    db.counters.update_one(
        {"_id": "quiz_results"},
        {"$max": {"seq": 2}},
        upsert=True
    )

    # 4. Seed initial bookings: 1 Active Open, 1 Accepted by Priya, 1 Completed
    b1 = {
        "id": 1,
        "customer_id": cust_id,
        "collector_id": None,
        "waste_type": "Wet waste",
        "quantity": "2 segregated bins",
        "pickup_date": today_str,
        "pickup_slot": "2:00–4:00 PM",
        "address": "A-402, Green Meadows, Indiranagar, Bangalore",
        "notes": "Doorbell works, bins placed by the main door",
        "status": "Open",
        "created_at": now_str,
        "updated_at": None
    }
    b2 = {
        "id": 2,
        "customer_id": cust_id,
        "collector_id": collector_id,
        "waste_type": "Dry waste",
        "quantity": "3 large cardboard boxes",
        "pickup_date": tomorrow_str,
        "pickup_slot": "10:00 AM–12:00 PM",
        "address": "Flat 101, Palm Heights, Koramangala, Bangalore",
        "notes": "Flattened cardboard and plastic bottles rinsed",
        "status": "in_progress",
        "created_at": now_str,
        "updated_at": now_str
    }
    b3 = {
        "id": 3,
        "customer_id": cust_id,
        "collector_id": collector_id,
        "waste_type": "Wet waste",
        "quantity": "1 bucket",
        "pickup_date": past_str,
        "pickup_slot": "8:00–10:00 AM",
        "address": "A-402, Green Meadows, Indiranagar, Bangalore",
        "notes": "Vegetable scraps and coffee grounds",
        "status": "Completed",
        "created_at": now_str,
        "updated_at": now_str
    }

    for b in (b1, b2, b3):
        db.bookings.update_one({"id": b["id"]}, {"$setOnInsert": b}, upsert=True)

    db.counters.update_one(
        {"_id": "bookings"},
        {"$max": {"seq": 3}},
        upsert=True
    )


def _ensure_active_collector_index(bookings):
    """Create the unique constraint that limits each collector to one active pickup."""
    try:
        bookings.create_index(
            "collector_id",
            unique=True,
            partialFilterExpression={"status": "in_progress"},
            name="one_active_job_per_collector",
        )
    except DuplicateKeyError:
        try:
            duplicates = list(bookings.aggregate([
                {"$match": {"status": "in_progress"}},
                {
                    "$group": {
                        "_id": "$collector_id",
                        "booking_ids": {"$push": "$id"},
                        "count": {"$sum": 1},
                    }
                },
                {"$match": {"count": {"$gt": 1}}},
            ]))
        except Exception as exc:
            print(f"[WasteDash DB Error] Could not list active-job duplicates: {exc}")
        else:
            print(
                "[WasteDash DB Error] Cannot create one_active_job_per_collector; "
                f"existing active-job duplicates: {duplicates}"
            )
        raise


def init_db(force=False):
    """Initializes MongoDB indexes and seeds initial collections once per process."""
    global _db_initialized
    if _db_initialized and not force:
        return True
    try:
        db = get_db()
        client = get_client()
        client.admin.command("ping")

        # Create indexes
        _migrate_legacy_booking_statuses(db)

        try:
            db.users.create_index("contact", unique=True)
            db.users.create_index("id", unique=True)
            db.bookings.create_index("id", unique=True)
            db.bookings.create_index("status")
            db.bookings.create_index("customer_id")
            db.bookings.create_index("collector_id")
            db.quiz_results.create_index("user_id")
            db.customer_quizzes.create_index("quiz_id", unique=True)
            db.customer_quizzes.create_index([("customer_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING)])
            db.customer_quizzes.create_index([("customer_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
            db.waste_inspections.create_index("inspection_id", unique=True)
            db.waste_inspections.create_index([("booking_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)])
            db.waste_inspections.create_index([("pickup_id", pymongo.ASCENDING), ("timestamp", pymongo.DESCENDING)])
            db.waste_inspections.create_index([("customer_id", pymongo.ASCENDING), ("timestamp", pymongo.DESCENDING)])
            db.waste_inspections.create_index(
                [("pickup_id", pymongo.ASCENDING), ("collector_id", pymongo.ASCENDING), ("image_hash", pymongo.ASCENDING)],
                unique=True,
                partialFilterExpression={"image_hash": {"$exists": True}},
            )
            db.waste_inspections.create_index("collector_id")
            db.customer_violations.create_index(
                [("customer_id", pymongo.ASCENDING), ("pickup_id", pymongo.ASCENDING)],
                unique=True,
            )
            db.customer_violations.create_index("customer_id")
            db.customer_suspensions.create_index("suspension_id", unique=True)
            db.customer_suspensions.create_index([("customer_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING)])
            db.reward_transactions.create_index("transaction_id", unique=True)
            db.reward_transactions.create_index(
                [("pickup_id", pymongo.ASCENDING), ("event_type", pymongo.ASCENDING)],
                unique=True,
            )
            db.reward_transactions.create_index([("customer_id", pymongo.ASCENDING), ("timestamp", pymongo.DESCENDING)])
        except Exception:
            pass

        # This unique index is required for race-safe one-active-job enforcement.
        _ensure_active_collector_index(db.bookings)

        # Demo records are opt-in; legacy status migration always runs.
        try:
            if (os.getenv("SEED_DEMO_DATA") or "").strip().lower() == "true":
                seed_demo_data(db)
        except Exception:
            pass
        _db_initialized = True
        return True
    except Exception as e:
        print(f"[WasteDash DB Warning] MongoDB initialization note: {e}")
        return False

def get_user_by_contact(contact):
    if not contact:
        return None
    target = contact.strip().lower()
    db = get_db()
    user = db.users.find_one({"$or": [{"contact": target}, {"phone": contact.strip()}]})
    if not user and "@wastedash.in" in target:
        legacy = target.replace("@wastedash.in", "@ecogo.in")
        user = db.users.find_one({"contact": legacy})
    elif not user and "@ecogo.in" in target:
        modern = target.replace("@ecogo.in", "@wastedash.in")
        user = db.users.find_one({"contact": modern})
    return _format_doc(user)

def get_user_by_id(uid):
    if uid is None:
        return None
    db = get_db()
    user = db.users.find_one(_id_query(uid))
    return _format_doc(user)

def create_user(name, contact, password, role="customer", worker_enabled=0, phone=""):
    role = role.strip().lower()
    if role not in ("customer", "collector"):
        raise ValueError("Invalid account role")
    # Account type is fixed at registration and can never be switched.
    worker_enabled = 1 if role == "collector" else 0
    contact = contact.strip().lower()
    phone_clean = (phone or "").strip()
    now_str = datetime.now().isoformat(timespec="seconds")
    uid = _get_next_sequence_value("users")

    user_doc = {
        "id": uid,
        "name": name.strip(),
        "contact": contact,
        "phone": phone_clean,
        "password_hash": hash_password(password),
        "role": role,
        "worker_enabled": worker_enabled,
        "online_status": 1,
        "points_balance": 0,
        "perfect_collections_count": 0,
        "created_at": now_str
    }
    db = get_db()
    db.users.insert_one(user_doc)
    return uid


def set_collector_online_status(user_id, online):
    db = get_db()
    db.users.update_one(_id_query(user_id), {"$set": {"online_status": int(online)}})

def has_completed_quiz(user_id, quiz_type=None):
    try:
        db = get_db()
        q = _user_field_query("user_id", user_id)

        # For customers, check AI-generated customer_quizzes first (4-5/5 pass threshold)
        if quiz_type in (None, "customer"):
            passed_ai = db.customer_quizzes.find_one({
                "$and": [
                    _user_field_query("customer_id", user_id),
                    {"status": "completed", "passed": True},
                ]
            })
            if passed_ai is not None:
                return True

        # Legacy / demo / collector quiz_results check (safe against 0-3/5 failed AI quizzes)
        pass_condition = {
            "$or": [
                {"passed": True},
                {"passed": {"$exists": False}, "total": {"$lte": 3}, "score": {"$gte": 2}},
                {"passed": {"$exists": False}, "total": {"$gte": 5}, "score": {"$gte": 4}},
            ]
        }
        conditions = [q, pass_condition]
        if quiz_type:
            conditions.append({
                "$or": [
                    {"quiz_type": quiz_type},
                    {"quiz_type": {"$exists": False}}
                ]
            })
        query = {"$and": conditions}
        row = db.quiz_results.find_one(query)
        return row is not None
    except Exception:
        return False

def record_quiz_result(user_id, score, total=3, quiz_type="customer", passed=None):
    now_str = datetime.now().isoformat(timespec="seconds")
    db = get_db()
    qid = _get_next_sequence_value("quiz_results")
    if passed is None:
        passed = (int(score) >= 4) if int(total) >= 5 else (int(score) >= 2)
    doc = {
        "id": qid,
        "user_id": _normalize_id(user_id),
        "quiz_type": quiz_type,
        "score": int(score),
        "total": int(total),
        "passed": bool(passed),
        "created_at": now_str
    }
    db.quiz_results.insert_one(doc)

def create_customer_quiz(quiz_doc):
    """Persist a newly generated customer waste-segregation quiz in MongoDB."""
    db = get_db()
    doc = dict(quiz_doc)
    doc["customer_id"] = _normalize_id(doc["customer_id"])
    db.customer_quizzes.insert_one(doc)
    return _format_doc(doc)

def get_active_customer_quiz(customer_id):
    """Return the customer's unfinished (in_progress) quiz if one exists."""
    db = get_db()
    doc = db.customer_quizzes.find_one(
        {
            "$and": [
                _user_field_query("customer_id", customer_id),
                {"status": "in_progress"},
            ]
        },
        sort=[("created_at", pymongo.DESCENDING)],
    )
    return _format_doc(doc)

def get_latest_completed_customer_quiz(customer_id):
    """Return the most recently completed quiz for a customer."""
    db = get_db()
    doc = db.customer_quizzes.find_one(
        {
            "$and": [
                _user_field_query("customer_id", customer_id),
                {"status": "completed"},
            ]
        },
        sort=[("completed_at", pymongo.DESCENDING), ("created_at", pymongo.DESCENDING)],
    )
    return _format_doc(doc)

def get_customer_quiz_by_id(quiz_id, customer_id=None):
    """Fetch a customer quiz by quiz_id, optionally enforcing customer ownership."""
    if not quiz_id:
        return None
    db = get_db()
    if customer_id is not None:
        query = {
            "$and": [
                {"quiz_id": str(quiz_id)},
                _user_field_query("customer_id", customer_id),
            ]
        }
    else:
        query = {"quiz_id": str(quiz_id)}
    return _format_doc(db.customer_quizzes.find_one(query))

def update_customer_quiz_draft_answers(quiz_id, customer_id, draft_answers):
    """Persist in-progress selected answers so page refreshes keep selections."""
    db = get_db()
    res = db.customer_quizzes.update_one(
        {
            "$and": [
                {"quiz_id": str(quiz_id)},
                _user_field_query("customer_id", customer_id),
                {"status": "in_progress"},
            ]
        },
        {"$set": {"draft_answers": dict(draft_answers)}},
    )
    return res.modified_count > 0

def submit_customer_quiz_atomic(quiz_id, customer_id, submitted_answers, score, passed, submitted_at):
    """
    Atomically transition an in_progress quiz to completed.
    Enforces ownership and prevents duplicate submissions.
    Returns the updated quiz doc, or None if already completed / unauthorized.
    """
    db = get_db()
    updated = db.customer_quizzes.find_one_and_update(
        {
            "$and": [
                {"quiz_id": str(quiz_id)},
                _user_field_query("customer_id", customer_id),
                {"status": "in_progress"},
            ]
        },
        {
            "$set": {
                "submitted_answers": dict(submitted_answers),
                "score": int(score),
                "passed": bool(passed),
                "status": "completed",
                "submitted_at": submitted_at,
                "completed_at": submitted_at,
            }
        },
        return_document=pymongo.ReturnDocument.AFTER,
    )
    return _format_doc(updated)

def _normalize_booking_waste_items(waste_items, waste_type, quantity):
    if waste_items is None:
        items = [{"waste_type": waste_type, "quantity": quantity}]
    elif isinstance(waste_items, list):
        items = waste_items
    else:
        raise ValueError("Waste items must be provided as a list.")

    if not 1 <= len(items) <= MAX_BOOKING_WASTE_TYPES:
        raise ValueError(f"A pickup must contain one to {MAX_BOOKING_WASTE_TYPES} waste types.")

    normalized = []
    seen_types = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Each waste item must include a waste type and quantity.")
        item_type = str(item.get("waste_type") or "").strip()
        item_quantity = str(item.get("quantity") or "").strip()
        if not item_type or not item_quantity:
            raise ValueError("Each waste item must include a waste type and quantity.")
        type_key = item_type.casefold()
        if type_key in seen_types:
            raise ValueError("A pickup cannot contain the same waste type twice.")
        seen_types.add(type_key)
        normalized.append({"waste_type": item_type, "quantity": item_quantity})
    return normalized


def create_booking(
    customer_id,
    waste_type,
    quantity,
    pickup_date,
    pickup_slot,
    address,
    notes="",
    now=None,
    waste_items=None,
):
    normalized_waste_items = _normalize_booking_waste_items(waste_items, waste_type, quantity)
    combined_waste_type = " + ".join(item["waste_type"] for item in normalized_waste_items)
    combined_quantity = (
        normalized_waste_items[0]["quantity"]
        if len(normalized_waste_items) == 1
        else " + ".join(
            f"{item['waste_type']}: {item['quantity']}" for item in normalized_waste_items
        )
    )

    # Backend suspension enforcement (cannot be bypassed by frontend, refresh, or re-login)
    susp_status = get_customer_suspension_status(customer_id, now=now)
    if susp_status.get("is_suspended"):
        raise CustomerSuspendedError(
            f"Your account is temporarily suspended until {susp_status['expires_at']} due to repeated waste segregation violations.",
            suspension=susp_status,
        )

    now_dt = now if isinstance(now, datetime) else datetime.now()
    now_str = now_dt.isoformat(timespec="seconds")
    db = get_db()
    bid = _get_next_sequence_value("bookings")
    booking_doc = {
        "id": bid,
        "customer_id": _normalize_id(customer_id),
        "collector_id": None,
        "waste_type": combined_waste_type,
        "quantity": combined_quantity,
        "waste_items": normalized_waste_items,
        "pickup_date": str(pickup_date),
        "pickup_slot": pickup_slot,
        "address": address.strip(),
        "notes": notes.strip(),
        "status": "Open",
        "created_at": now_str,
        "updated_at": None
    }
    db.bookings.insert_one(booking_doc)
    return bid

def get_bookings_for_customer(customer_id):
    db = get_db()
    cid = _normalize_id(customer_id)
    cursor = db.bookings.find(_user_field_query("customer_id", cid)).sort([("pickup_date", pymongo.DESCENDING), ("id", pymongo.DESCENDING)])
    return _enrich_bookings(db, list(cursor))

def get_open_bookings():
    db = get_db()
    cursor = db.bookings.find({"status": {"$in": ["Open", "open"]}}).sort([("pickup_date", pymongo.ASCENDING), ("id", pymongo.ASCENDING)])
    return _enrich_bookings(db, list(cursor))

def get_collector_bookings(collector_id):
    db = get_db()
    cid = _normalize_id(collector_id)
    cursor = db.bookings.find(_user_field_query("collector_id", cid)).sort([("pickup_date", pymongo.DESCENDING), ("id", pymongo.DESCENDING)])
    return _enrich_bookings(db, list(cursor))

def collector_has_active_job(collector_id):
    """Returns True if the collector already has an active (in_progress) pickup."""
    if collector_id is None:
        return False
    try:
        db = get_db()
        cid = _normalize_id(collector_id)
        row = db.bookings.find_one({
            "collector_id": cid,
            "status": {"$in": list(ACTIVE_BOOKING_STATUSES)}
        })
        return row is not None
    except Exception:
        return False

def accept_booking(booking_id, collector_id):
    """
    Concurrency-safe atomic pickup acceptance:
    - Enforces that the collector has NO other active pickup (one active job at a time).
    - Atomically claims the booking only if it is currently 'Open' and unassigned.
    - Transitions status to 'in_progress'.
    Returns True if successfully claimed, False otherwise.
    """
    if booking_id is None or collector_id is None:
        return False
    cid = _normalize_id(collector_id)

    # Backend enforcement: collector may hold at most ONE active pickup at a time
    if collector_has_active_job(cid):
        return False

    now_str = datetime.now().isoformat(timespec="seconds")
    db = get_db()
    q = _id_query(booking_id)
    open_clause = {"status": {"$in": ["Open", "open"]}, "collector_id": None}
    query = {"$and": [q, open_clause]} if "$or" in q else {**q, **open_clause}

    try:
        res = db.bookings.update_one(
            query,
            {"$set": {
                "status": "in_progress",
                "collector_id": cid,
                "accepted_at": now_str,
                "updated_at": now_str
            }}
        )
    except DuplicateKeyError:
        return False
    return res.modified_count > 0

def has_pickup_inspection(pickup_id, collector_id=None):
    """Return True if at least one AI waste inspection record exists for this pickup (optionally by collector_id)."""
    if pickup_id is None:
        return False
    db = get_db()
    pickup_clause = {"$or": [_user_field_query("pickup_id", pickup_id), _user_field_query("booking_id", pickup_id)]}
    if collector_id is not None:
        query = {"$and": [pickup_clause, _user_field_query("collector_id", collector_id)]}
    else:
        query = pickup_clause
    return db.waste_inspections.find_one(query) is not None


MANUAL_CHECK_ERROR_CODES = {"api_error", "rate_limited", "missing_api_key", "invalid_model_response"}


def _booking_waste_type_names(booking):
    items = booking.get("waste_items")
    if isinstance(items, list) and items:
        names = [str(item.get("waste_type") or "").strip() for item in items if isinstance(item, dict)]
        return [name for name in names if name]
    legacy_types = [part.strip() for part in str(booking.get("waste_type") or "").split("+")]
    return [name for name in legacy_types if name]


def _inspection_matches_waste_type(inspection, booking, waste_type):
    stored_type = inspection.get("waste_type")
    if stored_type:
        return str(stored_type).strip().casefold() == waste_type.casefold()

    booked_types = _booking_waste_type_names(booking)
    expected_type = str(inspection.get("expected_waste_type") or "").strip()
    if len(booked_types) == 1:
        return not expected_type or expected_type.casefold() == waste_type.casefold()

    # Older multi-type inspections stored the combined booking type before inspections
    # were separated by waste type. Keep those in-progress pickups completable.
    combined_type = str(booking.get("waste_type") or "").strip()
    return bool(expected_type and expected_type.casefold() == combined_type.casefold())


def _inspection_resolves_waste_type(inspection):
    result = str(inspection.get("ai_result") or inspection.get("status") or "").lower()
    if result not in ("confirmed", "not_detected"):
        return False
    source = inspection.get("source")
    if source in (None, "gemini"):
        return True
    return (
        source == "manual"
        and inspection.get("manual_check") is True
        and inspection.get("error_code") in MANUAL_CHECK_ERROR_CODES
    )


def _summarize_inspection_submission(records):
    photo_count = max(
        (int(record.get("submission_photo_count") or 1) for record in records),
        default=1,
    )
    confirmed_records = [
        record
        for record in records
        if str(record.get("ai_result") or record.get("status") or "").lower() == "confirmed"
        and _inspection_resolves_waste_type(record)
    ]
    complete = len(records) >= photo_count
    if complete and confirmed_records:
        status = "confirmed"
    elif complete and len(records) == photo_count and all(
        str(record.get("ai_result") or record.get("status") or "").lower() == "not_detected"
        and _inspection_resolves_waste_type(record)
        for record in records
    ):
        status = "not_detected"
    else:
        status = "uncertain"

    unclear_photos = [
        str((record.get("image_meta") or {}).get("filename") or "Unnamed photo")
        for record in records
        if not _inspection_resolves_waste_type(record)
    ]
    if not complete and not unclear_photos:
        unclear_photos = [
            str((record.get("image_meta") or {}).get("filename") or "Unnamed photo")
            for record in records
        ]
    latest_record = records[0] if records else {}
    return {
        "submission_id": latest_record.get("submission_id") or latest_record.get("inspection_id"),
        "status": status,
        "ai_result": status,
        "resolved": status in ("confirmed", "not_detected"),
        "photo_count": len(records),
        "expected_photo_count": photo_count,
        "unclear_photos": unclear_photos,
        "confirmed_record": confirmed_records[0] if confirmed_records else None,
        "timestamp": latest_record.get("timestamp") or latest_record.get("created_at"),
        "records": records,
        "latest_record": latest_record,
    }


def get_inspection_submissions_by_type(booking, inspections, collector_id=None):
    """Summarize pickup history into latest and latest-resolved submissions per waste type."""
    submissions_by_type = {}
    for waste_type in _booking_waste_type_names(booking):
        matching = [
            record
            for record in inspections
            if (collector_id is None or str(record.get("collector_id")) == str(collector_id))
            and _inspection_matches_waste_type(record, booking, waste_type)
        ]
        grouped_records = {}
        for record in matching:
            submission_id = record.get("submission_id") or record.get("inspection_id")
            grouped_records.setdefault(str(submission_id), []).append(record)
        summaries = [
            _summarize_inspection_submission(records)
            for records in grouped_records.values()
        ]
        submissions_by_type[waste_type.casefold()] = {
            "latest": summaries[0] if summaries else None,
            "latest_resolved": next(
                (summary for summary in summaries if summary["resolved"]),
                None,
            ),
        }
    return submissions_by_type


def _latest_successful_inspections_by_type(booking, inspections, collector_id=None):
    submissions_by_type = get_inspection_submissions_by_type(booking, inspections, collector_id)
    return {
        waste_type: submissions["latest_resolved"]
        for waste_type, submissions in submissions_by_type.items()
        if submissions["latest_resolved"] is not None
    }


def _pending_booking_waste_types(booking, inspections, collector_id=None):
    waste_types = _booking_waste_type_names(booking)
    if not waste_types:
        return ["Waste type not specified"]
    latest_by_type = _latest_successful_inspections_by_type(booking, inspections, collector_id)
    return [
        waste_type
        for waste_type in waste_types
        if waste_type.casefold() not in latest_by_type
    ]


def get_pending_waste_types(booking_id, collector_id=None):
    """Return booked types without a successful result, ignoring newer unresolved retakes."""
    if booking_id is None:
        return []
    db = get_db()
    query = _id_query(booking_id)
    booking = db.bookings.find_one(query)
    if not booking:
        return []
    pickup_clause = {"$or": [_user_field_query("pickup_id", booking_id), _user_field_query("booking_id", booking_id)]}
    inspections = list(
        db.waste_inspections.find(pickup_clause).sort(
            [("timestamp", pymongo.DESCENDING), ("created_at", pymongo.DESCENDING)]
        )
    )
    return _pending_booking_waste_types(booking, inspections, collector_id)


def complete_booking(booking_id, collector_id):
    """
    Explicit, atomic backend pickup completion:
    - Only the assigned collector can complete an active ('in_progress') pickup.
    - Requires an eligible inspection result for every booked waste type.
    - Prevents accidental or duplicate completion.
    - Awards/deducts customer reward points atomically once upon completion.
    Returns True if transitioned to 'completed', False otherwise.
    """
    if booking_id is None or collector_id is None:
        return False
    cid = _normalize_id(collector_id)

    db = get_db()
    q = _id_query(booking_id)
    booking = db.bookings.find_one(q)
    if not booking or str(booking.get("collector_id")) != str(cid):
        return False
    pickup_clause = {"$or": [_user_field_query("pickup_id", booking_id), _user_field_query("booking_id", booking_id)]}
    inspections = list(
        db.waste_inspections.find(pickup_clause).sort(
            [("timestamp", pymongo.DESCENDING), ("created_at", pymongo.DESCENDING)]
        )
    )
    if _pending_booking_waste_types(booking, inspections, cid):
        return False

    now_str = datetime.now().isoformat(timespec="seconds")
    active_clause = {"collector_id": cid, "status": {"$in": list(ACTIVE_BOOKING_STATUSES)}}
    query = {"$and": [q, active_clause]} if "$or" in q else {**q, **active_clause}

    res = db.bookings.update_one(
        query,
        {"$set": {
            "status": "completed",
            "completed_at": now_str,
            "updated_at": now_str
        }}
    )
    if res.modified_count > 0:
        booking = db.bookings.find_one(q)
        if booking and booking.get("customer_id") is not None:
            try:
                process_pickup_rewards(
                    pickup_id=booking.get("id", booking_id),
                    customer_id=booking["customer_id"],
                    timestamp=now_str,
                )
            except Exception as exc:
                print(f"[WasteDash Rewards Warning] Could not process rewards for pickup #{booking_id}: {exc}")
        return True
    return False

def update_booking_status(booking_id, new_status, customer_id):
    """Atomically cancel a customer's Open booking; return whether it was still cancellable."""
    if str(new_status).lower() == "open":
        raise ValueError("Accepted/in-progress pickups cannot be rejected or returned to Open.")
    if booking_id is None or customer_id is None:
        return False
    now_str = datetime.now().isoformat(timespec="seconds")
    db = get_db()
    res = db.bookings.update_one(
        {"$and": [
            _id_query(booking_id),
            {"customer_id": _normalize_id(customer_id)},
            {"status": "Open"},
        ]},
        {"$set": {
            "status": new_status,
            "updated_at": now_str
        }}
    )
    return res.modified_count > 0

def get_booking_by_id(booking_id):
    if booking_id is None:
        return None
    db = get_db()
    doc = db.bookings.find_one(_id_query(booking_id))
    return _enrich_booking(db, doc) if doc else None

def find_duplicate_waste_inspection(pickup_id, collector_id, image_hash):
    """Return an existing inspection if the exact same image was already submitted for this pickup by this collector."""
    if pickup_id is None or collector_id is None or not image_hash:
        return None
    db = get_db()
    doc = db.waste_inspections.find_one(
        {
            "$and": [
                _user_field_query("pickup_id", pickup_id),
                _user_field_query("collector_id", collector_id),
                {"image_hash": str(image_hash)},
            ]
        }
    )
    return _format_doc(doc)

def delete_waste_inspection_by_id(inspection_id):
    """Remove a transient failed-API fallback inspection so the collector can retry the same photo."""
    if not inspection_id:
        return False
    db = get_db()
    res = db.waste_inspections.delete_one({"inspection_id": str(inspection_id)})
    return res.deleted_count > 0


def resolve_waste_inspection_manual_check(
    inspection_id,
    status,
    violation_category,
    anomaly_description,
    explanation,
    timestamp,
):
    """Resolve an uncertain inspection only when Gemini failed and a collector checked it manually."""
    if status not in ("confirmed", "not_detected"):
        return None
    db = get_db()
    res = db.waste_inspections.update_one(
        {
            "inspection_id": str(inspection_id),
            "source": "fallback",
            "ai_result": "uncertain",
            "error_code": {"$in": sorted(MANUAL_CHECK_ERROR_CODES)},
        },
        {
            "$set": {
                "ai_result": status,
                "status": status,
                "category": violation_category,
                "violation_category": violation_category,
                "anomaly_description": anomaly_description,
                "explanation": explanation,
                "source": "manual",
                "manual_check": True,
                "timestamp": timestamp,
                "updated_at": timestamp,
            }
        },
    )
    if res.modified_count == 0:
        return None
    return _format_doc(db.waste_inspections.find_one({"inspection_id": str(inspection_id)}))


def create_waste_inspection(inspection_doc):
    """Persist a Gemini Vision waste inspection record in MongoDB (preserves full history)."""
    db = get_db()
    doc = dict(inspection_doc)
    if doc.get("pickup_id") is not None:
        doc["pickup_id"] = _normalize_id(doc["pickup_id"])
    if doc.get("booking_id") is not None:
        doc["booking_id"] = _normalize_id(doc["booking_id"])
    elif doc.get("pickup_id") is not None:
        doc["booking_id"] = doc["pickup_id"]
    if doc.get("collector_id") is not None:
        doc["collector_id"] = _normalize_id(doc["collector_id"])
    if doc.get("customer_id") is not None:
        doc["customer_id"] = _normalize_id(doc["customer_id"])
    db.waste_inspections.insert_one(doc)
    return _format_doc(doc)

def get_latest_waste_inspection(pickup_id):
    """Return the most recent AI waste inspection for a pickup/booking, if any."""
    if pickup_id is None:
        return None
    db = get_db()
    doc = db.waste_inspections.find_one(
        {"$or": [_user_field_query("pickup_id", pickup_id), _user_field_query("booking_id", pickup_id)]},
        sort=[("timestamp", pymongo.DESCENDING), ("created_at", pymongo.DESCENDING)],
    )
    return _format_doc(doc)

def get_waste_inspections_for_pickup(pickup_id):
    """Return full chronological inspection history for a pickup (newest first)."""
    if pickup_id is None:
        return []
    db = get_db()
    cursor = db.waste_inspections.find(
        {"$or": [_user_field_query("pickup_id", pickup_id), _user_field_query("booking_id", pickup_id)]}
    ).sort([("timestamp", pymongo.DESCENDING), ("created_at", pymongo.DESCENDING)])
    return [_format_doc(d) for d in cursor]

def get_waste_inspections_for_customer(customer_id):
    """Return full inspection history for a customer (newest first)."""
    if customer_id is None:
        return []
    db = get_db()
    cursor = db.waste_inspections.find(
        _user_field_query("customer_id", customer_id)
    ).sort([("timestamp", pymongo.DESCENDING), ("created_at", pymongo.DESCENDING)])
    return [_format_doc(d) for d in cursor]

def get_waste_inspections_for_collector(collector_id):
    """Return full inspection history performed by a collector (newest first)."""
    if collector_id is None:
        return []
    db = get_db()
    cursor = db.waste_inspections.find(
        _user_field_query("collector_id", collector_id)
    ).sort([("timestamp", pymongo.DESCENDING), ("created_at", pymongo.DESCENDING)])
    return [_format_doc(d) for d in cursor]

def record_confirmed_pickup_violation(
    customer_id,
    pickup_id,
    inspection_id,
    category,
    anomaly_description,
    confidence,
    timestamp,
    confirmed_photo_count=1,
):
    """
    Record a confirmed segregation violation keyed strictly by distinct (customer_id, pickup_id).
    Multiple confirmed anomaly photographs from the same pickup update the existing pickup
    violation record (preserving history) without increasing the customer's violation count.
    Does NOT suspend the customer.
    """
    db = get_db()
    cid = _normalize_id(customer_id)
    pid = _normalize_id(pickup_id)
    photo_count = max(1, int(confirmed_photo_count))

    existing = db.customer_violations.find_one(
        {"$and": [_user_field_query("customer_id", cid), _user_field_query("pickup_id", pid)]}
    )

    is_new_pickup_violation = existing is None
    if is_new_pickup_violation:
        db.customer_violations.insert_one(
            {
                "customer_id": cid,
                "pickup_id": pid,
                "first_inspection_id": str(inspection_id),
                "latest_inspection_id": str(inspection_id),
                "confirmed_photo_count": photo_count,
                "category": str(category),
                "anomaly_description": str(anomaly_description),
                "confidence": float(confidence),
                "first_detected_at": timestamp,
                "updated_at": timestamp,
            }
        )
    else:
        db.customer_violations.update_one(
            {"$and": [_user_field_query("customer_id", cid), _user_field_query("pickup_id", pid)]},
            {
                "$set": {
                    "latest_inspection_id": str(inspection_id),
                    "category": str(category),
                    "anomaly_description": str(anomaly_description),
                    "confidence": float(confidence),
                    "updated_at": timestamp,
                },
                "$inc": {"confirmed_photo_count": photo_count},
            },
        )

    # Compute exact distinct pickup violation summary from customer_violations
    summary = get_customer_violation_summary(cid)

    # Sync denormalized summary fields onto the customer's users document
    db.users.update_one(
        _id_query(cid),
        {
            "$set": {
                "violation_count": summary["violation_count"],
                "violated_pickup_ids": summary["violated_pickup_ids"],
                "last_violation_at": timestamp,
            }
        },
    )

    # Evaluate automatic 3-minute suspension at 3 distinct pickup violations (no duplicate suspensions)
    try:
        event_dt = datetime.fromisoformat(str(timestamp))
    except Exception:
        event_dt = datetime.now()
    suspension_status = evaluate_and_apply_customer_suspension(cid, now=event_dt)

    # Re-read summary AFTER suspension evaluation so active violation_count reflects reset to 0 on suspension
    post_summary = get_customer_violation_summary(cid)

    return {
        "is_new_pickup_violation": is_new_pickup_violation,
        "violation_count": post_summary["violation_count"],
        "violated_pickup_ids": post_summary["violated_pickup_ids"],
        "suspension": suspension_status,
    }


def reconcile_pickup_confirmed_violation(customer_id, pickup_id):
    """Keep the pickup violation record in sync with its latest successful type results."""
    if customer_id is None or pickup_id is None:
        return False

    database = get_db()
    cid = _normalize_id(customer_id)
    pid = _normalize_id(pickup_id)
    booking = database.bookings.find_one(_id_query(pid))
    if not booking:
        return False

    pickup_clause = {
        "$or": [
            _user_field_query("pickup_id", pid),
            _user_field_query("booking_id", pid),
        ]
    }
    inspections = list(
        database.waste_inspections.find(pickup_clause).sort(
            [("timestamp", pymongo.DESCENDING), ("created_at", pymongo.DESCENDING)]
        )
    )
    latest_by_type = _latest_successful_inspections_by_type(booking, inspections)
    if len(latest_by_type) != len(_booking_waste_type_names(booking)):
        return False
    confirmed = [
        submission
        for submission in latest_by_type.values()
        if submission["status"] == "confirmed"
    ]
    violation_query = {
        "$and": [
            _user_field_query("customer_id", cid),
            _user_field_query("pickup_id", pid),
        ]
    }
    existing = database.customer_violations.find_one(violation_query)

    if confirmed:
        if existing:
            latest = max(
                confirmed,
                key=lambda submission: str(submission.get("timestamp") or ""),
            )
            latest_confirmed_record = latest["confirmed_record"] or latest["latest_record"]
            database.customer_violations.update_one(
                violation_query,
                {
                    "$set": {
                        "latest_inspection_id": str(latest_confirmed_record.get("inspection_id")),
                        "category": str(
                            latest_confirmed_record.get("category")
                            or latest_confirmed_record.get("violation_category")
                            or "uncertain"
                        ),
                        "anomaly_description": str(latest_confirmed_record.get("anomaly_description") or ""),
                        "confidence": float(
                            latest_confirmed_record.get("confidence")
                            or latest_confirmed_record.get("confidence_score")
                            or 0.0
                        ),
                        "updated_at": latest_confirmed_record.get("timestamp")
                        or latest_confirmed_record.get("created_at"),
                    }
                },
            )
        return False

    if not existing:
        return False

    suspensions = database.customer_suspensions.find(_user_field_query("customer_id", cid))
    already_actioned = any(
        pid in {
            _normalize_id(actioned_pid)
            for actioned_pid in (suspension.get("related_pickup_ids") or [])
        }
        for suspension in suspensions
    )
    if already_actioned:
        return False

    deleted = database.customer_violations.delete_one(violation_query)
    if deleted.deleted_count == 0:
        return False

    summary = get_customer_violation_summary(cid)
    database.users.update_one(
        _id_query(cid),
        {
            "$set": {
                "violation_count": summary["violation_count"],
                "violated_pickup_ids": summary["violated_pickup_ids"],
            }
        },
    )
    return True


def get_customer_violation_summary(customer_id):
    """
    Return distinct-pickup active confirmed violation count (resets to 0 once actioned by a suspension)
    while preserving all historical violation records in `violations`.
    """
    if customer_id is None:
        return {
            "customer_id": None,
            "violation_count": 0,
            "total_historical_violations": 0,
            "violated_pickup_ids": [],
            "violations": [],
        }
    db = get_db()
    cid = _normalize_id(customer_id)
    cursor = db.customer_violations.find(_user_field_query("customer_id", cid))
    records = [_format_doc(d) for d in cursor]
    all_distinct_pids = sorted({r["pickup_id"] for r in records if r.get("pickup_id") is not None})

    # Exclude pickup_ids already actioned by a suspension so active violation_count resets to 0 after suspension
    prior_suspensions = list(db.customer_suspensions.find(_user_field_query("customer_id", cid)))
    actioned_pids = set()
    for ps in prior_suspensions:
        for pid in ps.get("related_pickup_ids") or []:
            actioned_pids.add(_normalize_id(pid))

    active_pids = sorted(pid for pid in all_distinct_pids if _normalize_id(pid) not in actioned_pids)
    return {
        "customer_id": cid,
        "violation_count": len(active_pids),
        "total_historical_violations": len(all_distinct_pids),
        "violated_pickup_ids": active_pids,
        "violations": records,
    }

def get_customer_suspension_status(customer_id, now=None):
    """
    Check whether a customer currently has an active suspension in MongoDB.
    Automatically expires & restores access if `now >= expires_at`, while preserving
    all violation and suspension history.
    """
    if customer_id is None:
        return {"is_suspended": False, "suspension_id": None}

    db = get_db()
    cid = _normalize_id(customer_id)
    now_dt = now if isinstance(now, datetime) else datetime.now()
    now_str = now_dt.isoformat(timespec="seconds")

    active_docs = list(
        db.customer_suspensions.find(
            {"$and": [_user_field_query("customer_id", cid), {"status": "active"}]}
        )
    )

    still_active = None
    for doc in active_docs:
        exp_str = doc.get("expires_at")
        expired = False
        if exp_str:
            try:
                exp_dt = datetime.fromisoformat(str(exp_str))
                if now_dt >= exp_dt:
                    expired = True
            except Exception:
                expired = False

        if expired:
            db.customer_suspensions.update_one(
                {"suspension_id": doc["suspension_id"]},
                {"$set": {"status": "expired", "restored_at": now_str}},
            )
        else:
            still_active = _format_doc(doc)

    if still_active is not None:
        return {
            "is_suspended": True,
            "suspension_id": still_active["suspension_id"],
            "customer_id": cid,
            "started_at": still_active["started_at"],
            "expires_at": still_active["expires_at"],
            "reason": still_active["reason"],
            "related_pickup_ids": list(still_active.get("related_pickup_ids") or []),
            "related_violations": list(still_active.get("related_violations") or []),
            "status": "active",
        }

    # If we expired an active suspension (or user doc still marked suspended), restore access cleanly
    if active_docs:
        db.users.update_one(
            _id_query(cid),
            {
                "$set": {
                    "is_suspended": False,
                    "suspension_id": None,
                    "suspension_started_at": None,
                    "suspension_expires_at": None,
                    "suspension_reason": None,
                }
            },
        )
    return {
        "is_suspended": False,
        "suspension_id": None,
        "customer_id": cid,
        "started_at": None,
        "expires_at": None,
        "reason": None,
        "related_pickup_ids": [],
        "related_violations": [],
        "status": "none",
    }

def evaluate_and_apply_customer_suspension(customer_id, now=None):
    """
    Flag and suspend a customer for exactly 3 minutes once they accumulate
    confirmed anomalies across 3 distinct unactioned pickups.
    Prevents duplicate suspensions while an active suspension already exists.
    """
    db = get_db()
    cid = _normalize_id(customer_id)
    now_dt = now if isinstance(now, datetime) else datetime.now()

    # 1. Check existing active suspension (and auto-expire any past-due suspension first)
    current = get_customer_suspension_status(cid, now=now_dt)
    if current["is_suspended"]:
        return current

    # 2. Gather pickup_ids already covered by previous suspensions so restored history does not re-trigger
    prior_suspensions = list(db.customer_suspensions.find(_user_field_query("customer_id", cid)))
    already_actioned_pids = set()
    for ps in prior_suspensions:
        for pid in ps.get("related_pickup_ids") or []:
            already_actioned_pids.add(_normalize_id(pid))

    # 3. Check distinct unactioned confirmed violations
    summary = get_customer_violation_summary(cid)
    unactioned_violations = [
        v for v in summary["violations"]
        if _normalize_id(v.get("pickup_id")) not in already_actioned_pids
    ]
    distinct_unactioned_pids = sorted({v["pickup_id"] for v in unactioned_violations if v.get("pickup_id") is not None})

    if len(distinct_unactioned_pids) < SUSPENSION_VIOLATION_THRESHOLD:
        return current

    # 4. Trigger 3-minute suspension
    started_at = now_dt.isoformat(timespec="seconds")
    expires_at = (now_dt + timedelta(minutes=SUSPENSION_DURATION_MINUTES)).isoformat(timespec="seconds")
    suspension_id = str(uuid.uuid4())
    reason = (
        f"Automatic {SUSPENSION_DURATION_MINUTES}-minute suspension: confirmed waste segregation "
        f"anomalies detected across {len(distinct_unactioned_pids)} distinct pickups "
        f"(Pickups: {', '.join(f'#{p}' for p in distinct_unactioned_pids)})."
    )
    related_violations_snapshot = [
        {
            "pickup_id": v.get("pickup_id"),
            "inspection_id": v.get("latest_inspection_id") or v.get("first_inspection_id"),
            "category": v.get("category"),
            "anomaly_description": v.get("anomaly_description"),
            "confidence": v.get("confidence"),
            "detected_at": v.get("first_detected_at"),
        }
        for v in unactioned_violations
    ]

    susp_doc = {
        "suspension_id": suspension_id,
        "customer_id": cid,
        "status": "active",
        "started_at": started_at,
        "expires_at": expires_at,
        "reason": reason,
        "related_pickup_ids": distinct_unactioned_pids,
        "related_violations": related_violations_snapshot,
        "restored_at": None,
    }
    db.customer_suspensions.insert_one(susp_doc)

    db.users.update_one(
        _id_query(cid),
        {
            "$set": {
                "flagged": True,
                "is_suspended": True,
                "violation_count": 0,
                "violated_pickup_ids": [],
                "suspension_id": suspension_id,
                "suspension_started_at": started_at,
                "suspension_expires_at": expires_at,
                "suspension_reason": reason,
                "suspension_related_pickup_ids": distinct_unactioned_pids,
            }
        },
    )

    return {
        "is_suspended": True,
        "suspension_id": suspension_id,
        "customer_id": cid,
        "started_at": started_at,
        "expires_at": expires_at,
        "reason": reason,
        "related_pickup_ids": distinct_unactioned_pids,
        "related_violations": related_violations_snapshot,
        "status": "active",
    }


def _pickup_has_confirmed_violation(db, customer_id, pickup_id):
    """Return True if this pickup has a verified segregation violation."""
    pid = _normalize_id(pickup_id)
    booking = db.bookings.find_one(_id_query(pid))
    if not booking or str(booking.get("customer_id")) != str(customer_id):
        return False
    pickup_clause = {"$or": [_user_field_query("pickup_id", pid), _user_field_query("booking_id", pid)]}
    inspections = list(
        db.waste_inspections.find(pickup_clause).sort(
            [("timestamp", pymongo.DESCENDING), ("created_at", pymongo.DESCENDING)]
        )
    )
    latest_by_type = _latest_successful_inspections_by_type(booking, inspections, booking.get("collector_id"))
    return any(submission["status"] == "confirmed" for submission in latest_by_type.values())


def _pickup_is_verified_perfect(db, customer_id, pickup_id, has_violation):
    """Return True only when every booked type has a resolved not_detected result."""
    if has_violation:
        return False
    pid = _normalize_id(pickup_id)
    booking = db.bookings.find_one(_id_query(pid))
    if not booking:
        return False
    waste_types = _booking_waste_type_names(booking)
    if not waste_types:
        return False
    pickup_clause = {"$or": [_user_field_query("pickup_id", pid), _user_field_query("booking_id", pid)]}
    inspections = list(
        db.waste_inspections.find(pickup_clause).sort(
            [("timestamp", pymongo.DESCENDING), ("created_at", pymongo.DESCENDING)]
        )
    )
    latest_by_type = _latest_successful_inspections_by_type(
        booking,
        inspections,
        booking.get("collector_id"),
    )
    return len(latest_by_type) == len(waste_types) and all(
        submission["status"] == "not_detected"
        for submission in latest_by_type.values()
    )


def process_pickup_rewards(pickup_id, customer_id, timestamp=None):
    """
    Award/deduct customer reward points for a completed pickup (idempotent per pickup & event):
    - Successful completed pickup: +5 points
    - Verified segregation violation on this pickup: -2 points (does NOT count toward or reset perfect count)
    - Verified perfect collection (no violation + clean AI verification): +1 cumulative perfect collection;
      every 3rd perfect collection awards an additional +10 bonus points.
    - Cancelled / non-completed pickups never earn or lose points.
    - Points balance never falls below 0.
    """
    if pickup_id is None or customer_id is None:
        return {"processed": False, "transactions": []}

    db = get_db()
    pid = _normalize_id(pickup_id)
    cid = _normalize_id(customer_id)

    booking = db.bookings.find_one(_id_query(pid))
    if not booking or booking.get("status") not in COMPLETED_BOOKING_STATUSES:
        return {"processed": False, "transactions": []}

    # Prevent duplicate processing if rewards were already granted for this pickup
    if db.reward_transactions.find_one({"pickup_id": pid, "event_type": "collection_completed"}) is not None:
        summary = get_customer_rewards_summary(cid)
        return {
            "processed": False,
            "duplicate": True,
            "points_balance": summary["points_balance"],
            "perfect_collections_count": summary["perfect_collections_count"],
            "transactions": [],
        }

    user_doc = db.users.find_one(_id_query(cid))
    if not user_doc:
        return {"processed": False, "transactions": []}

    balance = max(0, int(user_doc.get("points_balance") or 0))
    perfect_count = max(0, int(user_doc.get("perfect_collections_count") or 0))
    ts = str(timestamp or datetime.now().isoformat(timespec="seconds"))
    created_txs = []

    def _record_tx(event_type, delta, reason):
        nonlocal balance
        if db.reward_transactions.find_one({"pickup_id": pid, "event_type": event_type}) is not None:
            return False
        new_balance = max(0, balance + int(delta))
        actual_delta = new_balance - balance if delta < 0 else int(delta)
        balance = new_balance
        tx_doc = {
            "transaction_id": str(uuid.uuid4()),
            "customer_id": cid,
            "pickup_id": pid,
            "event_type": event_type,
            "points": int(actual_delta),
            "reason": reason,
            "balance_after": balance,
            "timestamp": ts,
        }
        try:
            db.reward_transactions.insert_one(tx_doc)
            created_txs.append(_format_doc(tx_doc))
            return True
        except Exception:
            return False

    # 1. Base points for successful completed garbage collection (+5)
    _record_tx(
        "collection_completed",
        REWARD_POINTS_COLLECTION,
        f"Successful garbage collection (Pickup #{pid})",
    )

    # 2. Check verified segregation violation vs verified perfect collection
    has_violation = _pickup_has_confirmed_violation(db, cid, pid)
    is_perfect = _pickup_is_verified_perfect(db, cid, pid, has_violation)

    if has_violation:
        # Deduct 2 points (floor at 0); does NOT count toward or reset perfect_collections_count
        _record_tx(
            "segregation_violation",
            REWARD_POINTS_VIOLATION_PENALTY,
            f"Verified segregation violation penalty (Pickup #{pid})",
        )
    elif is_perfect:
        perfect_count += 1
        if perfect_count % PERFECT_COLLECTION_MILESTONE == 0:
            _record_tx(
                "perfect_milestone_bonus",
                REWARD_POINTS_PERFECT_BONUS,
                f"Milestone bonus: {perfect_count} perfect segregated collections! (Pickup #{pid})",
            )

    # 3. Persist updated balance and cumulative perfect collections count consistently on user doc
    db.users.update_one(
        _id_query(cid),
        {
            "$set": {
                "points_balance": balance,
                "perfect_collections_count": perfect_count,
            }
        },
    )

    return {
        "processed": True,
        "points_balance": balance,
        "perfect_collections_count": perfect_count,
        "has_violation": has_violation,
        "is_perfect": is_perfect,
        "transactions": created_txs,
    }


def get_customer_rewards_summary(customer_id):
    """Return customer's current points balance, cumulative perfect collections, milestone progress, and history."""
    if customer_id is None:
        return {
            "customer_id": None,
            "points_balance": 0,
            "perfect_collections_count": 0,
            "progress_in_cycle": 0,
            "remaining_for_bonus": PERFECT_COLLECTION_MILESTONE,
            "milestone_target": PERFECT_COLLECTION_MILESTONE,
            "transactions": [],
        }

    db = get_db()
    cid = _normalize_id(customer_id)
    user_doc = db.users.find_one(_id_query(cid)) or {}
    balance = max(0, int(user_doc.get("points_balance") or 0))
    perfect_count = max(0, int(user_doc.get("perfect_collections_count") or 0))

    progress_in_cycle = perfect_count % PERFECT_COLLECTION_MILESTONE
    remaining_for_bonus = PERFECT_COLLECTION_MILESTONE - progress_in_cycle

    cursor = db.reward_transactions.find(
        _user_field_query("customer_id", cid)
    ).sort([("timestamp", pymongo.DESCENDING)])
    transactions = [_format_doc(d) for d in cursor]

    return {
        "customer_id": cid,
        "points_balance": balance,
        "perfect_collections_count": perfect_count,
        "progress_in_cycle": progress_in_cycle,
        "remaining_for_bonus": remaining_for_bonus,
        "milestone_target": PERFECT_COLLECTION_MILESTONE,
        "transactions": transactions,
    }
