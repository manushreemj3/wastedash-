"""
Backend Quiz Service / Controller for WasteDash AI-powered customer quizzes.

Enforces:
- Authentication & customer role / ownership validation
- Answer-key redaction prior to submission (never exposed to frontend)
- Backend-only scoring (4-5/5 = Pass, 0-3/5 = Fail)
- Unfinished quiz reuse on refresh (no unnecessary Groq regeneration)
- Atomic duplicate-submission prevention
- Full per-question explanations (including user selection, correct answer, and status) after submission
"""

from datetime import datetime
import uuid
from typing import Any, Dict, List

from backend import db
from backend import groq_quiz_service

PASS_THRESHOLD = 4
TOTAL_QUESTIONS = groq_quiz_service.QUIZ_QUESTION_COUNT


class QuizServiceError(Exception):
    """Base error for quiz service operations."""


class QuizAuthorizationError(QuizServiceError):
    """Raised when a user is unauthenticated, not a customer, or does not own the quiz."""


class QuizSubmissionError(QuizServiceError):
    """Raised on invalid answers or duplicate submission attempts."""


def _require_customer(customer_id: Any) -> Dict[str, Any]:
    if customer_id is None:
        raise QuizAuthorizationError("Authentication required to access the customer quiz.")
    user = db.get_user_by_id(customer_id)
    if not user:
        raise QuizAuthorizationError("Authenticated user not found.")
    if user.get("role") != "customer":
        raise QuizAuthorizationError("Only customer accounts can access the waste segregation quiz.")
    return user


def serialize_quiz_for_frontend(quiz_doc: Dict[str, Any]) -> Dict[str, Any]:
    """
    Build a frontend-safe view of a quiz document.
    - While status == 'in_progress': strictly strips `correct_index` and `explanation`.
    - Once status == 'completed': includes score, pass/fail status, user selections,
      correct answers, and explanations for ALL questions.
    """
    status = quiz_doc.get("status", "in_progress")
    raw_questions = quiz_doc.get("questions", [])

    if status != "completed":
        public_questions = [
            {
                "id": q["id"],
                "question": q["question"],
                "options": list(q["options"]),
                "category": q.get("category", "Waste Segregation"),
            }
            for q in raw_questions
        ]
        return {
            "quiz_id": quiz_doc["quiz_id"],
            "customer_id": quiz_doc["customer_id"],
            "status": "in_progress",
            "source": quiz_doc.get("source", "groq"),
            "total": int(quiz_doc.get("total", len(public_questions))),
            "questions": public_questions,
            "draft_answers": dict(quiz_doc.get("draft_answers") or {}),
            "created_at": quiz_doc.get("created_at"),
        }

    submitted = quiz_doc.get("submitted_answers") or {}
    review: List[Dict[str, Any]] = []
    for q in raw_questions:
        qid = q["id"]
        options = list(q["options"])
        correct_idx = int(q["correct_index"])
        selected_idx = submitted.get(qid)
        if selected_idx is not None:
            selected_idx = int(selected_idx)
        is_correct = selected_idx == correct_idx

        review.append(
            {
                "id": qid,
                "question": q["question"],
                "category": q.get("category", "Waste Segregation"),
                "options": options,
                "selected_index": selected_idx,
                "selected_option": options[selected_idx] if (selected_idx is not None and 0 <= selected_idx < len(options)) else None,
                "correct_index": correct_idx,
                "correct_option": options[correct_idx],
                "is_correct": is_correct,
                "explanation": q["explanation"],
            }
        )

    return {
        "quiz_id": quiz_doc["quiz_id"],
        "customer_id": quiz_doc["customer_id"],
        "status": "completed",
        "source": quiz_doc.get("source", "groq"),
        "score": int(quiz_doc.get("score", 0)),
        "total": int(quiz_doc.get("total", len(raw_questions))),
        "passed": bool(quiz_doc.get("passed", False)),
        "pass_threshold": PASS_THRESHOLD,
        "submitted_answers": dict(submitted),
        "review": review,
        "created_at": quiz_doc.get("created_at"),
        "submitted_at": quiz_doc.get("submitted_at"),
        "completed_at": quiz_doc.get("completed_at"),
    }


def generate_quiz_for_customer(customer_id: Any, force_new: bool = False) -> Dict[str, Any]:
    """
    Generate and persist a 5-question AI quiz for a customer.
    If an unfinished ('in_progress') quiz already exists and `force_new` is False,
    reuses it without calling Groq again.
    Returns the sanitized frontend payload (no answer keys).
    """
    _require_customer(customer_id)

    if not force_new:
        existing_active = db.get_active_customer_quiz(customer_id)
        if existing_active is not None:
            return serialize_quiz_for_frontend(existing_active)

    generated = groq_quiz_service.generate_waste_segregation_quiz(num_questions=TOTAL_QUESTIONS)
    now_str = datetime.now().isoformat(timespec="seconds")
    quiz_doc = {
        "quiz_id": str(uuid.uuid4()),
        "customer_id": customer_id,
        "source": generated["source"],
        "model": generated["model"],
        "questions": generated["questions"],
        "draft_answers": {},
        "submitted_answers": None,
        "score": None,
        "total": len(generated["questions"]),
        "passed": None,
        "status": "in_progress",
        "created_at": now_str,
        "submitted_at": None,
        "completed_at": None,
    }
    saved = db.create_customer_quiz(quiz_doc)
    return serialize_quiz_for_frontend(saved)


def get_customer_quiz_state(customer_id: Any) -> Dict[str, Any]:
    """
    Retrieve the customer's current quiz state:
    1. If an unfinished ('in_progress') quiz exists, reuse and return it (sanitized).
    2. Else if a completed quiz exists, return the latest completed graded quiz.
    3. Else generate and persist a fresh quiz (covers customers registered before AI quiz rollout).
    """
    _require_customer(customer_id)

    active = db.get_active_customer_quiz(customer_id)
    if active is not None:
        return serialize_quiz_for_frontend(active)

    latest_completed = db.get_latest_completed_customer_quiz(customer_id)
    if latest_completed is not None:
        return serialize_quiz_for_frontend(latest_completed)

    return generate_quiz_for_customer(customer_id)


def save_draft_answer(customer_id: Any, quiz_id: str, draft_answers: Dict[str, int]) -> bool:
    """Persist in-progress selections for an unfinished quiz owned by `customer_id`."""
    _require_customer(customer_id)
    clean_draft: Dict[str, int] = {}
    for qid, idx in (draft_answers or {}).items():
        if idx is None:
            continue
        if isinstance(idx, int) and 0 <= idx < groq_quiz_service.OPTIONS_PER_QUESTION:
            clean_draft[str(qid)] = idx
    return db.update_customer_quiz_draft_answers(quiz_id, customer_id, clean_draft)


def start_retake_quiz(customer_id: Any) -> Dict[str, Any]:
    """
    Start a new quiz attempt after a failed attempt (0-3/5).
    - Reuses existing in_progress quiz if one already exists.
    - Blocks retake if the customer has already passed.
    """
    _require_customer(customer_id)

    active = db.get_active_customer_quiz(customer_id)
    if active is not None:
        return serialize_quiz_for_frontend(active)

    if db.has_completed_quiz(customer_id, quiz_type="customer"):
        latest = db.get_latest_completed_customer_quiz(customer_id)
        if latest is not None:
            return serialize_quiz_for_frontend(latest)

    return generate_quiz_for_customer(customer_id, force_new=True)


def submit_customer_quiz(
    customer_id: Any, quiz_id: str, answers: Dict[str, int]
) -> Dict[str, Any]:
    """
    Grade and atomically complete a customer's quiz on the backend.

    Rules:
    - Enforces customer role & quiz ownership.
    - Rejects duplicate submissions (status must be 'in_progress').
    - Requires valid option index (0..3) for all 5 questions.
    - Calculates score exclusively from MongoDB-stored answer keys.
    - 4-5/5 => Pass; 0-3/5 => Fail (returns explanations for ALL questions).
    """
    _require_customer(customer_id)

    if not quiz_id:
        raise QuizSubmissionError("Quiz ID is required.")

    quiz = db.get_customer_quiz_by_id(quiz_id)
    if not quiz:
        raise QuizSubmissionError("Quiz not found.")

    if str(quiz.get("customer_id")) != str(customer_id):
        raise QuizAuthorizationError("You are not authorized to submit this quiz.")

    if quiz.get("status") != "in_progress":
        raise QuizSubmissionError("This quiz has already been submitted. Duplicate submissions are not allowed.")

    if not isinstance(answers, dict):
        raise QuizSubmissionError("Answers must be provided as a mapping of question ID to selected option index.")

    questions = quiz.get("questions", [])
    if len(questions) != TOTAL_QUESTIONS:
        raise QuizSubmissionError("Stored quiz is malformed.")

    normalized_answers: Dict[str, int] = {}
    score = 0

    for q in questions:
        qid = q["id"]
        if qid not in answers or answers[qid] is None:
            raise QuizSubmissionError("Please answer all 5 questions before submitting.")
        selected = answers[qid]
        if isinstance(selected, bool) or not isinstance(selected, int) or not (0 <= selected < len(q["options"])):
            raise QuizSubmissionError(f"Invalid option selected for question {qid}.")
        normalized_answers[qid] = selected
        if selected == int(q["correct_index"]):
            score += 1

    passed = score >= PASS_THRESHOLD
    now_str = datetime.now().isoformat(timespec="seconds")

    updated = db.submit_customer_quiz_atomic(
        quiz_id=quiz_id,
        customer_id=customer_id,
        submitted_answers=normalized_answers,
        score=score,
        passed=passed,
        submitted_at=now_str,
    )
    if updated is None:
        raise QuizSubmissionError("This quiz has already been submitted. Duplicate submissions are not allowed.")

    # Also log summary in quiz_results for historical/analytics consistency
    try:
        db.record_quiz_result(
            user_id=customer_id,
            score=score,
            total=len(questions),
            quiz_type="customer",
            passed=passed,
        )
    except Exception:
        pass

    return serialize_quiz_for_frontend(updated)
