from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings


class TestProviderModelDefaults(unittest.TestCase):
    def test_default_gemini_model_is_current_free_tier_model(self):
        settings = Settings(_env_file=None)
        self.assertEqual(settings.GEMINI_ENTITY_MODEL, "gemini-3.8-flash")

    def test_groq_fallback_default_is_current_gpt_oss_model(self):
        settings = Settings(_env_file=None)
        self.assertEqual(settings.GROQ_ENTITY_MODEL, "openai/gpt-oss-120b")

    def test_provider_keys_are_absent_by_default(self):
        settings = Settings(_env_file=None)
        self.assertIsNone(settings.GEMINI_API_KEY)
        self.assertIsNone(settings.GROQ_API_KEY)


if __name__ == "__main__":
    unittest.main()
