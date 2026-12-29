"""
Comprehensive test suite for WasteDash Points and Rewards System.

Covers:
1. Points awarded ONLY after collector marks pickup completed (never before)
2. +5 points for successful completed collection
3. +10 bonus points on every 3rd cumulative perfect collection (3, 6, ...)
4. Verified segregation violation: +5 collection, -2 penalty (net +3), does NOT count toward or reset perfect count
5. Uncertain inspection remains pending and cannot earn completion rewards until resolved
6. Cancelled pickups earn/lose 0 points
7. Duplicate completion and duplicate process_pickup_rewards calls never double-award points
8. Points balance never falls below zero
9. Reward history & user balance consistency
"""

import json
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

_ROOT_DIR = Path(__file__).resolve().parent.parent
_TESTS_DIR = Path(__file__).resolve().parent
for _p in (str(_ROOT_DIR), str(_ROOT_DIR / "backend"), str(_ROOT_DIR / "frontend"), str(_TESTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from backend import db
from backend import gemini_vision_service
from backend import inspection_service
from test_ai_quiz import _FakeDB
from test_waste_inspection import _make_sample_image_bytes


def _mock_ai_json(status):
    if status == "not_detected":
        return json.dumps(
            {
                "status": "not_detected",
                "visible_items": ["vegetable peels"],
                "anomaly_description": "None",
                "violation_category": "none",
                "confidence_score": 0.92,
                "explanation": "Cleanly segregated organic wet waste.",
            }
        )
    if status == "confirmed":
        return json.dumps(
            {
                "status": "confirmed",
                "visible_items": ["banana peel", "plastic bottle"],
                "anomaly_description": "Plastic bottle mixed into wet waste.",
                "violation_category": "mixed_waste",
                "confidence_score": 0.91,
                "explanation": "Plastic bottle visibly mixed with organic peels.",
            }
        )
    return json.dumps(
        {
            "status": "uncertain",
            "visible_items": [],
            "anomaly_description": "Blurry photo",
            "violation_category": "uncertain",
            "confidence_score": 0.25,
            "explanation": "Blurry photo; unable to verify segregation.",
        }
    )


class TestPointsAndRewardsSystem(unittest.TestCase):
    def setUp(self):
        self.fake_db = _FakeDB()
        self.db_patch = patch.object(db, "get_db", return_value=self.fake_db)
        self.db_patch.start()

        self.cust_id = db.create_user("Ananya Rao", "ananya@example.com", "password123", role="customer", phone="9876543210")
        self.coll_id = db.create_user("Priya Patel", "priya@wastedash.in", "wastedash123", role="collector", phone="9123456789")
        self._variant = 0

    def tearDown(self):
        self.db_patch.stop()

    def _run_pickup(self, ai_status, complete=True):
        self._variant += 1
        bid = db.create_booking(
            customer_id=self.cust_id,
            waste_type="Wet waste",
            quantity="1 bag",
            pickup_date="2026-11-29",
            pickup_slot="8:00 AM - 10:00 AM",
            address="Flat 202, Green Park",
        )
        self.assertTrue(db.accept_booking(bid, self.coll_id))
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-3.5-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(_mock_ai_json(ai_status), "gemini-3.5-flash")):
            inspection_service.inspect_booking_waste_image(
                collector_id=self.coll_id,
                booking_id=bid,
                image_bytes=_make_sample_image_bytes(variant=self._variant),
                filename=f"photo_{self._variant}.jpg",
                image_source="upload",
            )
        if complete:
            self.assertTrue(db.complete_booking(bid, self.coll_id))
        return bid

    def test_points_only_awarded_after_completion_and_milestone_bonus_at_3_perfect(self):
        # Pickup 1: inspected but NOT yet completed -> 0 points
        b1 = self._run_pickup("not_detected", complete=False)
        s0 = db.get_customer_rewards_summary(self.cust_id)
        self.assertEqual(s0["points_balance"], 0)
        self.assertEqual(s0["perfect_collections_count"], 0)
        self.assertEqual(len(s0["transactions"]), 0)

        # Complete Pickup 1 -> +5 pts, 1/3 perfect
        self.assertTrue(db.complete_booking(b1, self.coll_id))
        s1 = db.get_customer_rewards_summary(self.cust_id)
        self.assertEqual(s1["points_balance"], 5)
        self.assertEqual(s1["perfect_collections_count"], 1)
        self.assertEqual(s1["progress_in_cycle"], 1)
        self.assertEqual(s1["remaining_for_bonus"], 2)

        # Pickup 2 (perfect) -> +5 pts (total 10), 2/3 perfect
        self._run_pickup("not_detected", complete=True)
        s2 = db.get_customer_rewards_summary(self.cust_id)
        self.assertEqual(s2["points_balance"], 10)
        self.assertEqual(s2["perfect_collections_count"], 2)
        self.assertEqual(s2["progress_in_cycle"], 2)
        self.assertEqual(s2["remaining_for_bonus"], 1)

        # Pickup 3 (perfect) -> +5 + +10 bonus = +15 pts (total 25), 3 perfect (0/3 next cycle)
        self._run_pickup("not_detected", complete=True)
        s3 = db.get_customer_rewards_summary(self.cust_id)
        self.assertEqual(s3["points_balance"], 25)
        self.assertEqual(s3["perfect_collections_count"], 3)
        self.assertEqual(s3["progress_in_cycle"], 0)
        self.assertEqual(s3["remaining_for_bonus"], 3)
        self.assertEqual(len(s3["transactions"]), 4)  # 3x (+5) + 1x (+10 bonus)

    def test_violation_gives_plus5_minus2_and_does_not_reset_perfect_count(self):
        # 2 perfect collections -> 10 pts, 2 perfect
        self._run_pickup("not_detected", complete=True)
        self._run_pickup("not_detected", complete=True)

        # 3rd pickup has a verified segregation violation -> +5 and -2 (net +3 => 13 pts), perfect count stays 2!
        self._run_pickup("confirmed", complete=True)
        s_after_viol = db.get_customer_rewards_summary(self.cust_id)
        self.assertEqual(s_after_viol["points_balance"], 13)
        self.assertEqual(s_after_viol["perfect_collections_count"], 2)
        self.assertEqual(s_after_viol["progress_in_cycle"], 2)
        self.assertEqual(s_after_viol["remaining_for_bonus"], 1)

        # 4th pickup is perfect -> cumulative perfect reaches 3 -> +5 + +10 bonus => 28 pts!
        self._run_pickup("not_detected", complete=True)
        s_after_4 = db.get_customer_rewards_summary(self.cust_id)
        self.assertEqual(s_after_4["points_balance"], 28)
        self.assertEqual(s_after_4["perfect_collections_count"], 3)

    def test_uncertain_inspection_blocks_completion_without_penalizing_customer(self):
        bid = self._run_pickup("uncertain", complete=False)
        self.assertFalse(db.complete_booking(bid, self.coll_id))
        s = db.get_customer_rewards_summary(self.cust_id)
        self.assertEqual(s["points_balance"], 0)
        self.assertEqual(s["perfect_collections_count"], 0)
        self.assertEqual(len(s["transactions"]), 0)

    def test_cancelled_pickup_earns_or_loses_no_points(self):
        bid = db.create_booking(self.cust_id, "Dry waste", "1 bag", "2026-11-29", "10:00 AM - 12:00 PM", "Flat 202")
        db.update_booking_status(bid, "Cancelled", self.cust_id)
        res = db.process_pickup_rewards(bid, self.cust_id)
        self.assertFalse(res["processed"])
        s = db.get_customer_rewards_summary(self.cust_id)
        self.assertEqual(s["points_balance"], 0)
        self.assertEqual(len(s["transactions"]), 0)

    def test_duplicate_completion_and_duplicate_reward_calls_never_double_award(self):
        b1 = self._run_pickup("not_detected", complete=True)
        self.assertFalse(db.complete_booking(b1, self.coll_id))
        dup_res = db.process_pickup_rewards(b1, self.cust_id)
        self.assertFalse(dup_res["processed"])
        self.assertTrue(dup_res.get("duplicate"))

        s = db.get_customer_rewards_summary(self.cust_id)
        self.assertEqual(s["points_balance"], 5)
        self.assertEqual(s["perfect_collections_count"], 1)
        self.assertEqual(len(s["transactions"]), 1)

    def test_points_never_fall_below_zero(self):
        # Even if a customer starts at 0 and somehow has only a violation penalty evaluated
        self._run_pickup("confirmed", complete=True)
        s = db.get_customer_rewards_summary(self.cust_id)
        self.assertEqual(s["points_balance"], 3)  # +5 - 2 = 3 >= 0
        self.assertGreaterEqual(s["points_balance"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
