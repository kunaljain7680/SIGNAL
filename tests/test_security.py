import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid

from app.core.security import (
    create_access_token,
    decode_access_token,
    decode_access_token_claims,
    hash_password,
    verify_password,
)


SETTINGS = SimpleNamespace(
    JWT_SECRET_KEY="test-signing-secret-with-more-than-32-characters",
    JWT_ALGORITHM="HS256",
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES=30,
)


class TestPasswordSecurity(unittest.TestCase):
    def test_argon2_hash_verifies_only_correct_password(self):
        encoded = hash_password("StrongPassword123")
        self.assertNotEqual(encoded, "StrongPassword123")
        self.assertTrue(verify_password("StrongPassword123", encoded))
        self.assertFalse(verify_password("WrongPassword123", encoded))

    def test_weak_password_rejected(self):
        for password in ("short", "alllowercase123", "ALLUPPERCASE123"):
            with self.subTest(password=password):
                with self.assertRaises(ValueError):
                    hash_password(password)


class TestJWT(unittest.TestCase):
    def test_token_round_trip(self):
        user_id = uuid.uuid4()
        token = create_access_token(user_id, settings_object=SETTINGS)
        self.assertEqual(
            decode_access_token(token, settings_object=SETTINGS),
            user_id,
        )

    def test_expired_token_rejected(self):
        user_id = uuid.uuid4()
        token = create_access_token(
            user_id,
            settings_object=SETTINGS,
            now=datetime.now(timezone.utc) - timedelta(hours=2),
        )
        with self.assertRaises(ValueError):
            decode_access_token(token, settings_object=SETTINGS)

    def test_token_version_is_preserved_for_password_reset_revocation(self):
        user_id = uuid.uuid4()
        token = create_access_token(
            user_id,
            settings_object=SETTINGS,
            token_version=4,
        )
        self.assertEqual(
            decode_access_token_claims(token, settings_object=SETTINGS),
            (user_id, 4),
        )


if __name__ == "__main__":
    unittest.main()
