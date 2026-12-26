import ast
import unittest
from pathlib import Path


MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "backend"
    / "migrations"
    / "versions"
    / "b8f31c6a9d42_seed_technology_aliases.py"
)


class TestTechnologyAliasSeedMigration(unittest.TestCase):
    def test_migration_seeds_known_aliases_without_overwriting_existing_rows(self):
        source = MIGRATION.read_text(encoding="utf-8")
        module = ast.parse(source)
        aliases_node = next(
            node
            for node in module.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "ALIASES"
                for target in node.targets
            )
        )
        aliases = ast.literal_eval(aliases_node.value)

        self.assertGreaterEqual(len(aliases), 45)
        self.assertIn(("kubernetes", "k8s"), aliases)
        self.assertIn(("postgresql", "postgres"), aliases)
        self.assertIn(("aws", "amazon web services"), aliases)
        self.assertIn(("mcp", "model context protocol"), aliases)
        self.assertIn("ON CONFLICT (alias_text) DO NOTHING", source)

    def test_downgrade_does_not_delete_owner_curated_alias_data(self):
        source = MIGRATION.read_text(encoding="utf-8")
        downgrade = source.split("def downgrade()", 1)[1]
        self.assertIn("pass", downgrade)
        self.assertNotIn("DELETE FROM technology_aliases", downgrade)


if __name__ == "__main__":
    unittest.main()
