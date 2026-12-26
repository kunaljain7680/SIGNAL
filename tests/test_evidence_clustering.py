import unittest

from app.services.evidence_clustering import is_semantic_duplicate_distance


class TestSemanticDuplicateThreshold(unittest.TestCase):
    def test_distance_strictly_above_point_nine_two_similarity_is_duplicate(self):
        self.assertTrue(is_semantic_duplicate_distance(0.079))
        self.assertFalse(is_semantic_duplicate_distance(0.08))
        self.assertFalse(is_semantic_duplicate_distance(0.25))

    def test_distance_outside_cosine_range_is_rejected(self):
        for distance in (-0.01, 2.01):
            with self.subTest(distance=distance):
                with self.assertRaises(ValueError):
                    is_semantic_duplicate_distance(distance)


if __name__ == "__main__":
    unittest.main()
