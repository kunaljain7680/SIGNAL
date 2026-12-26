import unittest
from types import SimpleNamespace

import httpx
from pydantic import ValidationError

from app.clients.recommendation_explanation_client import (
    RecommendationExplanation,
    RecommendationExplanationClient,
)
from app.services.recommendation_explanations import format_explanation


class TestRecommendationExplanationSchema(unittest.TestCase):
    def test_valid_explanation_formats_as_readable_sections(self):
        explanation = RecommendationExplanation(
            headline="A growing developer tool",
            why_trending="The stored evidence shows increased activity across sources.",
            why_relevant="Its backend tags overlap with the selected profile domains.",
            what_to_watch="Watch for continued source agreement in the next window.",
        )
        formatted = format_explanation(explanation)
        self.assertIn("Why it is trending:", formatted)
        self.assertIn("Why it may matter to you:", formatted)
        self.assertIn("What to watch:", formatted)

    def test_extra_fields_and_oversized_content_are_rejected(self):
        with self.assertRaises(ValidationError):
            RecommendationExplanation.model_validate(
                {
                    "headline": "A growing developer tool",
                    "why_trending": "Evidence exists.",
                    "why_relevant": "Relevant.",
                    "what_to_watch": "Watch evidence.",
                    "final_score": 99,
                }
            )


class TestRecommendationExplanationClient(unittest.IsolatedAsyncioTestCase):
    async def test_missing_keys_skip_provider_calls(self):
        client = RecommendationExplanationClient(
            settings_object=SimpleNamespace(
                GEMINI_API_KEY=None,
                GROQ_API_KEY=None,
                GEMINI_ENTITY_MODEL="gemini-3.8-flash",
                GROQ_ENTITY_MODEL="openai/gpt-oss-120b",
            )
        )
        result = await client.explain({"technology": "FastAPI", "score": 80})
        self.assertFalse(result.configured)
        self.assertIsNone(result.explanation)
        self.assertEqual(result.attempts, ())

    async def test_gemini_failures_fall_back_to_groq(self):
        valid = {
            "headline": "A growing developer tool",
            "why_trending": "Stored evidence shows increased activity across sources.",
            "why_relevant": "Its backend tags overlap with the saved career profile.",
            "what_to_watch": "Watch for continued source agreement in the next window.",
        }
        calls = []

        async def handler(request):
            calls.append(str(request.url))
            if "generativelanguage.googleapis.com" in str(request.url):
                return httpx.Response(503, json={"error": {"message": "temporary"}})
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": __import__("json").dumps(valid)}}],
                    "usage": {"prompt_tokens": 90, "completion_tokens": 45},
                },
            )

        settings = SimpleNamespace(
            GEMINI_API_KEY="gemini-test",
            GROQ_API_KEY="groq-test",
            GEMINI_ENTITY_MODEL="gemini-3.8-flash",
            GROQ_ENTITY_MODEL="openai/gpt-oss-120b",
        )
        client = RecommendationExplanationClient(
            settings_object=settings,
            retry_delay_s=0,
            client_factory=lambda timeout: httpx.AsyncClient(
                transport=httpx.MockTransport(handler),
                timeout=timeout,
            ),
        )

        result = await client.explain({"technology": "FastAPI", "signal_score": 80})

        self.assertTrue(result.configured)
        self.assertEqual(result.explanation.headline, "A growing developer tool")
        self.assertEqual([attempt.provider for attempt in result.attempts], [
            "gemini", "gemini", "groq"
        ])
        self.assertFalse(result.attempts[0].success)
        self.assertFalse(result.attempts[1].success)
        self.assertTrue(result.attempts[2].success)
        self.assertEqual(len(calls), 3)

    async def test_all_provider_failures_return_without_raising_for_template_fallback(self):
        async def handler(request):
            return httpx.Response(503, json={"error": {"message": "temporary"}})

        settings = SimpleNamespace(
            GEMINI_API_KEY="gemini-test",
            GROQ_API_KEY="groq-test",
            GEMINI_ENTITY_MODEL="gemini-3.8-flash",
            GROQ_ENTITY_MODEL="openai/gpt-oss-120b",
        )
        client = RecommendationExplanationClient(
            settings_object=settings,
            retry_delay_s=0,
            client_factory=lambda timeout: httpx.AsyncClient(
                transport=httpx.MockTransport(handler),
                timeout=timeout,
            ),
        )

        result = await client.explain({"technology": "FastAPI", "signal_score": 80})

        self.assertTrue(result.configured)
        self.assertIsNone(result.explanation)
        self.assertEqual(len(result.attempts), 4)
        self.assertTrue(all(not attempt.success for attempt in result.attempts))


    async def test_gemini_json_response_is_validated(self):
        response_json = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": (
                                    '{"headline":"FastAPI adoption is rising",'
                                    '"why_trending":"Persisted evidence shows more '
                                    'recent source activity than its baseline.",'
                                    '"why_relevant":"The backend domain overlaps '
                                    'with the saved developer profile.",'
                                    '"what_to_watch":"Check whether repository and '
                                    'job evidence continue to corroborate."}'
                                )
                            }
                        ]
                    }
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 100,
                "candidatesTokenCount": 60,
            },
        }
        seen = {}

        async def handler(request):
            seen["url"] = str(request.url)
            seen["headers"] = request.headers
            return httpx.Response(200, json=response_json)

        settings = SimpleNamespace(
            GEMINI_API_KEY="test-key",
            GROQ_API_KEY=None,
            GEMINI_ENTITY_MODEL="gemini-3.8-flash",
            GROQ_ENTITY_MODEL="openai/gpt-oss-120b",
        )
        client = RecommendationExplanationClient(
            settings_object=settings,
            client_factory=lambda timeout: httpx.AsyncClient(
                transport=httpx.MockTransport(handler),
                timeout=timeout,
            ),
        )
        result = await client.explain(
            {"technology": "FastAPI", "category": "LEARN_NOW", "signal_score": 80}
        )

        self.assertTrue(result.configured)
        self.assertEqual(result.explanation.headline, "FastAPI adoption is rising")
        self.assertEqual(result.attempts[0].input_tokens, 100)
        self.assertEqual(result.attempts[0].output_tokens, 60)
        self.assertIn("generateContent", seen["url"])
        self.assertEqual(seen["headers"]["x-goog-api-key"], "test-key")


if __name__ == "__main__":
    unittest.main()
