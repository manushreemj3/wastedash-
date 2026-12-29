"""
Independent test suite for the WasteDash FastAPI Live GPS backend (`api/`).

Covers:
1. Required `API_AUTH_SECRET` enforcement (no silent predictable/temporary fallback)
2. Credential verification reusing `db.verify_password` + signed Bearer token minting/expiry/tampering
3. Removal of unrestricted `/api/v1/gps/collector/{collector_id}` route
4. Strict schema validation (rejects client-supplied `collector_id` and invalid lat/lng)
5. Collector cannot update GPS for another collector's pickup (`403`)
6. Customer cannot post GPS updates (`403`)
7. Live location readable only by owning customer or assigned collector (`403` for others)
8. 30-second GPS freshness check (`has_location: False` when older than 30s)
9. Completed and Cancelled pickups return `410 Gone` / `409 Conflict` and immediately purge stored coordinates
"""

from datetime import datetime, timedelta, timezone
import os
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

_ROOT_DIR = Path(__file__).resolve().parent.parent.parent
_BACKEND_DIR = _ROOT_DIR / "backend"
for _p in (str(_ROOT_DIR), str(_BACKEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError

import db as core_db
from api import auth, database, gps_service, main
from api.routes import auth as auth_routes
from api.routes import gps as gps_routes
from api.schemas import LocationUpdateRequest, TokenRequest


class _FakeDeleteResult:
    def __init__(self, deleted_count):
        self.deleted_count = deleted_count


class _FakeUpdateResult:
    def __init__(self, modified_count):
        self.modified_count = modified_count


class _FakeCollection:
    def __init__(self):
        self.docs = []

    @staticmethod
    def _matches(doc, query):
        if not query:
            return True
        for k, v in query.items():
            if k == "$or":
                if not any(_FakeCollection._matches(doc, clause) for clause in v):
                    return False
            elif k == "$and":
                if not all(_FakeCollection._matches(doc, clause) for clause in v):
                    return False
            else:
                if doc.get(k) != v:
                    return False
        return True

    def insert_one(self, doc):
        self.docs.append(dict(doc))

    def find_one(self, query=None):
        for d in self.docs:
            if self._matches(d, query or {}):
                return dict(d)
        return None

    def update_one(self, query, update, upsert=False):
        for d in self.docs:
            if self._matches(d, query):
                if "$set" in update:
                    d.update(update["$set"])
                return _FakeUpdateResult(1)
        if upsert:
            new_doc = {}
            for k, v in query.items():
                if not k.startswith("$"):
                    new_doc[k] = v
            if "$set" in update:
                new_doc.update(update["$set"])
            self.docs.append(new_doc)
            return _FakeUpdateResult(1)
        return _FakeUpdateResult(0)

    def delete_one(self, query):
        for idx, d in enumerate(self.docs):
            if self._matches(d, query):
                self.docs.pop(idx)
                return _FakeDeleteResult(1)
        return _FakeDeleteResult(0)


class _FakeApiDB:
    def __init__(self):
        self.users = _FakeCollection()
        self.bookings = _FakeCollection()
        self.collector_locations = _FakeCollection()


TEST_SECRET = "test-super-secret-wastedash-key-2026"


class TestFastAPIGpsBackend(unittest.TestCase):
    def setUp(self):
        self.fake_db = _FakeApiDB()
        self.db_patch = patch.object(database, "get_db", return_value=self.fake_db)
        self.env_patch = patch.dict(os.environ, {"API_AUTH_SECRET": TEST_SECRET}, clear=False)
        self.db_patch.start()
        self.env_patch.start()

        # Seed users with real db.hash_password hashes
        self.fake_db.users.insert_one({
            "id": 1,
            "name": "Rahul Sharma",
            "contact": "rahul@wastedash.in",
            "phone": "9876543210",
            "password_hash": core_db.hash_password("wastedash123"),
            "role": "customer",
        })
        self.fake_db.users.insert_one({
            "id": 2,
            "name": "Priya Patel",
            "contact": "priya@wastedash.in",
            "phone": "9123456789",
            "password_hash": core_db.hash_password("wastedash123"),
            "role": "collector",
        })
        self.fake_db.users.insert_one({
            "id": 3,
            "name": "Arjun Rao",
            "contact": "arjun@wastedash.in",
            "phone": "9988776655",
            "password_hash": core_db.hash_password("wastedash123"),
            "role": "collector",
        })
        self.fake_db.users.insert_one({
            "id": 4,
            "name": "Meera Nair",
            "contact": "meera@wastedash.in",
            "phone": "9000011111",
            "password_hash": core_db.hash_password("wastedash123"),
            "role": "customer",
        })

        # Seed active pickup #10 (Rahul -> assigned to Priya)
        self.fake_db.bookings.insert_one({
            "id": 10,
            "customer_id": 1,
            "collector_id": 2,
            "waste_type": "Wet waste",
            "status": "in_progress",
        })
        # Seed completed pickup #11 and cancelled pickup #12
        self.fake_db.bookings.insert_one({
            "id": 11,
            "customer_id": 1,
            "collector_id": 2,
            "waste_type": "Dry waste",
            "status": "completed",
        })
        self.fake_db.bookings.insert_one({
            "id": 12,
            "customer_id": 1,
            "collector_id": None,
            "waste_type": "Wet waste",
            "status": "Cancelled",
        })

    def tearDown(self):
        self.env_patch.stop()
        self.db_patch.stop()

    def test_missing_api_auth_secret_fails_explicitly(self):
        with patch.dict(os.environ, {"API_AUTH_SECRET": ""}, clear=False), \
             patch.object(auth, "load_dotenv", return_value=False):
            with self.assertRaises(RuntimeError):
                auth.create_access_token(2, "collector")

    def test_unrestricted_collector_endpoint_does_not_exist(self):
        route_paths = set(main.app.openapi()["paths"].keys())
        self.assertEqual(
            route_paths,
            {"/api/v1/health", "/api/v1/auth/token", "/api/v1/gps/update", "/api/v1/gps/pickup/{pickup_id}"},
        )
        self.assertFalse(any("/gps/collector" in p for p in route_paths))

    def test_token_issuance_and_verification_using_db_verify_password(self):
        resp = auth_routes.issue_access_token(TokenRequest(contact="priya@wastedash.in", password="wastedash123"))
        self.assertEqual(resp.user_id, 2)
        self.assertEqual(resp.role, "collector")
        self.assertTrue(resp.access_token)

        # Phone login works too
        resp_phone = auth_routes.issue_access_token(TokenRequest(contact="9876543210", password="wastedash123"))
        self.assertEqual(resp_phone.user_id, 1)
        self.assertEqual(resp_phone.role, "customer")

        # Wrong password -> 401
        with self.assertRaises(HTTPException) as ctx:
            auth_routes.issue_access_token(TokenRequest(contact="priya@wastedash.in", password="wrong"))
        self.assertEqual(ctx.exception.status_code, 401)

        # Valid Bearer token resolves live user from MongoDB
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=resp.access_token)
        resolved = auth.get_current_user(creds)
        self.assertEqual(resolved["id"], 2)
        self.assertEqual(resolved["role"], "collector")

        # Missing or tampered token -> 401
        with self.assertRaises(HTTPException) as ctx_miss:
            auth.get_current_user(None)
        self.assertEqual(ctx_miss.exception.status_code, 401)

        with self.assertRaises(HTTPException) as ctx_bad:
            auth.get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=resp.access_token + "tamper"))
        self.assertEqual(ctx_bad.exception.status_code, 401)

    def test_schema_rejects_client_supplied_collector_id_and_bad_coords(self):
        with self.assertRaises(ValidationError):
            LocationUpdateRequest(pickup_id=10, collector_id=2, latitude=12.97, longitude=77.59)
        with self.assertRaises(ValidationError):
            LocationUpdateRequest(pickup_id=10, latitude=95.0, longitude=77.59)
        with self.assertRaises(ValidationError):
            LocationUpdateRequest(pickup_id=10, latitude=12.97, longitude=200.0)

    def test_collector_update_authorization_and_cross_collector_block(self):
        priya = self.fake_db.users.find_one({"id": 2})
        arjun = self.fake_db.users.find_one({"id": 3})
        rahul = self.fake_db.users.find_one({"id": 1})
        payload = LocationUpdateRequest(pickup_id=10, latitude=12.9716, longitude=77.5946, accuracy_m=8.5)

        # Customer cannot update GPS -> 403
        with self.assertRaises(HTTPException) as ctx_cust:
            auth.require_collector(rahul)
        self.assertEqual(ctx_cust.exception.status_code, 403)

        # Unassigned collector (Arjun) CANNOT update Priya's pickup #10 -> 403
        with self.assertRaises(HTTPException) as ctx_other:
            gps_routes.post_gps_update(payload=payload, collector_user=arjun)
        self.assertEqual(ctx_other.exception.status_code, 403)

        # Assigned collector (Priya) updates pickup #10 -> 200
        res = gps_routes.post_gps_update(payload=payload, collector_user=priya)
        self.assertEqual(res.pickup_id, 10)
        self.assertEqual(res.collector_id, 2)
        stored = self.fake_db.collector_locations.find_one({"pickup_id": 10})
        self.assertIsNotNone(stored)
        self.assertIsNotNone(stored.get("expires_at"))

    def test_pickup_live_location_access_and_30s_freshness_check(self):
        priya = self.fake_db.users.find_one({"id": 2})
        rahul = self.fake_db.users.find_one({"id": 1})
        meera = self.fake_db.users.find_one({"id": 4})
        arjun = self.fake_db.users.find_one({"id": 3})

        t0 = datetime(2026, 11, 29, 18, 0, 0, tzinfo=timezone.utc)
        payload = LocationUpdateRequest(pickup_id=10, latitude=12.9716, longitude=77.5946)
        gps_service.update_collector_location(priya, payload, now=t0)

        # Owning customer (Rahul) sees fresh location at t0 + 10s
        res_fresh = gps_service.get_pickup_live_location(10, rahul, now=t0 + timedelta(seconds=10))
        self.assertTrue(res_fresh.has_location)
        self.assertIsNotNone(res_fresh.location)
        self.assertAlmostEqual(res_fresh.location.latitude, 12.9716)
        self.assertEqual(res_fresh.location.age_seconds, 10.0)

        # Assigned collector (Priya) also authorized
        res_coll = gps_service.get_pickup_live_location(10, priya, now=t0 + timedelta(seconds=20))
        self.assertTrue(res_coll.has_location)

        # Unrelated customer (Meera) & unrelated collector (Arjun) -> 403
        for unauthorized in (meera, arjun):
            with self.assertRaises(HTTPException) as ctx:
                gps_service.get_pickup_live_location(10, unauthorized, now=t0 + timedelta(seconds=5))
            self.assertEqual(ctx.exception.status_code, 403)

        # Freshness check: at t0 + 31s (> 30s) -> has_location=False, location=None
        res_stale = gps_service.get_pickup_live_location(10, rahul, now=t0 + timedelta(seconds=31))
        self.assertFalse(res_stale.has_location)
        self.assertIsNone(res_stale.location)

    def test_completed_and_cancelled_pickups_purge_and_refuse_location(self):
        priya = self.fake_db.users.find_one({"id": 2})
        rahul = self.fake_db.users.find_one({"id": 1})

        # Simulate stale coordinates stored before pickup #11 was completed
        self.fake_db.collector_locations.insert_one({
            "pickup_id": 11,
            "collector_id": 2,
            "customer_id": 1,
            "latitude": 12.97,
            "longitude": 77.59,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })

        # Reading completed pickup #11 -> 410 Gone AND immediately purges stored coordinates
        with self.assertRaises(HTTPException) as ctx_comp:
            gps_routes.get_pickup_location(pickup_id=11, current_user=rahul)
        self.assertEqual(ctx_comp.exception.status_code, 410)
        self.assertIsNone(self.fake_db.collector_locations.find_one({"pickup_id": 11}))

        # Updating completed pickup #11 -> 409 Conflict
        with self.assertRaises(HTTPException) as ctx_upd_comp:
            gps_routes.post_gps_update(
                payload=LocationUpdateRequest(pickup_id=11, latitude=12.97, longitude=77.59),
                collector_user=priya,
            )
        self.assertEqual(ctx_upd_comp.exception.status_code, 409)

        # Reading cancelled pickup #12 -> 410 Gone
        with self.assertRaises(HTTPException) as ctx_canc:
            gps_routes.get_pickup_location(pickup_id=12, current_user=rahul)
        self.assertEqual(ctx_canc.exception.status_code, 410)


if __name__ == "__main__":
    unittest.main(verbosity=2)
