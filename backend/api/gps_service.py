"""
Live Collector GPS Tracking Service for the WasteDash FastAPI backend.

Enforces:
- Server-derived identity only (from verified Bearer token, never client-supplied IDs)
- Collector can only update GPS for an active (`in_progress`) pickup assigned to them
- Live location is readable ONLY by the pickup's owning customer or assigned collector
- Completed / Cancelled / Open pickups immediately purge any stored GPS coordinates and return 410 Gone
- Freshness check: coordinates older than 30 seconds return `has_location: False`
- MongoDB TTL `expires_at` auto-purges abandoned records
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import HTTPException, status

from api import database
from api.schemas import CoordinatesPayload, LocationUpdateRequest, LocationUpdateResponse, PickupLocationResponse

GPS_FRESHNESS_SECONDS = 30
GPS_RECORD_TTL_MINUTES = 15


def _utc_now(now: Optional[datetime] = None) -> datetime:
    if isinstance(now, datetime):
        return now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _parse_utc_timestamp(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def cleanup_pickup_location(pickup_id: int) -> int:
    """Immediately delete stored GPS coordinates for a completed/cancelled/inactive pickup."""
    db = database.get_db()
    res = db.collector_locations.delete_one({"pickup_id": int(pickup_id)})
    return int(getattr(res, "deleted_count", 0))


def _get_booking_or_404(pickup_id: int) -> Dict[str, Any]:
    db = database.get_db()
    booking = db.bookings.find_one({"id": int(pickup_id)})
    if not booking:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pickup #{pickup_id} not found.",
        )
    return dict(booking)


def update_collector_location(
    collector_user: Dict[str, Any],
    payload: LocationUpdateRequest,
    now: Optional[datetime] = None,
) -> LocationUpdateResponse:
    """Upsert live GPS coordinates for an active pickup assigned to `collector_user`."""
    if collector_user.get("role") != "collector":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only authenticated collectors can update live pickup GPS.",
        )

    collector_id = int(collector_user["id"])
    pickup_id = int(payload.pickup_id)
    booking = _get_booking_or_404(pickup_id)

    booking_status = str(booking.get("status") or "")
    if booking_status not in database.ACTIVE_BOOKING_STATUSES:
        cleanup_pickup_location(pickup_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot update GPS for pickup #{pickup_id} with status '{booking_status}'. Only active in-progress pickups accept live location updates.",
        )

    assigned_collector_id = booking.get("collector_id")
    if assigned_collector_id is None or int(assigned_collector_id) != collector_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not the assigned collector for this pickup.",
        )

    now_dt = _utc_now(now)
    updated_at_iso = now_dt.isoformat(timespec="seconds")
    expires_at_dt = now_dt + timedelta(minutes=GPS_RECORD_TTL_MINUTES)

    db = database.get_db()
    location_doc = {
        "pickup_id": pickup_id,
        "collector_id": collector_id,
        "customer_id": int(booking["customer_id"]) if booking.get("customer_id") is not None else None,
        "latitude": float(payload.latitude),
        "longitude": float(payload.longitude),
        "accuracy_m": payload.accuracy_m,
        "speed_mps": payload.speed_mps,
        "heading": payload.heading,
        "updated_at": updated_at_iso,
        "expires_at": expires_at_dt,
    }
    db.collector_locations.update_one(
        {"pickup_id": pickup_id},
        {"$set": location_doc},
        upsert=True,
    )

    return LocationUpdateResponse(
        pickup_id=pickup_id,
        collector_id=collector_id,
        status=booking_status,
        updated_at=updated_at_iso,
        latitude=float(payload.latitude),
        longitude=float(payload.longitude),
    )


def get_pickup_live_location(
    pickup_id: int,
    current_user: Dict[str, Any],
    now: Optional[datetime] = None,
) -> PickupLocationResponse:
    """
    Return fresh (<= 30s) live collector GPS coordinates for an active pickup.
    - Only the booking's owning customer or assigned collector may access.
    - Completed/Cancelled/Open pickups purge any stored location and return 410 Gone.
    - Stale coordinates (> 30s old) return `has_location=False, location=None`.
    """
    pid = int(pickup_id)
    booking = _get_booking_or_404(pid)

    uid = int(current_user["id"])
    role = current_user.get("role")
    is_owning_customer = role == "customer" and booking.get("customer_id") is not None and int(booking["customer_id"]) == uid
    is_assigned_collector = role == "collector" and booking.get("collector_id") is not None and int(booking["collector_id"]) == uid

    if not (is_owning_customer or is_assigned_collector):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to view live location for this pickup.",
        )

    booking_status = str(booking.get("status") or "")
    if booking_status not in database.ACTIVE_BOOKING_STATUSES:
        cleanup_pickup_location(pid)
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=f"Live GPS tracking is no longer available because pickup #{pid} has status '{booking_status}'.",
        )

    db = database.get_db()
    loc_doc = db.collector_locations.find_one({"pickup_id": pid})
    if not loc_doc:
        return PickupLocationResponse(
            pickup_id=pid,
            pickup_status=booking_status,
            has_location=False,
            freshness_window_seconds=GPS_FRESHNESS_SECONDS,
            location=None,
        )

    # Extra safety: verify stored record matches current assigned collector
    if booking.get("collector_id") is None or int(loc_doc.get("collector_id", -1)) != int(booking["collector_id"]):
        return PickupLocationResponse(
            pickup_id=pid,
            pickup_status=booking_status,
            has_location=False,
            freshness_window_seconds=GPS_FRESHNESS_SECONDS,
            location=None,
        )

    now_dt = _utc_now(now)
    updated_dt = _parse_utc_timestamp(loc_doc.get("updated_at"))
    if updated_dt is None:
        return PickupLocationResponse(
            pickup_id=pid,
            pickup_status=booking_status,
            has_location=False,
            freshness_window_seconds=GPS_FRESHNESS_SECONDS,
            location=None,
        )

    age_seconds = max(0.0, (now_dt - updated_dt).total_seconds())
    if age_seconds > GPS_FRESHNESS_SECONDS:
        return PickupLocationResponse(
            pickup_id=pid,
            pickup_status=booking_status,
            has_location=False,
            freshness_window_seconds=GPS_FRESHNESS_SECONDS,
            location=None,
        )

    return PickupLocationResponse(
        pickup_id=pid,
        pickup_status=booking_status,
        has_location=True,
        freshness_window_seconds=GPS_FRESHNESS_SECONDS,
        location=CoordinatesPayload(
            latitude=float(loc_doc["latitude"]),
            longitude=float(loc_doc["longitude"]),
            accuracy_m=loc_doc.get("accuracy_m"),
            speed_mps=loc_doc.get("speed_mps"),
            heading=loc_doc.get("heading"),
            updated_at=str(loc_doc["updated_at"]),
            age_seconds=round(age_seconds, 2),
        ),
    )
