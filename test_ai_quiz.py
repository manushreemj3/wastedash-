"""
Comprehensive test suite for WasteDash AI-powered waste segregation quiz.

Covers:
1. Groq JSON parsing, strict validation, API errors, rate limits, and fallback behavior
2. Question & option randomization with correct_index integrity
3. Customer registration + quiz generation (including resilience on Groq failure)
4. Refresh persistence (reuses unfinished quiz; never regenerates unnecessarily) & draft answers
5. Answer-key redaction prior to submission
6. Backend-only scoring boundaries (0/5, 3/5 = Fail with ALL 5 explanations; 4/5, 5/5 = Pass)
7. Duplicate submission prevention & ownership / role authorization enforcement
8. Retake flow after failure and lock after pass
9. Existing customer/collector login & legacy quiz_results compatibility
"""

import json
import random
import unittest
from unittest.mock import patch

import db
import groq_quiz_service
import quiz_service


class _FakeInsertResult:
    def __init__(self, inserted_id):
        self.inserted_id = inserted_id


class _FakeUpdateResult:
    def __init__(self, modified_count):
        self.modified_count = modified_count


class _FakeCollection:
    """Minimal in-memory MongoDB collection supporting the queries used by db.py."""

    def __init__(self):
        self.docs = []
        self._oid = 0

    @staticmethod
    def _matches(doc, query):
        if not query:
            return True
        for k, v in query.items():
            if k == "$and":
                if not all(_FakeCollection._matches(doc, clause) for clause in v):
                    return False
            elif k == "$or":
                if not any(_FakeCollection._matches(doc, clause) for clause in v):
                    return False
            elif isinstance(v, dict):
                exists = k in doc
                val = doc.get(k)
                for op, target in v.items():
                    if op == "$exists":
                        if bool(target) != exists:
                            return False
                    elif op == "$gte":
                        if val is None or val < target:
                            return False
                    elif op == "$lte":
                        if val is None or val > target:
                            return False
                    elif op == "$ne":
                        if val == target:
                            return False
                    elif op == "$in":
                        if val not in target:
                            return False
                    else:
                        raise NotImplementedError(f"Unsupported operator: {op}")
            else:
                if doc.get(k) != v:
                    return False
        return True

    def insert_one(self, doc):
        self._oid += 1
        stored = dict(doc)
        stored.setdefault("_id", f"fake_oid_{self._oid}")
        self.docs.append(stored)
        return _FakeInsertResult(stored["_id"])

    def find_one(self, query=None, sort=None):
        matches = [dict(d) for d in self.docs if self._matches(d, query or {})]
        if not matches:
            return None
        if sort:
            for field, direction in reversed(sort):
                matches.sort(key=lambda d: (d.get(field) is None, d.get(field) or ""), reverse=(direction < 0))
        return matches[0]

    def find(self, query=None):
        matches = [dict(d) for d in self.docs if self._matches(d, query or {})]

        class _FakeCursor(list):
            def sort(self, keys):
                for field, direction in reversed(keys):
                    super().sort(key=lambda d: (d.get(field) is None, d.get(field) or ""), reverse=(direction < 0))
                return self

        return _FakeCursor(matches)

    def update_one(self, query, update, upsert=False):
        for d in self.docs:
            if self._matches(d, query):
                if "$set" in update:
                    d.update(update["$set"])
                if "$inc" in update:
                    for k, inc in update["$inc"].items():
                        d[k] = d.get(k, 0) + inc
                return _FakeUpdateResult(1)
        if upsert:
            new_doc = {}
            if "$setOnInsert" in update:
                new_doc.update(update["$setOnInsert"])
            if "$set" in update:
                new_doc.update(update["$set"])
            self.insert_one(new_doc)
            return _FakeUpdateResult(1)
        return _FakeUpdateResult(0)

    def find_one_and_update(self, query, update, upsert=False, return_document=None):
        for d in self.docs:
            if self._matches(d, query):
                if "$inc" in update:
                    for k, inc in update["$inc"].items():
                        d[k] = d.get(k, 0) + inc
                if "$set" in update:
                    d.update(update["$set"])
                return dict(d)
        if upsert:
            new_doc = {}
            for k, v in query.items():
                if not k.startswith("$"):
                    new_doc[k] = v
            if "$inc" in update:
                for k, inc in update["$inc"].items():
                    new_doc[k] = inc
            if "$set" in update:
                new_doc.update(update["$set"])
            self.insert_one(new_doc)
            return dict(new_doc)
        return None


class _FakeDB:
    def __init__(self):
        self.users = _FakeCollection()
        self.bookings = _FakeCollection()
        self.quiz_results = _FakeCollection()
        self.customer_quizzes = _FakeCollection()
        self.waste_inspections = _FakeCollection()
        self.customer_violations = _FakeCollection()
        self.customer_suspensions = _FakeCollection()
        self.reward_transactions = _FakeCollection()
        self.counters = _FakeCollection()


def _sample_valid_groq_json():
    return json.dumps(
        {
            "questions": [
                {
                    "question": "Where should used tea leaves and vegetable peels be disposed of?",
                    "options": [
                        "Green Wet Waste bin",
                        "Blue Dry Waste bin",
                        "Red Sanitary pouch",
                        "E-waste drop box",
                    ],
                    "correct_index": 0,
                    "explanation": "Tea leaves and vegetable peels are biodegradable organic kitchen waste for the Green Wet Waste bin.",
                    "category": "Wet Waste",
                },
                {
                    "question": "How should an empty plastic shampoo bottle be prepared before disposal?",
                    "options": [
                        "Throw it unwashed into wet waste",
                        "Empty, rinse, drain dry, and place in the Blue Dry Waste bin",
                        "Wrap in red-marked newspaper",
                        "Mix with leftover cooked food",
                    ],
                    "correct_index": 1,
                    "explanation": "Rinsed and dry plastic bottles are recyclable dry waste and go into the Blue Dry Waste bin.",
                    "category": "Dry Waste",
                },
                {
                    "question": "What is the safest way to dispose of a used baby diaper?",
                    "options": [
                        "Flush it down the toilet",
                        "Put it loose in the Blue Dry Waste bin",
                        "Wrap securely in newspaper, mark with red, and keep as Sanitary Waste",
                        "Compost it in the Green Wet Waste bin",
                    ],
                    "correct_index": 2,
                    "explanation": "Diapers are sanitary waste and must be wrapped in paper and marked for safe disposal.",
                    "category": "Sanitary Waste",
                },
                {
                    "question": "Where should expired tablets and dead remote-control batteries go?",
                    "options": [
                        "Green Wet Waste bin",
                        "Blue Dry Waste bin",
                        "Kitchen sink drain",
                        "Separate Domestic Hazardous / E-Waste handover",
                    ],
                    "correct_index": 3,
                    "explanation": "Expired medicines and batteries contain hazardous substances and must be segregated separately.",
                    "category": "Domestic Hazardous / E-Waste",
                },
                {
                    "question": "Why should oil-soaked paper tissues NOT be put in the Blue Dry Waste bin?",
                    "options": [
                        "Oil and food residue contaminate clean recyclable paper batches",
                        "Blue bins are only for glass",
                        "Paper tissues are made of metal",
                        "They cannot fit in the bin",
                    ],
                    "correct_index": 0,
                    "explanation": "Greasy or soiled paper contaminates clean paper recycling streams and cannot be recycled.",
                    "category": "Contamination & Preparation",
                },
            ]
        }
    )


class TestGroqQuizService(unittest.TestCase):
    def test_groq_valid_generation_and_schema(self):
        with patch.object(groq_quiz_service, "_get_groq_config", return_value=("fake-key", "openai/gpt-oss-20b")), \
             patch.object(groq_quiz_service, "_call_groq_api", return_value=_sample_valid_groq_json()):
            result = groq_quiz_service.generate_waste_segregation_quiz(rng=random.Random(42))
            self.assertEqual(result["source"], "groq")
            self.assertEqual(result["model"], "openai/gpt-oss-20b")
            self.assertEqual(len(result["questions"]), 5)
            for q in result["questions"]:
                self.assertEqual(len(q["options"]), 4)
                self.assertIn(q["correct_index"], (0, 1, 2, 3))
                self.assertTrue(len(q["explanation"]) >= 12)

    def test_markdown_fenced_json_is_parsed(self):
        fenced = f"```json\n{_sample_valid_groq_json()}\n```"
        with patch.object(groq_quiz_service, "_get_groq_config", return_value=("fake-key", "openai/gpt-oss-20b")), \
             patch.object(groq_quiz_service, "_call_groq_api", return_value=fenced):
            result = groq_quiz_service.generate_waste_segregation_quiz(rng=random.Random(7))
            self.assertEqual(result["source"], "groq")
            self.assertEqual(len(result["questions"]), 5)

    def test_invalid_json_falls_back_cleanly(self):
        with patch.object(groq_quiz_service, "_get_groq_config", return_value=("fake-key", "openai/gpt-oss-20b")), \
             patch.object(groq_quiz_service, "_call_groq_api", return_value="not valid json {{{"):
            result = groq_quiz_service.generate_waste_segregation_quiz(rng=random.Random(1))
            self.assertEqual(result["source"], "fallback")
            self.assertEqual(len(result["questions"]), 5)
            self.assertIsNotNone(result["fallback_reason"])

    def test_invalid_questions_fall_back_cleanly(self):
        bad_payload = json.dumps({"questions": [{"question": "Too short", "options": ["A", "B"], "correct_index": 0, "explanation": "Short"}]})
        with patch.object(groq_quiz_service, "_get_groq_config", return_value=("fake-key", "openai/gpt-oss-20b")), \
             patch.object(groq_quiz_service, "_call_groq_api", return_value=bad_payload):
            result = groq_quiz_service.generate_waste_segregation_quiz(rng=random.Random(2))
            self.assertEqual(result["source"], "fallback")
            self.assertEqual(len(result["questions"]), 5)

    def test_api_rate_limit_or_exception_falls_back_cleanly(self):
        with patch.object(groq_quiz_service, "_get_groq_config", return_value=("fake-key", "openai/gpt-oss-20b")), \
             patch.object(groq_quiz_service, "_call_groq_api", side_effect=RuntimeError("429 Rate limit exceeded")):
            result = groq_quiz_service.generate_waste_segregation_quiz(rng=random.Random(3))
            self.assertEqual(result["source"], "fallback")
            self.assertEqual(len(result["questions"]), 5)
            self.assertIn("Rate limit", result["fallback_reason"])

    def test_missing_api_key_falls_back_cleanly(self):
        with patch.object(groq_quiz_service, "_get_groq_config", return_value=(None, "openai/gpt-oss-20b")):
            result = groq_quiz_service.generate_waste_segregation_quiz(rng=random.Random(4))
            self.assertEqual(result["source"], "fallback")
            self.assertEqual(len(result["questions"]), 5)

    def test_randomization_of_questions_and_options_preserves_answer_key(self):
        parsed = json.loads(_sample_valid_groq_json())["questions"]
        orig_correct_map = {q["question"]: q["options"][q["correct_index"]] for q in parsed}

        r1 = groq_quiz_service.randomize_quiz_questions(parsed, rng=random.Random(101))
        r2 = groq_quiz_service.randomize_quiz_questions(parsed, rng=random.Random(202))

        self.assertNotEqual([q["question"] for q in r1], [q["question"] for q in r2])
        for run in (r1, r2):
            for q in run:
                self.assertEqual(q["options"][q["correct_index"]], orig_correct_map[q["question"]])


class TestQuizServiceAndMongoFlow(unittest.TestCase):
    def setUp(self):
        self.fake_db = _FakeDB()
        self.db_patch = patch.object(db, "get_db", return_value=self.fake_db)
        self.db_patch.start()

        # Seed legacy demo customer & collector
        self.rahul_id = db.create_user("Rahul Sharma", "rahul@wastedash.in", "wastedash123", role="customer", worker_enabled=0)
        db.record_quiz_result(self.rahul_id, score=3, total=3, quiz_type="customer")
        self.priya_id = db.create_user("Priya Patel", "priya@wastedash.in", "wastedash123", role="collector", worker_enabled=1)
        db.record_quiz_result(self.priya_id, score=3, total=3, quiz_type="collector")

    def tearDown(self):
        self.db_patch.stop()

    def _register_customer(self, name="Ananya Rao", contact="ananya@example.com"):
        return db.create_user(name, contact, "password123", role="customer", worker_enabled=0)

    def test_registration_generates_quiz_and_hides_answer_keys(self):
        uid = self._register_customer()
        with patch.object(groq_quiz_service, "_get_groq_config", return_value=("fake-key", "openai/gpt-oss-20b")), \
             patch.object(groq_quiz_service, "_call_groq_api", return_value=_sample_valid_groq_json()):
            quiz = quiz_service.generate_quiz_for_customer(uid)

        self.assertEqual(quiz["status"], "in_progress")
        self.assertEqual(quiz["total"], 5)
        self.assertEqual(len(quiz["questions"]), 5)
        for q in quiz["questions"]:
            self.assertNotIn("correct_index", q)
            self.assertNotIn("explanation", q)
            self.assertEqual(len(q["options"]), 4)

    def test_refresh_reuses_unfinished_quiz_without_regenerating_and_persists_drafts(self):
        uid = self._register_customer()
        with patch.object(groq_quiz_service, "generate_waste_segregation_quiz", wraps=groq_quiz_service.generate_waste_segregation_quiz) as gen_spy, \
             patch.object(groq_quiz_service, "_get_groq_config", return_value=(None, "openai/gpt-oss-20b")):
            first = quiz_service.generate_quiz_for_customer(uid)
            quiz_service.save_draft_answer(uid, first["quiz_id"], {"q1": 2, "q2": 0})
            second = quiz_service.get_customer_quiz_state(uid)
            third = quiz_service.generate_quiz_for_customer(uid)

            self.assertEqual(gen_spy.call_count, 1)
            self.assertEqual(first["quiz_id"], second["quiz_id"])
            self.assertEqual(first["quiz_id"], third["quiz_id"])
            self.assertEqual(second["draft_answers"], {"q1": 2, "q2": 0})

    def test_scoring_boundary_3_of_5_fails_and_returns_all_5_explanations(self):
        uid = self._register_customer(contact="score3@example.com")
        with patch.object(groq_quiz_service, "_get_groq_config", return_value=(None, "openai/gpt-oss-20b")):
            public_quiz = quiz_service.generate_quiz_for_customer(uid)

        stored = db.get_customer_quiz_by_id(public_quiz["quiz_id"], uid)
        answers = {}
        for idx, q in enumerate(stored["questions"]):
            if idx < 3:
                answers[q["id"]] = q["correct_index"]
            else:
                answers[q["id"]] = (q["correct_index"] + 1) % 4

        result = quiz_service.submit_customer_quiz(uid, public_quiz["quiz_id"], answers)
        self.assertEqual(result["score"], 3)
        self.assertEqual(result["total"], 5)
        self.assertFalse(result["passed"])
        self.assertFalse(db.has_completed_quiz(uid, quiz_type="customer"))

        # Must return explanations, user selections, and correct answers for ALL 5 questions
        self.assertEqual(len(result["review"]), 5)
        self.assertEqual(sum(1 for r in result["review"] if r["is_correct"]), 3)
        self.assertEqual(sum(1 for r in result["review"] if not r["is_correct"]), 2)
        for item in result["review"]:
            self.assertTrue(item["explanation"])
            self.assertIsNotNone(item["selected_option"])
            self.assertIsNotNone(item["correct_option"])

    def test_scoring_boundary_4_of_5_passes_and_unlocks_dashboard(self):
        uid = self._register_customer(contact="score4@example.com")
        with patch.object(groq_quiz_service, "_get_groq_config", return_value=(None, "openai/gpt-oss-20b")):
            public_quiz = quiz_service.generate_quiz_for_customer(uid)

        stored = db.get_customer_quiz_by_id(public_quiz["quiz_id"], uid)
        answers = {}
        for idx, q in enumerate(stored["questions"]):
            answers[q["id"]] = q["correct_index"] if idx < 4 else (q["correct_index"] + 1) % 4

        result = quiz_service.submit_customer_quiz(uid, public_quiz["quiz_id"], answers)
        self.assertEqual(result["score"], 4)
        self.assertTrue(result["passed"])
        self.assertTrue(db.has_completed_quiz(uid, quiz_type="customer"))

    def test_duplicate_submission_is_rejected(self):
        uid = self._register_customer(contact="dup@example.com")
        with patch.object(groq_quiz_service, "_get_groq_config", return_value=(None, "openai/gpt-oss-20b")):
            public_quiz = quiz_service.generate_quiz_for_customer(uid)

        stored = db.get_customer_quiz_by_id(public_quiz["quiz_id"], uid)
        answers = {q["id"]: q["correct_index"] for q in stored["questions"]}

        first_res = quiz_service.submit_customer_quiz(uid, public_quiz["quiz_id"], answers)
        self.assertEqual(first_res["score"], 5)
        self.assertTrue(first_res["passed"])

        with self.assertRaises(quiz_service.QuizSubmissionError):
            quiz_service.submit_customer_quiz(uid, public_quiz["quiz_id"], answers)

    def test_ownership_and_role_authorization_enforced(self):
        uid_a = self._register_customer("User A", "a@example.com")
        uid_b = self._register_customer("User B", "b@example.com")

        with patch.object(groq_quiz_service, "_get_groq_config", return_value=(None, "openai/gpt-oss-20b")):
            quiz_a = quiz_service.generate_quiz_for_customer(uid_a)

        stored_a = db.get_customer_quiz_by_id(quiz_a["quiz_id"], uid_a)
        answers = {q["id"]: q["correct_index"] for q in stored_a["questions"]}

        # Another customer cannot submit User A's quiz
        with self.assertRaises(quiz_service.QuizAuthorizationError):
            quiz_service.submit_customer_quiz(uid_b, quiz_a["quiz_id"], answers)

        # Collector cannot generate or submit customer quiz
        with self.assertRaises(quiz_service.QuizAuthorizationError):
            quiz_service.generate_quiz_for_customer(self.priya_id)
        with self.assertRaises(quiz_service.QuizAuthorizationError):
            quiz_service.submit_customer_quiz(self.priya_id, quiz_a["quiz_id"], answers)

        # Unauthenticated cannot access
        with self.assertRaises(quiz_service.QuizAuthorizationError):
            quiz_service.get_customer_quiz_state(None)

    def test_retake_after_fail_generates_new_quiz(self):
        uid = self._register_customer(contact="retake@example.com")
        with patch.object(groq_quiz_service, "_get_groq_config", return_value=(None, "openai/gpt-oss-20b")):
            q1 = quiz_service.generate_quiz_for_customer(uid)
            stored = db.get_customer_quiz_by_id(q1["quiz_id"], uid)
            wrong_answers = {q["id"]: (q["correct_index"] + 1) % 4 for q in stored["questions"]}
            res1 = quiz_service.submit_customer_quiz(uid, q1["quiz_id"], wrong_answers)
            self.assertFalse(res1["passed"])
            self.assertEqual(res1["score"], 0)

            q2 = quiz_service.start_retake_quiz(uid)
            self.assertNotEqual(q1["quiz_id"], q2["quiz_id"])
            self.assertEqual(q2["status"], "in_progress")

    def test_existing_login_and_legacy_quiz_compatibility(self):
        rahul = db.get_user_by_contact("rahul@wastedash.in")
        priya = db.get_user_by_contact("priya@wastedash.in")
        self.assertIsNotNone(rahul)
        self.assertIsNotNone(priya)
        self.assertTrue(db.verify_password("wastedash123", rahul["password_hash"]))
        self.assertTrue(db.verify_password("wastedash123", priya["password_hash"]))
        self.assertTrue(db.has_completed_quiz(rahul["id"], quiz_type="customer"))
        self.assertTrue(db.has_completed_quiz(priya["id"], quiz_type="collector"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
