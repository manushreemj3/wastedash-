"""
Live GPS tracking routes for WasteDash collectors and customers.

Notice: There is intentionally NO unrestricted `/collector/{collector_id}` endpoint.
Location is strictly scoped to authorized participants of an active `in_progress` pickup.
"""

from typing import Any, Dict

from fastapi import APIRouter, Depends

from api import auth, gps_service
from api.schemas import LocationUpdateRequest, LocationUpdateResponse, PickupLocationResponse

router = APIRouter(prefix="/api/v1/gps", tags=["Live GPS Tracking"])


@router.post("/update", response_model=LocationUpdateResponse)
def post_gps_update(
    payload: LocationUpdateRequest,
    collector_user: Dict[str, Any] = Depends(auth.require_collector),
) -> LocationUpdateResponse:
    """Collector sends live GPS coordinates for their assigned active pickup."""
    return gps_service.update_collector_location(collector_user=collector_user, payload=payload)


@router.get("/pickup/{pickup_id}", response_model=PickupLocationResponse)
def get_pickup_location(
    pickup_id: int,
    current_user: Dict[str, Any] = Depends(auth.get_current_user),
) -> PickupLocationResponse:
    """Authorized customer or assigned collector retrieves fresh (<= 30s) live GPS for an active pickup."""
    return gps_service.get_pickup_live_location(pickup_id=pickup_id, current_user=current_user)
