import ast
import unittest
from pathlib import Path


MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "backend"
    / "migrations"
    / "versions"
    / "a62d8e41c9f3_remove_deferred_email_auth.py"
)


class TestDeferredEmailAuthMigration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MIGRATION.read_text(encoding="utf-8")
        cls.module = ast.parse(cls.source)

    def test_migration_follows_the_email_auth_migration(self):
        assignments = {}
        for node in self.module.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in {
                        "revision",
                        "down_revision",
                    }:
                        assignments[target.id] = ast.literal_eval(node.value)
            elif isinstance(node, ast.AnnAssign):
                target = node.target
                if isinstance(target, ast.Name) and target.id in {
                    "revision",
                    "down_revision",
                }:
                    assignments[target.id] = ast.literal_eval(node.value)

        self.assertEqual(assignments["revision"], "a62d8e41c9f3")
        self.assertEqual(assignments["down_revision"], "f9a4c8d1e205")

    def test_upgrade_removes_email_challenge_table_and_user_columns(self):
        self.assertIn('op.drop_table("auth_email_challenges")', self.source)
        self.assertIn('op.drop_column("users", "email_verified")', self.source)
        self.assertIn('op.drop_column("users", "token_version")', self.source)

    def test_downgrade_can_restore_the_previous_schema(self):
        self.assertIn("op.create_table(", self.source)
        self.assertIn("op.add_column(", self.source)
        self.assertIn('"auth_email_challenges"', self.source)
        self.assertIn('"email_verified"', self.source)
        self.assertIn('"token_version"', self.source)


if __name__ == "__main__":
    unittest.main()
