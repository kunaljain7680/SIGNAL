import ast
import unittest
from pathlib import Path


MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "backend"
    / "migrations"
    / "versions"
    / "e8f3b1a9c204_expand_initial_technology_catalogue.py"
)


class TestCatalogueExpansionMigration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MIGRATION.read_text(encoding="utf-8")
        module = ast.parse(cls.source)
        cls.technologies = ast.literal_eval(next(
            node.value for node in module.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "TECHNOLOGIES" for target in node.targets)
        ))
        cls.aliases = ast.literal_eval(next(
            node.value for node in module.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "ALIASES" for target in node.targets)
        ))

    def test_catalogue_expansion_adds_forty_curated_technologies(self):
        self.assertEqual(len(self.technologies), 40)
        slugs = [technology[1] for technology in self.technologies]
        self.assertEqual(len(slugs), len(set(slugs)))
        self.assertIn(("C++", "cpp", "General-purpose systems programming language with broad use in performance-critical software.", ["language", "systems", "backend"], 120), self.technologies)

    def test_cpp_aliases_are_present_and_aliases_are_unique(self):
        self.assertIn(("cpp", "c++"), self.aliases)
        self.assertIn(("cpp", "cplusplus"), self.aliases)
        alias_names = [alias for _, alias in self.aliases]
        self.assertEqual(len(alias_names), len(set(alias_names)))

    def test_migration_adds_aliases_without_overwriting_existing_rows(self):
        self.assertIn("ON CONFLICT (alias_text) DO NOTHING", self.source)
        self.assertIn("d7c64fa1920b", self.source)


if __name__ == "__main__":
    unittest.main()
