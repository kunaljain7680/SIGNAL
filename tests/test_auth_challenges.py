import re
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.core.config import settings
from app.services.auth_challenges import generate_otp, otp_digest, otp_expiry, verify_otp_digest


class TestAuthChallenges(unittest.TestCase):
    def test_generated_otp_is_six_numeric_digits(self):
        for _ in range(20):
            self.assertRegex(generate_otp(), r"^[0-9]{6}$")

    def test_otp_digest_is_bound_to_email_purpose_and_code(self):
        with patch.object(settings, "JWT_SECRET_KEY", "test-signing-secret-with-more-than-32-characters"):
            digest = otp_digest("Person@example.com", "verify_email", "123456")
            self.assertTrue(verify_otp_digest("person@example.com", "verify_email", "123456", digest))
            self.assertFalse(verify_otp_digest("other@example.com", "verify_email", "123456", digest))
            self.assertFalse(verify_otp_digest("person@example.com", "reset_password", "123456", digest))
            self.assertFalse(verify_otp_digest("person@example.com", "verify_email", "654321", digest))

    def test_otp_expiry_uses_configured_ttl_and_requires_aware_time(self):
        now = datetime(2026, 12, 30, 10, 0, tzinfo=timezone.utc)
        with patch.object(settings, "AUTH_OTP_TTL_MINUTES", 12):
            self.assertEqual(otp_expiry(now), now + timedelta(minutes=12))
        with self.assertRaises(ValueError):
            otp_expiry(datetime(2026, 12, 30, 10, 0))


if __name__ == "__main__":
    unittest.main()
