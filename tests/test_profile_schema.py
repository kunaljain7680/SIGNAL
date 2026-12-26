import unittest

from pydantic import ValidationError

from app.schemas.profile import CareerProfileUpdate


class TestCareerProfileValidation(unittest.TestCase):
    def test_null_non_nullable_profile_fields_are_rejected(self):
        for field in ("experience_level", "target_domains", "interests"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    CareerProfileUpdate.model_validate({field: None})

    def test_career_goal_can_be_cleared(self):
        update = CareerProfileUpdate.model_validate({"career_goal": None})
        self.assertIsNone(update.career_goal)


if __name__ == "__main__":
    unittest.main()
