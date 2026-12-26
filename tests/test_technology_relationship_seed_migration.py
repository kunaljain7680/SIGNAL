import ast
import unittest
from pathlib import Path


MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "backend"
    / "migrations"
    / "versions"
    / "c5a71f9d2e40_seed_technology_relationships.py"
)


class TestTechnologyRelationshipSeedMigration(unittest.TestCase):
    def test_curated_adjacency_edges_are_present_and_idempotent(self):
        source = MIGRATION.read_text(encoding="utf-8")
        self.assertIn("ON CONFLICT DO NOTHING", source)
        self.assertEqual(source.count("CAST(:strength_"), 16)
        self.assertIn("technology_relationships", source)
        self.assertIn("fastapi", source)
        self.assertIn("pytorch", source)
        self.assertIn("kubernetes", source)
        self.assertIn("spring-boot", source)
        self.assertIn("terraform", source)

    def test_downgrade_preserves_manual_relationship_data(self):
        source = MIGRATION.read_text(encoding="utf-8")
        downgrade = source.split("def downgrade()", 1)[1]
        self.assertIn("pass", downgrade)


if __name__ == "__main__":
    unittest.main()
