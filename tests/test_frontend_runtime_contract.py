import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
JS_FILES = sorted((ROOT / "frontend").glob("*.js"))
JS_SOURCE = "\n".join(path.read_text(encoding="utf-8") for path in JS_FILES)
APP = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
HTML = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")


class TestFrontendRuntimeContract(unittest.TestCase):
    def test_collection_methods_use_the_collection_selector(self):
        broken = re.findall(
            r"(?<!\$)\$\([^)]*\)\s*\.(?:forEach|map)\s*\(",
            JS_SOURCE,
        )
        self.assertEqual(broken, [])
        self.assertNotIn('$(".filter-tab").forEach', JS_SOURCE)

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

    def test_registration_name_is_optional_and_has_a_friendly_fallback(self):
        self.assertIn('displayNameInput.required = false', APP)
        self.assertIn('if (displayName) credentials.display_name = displayName', APP)
        self.assertIn('const displayNameForUser = (user)', APP)
        self.assertIn('DISPLAY NAME (OPTIONAL)', HTML)
        self.assertIn('Leave blank to use your email name', HTML)

    def test_personal_data_failure_does_not_clear_a_validated_session(self):
        self.assertIn('const requestedToken = state.token;', APP)
        self.assertIn('if (state.token !== requestedToken) return;', APP)
        self.assertNotIn('const unauthorized = entries.find', APP)
        clear_session = APP.split('function clearSession()', 1)[1].split('async function submitAuth', 1)[0]
        self.assertNotIn('loadPersonalData()', clear_session)

    def test_profile_save_uses_the_patch_result_without_reloading_all_personal_data(self):
        save_profile = APP.split('async function saveProfile(event)', 1)[1].split('async function addSkill()', 1)[0]
        self.assertIn('api("/me/profile", {method: "PATCH"', save_profile)
        self.assertNotIn('await loadPersonalData()', save_profile)
        self.assertIn('Profile was not saved:', save_profile)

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
        self.assertIn('displayNameForUser(state.user)', APP)

    def test_recommendations_default_to_a_small_personalized_best_fit(self):
        self.assertIn('category: "BEST_FIT"', APP)
        self.assertIn('const bestFits = ranked.slice(0, 5)', APP)
        self.assertIn('data-category="BEST_FIT"', HTML)
        self.assertIn('id="recommendation-fit-note"', HTML)
        self.assertIn('data-category="">Full radar', HTML)

    def test_profile_exposes_real_catalogue_domain_suggestions(self):
        self.assertIn('id="profile-domain-suggestions"', HTML)
        self.assertIn('data-domain-tag', APP)
        self.assertIn('renderDomainSuggestions()', APP)


if __name__ == "__main__":
    unittest.main()
