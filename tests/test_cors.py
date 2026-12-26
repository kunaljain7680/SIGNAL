from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient
from app.main import app
from app.core.cors import normalize_cors_origins


class TestLocalDashboardCORS(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_bare_hostnames_are_normalized_for_hosted_frontend(self) -> None:
        self.assertEqual(
            normalize_cors_origins("signal-frontend.onrender.com, http://localhost:5500/"),
            ["https://signal-frontend.onrender.com", "http://localhost:5500"],
        )

    def test_unsupported_origin_scheme_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            normalize_cors_origins("ftp://example.com")

    def test_domain_relevance_preflight_allows_local_dashboard(self) -> None:
        response = self.client.options(
            "/technologies/domain-relevance",
            headers={
                "Origin": "http://127.0.0.1:5500",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers.get("access-control-allow-origin"),
            "http://127.0.0.1:5500",
        )


if __name__ == "__main__":
    unittest.main()
