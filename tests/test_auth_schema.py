import unittest

from pydantic import ValidationError

from app.schemas.auth import UserRegisterRequest


class TestUserRegisterRequest(unittest.TestCase):
    def test_registration_allows_missing_display_name(self):
        request = UserRegisterRequest(email="person@example.com", password="StrongPassword123")
        self.assertIsNone(request.display_name)

    def test_blank_display_name_is_treated_as_missing(self):
        request = UserRegisterRequest(
            email="person@example.com",
            display_name="   ",
            password="StrongPassword123",
        )
        self.assertIsNone(request.display_name)

    def test_display_name_is_trimmed_and_collapsed(self):
        request = UserRegisterRequest(
            email="person@example.com",
            display_name="  Kunal   Jain  ",
            password="StrongPassword123",
        )
        self.assertEqual(request.display_name, "Kunal Jain")


if __name__ == "__main__":
    unittest.main()
