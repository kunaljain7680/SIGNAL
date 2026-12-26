import unittest

from app.services.user_affinity import (
    clamp_affinity,
    event_affinity_delta,
)


class TestUserAffinityMath(unittest.TestCase):
    def test_implicit_actions_have_distinct_effects(self):
        self.assertEqual(event_affinity_delta("ignored"), -0.05)
        self.assertEqual(event_affinity_delta("marked_learning"), 0.08)
        self.assertEqual(event_affinity_delta("completed_learning"), 0.12)
        self.assertEqual(event_affinity_delta("saved"), 0.025)
        self.assertEqual(event_affinity_delta("viewed"), 0.0)
        self.assertEqual(event_affinity_delta("opened_evidence"), 0.0)

    def test_explicit_rating_has_stronger_signed_effect(self):
        self.assertEqual(event_affinity_delta("explicit_rating", 1), -0.2)
        self.assertEqual(event_affinity_delta("explicit_rating", 5), 0.2)
        self.assertGreater(
            abs(event_affinity_delta("explicit_rating", 5)),
            event_affinity_delta("completed_learning"),
        )

    def test_affinity_is_clamped(self):
        self.assertEqual(clamp_affinity(1.0), 0.3)
        self.assertEqual(clamp_affinity(-1.0), -0.3)


if __name__ == "__main__":
    unittest.main()
