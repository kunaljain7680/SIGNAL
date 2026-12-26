import unittest

from app.clients.llm_client import TechnologyClassification


class TestTechnologyClassificationSchema(unittest.TestCase):
    def test_known_alias_requires_single_label_and_suggestion(self):
        result = TechnologyClassification.model_validate(
            {
                "is_known_alias": True,
                "is_new_technology": False,
                "is_noise": False,
                "suggested_canonical_name": "PostgreSQL",
                "confidence": 0.93,
                "reasoning": "Postgres is a common name for PostgreSQL.",
            }
        )
        self.assertTrue(result.is_known_alias)

    def test_classification_flags_must_be_exclusive(self):
        with self.assertRaises(ValueError):
            TechnologyClassification.model_validate(
                {
                    "is_known_alias": True,
                    "is_new_technology": True,
                    "is_noise": False,
                    "suggested_canonical_name": "PostgreSQL",
                    "confidence": 0.9,
                    "reasoning": "Conflicting labels.",
                }
            )

    def test_confidence_must_be_in_range(self):
        with self.assertRaises(ValueError):
            TechnologyClassification.model_validate(
                {
                    "is_known_alias": False,
                    "is_new_technology": True,
                    "is_noise": False,
                    "suggested_canonical_name": "ExampleDB",
                    "confidence": 1.5,
                    "reasoning": "A new database engine.",
                }
            )


if __name__ == "__main__":
    unittest.main()
