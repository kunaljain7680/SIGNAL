import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
HTML = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")


class TestFrontendRuntimeContract(unittest.TestCase):
    def test_collection_methods_use_the_collection_selector(self):
        broken = re.findall(
            r"(?<!\$)\$\([^)]*\)\s*\.(?:forEach|map)\s*\(",
            APP,
        )
        self.assertEqual(broken, [])

    def test_authentication_flow_controls_exist_in_markup(self):
        for element_id in (
            "auth-password-field",
            "auth-code-field",
            "auth-forgot-link",
            "auth-resend-code",
            "auth-back-login",
            "recommendation-refresh",
            "technology-request-status",
        ):
            with self.subTest(element_id=element_id):
                self.assertIn(f'id="{element_id}"', HTML)

    def test_session_restore_and_personal_recommendation_refresh_are_wired(self):
        self.assertIn('api("/auth/me")', APP)
        self.assertIn('api("/recommendations/refresh"', APP)
        self.assertIn('state.user.display_name', APP)


if __name__ == "__main__":
    unittest.main()
