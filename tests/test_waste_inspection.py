"""
Comprehensive test suite for WasteDash Gemini Vision waste inspection service & API endpoint.

Covers:
1. Image preprocessing, format/size validation, blank/blurry frame detection
2. Gemini Vision structured JSON validation (confirmed, not_detected, uncertain)
3. Error handling: rate limits (429), API errors, invalid JSON, missing API key
4. Collector authentication, booking ownership, and booking status enforcement
5. Starlette HTTP API endpoint (POST /api/waste-inspection) multipart upload
"""

import io
import json
import sys
import threading
from types import SimpleNamespace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

_ROOT_DIR = Path(__file__).resolve().parent.parent
_TESTS_DIR = Path(__file__).resolve().parent
for _p in (str(_ROOT_DIR), str(_ROOT_DIR / "backend"), str(_ROOT_DIR / "frontend"), str(_TESTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from backend import db
from backend import gemini_vision_service
from backend import inspection_service
from backend.api import auth as api_auth
from test_ai_quiz import _FakeCollection, _FakeDB


def _make_sample_image_bytes(fmt="JPEG", size=(240, 180), blank=False, variant=0):
    img = Image.new("RGB", size, color=(20, 20, 20) if blank else (240, 248, 242))
    if not blank:
        draw = ImageDraw.Draw(img)
        draw.rectangle([20 + variant * 5, 20, 110, 140], fill=(34, 139, 34))
        draw.ellipse([130, 40 + variant * 3, 210, 140], fill=(30, 144, 255))
        draw.line([10, 160, 230, 160], fill=(200, 50 + variant * 10, 50), width=6)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


class TestGeminiVisionService(unittest.TestCase):
    def test_inspection_prompt_rejects_other_booked_types_for_this_photo(self):
        prompt = gemini_vision_service._build_inspection_prompt("Wet waste")
        self.assertIn("single waste category named for THIS photo", prompt)
        self.assertIn("Any clearly visible waste from another category is a violation", prompt)
        self.assertIn("Do not treat other booked categories as allowed here", prompt)
        self.assertNotIn("every listed type is allowed", prompt)

    def test_valid_confirmed_violation_response(self):
        fake_json = json.dumps(
            {
                "status": "confirmed",
                "visible_items": ["banana peel", "plastic water bottle"],
                "anomaly_description": "Plastic bottle mixed with organic kitchen peels in a Wet waste pickup.",
                "violation_category": "mixed_waste",
                "confidence_score": 0.91,
                "explanation": "A clear plastic bottle is visibly mixed alongside fruit peels inside the wet waste bin.",
            }
        )
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-2.5-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(fake_json, "gemini-2.5-flash")):
            res = gemini_vision_service.inspect_waste_image(_make_sample_image_bytes(), expected_waste_type="Wet waste")
            self.assertEqual(res["status"], "confirmed")
            self.assertEqual(res["violation_category"], "mixed_waste")
            self.assertAlmostEqual(res["confidence_score"], 0.91)
            self.assertEqual(res["source"], "gemini")
            self.assertEqual(len(res["visible_items"]), 2)

    def test_valid_not_detected_response(self):
        fake_json = json.dumps(
            {
                "status": "not_detected",
                "visible_items": ["cardboard box", "rinsed plastic bottle"],
                "anomaly_description": "None",
                "violation_category": "none",
                "confidence_score": 0.88,
                "explanation": "Only clean, dry recyclable cardboard and rinsed plastic are visible.",
            }
        )
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-2.5-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(fake_json, "gemini-2.5-flash")):
            res = gemini_vision_service.inspect_waste_image(_make_sample_image_bytes(), expected_waste_type="Dry waste")
            self.assertEqual(res["status"], "not_detected")
            self.assertEqual(res["violation_category"], "none")
            self.assertEqual(res["source"], "gemini")

    def test_low_confidence_confirmed_downgrades_to_uncertain(self):
        fake_json = json.dumps(
            {
                "status": "confirmed",
                "visible_items": ["unclear dark shape"],
                "anomaly_description": "Possible mixed waste",
                "violation_category": "mixed_waste",
                "confidence_score": 0.25,
                "explanation": "The photo is too blurry to tell clearly.",
            }
        )
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-2.5-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(fake_json, "gemini-2.5-flash")):
            res = gemini_vision_service.inspect_waste_image(_make_sample_image_bytes())
            self.assertEqual(res["status"], "uncertain")
            self.assertEqual(res["violation_category"], "uncertain")

    def test_blank_or_uniform_image_returns_uncertain_without_api_call(self):
        with patch.object(gemini_vision_service, "_call_gemini_vision_api") as mock_call:
            res = gemini_vision_service.inspect_waste_image(_make_sample_image_bytes(blank=True))
            self.assertEqual(res["status"], "uncertain")
            self.assertEqual(res["error_code"], "insufficient_image_quality")
            mock_call.assert_not_called()

    def test_invalid_file_bytes_returns_uncertain_invalid_image(self):
        res = gemini_vision_service.inspect_waste_image(b"this is plain text not an image")
        self.assertEqual(res["status"], "uncertain")
        self.assertEqual(res["error_code"], "invalid_image")

    def test_preprocessing_downscales_to_1024px_and_preserves_aspect_ratio(self):
        image_bytes = _make_sample_image_bytes(size=(2048, 1024))

        processed, mime_type, metadata = gemini_vision_service.preprocess_and_validate_image(image_bytes)

        self.assertEqual(mime_type, "image/jpeg")
        self.assertEqual((metadata["width"], metadata["height"]), (1024, 512))
        with Image.open(io.BytesIO(processed)) as image:
            self.assertEqual(image.size, (1024, 512))

    def test_gemini_tries_primary_and_one_listed_fallback_with_15_second_timeout(self):
        discovery_client = SimpleNamespace(
            models=SimpleNamespace(
                list=lambda: [
                    SimpleNamespace(name="models/gemini-primary", supported_actions=["generateContent"]),
                    SimpleNamespace(name="models/gemini-2.5-flash", supported_actions=["generateContent"]),
                    SimpleNamespace(name="models/gemini-3.5-flash-lite", supported_actions=["generateContent"]),
                    SimpleNamespace(name="models/gemini-z-flash", supported_actions=["generateContent"]),
                    SimpleNamespace(name="models/gemini-a-flash", supported_actions=["generateContent"]),
                    SimpleNamespace(name="models/gemini-embeddings", supported_actions=["embedContent"]),
                ]
            )
        )
        inference_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=Mock(
                    side_effect=[
                        RuntimeError("primary unavailable"),
                        SimpleNamespace(text='{"status":"not_detected"}'),
                    ]
                )
            )
        )
        with patch("google.genai.Client", side_effect=[discovery_client, inference_client]) as create_client, \
             self.assertLogs(gemini_vision_service.logger, level="WARNING") as logs:
            response_text, model_used = gemini_vision_service._call_gemini_vision_api(
                api_key="test-key",
                model="gemini-primary",
                image_bytes=b"image-bytes",
                mime_type="image/jpeg",
                prompt="inspect",
            )

        self.assertEqual(model_used, "gemini-3.5-flash-lite")
        self.assertIn('"status":"not_detected"', response_text)
        calls = inference_client.models.generate_content.call_args_list
        self.assertEqual(
            [call.kwargs["model"] for call in calls],
            ["gemini-primary", "gemini-3.5-flash-lite"],
        )
        self.assertEqual(create_client.call_count, 2)
        self.assertEqual(create_client.call_args_list[0].kwargs["http_options"].timeout, 2000)
        self.assertEqual(create_client.call_args_list[1].kwargs["http_options"].timeout, 15000)
        self.assertIn("model=gemini-primary", logs.output[0])
        self.assertIn("duration_seconds=", logs.output[0])
        self.assertIn("primary unavailable", logs.output[0])
        all_logs = "\n".join(logs.output)
        self.assertIn("Traceback (most recent call last)", all_logs)
        self.assertNotIn("test-key", all_logs)

    def test_rate_limit_error_returns_uncertain_fallback(self):
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-2.5-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", side_effect=RuntimeError("429 RESOURCE_EXHAUSTED")):
            res = gemini_vision_service.inspect_waste_image(_make_sample_image_bytes())
            self.assertEqual(res["status"], "uncertain")
            self.assertEqual(res["source"], "fallback")
            self.assertEqual(res["error_code"], "rate_limited")

    def test_invalid_model_json_returns_uncertain_fallback(self):
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-2.5-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=("not valid json", "gemini-2.5-flash")):
            res = gemini_vision_service.inspect_waste_image(_make_sample_image_bytes())
            self.assertEqual(res["status"], "uncertain")
            self.assertEqual(res["error_code"], "invalid_model_response")


class TestInspectionServiceAndEndpoint(unittest.TestCase):
    def setUp(self):
        self.fake_db = _FakeDB()
        self.fake_db.waste_inspections = _FakeCollection()
        self.fake_db.customer_violations = _FakeCollection()
        self.fake_db.customer_suspensions = _FakeCollection()
        self.db_patch = patch.object(db, "get_db", return_value=self.fake_db)
        self.db_patch.start()

        self.cust_id = db.create_user("Rahul Sharma", "rahul@wastedash.in", "wastedash123", role="customer", worker_enabled=0)
        self.coll_id = db.create_user("Priya Patel", "priya@wastedash.in", "wastedash123", role="collector", worker_enabled=1)
        self.other_coll_id = db.create_user("Arjun Rao", "arjun@wastedash.in", "wastedash123", role="collector", worker_enabled=1)

        self.booking_id = db.create_booking(
            customer_id=self.cust_id,
            waste_type="Wet waste",
            quantity="1 bag",
            pickup_date="2026-11-26",
            pickup_slot="8:00 AM - 10:00 AM",
            address="Flat 101, Green Park",
        )
        db.accept_booking(self.booking_id, self.coll_id)

    def tearDown(self):
        self.db_patch.stop()

    def test_assigned_collector_can_inspect_and_persist(self):
        fake_json = json.dumps(
            {
                "status": "not_detected",
                "visible_items": ["vegetable peels"],
                "anomaly_description": "None",
                "violation_category": "none",
                "confidence_score": 0.9,
                "explanation": "Visible organic vegetable peels match Wet waste.",
            }
        )
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-2.5-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(fake_json, "gemini-2.5-flash")):
            res = inspection_service.inspect_booking_waste_image(
                collector_id=self.coll_id,
                booking_id=self.booking_id,
                image_bytes=_make_sample_image_bytes(),
                filename="doorstep.jpg",
                image_source="camera",
            )
            self.assertEqual(res["status"], "not_detected")
            self.assertEqual(res["booking_id"], self.booking_id)
            self.assertEqual(res["collector_id"], self.coll_id)
            self.assertEqual(res["waste_type"], "Wet waste")
            self.assertIsNotNone(res["inspection_id"])

            latest = inspection_service.get_latest_booking_inspection(self.booking_id, self.coll_id)
            self.assertIsNotNone(latest)
            self.assertEqual(latest["inspection_id"], res["inspection_id"])

    def test_authorization_blocks_unassigned_collector_and_customer(self):
        img = _make_sample_image_bytes()
        with self.assertRaises(inspection_service.InspectionAuthorizationError):
            inspection_service.inspect_booking_waste_image(self.other_coll_id, self.booking_id, img)
        with self.assertRaises(inspection_service.InspectionAuthorizationError):
            inspection_service.inspect_booking_waste_image(self.cust_id, self.booking_id, img)

    def _make_booking_multi_type(self):
        booking_doc = self.fake_db.bookings.find_one({"id": self.booking_id})
        booking_doc["waste_items"] = [
            {"waste_type": "Wet waste", "quantity": "1 bag"},
            {"waste_type": "Dry waste", "quantity": "2 bags"},
        ]
        booking_doc["waste_type"] = "Wet waste + Dry waste"
        self.fake_db.bookings.update_one({"id": self.booking_id}, {"$set": booking_doc})

    def test_multi_photo_submission_runs_in_parallel_and_counts_pickup_once(self):
        first_image = _make_sample_image_bytes(variant=3)
        second_image = _make_sample_image_bytes(variant=4)
        barrier = threading.Barrier(2)
        inspected_images = []
        original_record_violation = db.record_confirmed_pickup_violation

        def fake_inspect(image_bytes, expected_waste_type=None):
            barrier.wait(timeout=3)
            inspected_images.append(image_bytes)
            status = "confirmed" if image_bytes == first_image else "uncertain"
            return {
                "status": status,
                "visible_items": ["mixed materials"] if status == "confirmed" else [],
                "anomaly_description": "Mixed materials visible." if status == "confirmed" else "Unclear photo.",
                "violation_category": "mixed_waste" if status == "confirmed" else "uncertain",
                "confidence_score": 0.9 if status == "confirmed" else 0.3,
                "explanation": "Test inspection result.",
                "source": "gemini",
                "model": "gemini-test",
                "error_code": None,
                "image_meta": {},
            }

        def count_after_all_photos_are_checked(*args, **kwargs):
            self.assertEqual(len(inspected_images), 2)
            return original_record_violation(*args, **kwargs)

        progress = []
        with patch.object(gemini_vision_service, "inspect_waste_image", side_effect=fake_inspect), \
             patch.object(
                 db,
                 "record_confirmed_pickup_violation",
                 side_effect=count_after_all_photos_are_checked,
             ):
            result = inspection_service.inspect_booking_waste_submission(
                collector_id=self.coll_id,
                booking_id=self.booking_id,
                waste_type="Wet waste",
                photos=[
                    {"bytes": first_image, "filename": "mixed.jpg", "image_source": "upload"},
                    {"bytes": second_image, "filename": "unclear.jpg", "image_source": "camera"},
                ],
                progress_callback=lambda done, total: progress.append((done, total)),
            )

        history = db.get_waste_inspections_for_pickup(self.booking_id)
        self.assertEqual(result["status"], "confirmed")
        self.assertTrue(result["resolved"])
        self.assertEqual(len(result["photo_results"]), 2)
        self.assertEqual(result["unclear_photos"], ["unclear.jpg"])
        self.assertEqual(len({record["submission_id"] for record in history}), 1)
        self.assertEqual({record["submission_id"] for record in result["photo_results"]}, {result["submission_id"]})
        self.assertEqual(sorted(progress), [(1, 2), (2, 2)])
        self.assertTrue(result["counted_as_new_violation"])
        self.assertEqual(len(self.fake_db.customer_violations.docs), 1)
        self.assertEqual(self.fake_db.customer_violations.docs[0]["confirmed_photo_count"], 1)
        self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), [])

    def test_uncertain_submission_keeps_previous_resolved_submission(self):
        clean = json.dumps(
            {
                "status": "not_detected",
                "visible_items": ["paper"],
                "anomaly_description": "None",
                "violation_category": "none",
                "confidence_score": 0.9,
                "explanation": "The photo is clean.",
            }
        )
        uncertain = json.dumps(
            {
                "status": "uncertain",
                "visible_items": [],
                "anomaly_description": "Blurred",
                "violation_category": "uncertain",
                "confidence_score": 0.3,
                "explanation": "The photos are unclear.",
            }
        )
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-test")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", side_effect=[
                 (clean, "gemini-test"),
                 (uncertain, "gemini-test"),
                 (uncertain, "gemini-test"),
             ]):
            first = inspection_service.inspect_booking_waste_image(
                self.coll_id,
                self.booking_id,
                _make_sample_image_bytes(variant=5),
                "previous-clean.jpg",
            )
            latest = inspection_service.inspect_booking_waste_submission(
                collector_id=self.coll_id,
                booking_id=self.booking_id,
                waste_type="Wet waste",
                photos=[
                    {"bytes": _make_sample_image_bytes(variant=6), "filename": "blur-one.jpg"},
                    {"bytes": _make_sample_image_bytes(variant=7), "filename": "blur-two.jpg"},
                ],
            )

        history = db.get_waste_inspections_for_pickup(self.booking_id)
        summaries = db.get_inspection_submissions_by_type(
            db.get_booking_by_id(self.booking_id),
            history,
            collector_id=self.coll_id,
        )["wet waste"]
        self.assertEqual(latest["status"], "uncertain")
        self.assertFalse(latest["resolved"])
        self.assertEqual(latest["unclear_photos"], ["blur-one.jpg", "blur-two.jpg"])
        self.assertEqual(summaries["latest"]["submission_id"], latest["submission_id"])
        self.assertEqual(summaries["latest"]["status"], "uncertain")
        self.assertEqual(summaries["latest_resolved"]["submission_id"], first["submission_id"])
        self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), [])
        self.assertTrue(db.complete_booking(self.booking_id, self.coll_id))

    def test_clean_multi_photo_retake_clears_violation_and_rewards_perfect_pickup(self):
        confirmed = json.dumps(
            {
                "status": "confirmed",
                "visible_items": ["plastic wrapper"],
                "anomaly_description": "Plastic wrapper mixed with wet waste.",
                "violation_category": "mixed_waste",
                "confidence_score": 0.9,
                "explanation": "A plastic wrapper is visible.",
            }
        )
        clean = json.dumps(
            {
                "status": "not_detected",
                "visible_items": ["vegetable peels"],
                "anomaly_description": "None",
                "violation_category": "none",
                "confidence_score": 0.92,
                "explanation": "The photos are clean.",
            }
        )
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-test")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", side_effect=[
                 (confirmed, "gemini-test"),
                 (confirmed, "gemini-test"),
                 (clean, "gemini-test"),
                 (clean, "gemini-test"),
             ]):
            first = inspection_service.inspect_booking_waste_submission(
                collector_id=self.coll_id,
                booking_id=self.booking_id,
                waste_type="Wet waste",
                photos=[
                    {"bytes": _make_sample_image_bytes(variant=8), "filename": "violation-one.jpg"},
                    {"bytes": _make_sample_image_bytes(variant=9), "filename": "violation-two.jpg"},
                ],
            )
            retake = inspection_service.inspect_booking_waste_submission(
                self.coll_id,
                self.booking_id,
                [
                    {"bytes": _make_sample_image_bytes(variant=10), "filename": "clean-one.jpg"},
                    {"bytes": _make_sample_image_bytes(variant=11), "filename": "clean-two.jpg"},
                ],
                waste_type="Wet waste",
            )

        self.assertEqual(first["status"], "confirmed")
        self.assertEqual(retake["status"], "not_detected")
        self.assertFalse(retake["counted_as_new_violation"])
        self.assertEqual(self.fake_db.customer_violations.docs, [])
        self.assertEqual(len(db.get_waste_inspections_for_pickup(self.booking_id)), 4)
        self.assertTrue(db.complete_booking(self.booking_id, self.coll_id))
        rewards = db.get_customer_rewards_summary(self.cust_id)
        self.assertEqual(rewards["perfect_collections_count"], 1)

    def test_duplicate_photo_within_submission_is_rejected(self):
        repeated_image = _make_sample_image_bytes(variant=12)
        with self.assertRaises(inspection_service.InspectionDuplicateError):
            inspection_service.inspect_booking_waste_submission(
                self.coll_id,
                self.booking_id,
                photos=[
                    {"bytes": repeated_image, "filename": "same-a.jpg"},
                    {"bytes": repeated_image, "filename": "same-b.jpg"},
                ],
                waste_type="Wet waste",
            )
        with self.assertRaises(inspection_service.InspectionValidationError):
            inspection_service.inspect_booking_waste_submission(
                self.coll_id,
                self.booking_id,
                photos=[],
                waste_type="Wet waste",
            )
        self.assertEqual(self.fake_db.waste_inspections.docs, [])

    def test_large_submission_queues_photos_and_retries_only_transient_failures(self):
        photos = [
            {"bytes": _make_sample_image_bytes(variant=i), "filename": f"{i}.jpg",
             "image_source": "camera" if i % 2 else "upload"}
            for i in range(10)
        ]
        attempts = dict.fromkeys((photo["bytes"] for photo in photos), 0)
        progress = []
        barrier = threading.Barrier(3)
        lock = threading.Lock()
        active = peak = 0

        def inspect(image_bytes, expected_waste_type):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
                attempts[image_bytes] += 1
                first_wave = sum(attempts.values()) <= 3
            try:
                if first_wave:
                    barrier.wait(timeout=3)
                if attempts[image_bytes] == 1:
                    if image_bytes == photos[0]["bytes"]:
                        raise TimeoutError()
                    if image_bytes == photos[1]["bytes"]:
                        return gemini_vision_service._make_uncertain_fallback("Busy", "rate_limited")
                return dict(status="not_detected", violation_category="none", confidence_score=0.9,
                            anomaly_description="None", explanation="Clean", source="gemini")
            finally:
                with lock:
                    active -= 1

        with patch.object(gemini_vision_service, "inspect_waste_image", side_effect=inspect):
            result = inspection_service.inspect_booking_waste_submission(
                self.coll_id, self.booking_id, photos,
                progress_callback=lambda done, total: progress.append((done, total)),
            )
        self.assertEqual(peak, 3)
        self.assertEqual(list(attempts.values()), [2, 2] + [1] * 8)
        self.assertEqual(progress, [(i, 10) for i in range(1, 11)])
        self.assertEqual(result["status"], "not_detected")
        self.assertEqual([r["image_meta"]["filename"] for r in result["photo_results"]],
                         [photo["filename"] for photo in photos])
        self.assertEqual(len(db.get_waste_inspections_for_pickup(self.booking_id)), 10)
        self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), [])

    def test_each_booked_type_needs_its_own_inspection_and_violation_counts_once(self):
        self._make_booking_multi_type()
        violation = json.dumps(
            {
                "status": "confirmed",
                "visible_items": ["plastic bottle"],
                "anomaly_description": "A wrong waste category is visible.",
                "violation_category": "wrong_bin_category",
                "confidence_score": 0.9,
                "explanation": "A plastic bottle is visible in the dry waste inspection.",
            }
        )
        self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), ["Wet waste", "Dry waste"])
        self.assertFalse(db.complete_booking(self.booking_id, self.coll_id))

        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-test")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(violation, "gemini-test")) as call:
            wet_result = inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=6),
                "wet.jpg", waste_type="Wet waste",
            )
            self.assertEqual(wet_result["waste_type"], "Wet waste")
            self.assertEqual(wet_result["status"], "confirmed")
            self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), ["Dry waste"])
            self.assertFalse(db.complete_booking(self.booking_id, self.coll_id))

            dry_result = inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=7),
                "dry.jpg", waste_type="Dry waste",
            )
            self.assertEqual(dry_result["waste_type"], "Dry waste")
            self.assertEqual(dry_result["status"], "confirmed")
            prompts = [entry.kwargs["prompt"] for entry in call.call_args_list]
            self.assertIn("for THIS photo: Wet waste", prompts[0])
            self.assertIn("for THIS photo: Dry waste", prompts[1])

        self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), [])
        self.assertTrue(db.complete_booking(self.booking_id, self.coll_id))
        summary = db.get_customer_violation_summary(self.cust_id)
        self.assertEqual(summary["total_historical_violations"], 1)
        self.assertEqual(self.fake_db.customer_violations.docs[0]["confirmed_photo_count"], 2)
        self.assertEqual(
            {record["waste_type"] for record in db.get_waste_inspections_for_pickup(self.booking_id)},
            {"Wet waste", "Dry waste"},
        )
        self.assertEqual(db.get_customer_rewards_summary(self.cust_id)["perfect_collections_count"], 0)

    def test_same_photo_cannot_be_reused_for_another_waste_type(self):
        self._make_booking_multi_type()
        clean = json.dumps(
            {
                "status": "not_detected",
                "visible_items": ["vegetable peels"],
                "anomaly_description": "None",
                "violation_category": "none",
                "confidence_score": 0.9,
                "explanation": "Visible wet waste is properly segregated.",
            }
        )
        same_photo = _make_sample_image_bytes(variant=8)
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-test")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(clean, "gemini-test")) as call:
            inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, same_photo, "same.jpg", waste_type="Wet waste"
            )
            with self.assertRaises(inspection_service.InspectionDuplicateError):
                inspection_service.inspect_booking_waste_image(
                    self.coll_id, self.booking_id, same_photo, "same.jpg", waste_type="Dry waste"
                )
            call.assert_called_once()

    def test_failed_retake_keeps_latest_successful_result_and_allows_completion(self):
        clean = json.dumps(
            {
                "status": "not_detected",
                "visible_items": ["vegetable peels"],
                "anomaly_description": "None",
                "violation_category": "none",
                "confidence_score": 0.9,
                "explanation": "Visible wet waste is properly segregated.",
            }
        )
        uncertain = json.dumps(
            {
                "status": "uncertain",
                "visible_items": [],
                "anomaly_description": "Blurry photo",
                "violation_category": "uncertain",
                "confidence_score": 0.2,
                "explanation": "The photo is too blurry to verify this waste.",
            }
        )
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-test")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", side_effect=[
                 (clean, "gemini-test"),
                 (uncertain, "gemini-test"),
             ]):
            inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=11), "clean.jpg"
            )
            self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), [])
            inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=12), "blurry.jpg"
            )
        self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), [])
        self.assertEqual(len(db.get_waste_inspections_for_pickup(self.booking_id)), 2)
        self.assertTrue(db.complete_booking(self.booking_id, self.coll_id))

    def test_successful_clean_retake_clears_only_current_pickup_violation(self):
        self._make_booking_multi_type()
        confirmed = json.dumps(
            {
                "status": "confirmed",
                "visible_items": ["plastic wrapper"],
                "anomaly_description": "Plastic wrapper mixed with wet waste.",
                "violation_category": "mixed_waste",
                "confidence_score": 0.9,
                "explanation": "A plastic wrapper is visible.",
            }
        )
        clean = json.dumps(
            {
                "status": "not_detected",
                "visible_items": ["vegetable peels"],
                "anomaly_description": "None",
                "violation_category": "none",
                "confidence_score": 0.92,
                "explanation": "The waste is properly segregated.",
            }
        )
        uncertain = json.dumps(
            {
                "status": "uncertain",
                "visible_items": [],
                "anomaly_description": "Unclear image",
                "violation_category": "uncertain",
                "confidence_score": 0.3,
                "explanation": "The image is unclear.",
            }
        )
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-test")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", side_effect=[
                 (confirmed, "gemini-test"),
                 (confirmed, "gemini-test"),
                 (uncertain, "gemini-test"),
                 (clean, "gemini-test"),
                 (clean, "gemini-test"),
             ]):
            inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=5),
                "wet-violation.jpg", waste_type="Wet waste",
            )
            inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=6),
                "dry-violation.jpg", waste_type="Dry waste",
            )
            self.assertEqual(db.get_customer_violation_summary(self.cust_id)["violation_count"], 1)

            failed_retake = inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=7),
                "wet-unclear.jpg", waste_type="Wet waste",
            )
            self.assertEqual(failed_retake["status"], "uncertain")
            self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), [])
            self.assertEqual(len(self.fake_db.customer_violations.docs), 1)

            inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=8),
                "wet-clean.jpg", waste_type="Wet waste",
            )
            self.assertEqual(db.get_customer_violation_summary(self.cust_id)["violation_count"], 1)
            self.assertEqual(len(self.fake_db.customer_violations.docs), 1)

            inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=9),
                "dry-clean.jpg", waste_type="Dry waste",
            )

        self.assertEqual(db.get_customer_violation_summary(self.cust_id)["violation_count"], 0)
        self.assertEqual(self.fake_db.customer_violations.docs, [])
        self.assertEqual(len(db.get_waste_inspections_for_pickup(self.booking_id)), 5)
        self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), [])
        self.assertTrue(
            db.complete_booking(self.booking_id, self.coll_id),
            db.get_booking_by_id(self.booking_id),
        )

    def test_api_failure_requires_explicit_manual_check_before_completion(self):
        self._make_booking_multi_type()
        failed_image = _make_sample_image_bytes(variant=9)
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-test")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", side_effect=RuntimeError("network timeout")):
            failed = inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, failed_image, "wet-failed.jpg", waste_type="Wet waste"
            )
        self.assertEqual(failed["source"], "fallback")
        self.assertEqual(failed["error_code"], "api_error")
        self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), ["Wet waste", "Dry waste"])
        self.assertFalse(db.complete_booking(self.booking_id, self.coll_id))

        manual = inspection_service.resolve_inspection_manual_check(
            collector_id=self.coll_id,
            booking_id=self.booking_id,
            inspection_id=failed["inspection_id"],
            status="not_detected",
        )
        self.assertEqual(manual["source"], "manual")
        self.assertTrue(manual["manual_check"])
        self.assertEqual(manual["waste_type"], "Wet waste")
        self.assertEqual(db.get_pending_waste_types(self.booking_id, self.coll_id), ["Dry waste"])

        clean = json.dumps(
            {
                "status": "not_detected",
                "visible_items": ["cardboard"],
                "anomaly_description": "None",
                "violation_category": "none",
                "confidence_score": 0.9,
                "explanation": "Only visible dry waste is properly segregated.",
            }
        )
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-test")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(clean, "gemini-test")):
            inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=10),
                "dry.jpg", waste_type="Dry waste",
            )
        self.assertTrue(db.complete_booking(self.booking_id, self.coll_id))
        self.assertEqual(db.get_customer_rewards_summary(self.cust_id)["perfect_collections_count"], 1)

    def test_http_api_endpoint_upload_and_validation(self):
        class _FakeUpload:
            def __init__(self, data, filename):
                self._data = data
                self.filename = filename

            async def read(self):
                return self._data

        class _FakeRequest:
            def __init__(self, form_dict, headers=None):
                self._form = form_dict
                self.headers = headers or {}

            async def form(self):
                return self._form

        def _run_coro(coro):
            try:
                coro.send(None)
            except StopIteration as stop:
                return stop.value
            raise AssertionError("Coroutine unexpectedly yielded")

        # Missing or invalid Bearer credentials fail before multipart parsing.
        resp_unauth = _run_coro(inspection_service.waste_inspection_endpoint(_FakeRequest({})))
        self.assertEqual(resp_unauth.status_code, 401)

        with patch.dict("os.environ", {"API_AUTH_SECRET": "test-super-secret-wastedash-key-2026"}), \
             patch.object(api_auth.database, "get_db", return_value=self.fake_db):
            collector_token = api_auth.create_access_token(self.coll_id, "collector")
            customer_token = api_auth.create_access_token(self.cust_id, "customer")
            collector_headers = {"authorization": f"Bearer {collector_token}"}
            customer_headers = {"authorization": f"Bearer {customer_token}"}
            invalid_headers = {"authorization": "Bearer invalid-token"}

            resp_cust = _run_coro(
                inspection_service.waste_inspection_endpoint(
                    _FakeRequest(
                        {"image": _FakeUpload(_make_sample_image_bytes(), "sample.jpg")},
                        headers=customer_headers,
                    )
                )
            )
            self.assertEqual(resp_cust.status_code, 403)
            resp_invalid = _run_coro(
                inspection_service.waste_inspection_endpoint(
                    _FakeRequest({}, headers=invalid_headers)
                )
            )
            self.assertEqual(resp_invalid.status_code, 401)

            # Valid multipart upload uses the authenticated ID, ignoring form collector_id.
            fake_json = json.dumps(
                {
                    "status": "confirmed",
                    "visible_items": ["food scraps", "plastic wrapper"],
                    "anomaly_description": "Plastic wrapper visible in organic waste.",
                    "violation_category": "mixed_waste",
                    "confidence_score": 0.86,
                    "explanation": "A plastic wrapper is visibly mixed with food scraps.",
                }
            )
            with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-2.5-flash")), \
                 patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(fake_json, "gemini-2.5-flash")):
                req = _FakeRequest(
                    {
                        "image": _FakeUpload(_make_sample_image_bytes(), "sample.jpg"),
                        "booking_id": str(self.booking_id),
                        "collector_id": str(self.cust_id),
                        "image_source": "upload",
                    },
                    headers=collector_headers,
                )
                resp = _run_coro(inspection_service.waste_inspection_endpoint(req))
                self.assertEqual(resp.status_code, 200)
                body = json.loads(resp.body.decode("utf-8"))
                self.assertEqual(body["status"], "confirmed")
                self.assertEqual(body["violation_category"], "mixed_waste")
                self.assertEqual(body["confidence_score"], 0.86)
                self.assertEqual(body["collector_id"], self.coll_id)

                # Submitting exact same photo again via HTTP -> 409 Conflict.
                resp_dup = _run_coro(inspection_service.waste_inspection_endpoint(req))
                self.assertEqual(resp_dup.status_code, 409)

            # Standalone inspections also require the collector's verified Bearer token.
            with patch.object(
                gemini_vision_service,
                "inspect_waste_image",
                return_value={"status": "uncertain", "violation_category": "uncertain"},
            ) as standalone_inspect:
                standalone = _run_coro(
                    inspection_service.waste_inspection_endpoint(
                        _FakeRequest(
                            {
                                "image": _FakeUpload(_make_sample_image_bytes(variant=3), "standalone.jpg"),
                                "collector_id": str(self.cust_id),
                            },
                            headers=collector_headers,
                        )
                    )
                )
                self.assertEqual(standalone.status_code, 200)
                standalone_inspect.assert_called_once()

    def test_anomaly_tracking_distinct_pickups_and_history_preservation(self):
        confirmed_json = json.dumps(
            {
                "status": "confirmed",
                "visible_items": ["banana peel", "plastic bottle"],
                "anomaly_description": "Plastic bottle mixed into wet waste.",
                "violation_category": "mixed_waste",
                "confidence_score": 0.92,
                "explanation": "Plastic bottle is visibly mixed with organic peels.",
            }
        )
        not_detected_json = json.dumps(
            {
                "status": "not_detected",
                "visible_items": ["vegetable peels"],
                "anomaly_description": "None",
                "violation_category": "none",
                "confidence_score": 0.9,
                "explanation": "Cleanly segregated wet waste.",
            }
        )
        uncertain_json = json.dumps(
            {
                "status": "uncertain",
                "visible_items": [],
                "anomaly_description": "Blurry photo",
                "violation_category": "uncertain",
                "confidence_score": 0.3,
                "explanation": "Too blurry to determine segregation.",
            }
        )

        # 1. not_detected and uncertain MUST NOT increase violation count, but MUST preserve history
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-3.8-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(not_detected_json, "gemini-3.8-flash")):
            r_ok = inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=1), "clean.jpg", "upload"
            )
            self.assertEqual(r_ok["ai_result"], "not_detected")
            self.assertFalse(r_ok["counted_as_new_violation"])
            self.assertEqual(r_ok["customer_violation_count"], 0)

        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-3.8-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(uncertain_json, "gemini-3.8-flash")):
            r_unc = inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, _make_sample_image_bytes(variant=2), "blurry.jpg", "camera"
            )
            self.assertEqual(r_unc["ai_result"], "uncertain")
            self.assertFalse(r_unc["counted_as_new_violation"])
            self.assertEqual(r_unc["customer_violation_count"], 0)

        # 2. First confirmed anomaly on pickup 1 -> counts as 1 violation
        img_p1_a = _make_sample_image_bytes(variant=3)
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-3.8-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(confirmed_json, "gemini-3.8-flash")):
            r_conf1 = inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, img_p1_a, "angle1.jpg", "camera"
            )
            self.assertEqual(r_conf1["ai_result"], "confirmed")
            self.assertTrue(r_conf1["counted_as_new_violation"])
            self.assertEqual(r_conf1["customer_violation_count"], 1)
            # Verify all required stored fields
            for field in (
                "inspection_id", "customer_id", "collector_id", "pickup_id",
                "image_reference", "ai_result", "anomaly_description", "category",
                "confidence", "timestamp",
            ):
                self.assertIn(field, r_conf1)
                self.assertIsNotNone(r_conf1[field])

        # 3. Duplicate submission of exact same photo -> rejected (does not call Gemini or double count)
        with patch.object(gemini_vision_service, "_call_gemini_vision_api") as mock_api:
            with self.assertRaises(inspection_service.InspectionDuplicateError):
                inspection_service.inspect_booking_waste_image(
                    self.coll_id, self.booking_id, img_p1_a, "angle1.jpg", "camera"
                )
            mock_api.assert_not_called()

        # 4. Second DIFFERENT confirmed photo from the SAME pickup -> preserved in history, still 1 violation!
        img_p1_b = _make_sample_image_bytes(variant=4)
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-3.8-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(confirmed_json, "gemini-3.8-flash")):
            r_conf2 = inspection_service.inspect_booking_waste_image(
                self.coll_id, self.booking_id, img_p1_b, "angle2.jpg", "camera"
            )
            self.assertEqual(r_conf2["ai_result"], "confirmed")
            self.assertFalse(r_conf2["counted_as_new_violation"])
            self.assertEqual(r_conf2["customer_violation_count"], 1)

        # Full inspection history for pickup 1 has all 4 distinct submissions preserved
        history = inspection_service.get_pickup_inspection_history(self.booking_id, self.coll_id)
        self.assertEqual(len(history), 4)

        # 5. Confirmed anomaly on a SECOND distinct pickup -> violation count increments to 2
        # First complete pickup 1 so collector can accept pickup 2 (one active job at a time!)
        self.assertTrue(db.complete_booking(self.booking_id, self.coll_id))
        booking_id_2 = db.create_booking(
            customer_id=self.cust_id,
            waste_type="Dry waste",
            quantity="2 bags",
            pickup_date="2026-11-27",
            pickup_slot="10:00 AM - 12:00 PM",
            address="Flat 101, Green Park",
        )
        self.assertTrue(db.accept_booking(booking_id_2, self.coll_id))
        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-3.8-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(confirmed_json, "gemini-3.8-flash")):
            r_p2 = inspection_service.inspect_booking_waste_image(
                self.coll_id, booking_id_2, _make_sample_image_bytes(variant=5), "pickup2.jpg", "upload"
            )
            self.assertTrue(r_p2["counted_as_new_violation"])
            self.assertEqual(r_p2["customer_violation_count"], 2)

        summary = inspection_service.get_customer_violation_summary(self.cust_id)
        self.assertEqual(summary["violation_count"], 2)
        self.assertEqual(summary["violated_pickup_ids"], sorted([self.booking_id, booking_id_2]))
        user_doc = db.get_user_by_id(self.cust_id)
        self.assertEqual(user_doc["violation_count"], 2)
        self.assertFalse(user_doc.get("is_suspended", False))

    def test_complete_collector_pickup_workflow_and_3_minute_suspension(self):
        from datetime import datetime, timedelta

        # 0. Verify no collector rejection / auto-release exists in backend
        self.assertFalse(hasattr(db, "reject_booking"))
        self.assertFalse(hasattr(db, "release_expired_accepted_bookings"))
        with self.assertRaises(ValueError):
            db.update_booking_status(self.booking_id, "Open", self.cust_id)

        # 1. Pickup 1 is already accepted by self.coll_id -> status MUST be 'in_progress'
        b1 = db.get_booking_by_id(self.booking_id)
        self.assertEqual(b1["status"], "in_progress")
        self.assertEqual(b1["collector_id"], self.coll_id)

        # Create 2 additional open pickups (p2, p3)
        p2 = db.create_booking(self.cust_id, "Dry waste", "1 bag", "2026-11-26", "10:00 AM - 12:00 PM", "Flat 101")
        p3 = db.create_booking(self.cust_id, "Wet waste", "1 bag", "2026-11-27", "12:00 PM - 2:00 PM", "Flat 101")

        # 2. One-active-job lock: self.coll_id CANNOT accept p2 while booking_id is in_progress
        self.assertFalse(db.accept_booking(p2, self.coll_id))
        # Duplicate acceptance prevented: other_coll_id CANNOT accept already-claimed booking_id
        self.assertFalse(db.accept_booking(self.booking_id, self.other_coll_id))
        # Other collector CAN still accept unclaimed open pickup p2!
        self.assertTrue(db.accept_booking(p2, self.other_coll_id))
        self.assertEqual(db.get_booking_by_id(p2)["status"], "in_progress")

        confirmed_json = json.dumps(
            {
                "status": "confirmed",
                "visible_items": ["food scraps", "plastic bottle"],
                "anomaly_description": "Plastic bottle mixed into wet waste.",
                "violation_category": "mixed_waste",
                "confidence_score": 0.93,
                "explanation": "Plastic bottle is visibly mixed with organic kitchen waste.",
            }
        )

        with patch.object(gemini_vision_service, "_get_gemini_config", return_value=("fake-key", "gemini-3.8-flash")), \
             patch.object(gemini_vision_service, "_call_gemini_vision_api", return_value=(confirmed_json, "gemini-3.8-flash")):
            # 2b. Cannot complete pickup BEFORE submitting a waste image to Gemini Vision!
            self.assertFalse(db.complete_booking(self.booking_id, self.coll_id))
            self.assertEqual(db.get_booking_by_id(self.booking_id)["status"], "in_progress")

            # 3. Upload/capture + Gemini inspection on pickup 1 -> MUST keep status 'in_progress'!
            r1 = inspection_service.inspect_booking_waste_image(self.coll_id, self.booking_id, _make_sample_image_bytes(variant=11), "p1.jpg", "camera")
            self.assertFalse(r1["customer_suspended"])
            self.assertEqual(db.get_booking_by_id(self.booking_id)["status"], "in_progress")

            # 4. Explicit Complete Pickup: unauthorized collector fails; assigned collector succeeds; duplicate completion fails
            self.assertFalse(db.complete_booking(self.booking_id, self.other_coll_id))
            self.assertTrue(db.complete_booking(self.booking_id, self.coll_id))
            self.assertEqual(db.get_booking_by_id(self.booking_id)["status"], "completed")
            self.assertFalse(db.complete_booking(self.booking_id, self.coll_id))

            # Inspection on pickup 2 by other_coll_id -> stays in_progress -> then complete
            r2 = inspection_service.inspect_booking_waste_image(self.other_coll_id, p2, _make_sample_image_bytes(variant=12), "p2.jpg", "upload")
            self.assertFalse(r2["customer_suspended"])
            self.assertEqual(db.get_booking_by_id(p2)["status"], "in_progress")
            self.assertTrue(db.complete_booking(p2, self.other_coll_id))

            # Now self.coll_id has no active job, so they CAN accept pickup 3!
            self.assertTrue(db.accept_booking(p3, self.coll_id))
            self.assertEqual(db.get_booking_by_id(p3)["status"], "in_progress")

            # 5. Violation 3 on pickup 3 -> triggers automatic 3-MINUTE suspension AND resets active violation_count to 0!
            r3 = inspection_service.inspect_booking_waste_image(self.coll_id, p3, _make_sample_image_bytes(variant=13), "p3.jpg", "camera")
            self.assertTrue(r3["customer_suspended"])
            self.assertEqual(r3["customer_violation_count"], 0)
            # Pickup 3 STILL remains in_progress after inspection!
            self.assertEqual(db.get_booking_by_id(p3)["status"], "in_progress")

            susp = db.get_customer_suspension_status(self.cust_id)
            self.assertTrue(susp["is_suspended"])
            self.assertEqual(susp["status"], "active")
            self.assertEqual(susp["related_pickup_ids"], sorted([self.booking_id, p2, p3]))
            self.assertEqual(len(susp["related_violations"]), 3)
            self.assertIn("3-minute", susp["reason"])

            start_dt = datetime.fromisoformat(susp["started_at"])
            exp_dt = datetime.fromisoformat(susp["expires_at"])
            self.assertEqual(exp_dt - start_dt, timedelta(minutes=3))

            # Prevent duplicate suspension on another confirmed photo for pickup 3
            r3_extra = inspection_service.inspect_booking_waste_image(self.coll_id, p3, _make_sample_image_bytes(variant=14), "p3_b.jpg", "camera")
            self.assertTrue(r3_extra["customer_suspended"])
            self.assertEqual(len(self.fake_db.customer_suspensions.docs), 1)

            clean_retake = json.dumps(
                {
                    "status": "not_detected",
                    "visible_items": ["food scraps"],
                    "anomaly_description": "None",
                    "violation_category": "none",
                    "confidence_score": 0.94,
                    "explanation": "The waste is properly segregated.",
                }
            )
            with patch.object(
                gemini_vision_service,
                "_call_gemini_vision_api",
                return_value=(clean_retake, "gemini-3.8-flash"),
            ):
                inspection_service.inspect_booking_waste_image(
                    self.coll_id, p3, _make_sample_image_bytes(variant=15), "p3_clean_retake.jpg", "camera"
                )
            self.assertTrue(
                any(record["pickup_id"] == p3 for record in self.fake_db.customer_violations.docs)
            )

            # Explicitly complete pickup 3
            self.assertTrue(db.complete_booking(p3, self.coll_id))
            self.assertEqual(db.get_booking_by_id(p3)["status"], "completed")

        # 6. Backend booking enforcement during the 3-minute suspension window
        bookings_before = len(self.fake_db.bookings.docs)
        with self.assertRaises(db.CustomerSuspendedError):
            db.create_booking(self.cust_id, "Wet waste", "1 bag", "2026-11-28", "8:00 AM - 10:00 AM", "Flat 101")
        self.assertEqual(len(self.fake_db.bookings.docs), bookings_before)

        # Still suspended at 2 minutes 59 seconds
        almost_expired = start_dt + timedelta(minutes=2, seconds=59)
        self.assertTrue(db.get_customer_suspension_status(self.cust_id, now=almost_expired)["is_suspended"])
        with self.assertRaises(db.CustomerSuspendedError):
            db.create_booking(self.cust_id, "Wet waste", "1 bag", "2026-11-28", "8:00 AM - 10:00 AM", "Flat 101", now=almost_expired)

        # 7. Automatically restored after 3 minutes while preserving ALL violation & inspection history
        after_expiry = start_dt + timedelta(minutes=3, seconds=1)
        restored_status = db.get_customer_suspension_status(self.cust_id, now=after_expiry)
        self.assertFalse(restored_status["is_suspended"])

        u_after = db.get_user_by_id(self.cust_id)
        self.assertFalse(u_after["is_suspended"])
        self.assertEqual(u_after["violation_count"], 0)
        v_summary_after = db.get_customer_violation_summary(self.cust_id)
        self.assertEqual(v_summary_after["violation_count"], 0)
        self.assertEqual(v_summary_after["total_historical_violations"], 3)
        self.assertEqual(self.fake_db.customer_suspensions.docs[0]["status"], "expired")
        self.assertIsNotNone(self.fake_db.customer_suspensions.docs[0]["restored_at"])

        # Customer can create a new booking again after 3-minute expiry
        new_bid = db.create_booking(self.cust_id, "Wet waste", "1 bag", "2026-11-28", "8:00 AM - 10:00 AM", "Flat 101", now=after_expiry)
        self.assertIsNotNone(new_bid)

        # Collector inspection history & customer compliance overview return complete preserved records
        coll_hist = inspection_service.get_collector_inspection_history(self.coll_id)
        self.assertEqual(len(coll_hist), 4)
        cust_comp = inspection_service.get_customer_compliance_overview(self.cust_id)
        self.assertEqual(cust_comp["violation_count"], 0)
        self.assertEqual(len(cust_comp["violations"]), 3)
        with self.assertRaises(inspection_service.InspectionAuthorizationError):
            inspection_service.get_customer_compliance_overview(self.coll_id)


if __name__ == "__main__":
    unittest.main(verbosity=2)
