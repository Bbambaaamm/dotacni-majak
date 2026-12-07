"""Concrete embedding provider adapters.

This module hosts runtime adapters that implement the
:class:`~dotacni_majak_search.semantic.EmbeddingProvider` protocol.  It is
deliberately separate from the core :mod:`semantic` module so that the core
package has no hard dependency on any external HTTP client or provider SDK.

Adapters available:

- :class:`WorkersAIEmbeddingProvider` — Cloudflare Workers AI (``@cf/baai/bge-m3``)

All adapters use only the Python standard library.  No credentials are
hardcoded — they are injected at construction time.
"""

from __future__ import annotations

import asyncio
import json
import socket
import urllib.error
import urllib.request
from typing import Sequence

from .semantic import EmbeddingError, EmbeddingProvider

__all__ = ["WorkersAIEmbeddingProvider"]


# Cloudflare Workers AI models and their known output dimensions.
# These match the model card dimensions published in the Cloudflare docs
# as of 2026-09-23.  The list is explicit rather than discovered so that
# tests remain deterministic and providers cannot change dimensions silently.
_KNOWN_DIMENSIONS: dict[str, int] = {
    "@cf/baai/bge-m3": 1024,
    "@cf/baai/bge-small-en-v1.5": 384,
    "@cf/baai/bge-base-en-v1.5": 768,
    "@cf/baai/bge-large-en-v1.5": 1024,
    "@cf/snowflake/snowflake-math-embedding-multilingual-v1": 768,
    "@cf/intFloat/e5-large-v2-ia": 1024,
    "@cf/intFloat/e5-base-uncased": 768,
    "@cf/intFloat/e5-small-uncased": 384,
}


class WorkersAIEmbeddingProvider:
    """Cloudflare Workers AI embedding provider adapter.

    Calls the Cloudflare Workers AI HTTP API to generate embeddings using
    a specified model (default: ``@cf/baai/bge-m3``).  Uses only the Python
    standard library — no external HTTP client dependencies.

    Credentials are injected at construction time.  No secrets are
    hardcoded or read from environment variables by default.

    Example::

        provider = WorkersAIEmbeddingProvider(
            account_id=os.environ["CF_ACCOUNT_ID"],
            api_token=os.environ["CF_API_TOKEN"],
        )
        vectors = await provider.embed(["grant application text"])

    Raises :class:`~dotacni_majak_search.semantic.EmbeddingError` on any
    API or network failure.
    """

    DEFAULT_MODEL = "@cf/baai/bge-m3"
    DEFAULT_TIMEOUT = 30.0
    DEFAULT_BASE_URL = "https://api.cloudflare.com/client/v4"

    def __init__(
        self,
        *,
        account_id: str,
        api_token: str,
        model_name: str = DEFAULT_MODEL,
        timeout: float = DEFAULT_TIMEOUT,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        if not account_id:
            raise ValueError("account_id is required")
        if not api_token:
            raise ValueError("api_token is required")
        if timeout <= 0:
            raise ValueError("timeout must be > 0")
        self._account_id = account_id
        self._api_token = api_token
        self._model_name = model_name
        self._timeout = timeout
        self._base_url = base_url
        self._dimensions = self._resolve_dimensions(model_name)

    @staticmethod
    def _resolve_dimensions(model_name: str) -> int:
        """Determine the embedding dimensionality for a known model name."""
        if model_name in _KNOWN_DIMENSIONS:
            return _KNOWN_DIMENSIONS[model_name]
        # Unknown model — dimensions are not known at construction time.
        # This will cause an EmbeddingError at embed time rather than a
        # silent mismatch, which is the safer failure mode.
        return -1

    @property
    def name(self) -> str:
        return f"workers-ai({self._model_name})"

    @property
    def dimensions(self) -> int:
        if self._dimensions < 1:
            raise EmbeddingError(
                f"embedding dimensions unknown for model {self._model_name!r}; "
                f"known models: {sorted(_KNOWN_DIMENSIONS)}"
            )
        return self._dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a batch of texts via the Workers AI API.

        Texts are sent in a single HTTP request.  Returns one vector per
        input text, in order.
        """
        if not texts:
            return []
        if self._dimensions < 1:
            raise EmbeddingError(
                f"embedding dimensions unknown for model {self._model_name!r}; "
                f"known models: {sorted(_KNOWN_DIMENSIONS)}"
            )
        return await asyncio.to_thread(self._call_api, list(texts))

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _call_api(self, texts: list[str]) -> list[list[float]]:
        url = (
            f"{self._base_url}/accounts/{self._account_id}"
            f"/ai/run/{self._model_name}"
        )
        body = json.dumps({"text": texts}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Bearer {self._api_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise EmbeddingError(
                f"Workers AI HTTP {exc.code}: {exc.reason}"
            ) from exc
        except urllib.error.URLError as exc:
            # urllib wraps socket timeouts in URLError whose .reason is
            # a socket.timeout (alias for TimeoutError in 3.10+).
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                raise EmbeddingError(
                    f"Workers AI request timed out after {self._timeout}s"
                ) from exc
            raise EmbeddingError(
                f"Workers AI connection failed: {exc.reason}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise EmbeddingError(
                f"Workers AI returned invalid JSON: {exc}"
            ) from exc
        except TimeoutError as exc:
            raise EmbeddingError(
                f"Workers AI request timed out after {self._timeout}s"
            ) from exc

        if not isinstance(payload, dict) or not payload.get("success", False):
            errors = payload.get("errors", []) if isinstance(payload, dict) else []
            raise EmbeddingError(
                f"Workers AI API rejected request: {errors}"
            )

        result = payload.get("result", {})
        data = result.get("data") if isinstance(result, dict) else None
        if not data or not isinstance(data, list):
            raise EmbeddingError("Workers AI returned no embedding data")

        if len(data) != len(texts):
            raise EmbeddingError(
                f"Workers AI returned {len(data)} vectors "
                f"for {len(texts)} texts"
            )

        expected_dims = self._dimensions
        vectors: list[list[float]] = []
        for item in data:
            if not isinstance(item, list):
                raise EmbeddingError(
                    "Workers AI returned malformed embedding (not a list)"
                )
            vector = [float(x) for x in item]
            if len(vector) != expected_dims:
                raise EmbeddingError(
                    f"embedding dimension mismatch: "
                    f"{len(vector)} != {expected_dims}"
                )
            vectors.append(vector)
        return vectors
