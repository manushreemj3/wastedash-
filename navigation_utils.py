"""
Customer-address Google Maps navigation helpers for WasteDash collectors.

- Uses the existing `address` field from MongoDB booking records (no schema changes).
- Builds properly URL-encoded Google Maps Directions URLs with driving directions by default.
- Enforces collector role, active booking status, and exact collector assignment checks
  before exposing navigation links.
"""

from typing import Any, Dict, Mapping, Optional
from urllib.parse import quote, urlencode

GOOGLE_MAPS_DIRECTIONS_BASE_URL = "https://www.google.com/maps/dir/"
_ACTIVE_BOOKING_STATUSES = {"in_progress", "in progress"}
_COLLECTOR_ROLES = {"collector", "partner"}


def normalize_pickup_address(address: Optional[Any]) -> Optional[str]:
    """Return a trimmed non-empty address string, or None when missing/blank."""
    if not isinstance(address, str):
        return None
    cleaned = address.strip()
    return cleaned if cleaned else None


def build_google_maps_directions_url(
    address: Optional[Any],
    travelmode: str = "driving",
) -> Optional[str]:
    """
    Build a Google Maps Directions URL for the given pickup address:
    https://www.google.com/maps/dir/?api=1&destination=ENCODED_ADDRESS&travelmode=driving

    Returns None if the address is missing or blank.
    """
    cleaned = normalize_pickup_address(address)
    if not cleaned:
        return None

    mode = str(travelmode or "driving").strip().lower() or "driving"
    query = urlencode(
        {
            "api": "1",
            "destination": cleaned,
            "travelmode": mode,
        },
        quote_via=quote,
    )
    return f"{GOOGLE_MAPS_DIRECTIONS_BASE_URL}?{query}"


def can_collector_navigate_to_booking(
    booking: Optional[Mapping[str, Any]],
    user: Optional[Mapping[str, Any]],
) -> bool:
    """
    Return True only if:
    1. `user` is an authenticated collector/partner.
    2. `booking` is currently active (`in_progress`).
    3. `booking['collector_id']` matches `user['id']`.
    """
    if not booking or not user:
        return False

    user_id = user.get("id")
    role = str(user.get("role") or "").strip().lower()
    if user_id is None or role not in _COLLECTOR_ROLES:
        return False

    status = str(booking.get("status") or "").strip().lower()
    if status not in _ACTIVE_BOOKING_STATUSES:
        return False

    assigned_collector_id = booking.get("collector_id")
    if assigned_collector_id is None:
        return False

    try:
        return int(assigned_collector_id) == int(user_id)
    except (TypeError, ValueError):
        return False


def get_authorized_navigation_details(
    booking: Optional[Mapping[str, Any]],
    user: Optional[Mapping[str, Any]],
) -> Dict[str, Any]:
    """
    Validate collector authorization for a booking and return its normalized address
    and Google Maps driving directions URL. Never returns a URL or address for
    unauthorized or inactive bookings.
    """
    if not can_collector_navigate_to_booking(booking, user):
        return {
            "allowed": False,
            "address": None,
            "url": None,
            "reason": "Navigation is only available to the collector assigned to an active pickup.",
        }

    address = normalize_pickup_address(booking.get("address") if booking else None)
    if not address:
        return {
            "allowed": True,
            "address": None,
            "url": None,
            "reason": "Pickup address is missing for this booking.",
        }

    return {
        "allowed": True,
        "address": address,
        "url": build_google_maps_directions_url(address, travelmode="driving"),
        "reason": None,
    }
