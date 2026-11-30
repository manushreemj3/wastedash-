"""Pydantic v2 request and response schemas for the WasteDash FastAPI GPS backend."""

from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    status: str
    service: str
    database_connected: bool


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contact: str = Field(..., min_length=3, max_length=255, description="Registered email or phone number")
    password: str = Field(..., min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    user_id: int
    role: str
    name: str


class LocationUpdateRequest(BaseModel):
    """
    Collector GPS ping payload.
    Note: `collector_id` is intentionally NOT accepted from the client;
    identity is derived strictly from the verified Bearer token.
    """
    model_config = ConfigDict(extra="forbid")

    pickup_id: int = Field(..., gt=0, description="Active pickup/booking integer ID assigned to the collector")
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    accuracy_m: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    speed_mps: Optional[float] = Field(default=None, ge=0.0, le=200.0)
    heading: Optional[float] = Field(default=None, ge=0.0, le=360.0)


class CoordinatesPayload(BaseModel):
    latitude: float
    longitude: float
    accuracy_m: Optional[float] = None
    speed_mps: Optional[float] = None
    heading: Optional[float] = None
    updated_at: str
    age_seconds: float


class LocationUpdateResponse(BaseModel):
    pickup_id: int
    collector_id: int
    status: str
    updated_at: str
    latitude: float
    longitude: float


class PickupLocationResponse(BaseModel):
    pickup_id: int
    pickup_status: str
    has_location: bool
    freshness_window_seconds: int
    location: Optional[CoordinatesPayload] = None
