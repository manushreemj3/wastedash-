"""
Backend Waste Inspection Service & HTTP API Endpoint (Starlette/ASGI).

Responsibilities:
- Enforce collector authentication and pickup/booking ownership
- Prevent duplicate photograph submissions (SHA-256 hash check per pickup & collector)
- Call `gemini_vision_service.inspect_waste_image`
- Persist full inspection history in MongoDB (`waste_inspections`)
- Track customer confirmed violations strictly by distinct `pickup_id` in
  `customer_violations` (and sync summary onto `users`) — never double-counting
  multiple photographs from the same pickup, and never counting `not_detected`
  or `uncertain` results.
- Expose HTTP multipart endpoint (`POST /api/waste-inspection`).

Note: Does NOT implement customer suspension.
"""

from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from backend import db
from backend.api import auth as api_auth
from backend import gemini_vision_service


class InspectionError(Exception):
    """Base error for waste inspection operations."""


class InspectionAuthorizationError(InspectionError):
    """Raised when caller is not an authenticated collector or not assigned to the pickup."""


class InspectionValidationError(InspectionError):
    """Raised when pickup or image input is invalid."""


class InspectionDuplicateError(InspectionError):
    """Raised when the exact same photograph is submitted more than once for a pickup."""


def _require_collector(collector_id: Any) -> Dict[str, Any]:
    if collector_id is None:
        raise InspectionAuthorizationError("Authentication required for waste inspection.")
    user = db.get_user_by_id(collector_id)
    if not user:
        raise InspectionAuthorizationError("Authenticated user not found.")
    if user.get("role") != "collector":
        raise InspectionAuthorizationError("Only collector accounts can perform doorstep waste inspection.")
    return user


def _serialize_inspection(
    doc: Dict[str, Any],
    counted_as_new_violation: Optional[bool] = None,
    customer_violation_count: Optional[int] = None,
    suspension: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ai_result = doc.get("ai_result") or doc.get("status", "uncertain")
    category = doc.get("category") or doc.get("violation_category", "uncertain")
    confidence = float(doc.get("confidence") if doc.get("confidence") is not None else doc.get("confidence_score", 0.0))
    pickup_id = doc.get("pickup_id") if doc.get("pickup_id") is not None else doc.get("booking_id")
    ts = doc.get("timestamp") or doc.get("created_at")

    out = {
        "inspection_id": doc.get("inspection_id"),
        "customer_id": doc.get("customer_id"),
        "collector_id": doc.get("collector_id"),
        "pickup_id": pickup_id,
        "booking_id": pickup_id,
        "waste_type": doc.get("waste_type"),
        "expected_waste_type": doc.get("expected_waste_type"),
        "submission_id": doc.get("submission_id"),
        "submission_status": doc.get("submission_status"),
        "image_reference": doc.get("image_reference", ""),
        "ai_result": ai_result,
        "status": ai_result,
        "visible_items": list(doc.get("visible_items") or []),
        "anomaly_description": doc.get("anomaly_description", ""),
        "category": category,
        "violation_category": category,
        "confidence": confidence,
        "confidence_score": confidence,
        "explanation": doc.get("explanation", ""),
        "model": doc.get("model"),
        "source": doc.get("source", "gemini"),
        "manual_check": bool(doc.get("manual_check", False)),
        "error_code": doc.get("error_code"),
        "image_source": doc.get("image_source", "upload"),
        "image_meta": dict(doc.get("image_meta") or {}),
        "timestamp": ts,
        "created_at": ts,
    }
    if counted_as_new_violation is not None:
        out["counted_as_new_violation"] = bool(counted_as_new_violation)
    if customer_violation_count is not None:
        out["customer_violation_count"] = int(customer_violation_count)
    if suspension is not None:
        out["customer_suspended"] = bool(suspension.get("is_suspended", False))
        out["suspension_expires_at"] = suspension.get("expires_at")
    return out


def inspect_booking_waste_image(
    collector_id: Any,
    booking_id: Any,
    image_bytes: bytes,
    filename: str = "waste_photo.jpg",
    image_source: str = "upload",
    waste_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Inspect one photo as a one-photo submission (legacy API compatibility)."""
    submission = inspect_booking_waste_submission(
        collector_id=collector_id,
        booking_id=booking_id,
        waste_type=waste_type,
        photos=[
            {
                "bytes": image_bytes,
                "filename": filename,
                "image_source": image_source,
            }
        ],
    )
    result = dict(submission["photo_results"][0])
    result.update(
        {
            "status": submission["status"],
            "ai_result": submission["status"],
            "counted_as_new_violation": submission["counted_as_new_violation"],
            "customer_violation_count": submission["customer_violation_count"],
            "customer_suspended": submission["customer_suspended"],
            "suspension_expires_at": submission["suspension_expires_at"],
        }
    )
    return result


def inspect_booking_waste_submission(
    collector_id: Any,
    booking_id: Any,
    photos: List[Dict[str, Any]],
    waste_type: Optional[str] = None,
    progress_callback: Optional[Callable[[int, int], None]] = None,
) -> Dict[str, Any]:
    """Inspect and persist one complete set of photos for a booked type."""
    _require_collector(collector_id)

    booking = db.get_booking_by_id(booking_id)
    if not booking:
        raise InspectionValidationError("Pickup booking not found.")

    if str(booking.get("collector_id")) != str(collector_id):
        raise InspectionAuthorizationError("You are not the assigned collector for this pickup.")

    if booking.get("status") not in db.ACTIVE_BOOKING_STATUSES:
        raise InspectionValidationError("Waste inspection is only allowed on active (in_progress) pickups.")

    if not isinstance(photos, list) or not photos:
        raise InspectionValidationError("A submission must contain at least one photo.")

    pickup_id = booking["id"]
    customer_id = booking.get("customer_id")
    booked_items = booking.get("waste_items")
    if isinstance(booked_items, list) and booked_items:
        booked_types = [
            str(item.get("waste_type") or "").strip()
            for item in booked_items
            if isinstance(item, dict) and str(item.get("waste_type") or "").strip()
        ]
    else:
        booked_types = [
            item.strip()
            for item in str(booking.get("waste_type") or "").split("+")
            if item.strip()
        ]

    requested_type = str(waste_type or "").strip()
    if not requested_type:
        if len(booked_types) != 1:
            raise InspectionValidationError("Specify the waste type for this photo.")
        expected_waste_type = booked_types[0]
    else:
        expected_waste_type = next(
            (item for item in booked_types if item.casefold() == requested_type.casefold()),
            None,
        )
        if expected_waste_type is None:
            raise InspectionValidationError("The selected waste type is not part of this pickup.")

    prepared_photos = []
    seen_hashes = set()
    transient_failure_ids = []
    for photo in photos:
        image_bytes = photo.get("bytes")
        if not image_bytes or not isinstance(image_bytes, (bytes, bytearray)):
            raise InspectionValidationError("Every photo in the submission must contain image data.")
        safe_filename = str(photo.get("filename") or "waste_photo.jpg").strip()
        image_source = str(photo.get("image_source") or "upload")
        image_hash = hashlib.sha256(bytes(image_bytes)).hexdigest()
        if image_hash in seen_hashes:
            raise InspectionDuplicateError("The same photograph cannot be added twice to one submission.")
        seen_hashes.add(image_hash)

        duplicate = db.find_duplicate_waste_inspection(pickup_id, collector_id, image_hash)
        if duplicate is not None:
            duplicate_type = str(
                duplicate.get("waste_type") or duplicate.get("expected_waste_type") or ""
            ).strip()
            if duplicate_type.casefold() != expected_waste_type.casefold():
                raise InspectionDuplicateError(
                    "This photograph was already used for a different waste type in this pickup."
                )
            is_transient_failure = (
                duplicate.get("source") == "fallback"
                and duplicate.get("error_code") in db.MANUAL_CHECK_ERROR_CODES
            )
            if is_transient_failure:
                transient_failure_ids.append(duplicate.get("inspection_id"))
            else:
                raise InspectionDuplicateError(
                    "This exact photograph has already been submitted for this pickup. "
                    "Upload or capture a different angle if another inspection is needed."
                )

        prepared_photos.append(
            {
                "bytes": bytes(image_bytes),
                "filename": safe_filename,
                "image_source": image_source,
                "image_hash": image_hash,
            }
        )

    for inspection_id in transient_failure_ids:
        db.delete_waste_inspection_by_id(inspection_id)

    ai_results = [None] * len(prepared_photos)

    def _inspect_photo(index):
        try:
            return gemini_vision_service.inspect_waste_image(
                image_bytes=prepared_photos[index]["bytes"],
                expected_waste_type=expected_waste_type,
            )
        except TimeoutError:
            return gemini_vision_service._make_uncertain_fallback(
                "Inspection timed out. Please retry or verify manually.", error_code="api_error"
            )

    # Keep results in submission order. Only count a photo once its last attempt finishes.
    pending = range(len(prepared_photos))
    completed_count = 0
    with ThreadPoolExecutor(max_workers=3) as executor:
        for attempt in range(2):
            if attempt:
                time.sleep(1)
            futures = {executor.submit(_inspect_photo, index): index for index in pending}
            pending = []
            for future in as_completed(futures):
                index = futures[future]
                result = future.result()
                if attempt == 0 and result.get("error_code") in ("rate_limited", "api_error", "timeout"):
                    pending.append(index)
                    continue
                ai_results[index] = result
                completed_count += 1
                if progress_callback is not None:
                    progress_callback(completed_count, len(prepared_photos))
            if not pending:
                break

    submission_id = str(uuid.uuid4())
    confirmed_indexes = [
        index
        for index, result in enumerate(ai_results)
        if result["status"] == "confirmed" and db._inspection_resolves_waste_type(result)
    ]
    all_clean = all(
        result["status"] == "not_detected" and db._inspection_resolves_waste_type(result)
        for result in ai_results
    )
    submission_status = "confirmed" if confirmed_indexes else "not_detected" if all_clean else "uncertain"
    records = []
    for photo, ai_result in zip(prepared_photos, ai_results):
        now_str = datetime.now().isoformat(timespec="microseconds")
        status_val = ai_result["status"]
        category_val = ai_result["violation_category"]
        confidence_val = float(ai_result["confidence_score"])
        records.append(
            {
                "inspection_id": str(uuid.uuid4()),
                "submission_id": submission_id,
                "submission_photo_count": len(prepared_photos),
                "submission_status": submission_status,
                "customer_id": customer_id,
                "collector_id": collector_id,
                "pickup_id": pickup_id,
                "booking_id": pickup_id,
                "waste_type": expected_waste_type,
                "expected_waste_type": expected_waste_type,
                "image_reference": (
                    f"{photo['image_source']}:{photo['filename']}#sha256:{photo['image_hash'][:16]}"
                ),
                "image_hash": photo["image_hash"],
                "ai_result": status_val,
                "status": status_val,
                "visible_items": ai_result.get("visible_items", []),
                "anomaly_description": ai_result["anomaly_description"],
                "category": category_val,
                "violation_category": category_val,
                "confidence": confidence_val,
                "confidence_score": confidence_val,
                "explanation": ai_result["explanation"],
                "model": ai_result.get("model"),
                "source": ai_result.get("source", "gemini"),
                "error_code": ai_result.get("error_code"),
                "image_source": photo["image_source"],
                "image_meta": {
                    **dict(ai_result.get("image_meta") or {}),
                    "filename": photo["filename"],
                },
                "timestamp": now_str,
                "created_at": now_str,
            }
        )

    saved_records = []
    for record in records:
        try:
            saved_records.append(db.create_waste_inspection(record))
        except Exception as exc:
            if "duplicate key" in str(exc).lower() or "e11000" in str(exc).lower():
                raise InspectionDuplicateError(
                    "This exact photograph has already been submitted for this pickup."
                ) from exc
            raise InspectionError("The photo submission could not be saved completely.") from exc

    counted_as_new_violation = False
    customer_violation_count = 0
    suspension_info: Optional[Dict[str, Any]] = None
    if submission_status == "confirmed" and customer_id is not None:
        confirmed_record = records[confirmed_indexes[0]]
        v_res = db.record_confirmed_pickup_violation(
            customer_id=customer_id,
            pickup_id=pickup_id,
            inspection_id=confirmed_record["inspection_id"],
            category=confirmed_record["category"],
            anomaly_description=confirmed_record["anomaly_description"],
            confidence=confirmed_record["confidence"],
            timestamp=confirmed_record["timestamp"],
            confirmed_photo_count=len(confirmed_indexes),
        )
        counted_as_new_violation = bool(v_res["is_new_pickup_violation"])
        customer_violation_count = int(v_res["violation_count"])
        suspension_info = v_res.get("suspension")
    else:
        if submission_status == "not_detected" and customer_id is not None:
            db.reconcile_pickup_confirmed_violation(customer_id, pickup_id)
        if customer_id is not None:
            summary = db.get_customer_violation_summary(customer_id)
            customer_violation_count = int(summary["violation_count"])
            suspension_info = db.get_customer_suspension_status(customer_id)

    serialized = [
        _serialize_inspection(record)
        for record in saved_records
    ]
    unresolved_photos = [
        photo["filename"]
        for photo, ai_result in zip(prepared_photos, ai_results)
        if not db._inspection_resolves_waste_type(ai_result)
    ]
    return {
        "submission_id": submission_id,
        "status": submission_status,
        "submission_status": submission_status,
        "resolved": submission_status in ("confirmed", "not_detected"),
        "unclear_photos": unresolved_photos,
        "photo_results": serialized,
        "counted_as_new_violation": counted_as_new_violation,
        "customer_violation_count": customer_violation_count,
        "customer_suspended": bool((suspension_info or {}).get("is_suspended", False)),
        "suspension_expires_at": (suspension_info or {}).get("expires_at"),
    }


def resolve_inspection_manual_check(
    collector_id: Any,
    booking_id: Any,
    inspection_id: str,
    status: str,
    violation_category: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve a Gemini API-failure fallback using an explicit collector manual check."""
    _require_collector(collector_id)
    if status not in ("confirmed", "not_detected"):
        raise InspectionValidationError("Manual check must be confirmed or not_detected.")
    if status == "not_detected":
        violation_category = "none"
        anomaly_description = "None"
        explanation = "Collector manually verified this waste type and found no visible segregation violation."
    else:
        if violation_category not in gemini_vision_service.VALID_VIOLATION_CATEGORIES - {"none", "uncertain"}:
            raise InspectionValidationError("Choose a valid violation category for the manual check.")
        anomaly_description = "Collector manually confirmed a segregation violation."
        explanation = "Collector manually verified this waste type and confirmed the selected violation."

    booking = db.get_booking_by_id(booking_id)
    if not booking:
        raise InspectionValidationError("Pickup booking not found.")
    if str(booking.get("collector_id")) != str(collector_id):
        raise InspectionAuthorizationError("You are not the assigned collector for this pickup.")
    if booking.get("status") not in db.ACTIVE_BOOKING_STATUSES:
        raise InspectionValidationError("Manual checks are only allowed on active pickups.")

    target_record = next(
        (
            record
            for record in db.get_waste_inspections_for_pickup(booking_id)
            if record.get("inspection_id") == str(inspection_id)
        ),
        None,
    )
    if (
        target_record is None
        or str(target_record.get("collector_id")) != str(collector_id)
        or target_record.get("source") != "fallback"
        or target_record.get("ai_result") != "uncertain"
        or target_record.get("error_code") not in db.MANUAL_CHECK_ERROR_CODES
        or not target_record.get("waste_type")
    ):
        raise InspectionValidationError("This inspection is not an eligible AI-failure fallback.")

    now_str = datetime.now().isoformat(timespec="microseconds")
    updated = db.resolve_waste_inspection_manual_check(
        inspection_id=inspection_id,
        status=status,
        violation_category=violation_category,
        anomaly_description=anomaly_description,
        explanation=explanation,
        timestamp=now_str,
    )
    if updated is None:
        raise InspectionValidationError("This inspection has already been resolved or is no longer eligible.")

    counted_as_new_violation = False
    if status == "confirmed" and booking.get("customer_id") is not None:
        violation = db.record_confirmed_pickup_violation(
            customer_id=booking["customer_id"],
            pickup_id=booking["id"],
            inspection_id=inspection_id,
            category=violation_category,
            anomaly_description=anomaly_description,
            confidence=float(updated.get("confidence") or 0.0),
            timestamp=now_str,
        )
        counted_as_new_violation = bool(violation["is_new_pickup_violation"])
        violation_count = int(violation["violation_count"])
        suspension = violation.get("suspension")
    else:
        if status == "not_detected" and booking.get("customer_id") is not None:
            db.reconcile_pickup_confirmed_violation(booking["customer_id"], booking["id"])
        summary = db.get_customer_violation_summary(booking.get("customer_id"))
        violation_count = int(summary["violation_count"])
        suspension = db.get_customer_suspension_status(booking.get("customer_id"))

    return _serialize_inspection(
        updated,
        counted_as_new_violation=counted_as_new_violation,
        customer_violation_count=violation_count,
        suspension=suspension,
    )


def get_latest_booking_inspection(booking_id: Any, user_id: Any) -> Optional[Dict[str, Any]]:
    """Return latest inspection for a pickup if caller is its collector or customer."""
    if user_id is None or booking_id is None:
        return None
    booking = db.get_booking_by_id(booking_id)
    if not booking:
        return None
    if str(booking.get("collector_id")) != str(user_id) and str(booking.get("customer_id")) != str(user_id):
        return None
    doc = db.get_latest_waste_inspection(booking_id)
    return _serialize_inspection(doc) if doc else None


def get_pickup_inspection_history(pickup_id: Any, user_id: Any) -> List[Dict[str, Any]]:
    """Return full inspection history for a pickup if caller is its collector or customer."""
    if user_id is None or pickup_id is None:
        return []
    booking = db.get_booking_by_id(pickup_id)
    if not booking:
        return []
    if str(booking.get("collector_id")) != str(user_id) and str(booking.get("customer_id")) != str(user_id):
        return []
    docs = db.get_waste_inspections_for_pickup(pickup_id)
    return [_serialize_inspection(d) for d in docs]


def get_customer_violation_summary(customer_id: Any) -> Dict[str, Any]:
    """Return distinct-pickup confirmed violation count and records for a customer."""
    return db.get_customer_violation_summary(customer_id)


def get_collector_inspection_history(collector_id: Any) -> List[Dict[str, Any]]:
    """Return all AI waste inspections performed by an authenticated collector."""
    _require_collector(collector_id)
    docs = db.get_waste_inspections_for_collector(collector_id)
    return [_serialize_inspection(d) for d in docs]


def get_customer_compliance_overview(customer_id: Any) -> Dict[str, Any]:
    """
    Return a customer's complete segregation compliance overview:
    distinct-pickup confirmed violations, dates, descriptions, and live suspension status.
    """
    if customer_id is None:
        raise InspectionAuthorizationError("Authentication required.")
    user = db.get_user_by_id(customer_id)
    if not user or user.get("role") != "customer":
        raise InspectionAuthorizationError("Customer account required.")

    summary = db.get_customer_violation_summary(customer_id)
    suspension = db.get_customer_suspension_status(customer_id)
    return {
        "customer_id": customer_id,
        "violation_count": summary["violation_count"],
        "violation_threshold": db.SUSPENSION_VIOLATION_THRESHOLD,
        "violated_pickup_ids": summary["violated_pickup_ids"],
        "violations": summary["violations"],
        "suspension": suspension,
    }


# -----------------------------------------------------------------------------
# HTTP API Endpoint: POST /api/waste-inspection (multipart/form-data)
# -----------------------------------------------------------------------------
async def waste_inspection_endpoint(request: Request) -> JSONResponse:
    """
    Accepts multipart/form-data with:
      - image: uploaded file (required)
      - Authorization: Bearer token for an authenticated collector (required)
      - booking_id / pickup_id: optional pickup ID (when provided, enforces assignment ownership & persists to MongoDB)
      - waste_type: required for multi-type bookings; selects the single booked category for this photo
      - expected_waste_type: optional category for standalone inspections
      - image_source: optional ('upload' | 'camera')
    """
    authorization = request.headers.get("authorization", "")
    scheme, separator, credentials = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not credentials.strip():
        return JSONResponse(
            {"error": "A valid Bearer token is required."},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user = api_auth.get_current_user(
            HTTPAuthorizationCredentials(scheme="Bearer", credentials=credentials.strip())
        )
    except HTTPException as exc:
        return JSONResponse(
            {"error": str(exc.detail)},
            status_code=exc.status_code,
            headers=exc.headers,
        )

    if user.get("role") != "collector":
        return JSONResponse({"error": "Collector role required for waste inspection."}, status_code=403)
    collector_id = user.get("id")
    if collector_id is None:
        return JSONResponse({"error": "Authenticated collector account not found."}, status_code=401)

    try:
        form = await request.form()
    except Exception:
        return JSONResponse({"error": "Invalid multipart form data."}, status_code=400)

    uploaded = form.get("image")
    if uploaded is None or not hasattr(uploaded, "read"):
        return JSONResponse({"error": "Missing required 'image' file upload."}, status_code=400)

    image_bytes = await uploaded.read()
    filename = getattr(uploaded, "filename", "waste_photo.jpg") or "waste_photo.jpg"
    pickup_id = form.get("pickup_id") or form.get("booking_id")
    expected_waste_type = form.get("expected_waste_type")
    image_source = str(form.get("image_source") or "upload")

    if pickup_id is not None:
        try:
            result = inspect_booking_waste_image(
                collector_id=collector_id,
                booking_id=pickup_id,
                image_bytes=image_bytes,
                filename=filename,
                image_source=image_source,
                waste_type=str(form.get("waste_type") or "").strip() or None,
            )
            return JSONResponse(result, status_code=200)
        except InspectionAuthorizationError as exc:
            return JSONResponse({"error": str(exc)}, status_code=403)
        except InspectionDuplicateError as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)
        except InspectionValidationError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    # Standalone collector inspection mode (validates image & runs Gemini Vision)
    result = gemini_vision_service.inspect_waste_image(
        image_bytes=image_bytes,
        expected_waste_type=str(expected_waste_type) if expected_waste_type else None,
    )
    return JSONResponse(result, status_code=200)


async def health_endpoint(request: Request) -> JSONResponse:
    del request
    return JSONResponse({"status": "ok", "service": "wastedash-waste-inspection"}, status_code=200)


api_app = Starlette(
    routes=[
        Route("/api/health", health_endpoint, methods=["GET"]),
        Route("/api/waste-inspection", waste_inspection_endpoint, methods=["POST"]),
    ]
)
