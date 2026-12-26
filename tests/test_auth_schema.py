import unittest

from pydantic import ValidationError

from app.schemas.auth import UserRegisterRequest


class TestUserRegisterRequest(unittest.TestCase):
    def test_registration_requires_display_name(self):
        with self.assertRaises(ValidationError):
            UserRegisterRequest(email="person@example.com", password="StrongPassword123")

    def test_display_name_is_trimmed_and_collapsed(self):
        request = UserRegisterRequest(
            email="person@example.com",
            display_name="  Kunal   Jain  ",
            password="StrongPassword123",
        )
        self.assertEqual(request.display_name, "Kunal Jain")

    def test_whitespace_only_display_name_is_rejected(self):
        with self.assertRaises(ValidationError):
            UserRegisterRequest(
                email="person@example.com",
                display_name="    ",
                password="StrongPassword123",
            )


if __name__ == "__main__":
    unittest.main()
