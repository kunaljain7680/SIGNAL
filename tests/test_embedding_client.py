import unittest
from types import SimpleNamespace

import httpx

from app.clients.embedding_client import (
    EMBEDDING_DIMENSIONS,
    EmbeddingProviderError,
    GeminiEmbeddingClient,
)


class TestGeminiEmbeddingClient(unittest.IsolatedAsyncioTestCase):
    async def test_batch_embedding_uses_768_dimensions_and_validates_response(self):
        seen = {}

        async def handler(request):
            seen["url"] = str(request.url)
            seen["headers"] = request.headers
            seen["payload"] = await request.aread()
            return httpx.Response(
                200,
                json={
                    "embeddings": [
                        {"values": [0.1] * EMBEDDING_DIMENSIONS},
                        {"values": [0.2] * EMBEDDING_DIMENSIONS},
                    ]
                },
            )

        transport = httpx.MockTransport(handler)
        client = GeminiEmbeddingClient(
            settings_object=SimpleNamespace(
                GEMINI_API_KEY="test-key",
                GEMINI_EMBEDDING_MODEL="gemini-embedding-001",
            ),
            client_factory=lambda timeout: httpx.AsyncClient(
                transport=transport,
                timeout=timeout,
            ),
        )

        vectors = await client.embed_many(
            ["First summary", "Second summary"]
        )

        self.assertEqual(len(vectors), 2)
        self.assertEqual(len(vectors[0]), EMBEDDING_DIMENSIONS)
        self.assertAlmostEqual(vectors[1][0], 0.2)
        self.assertIn("gemini-embedding-001:batchEmbedContents", seen["url"])
        self.assertEqual(seen["headers"]["x-goog-api-key"], "test-key")
        self.assertIn(b'"outputDimensionality":768', seen["payload"])

    async def test_missing_api_key_fails_without_provider_request(self):
        client = GeminiEmbeddingClient(
            settings_object=SimpleNamespace(
                GEMINI_API_KEY=None,
                GEMINI_EMBEDDING_MODEL="gemini-embedding-001",
            )
        )
        with self.assertRaises(EmbeddingProviderError):
            await client.embed_many(["a summary"])

    async def test_invalid_vector_dimension_is_rejected(self):
        async def handler(request):
            return httpx.Response(
                200,
                json={"embeddings": [{"values": [0.1, 0.2]}]},
            )

        client = GeminiEmbeddingClient(
            settings_object=SimpleNamespace(
                GEMINI_API_KEY="test-key",
                GEMINI_EMBEDDING_MODEL="gemini-embedding-001",
            ),
            client_factory=lambda timeout: httpx.AsyncClient(
                transport=httpx.MockTransport(handler),
                timeout=timeout,
            ),
        )
        with self.assertRaisesRegex(EmbeddingProviderError, "768 values"):
            await client.embed_many(["a summary"])


if __name__ == "__main__":
    unittest.main()
