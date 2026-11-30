"""Authentication routes for issuing signed Bearer tokens."""

from fastapi import APIRouter, HTTPException, status

from api import auth
from api.schemas import TokenRequest, TokenResponse

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


@router.post("/token", response_model=TokenResponse)
def issue_access_token(payload: TokenRequest) -> TokenResponse:
    """Authenticate against MongoDB `users` (using `db.verify_password`) and issue a signed Bearer token."""
    user = auth.authenticate_user(payload.contact, payload.password)
    try:
        token = auth.create_access_token(user_id=int(user["id"]), role=str(user["role"]))
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in_seconds=auth.get_token_ttl_seconds(),
        user_id=int(user["id"]),
        role=str(user["role"]),
        name=str(user.get("name", "")),
    )
