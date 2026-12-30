import ast
import unittest
from pathlib import Path


MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "backend"
    / "migrations"
    / "versions"
    / "b7d2f8a41c60_expand_technology_adjacency.py"
)


class TestTechnologyAdjacencyExpansionMigration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MIGRATION.read_text(encoding="utf-8")
        cls.module = ast.parse(cls.source)

    def test_migration_follows_email_cleanup_without_rewriting_history(self):
        assignments = {}
        for node in self.module.body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id in {"revision", "down_revision"}:
                    assignments[node.target.id] = ast.literal_eval(node.value)
        self.assertEqual(assignments["revision"], "b7d2f8a41c60")
        self.assertEqual(assignments["down_revision"], "a62d8e41c9f3")

    def test_expanded_adjacency_includes_major_learning_paths(self):
        for expected in (
            '("python", "scikit-learn", 0.95)',
            '("python", "tensorflow", 0.85)',
            '("javascript", "typescript", 0.90)',
            '("java", "kotlin", 0.80)',
            '("c-sharp", "dotnet", 0.95)',
            '("postgresql", "duckdb", 0.60)',
            '("apache-spark", "apache-airflow", 0.75)',
            '("opentelemetry", "prometheus", 0.85)',
            '("supabase", "postgresql", 0.95)',
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.source)

    def test_migration_is_conflict_safe_and_keeps_reviewed_edges(self):
        self.assertIn("ON CONFLICT DO NOTHING", self.source)
        self.assertIn("def downgrade() -> None:", self.source)
        self.assertIn("pass", self.source.split("def downgrade() -> None:", 1)[1])


if __name__ == "__main__":
    unittest.main()
