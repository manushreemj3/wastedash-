import os
import unittest
from unittest.mock import patch

from frontend.session_auth import (
    SESSION_COOKIE_SALT,
    create_session_cookie_token,
    verify_session_cookie_token,
)


class TestStreamlitSessionAuth(unittest.TestCase):
    def test_signed_cookie_token_round_trips_user_id(self):
        with patch.dict(os.environ, {"API_AUTH_SECRET": "test-auth-secret-for-session-cookie"}):
            token = create_session_cookie_token(42)
            self.assertEqual(verify_session_cookie_token(token), 42)

    def test_invalid_or_expired_cookie_tokens_are_rejected(self):
        with patch.dict(os.environ, {"API_AUTH_SECRET": "test-auth-secret-for-session-cookie"}):
            token = create_session_cookie_token(42)
            self.assertIsNone(verify_session_cookie_token(token + "tampered"))
            with patch("itsdangerous.timed.time.time", return_value=10**10):
                self.assertIsNone(verify_session_cookie_token(token))
        self.assertNotEqual(SESSION_COOKIE_SALT, "wastedash-fastapi-auth-v1")

    def test_missing_cookie_token_is_rejected(self):
        self.assertIsNone(verify_session_cookie_token(None))
        self.assertIsNone(verify_session_cookie_token(""))


if __name__ == "__main__":
    unittest.main()
