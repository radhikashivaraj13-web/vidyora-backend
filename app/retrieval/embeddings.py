import math
import time
from threading import Lock
from typing import Any, Sequence

from google import genai
from google.genai import errors, types


class GeminiEmbeddingError(Exception):
    pass


class GeminiEmbedder:
    def __init__(
        self,
        *,
        model: str,
        batch_size: int = 32,
        api_key: str | None = None,
        client: Any | None = None,
        max_retries: int = 3,
    ) -> None:
        if client is None and not api_key:
            raise ValueError("GEMINI_API_KEY is required for Gemini embeddings")
        if not 1 <= batch_size <= 100:
            raise ValueError("batch_size must be between 1 and 100")
        if max_retries < 1:
            raise ValueError("max_retries must be positive")

        self.model = model
        self.batch_size = batch_size
        self.max_retries = max_retries
        self._client = client if client is not None else genai.Client(api_key=api_key)
        self._embedding_dimension: int | None = None
        self._dimension_lock = Lock()

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = []
        for start in range(0, len(texts), self.batch_size):
            batch = list(texts[start : start + self.batch_size])
            if any(not text.strip() for text in batch):
                raise ValueError("Embedding inputs must not be empty")
            vectors.extend(self._embed_batch(batch, "RETRIEVAL_DOCUMENT"))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        if not text.strip():
            raise ValueError("Embedding input must not be empty")
        return self._embed_batch([text], "RETRIEVAL_QUERY")[0]

    def _embed_batch(self, texts: list[str], task_type: str) -> list[list[float]]:
        for attempt in range(self.max_retries):
            try:
                response = self._client.models.embed_content(
                    model=self.model,
                    contents=texts,
                    config=types.EmbedContentConfig(task_type=task_type),
                )
                embeddings = response.embeddings or []
                if len(embeddings) != len(texts):
                    raise GeminiEmbeddingError(
                        "Gemini returned an unexpected number of embeddings"
                    )

                vectors = []
                for embedding in embeddings:
                    values = getattr(embedding, "values", None)
                    if not values:
                        raise GeminiEmbeddingError(
                            "Gemini returned an empty embedding"
                        )
                    vector = [float(value) for value in values]
                    if not all(math.isfinite(value) for value in vector):
                        raise GeminiEmbeddingError(
                            "Gemini returned a non-finite embedding value"
                        )
                    vectors.append(vector)

                dimensions = {len(vector) for vector in vectors}
                if len(dimensions) != 1:
                    raise GeminiEmbeddingError(
                        "Gemini returned inconsistent embedding dimensions"
                    )
                dimension = dimensions.pop()
                with self._dimension_lock:
                    if (
                        self._embedding_dimension is not None
                        and self._embedding_dimension != dimension
                    ):
                        raise GeminiEmbeddingError(
                            "Gemini embedding dimensions changed"
                        )
                    self._embedding_dimension = dimension
                return vectors
            except errors.APIError as error:
                if not self._should_retry(error) or attempt + 1 == self.max_retries:
                    raise GeminiEmbeddingError(
                        "Gemini embedding request failed"
                    ) from error
                time.sleep(min(2**attempt, 4))
            except GeminiEmbeddingError:
                raise
            except Exception as error:
                raise GeminiEmbeddingError(
                    "Gemini embedding request failed"
                ) from error

        raise GeminiEmbeddingError("Gemini embedding request failed")

    @staticmethod
    def _should_retry(error: errors.APIError) -> bool:
        code = getattr(error, "code", None)
        return code in (408, 429) or (
            isinstance(code, int) and 500 <= code < 600
        )
