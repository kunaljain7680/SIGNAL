import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.rate_limit import RateLimitMiddleware, SlidingWindowRateLimiter


class TestSlidingWindowRateLimiter(unittest.TestCase):
    def test_limit_blocks_until_oldest_request_leaves_window(self):
        now = [100.0]
        limiter = SlidingWindowRateLimiter(
            window_seconds=60,
            clock=lambda: now[0],
        )

        self.assertTrue(limiter.consume("user:one", 2).allowed)
        self.assertTrue(limiter.consume("user:one", 2).allowed)
        blocked = limiter.consume("user:one", 2)
        self.assertFalse(blocked.allowed)
        self.assertEqual(blocked.remaining, 0)
        self.assertEqual(blocked.retry_after, 60)

        now[0] = 160.1
        self.assertTrue(limiter.consume("user:one", 2).allowed)

    def test_different_principals_have_independent_buckets(self):
        limiter = SlidingWindowRateLimiter()
        self.assertTrue(limiter.consume("ip:one", 1).allowed)
        self.assertTrue(limiter.consume("ip:two", 1).allowed)
        self.assertFalse(limiter.consume("ip:one", 1).allowed)

    def test_middleware_limits_anonymous_api_and_auth_paths(self):
        test_app = FastAPI()
        test_app.add_middleware(
            RateLimitMiddleware,
            api_limit=2,
            auth_limit=1,
            window_seconds=60,
        )

        @test_app.get("/public")
        async def public():
            return {"ok": True}

        @test_app.post("/auth/login")
        async def login():
            return {"ok": True}

        @test_app.get("/health")
        async def health():
            return {"ok": True}

        client = TestClient(test_app)
        self.assertEqual(client.get("/public").status_code, 200)
        self.assertEqual(client.get("/public").status_code, 200)
        blocked = client.get("/public")
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.headers.get("Retry-After"), "60")

        self.assertEqual(client.post("/auth/login").status_code, 200)
        self.assertEqual(client.post("/auth/login").status_code, 429)
        for _ in range(3):
            self.assertEqual(client.get("/health").status_code, 200)


if __name__ == "__main__":
    unittest.main()
