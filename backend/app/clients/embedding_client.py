"""Gemini 768-dimensional embedding client used only when an API key is configured."""

from __future__ import annotations

import math
from typing import Any, Callable

import httpx

from app.core.config import settings


GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
EMBEDDING_DIMENSIONS = 768


class EmbeddingProviderError(RuntimeError):
    """Raised when the configured embedding provider returns unusable data."""


class GeminiEmbeddingClient:
    def __init__(
        self,
        *,
        settings_object: Any = settings,
        client_factory: Callable[..., httpx.AsyncClient] = httpx.AsyncClient,
        timeout_s: float = 20.0,
    ) -> None:
        self.settings = settings_object
        self.client_factory = client_factory
        self.timeout_s = timeout_s

    @property
    def configured(self) -> bool:
        return bool(self.settings.GEMINI_API_KEY)

    async def embed_many(
        self,
        texts: list[str],
        *,
        task_type: str = "SEMANTIC_SIMILARITY",
    ) -> list[list[float]]:
        if not self.configured:
            raise EmbeddingProviderError("Gemini embedding API key is not configured.")
        if not texts:
            return []
        if any(not isinstance(value, str) or not value.strip() for value in texts):
            raise ValueError("Embedding inputs must be non-empty text.")

        model = self.settings.GEMINI_EMBEDDING_MODEL
        requests = [
            {
                "model": f"models/{model}",
                "content": {"parts": [{"text": value[:8_000]}]},
                "taskType": task_type,
                "outputDimensionality": EMBEDDING_DIMENSIONS,
            }
            for value in texts
        ]
        async with self.client_factory(timeout=self.timeout_s) as client:
            response = await client.post(
                f"{GEMINI_BASE_URL}/models/{model}:batchEmbedContents",
                headers={"x-goog-api-key": self.settings.GEMINI_API_KEY},
                json={"requests": requests},
            )
            response.raise_for_status()
            payload = response.json()

        embeddings = payload.get("embeddings") if isinstance(payload, dict) else None
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            raise EmbeddingProviderError(
                "Gemini returned a different number of embeddings than requested."
            )

        vectors: list[list[float]] = []
        for item in embeddings:
            values = item.get("values") if isinstance(item, dict) else None
            if not isinstance(values, list) or len(values) != EMBEDDING_DIMENSIONS:
                raise EmbeddingProviderError(
                    f"Gemini embedding must contain {EMBEDDING_DIMENSIONS} values."
                )
            vector: list[float] = []
            for value in values:
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise EmbeddingProviderError("Embedding values must be numeric.")
                numeric = float(value)
                if not math.isfinite(numeric):
                    raise EmbeddingProviderError("Embedding values must be finite.")
                vector.append(numeric)
            vectors.append(vector)
        return vectors
