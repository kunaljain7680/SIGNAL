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
            "auth-form",
            "auth-display-name-field",
            "auth-email",
            "auth-password",
            "auth-submit",
            "recommendation-refresh",
            "technology-request-status",
        ):
            with self.subTest(element_id=element_id):
                self.assertIn(f'id="{element_id}"', HTML)

    def test_email_delivery_and_recovery_are_not_required_or_advertised(self):
        for deferred_path in (
            "/auth/verify-email",
            "/auth/resend-verification",
            "/auth/password-reset/request",
            "/auth/password-reset/confirm",
        ):
            self.assertNotIn(deferred_path, APP)
        for deferred_control in (
            "auth-code-field",
            "auth-forgot-link",
            "auth-resend-code",
            "auth-back-login",
        ):
            self.assertNotIn(f'id="{deferred_control}"', HTML)

    def test_session_restore_and_personal_recommendation_refresh_are_wired(self):
        self.assertIn('api("/auth/me")', APP)
        self.assertIn('api("/recommendations/refresh"', APP)
        self.assertIn('state.user.display_name', APP)


if __name__ == "__main__":
    unittest.main()
