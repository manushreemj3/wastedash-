import os

from itsdangerous import BadData, URLSafeTimedSerializer


AUTH_COOKIE_NAME = "wastedash_session"
SESSION_COOKIE_SALT = "wastedash-streamlit-session-v1"
SESSION_COOKIE_TTL_SECONDS = 8 * 60 * 60
MIN_AUTH_SECRET_LENGTH = 16


def _serializer():
    secret = (os.getenv("API_AUTH_SECRET") or "").strip()
    if len(secret) < MIN_AUTH_SECRET_LENGTH:
        raise RuntimeError(
            "API_AUTH_SECRET must be set and at least "
            f"{MIN_AUTH_SECRET_LENGTH} characters long to create a login session."
        )
    return URLSafeTimedSerializer(secret, salt=SESSION_COOKIE_SALT)


def create_session_cookie_token(user_id):
    return _serializer().dumps({"uid": user_id})


def verify_session_cookie_token(token):
    if not isinstance(token, str) or not token:
        return None
    try:
        payload = _serializer().loads(token, max_age=SESSION_COOKIE_TTL_SECONDS)
    except BadData:
        return None
    if not isinstance(payload, dict):
        return None
    user_id = payload.get("uid")
    if isinstance(user_id, bool) or not isinstance(user_id, (int, str)):
        return None
    if isinstance(user_id, str) and not user_id.strip():
        return None
    return user_id
