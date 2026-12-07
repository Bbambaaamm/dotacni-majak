from __future__ import annotations

import asyncio
import hashlib
import math
import re
from dataclasses import dataclass
from typing import Protocol, Sequence


@dataclass(frozen=True, slots=True)
class SearchProfile:
    grant_call_version_id: str
    title: str
    purpose: str = ""
    supported_activities: tuple[str, ...] = ()
    applicant_summary: str = ""
    eligible_cost_summary: str = ""
    ontology_terms: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()

    def render(self) -> str:
        parts = [
            ("title", self.title),
            ("purpose", self.purpose),
            ("supported activities", "; ".join(self.supported_activities)),
            ("applicants", self.applicant_summary),
            ("eligible costs", self.eligible_cost_summary),
            ("ontology", "; ".join(self.ontology_terms)),
            ("keywords", "; ".join(self.keywords)),
        ]
        return "\n".join(
            f"{label}: {value.strip()}"
            for label, value in parts
            if value and value.strip()
        )


class EmbeddingProvider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


@dataclass(frozen=True, slots=True)
class SemanticVector:
    vector_id: str
    values: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class SemanticHit:
    grant_call_version_id: str
    score: float


class SemanticIndex(Protocol):
    async def upsert(self, vectors: Sequence[SemanticVector]) -> None: ...

    async def query(
        self,
        vector: Sequence[float],
        *,
        top_k: int,
    ) -> list[SemanticHit]: ...


@dataclass(frozen=True, slots=True)
class VectorBudgetLimits:
    max_stored_dimensions: int
    max_queried_dimensions: int

    def __post_init__(self) -> None:
        if self.max_stored_dimensions < 0 or self.max_queried_dimensions < 0:
            raise ValueError("vector budget limits must be >= 0")


@dataclass(slots=True)
class VectorBudgetUsage:
    stored_dimensions: int = 0
    queried_dimensions: int = 0


class VectorBudgetExceeded(RuntimeError):
    pass


class EmbeddingError(RuntimeError):
    """Base exception for embedding provider failures.

    Covers connection errors, HTTP failures, API rejections, and
    dimension validation problems.  Any ``EmbeddingError`` or
    ``EmbeddingTimeoutError`` raised by a provider is caught by
    :class:`SemanticSearchService` and converted to an explicit
    unavailable result rather than crashing the search request.
    """


class EmbeddingTimeoutError(EmbeddingError):
    """Raised when an embedding provider call exceeds its deadline."""


class VectorBudgetManager:
    """Provider-agnostic vector usage guard.

    Limits are explicit configuration, never assumed from a provider plan.
    This is intentional because provider free-tier availability may change.
    """

    def __init__(
        self,
        limits: VectorBudgetLimits,
        usage: VectorBudgetUsage | None = None,
    ) -> None:
        self.limits = limits
        self.usage = usage or VectorBudgetUsage()

    def reserve_store(
        self,
        *,
        vector_count: int,
        dimensions: int,
        replacing_vector_count: int = 0,
    ) -> None:
        if min(vector_count, dimensions, replacing_vector_count) < 0:
            raise ValueError("vector counts and dimensions must be >= 0")
        delta = (vector_count - replacing_vector_count) * dimensions
        projected = self.usage.stored_dimensions + delta
        if projected < 0:
            raise ValueError("stored dimensions cannot become negative")
        if projected > self.limits.max_stored_dimensions:
            raise VectorBudgetExceeded(
                f"stored vector dimensions would be {projected}, "
                f"limit is {self.limits.max_stored_dimensions}"
            )
        self.usage.stored_dimensions = projected

    def reserve_query(
        self,
        *,
        indexed_vector_count: int,
        dimensions: int,
    ) -> None:
        if indexed_vector_count < 0 or dimensions < 0:
            raise ValueError("indexed_vector_count/dimensions must be >= 0")
        # Vector providers may meter both query vector and examined index vectors.
        # We deliberately budget the conservative (N + 1) * dimensions shape.
        delta = (indexed_vector_count + 1) * dimensions
        projected = self.usage.queried_dimensions + delta
        if projected > self.limits.max_queried_dimensions:
            raise VectorBudgetExceeded(
                f"queried vector dimensions would be {projected}, "
                f"limit is {self.limits.max_queried_dimensions}"
            )
        self.usage.queried_dimensions = projected


class InMemoryCosineIndex:
    """Reference semantic index for tests/local development."""

    def __init__(self) -> None:
        self._vectors: dict[str, tuple[float, ...]] = {}

    async def upsert(self, vectors: Sequence[SemanticVector]) -> None:
        for vector in vectors:
            self._vectors[vector.vector_id] = vector.values

    async def query(
        self,
        vector: Sequence[float],
        *,
        top_k: int,
    ) -> list[SemanticHit]:
        if top_k < 1:
            raise ValueError("top_k must be >= 1")
        query_values = tuple(float(x) for x in vector)
        scored = [
            SemanticHit(vector_id, _cosine(query_values, values))
            for vector_id, values in self._vectors.items()
        ]
        return sorted(
            scored,
            key=lambda hit: (-hit.score, hit.grant_call_version_id),
        )[:top_k]

    @property
    def vector_count(self) -> int:
        return len(self._vectors)


class DeterministicEmbeddingProvider:
    """Deterministic, zero-cost embedding provider for tests and local development.

    Generates embeddings by hashing input text into a fixed-size,
    L2-normalized vector.  The same text always produces the same vector,
    and texts with overlapping tokens share higher cosine similarity.

    No external dependencies or network calls are required.  This makes it
    suitable as the default provider when no real embedding service is
    configured, so the semantic pipeline can be exercised end-to-end in CI
    and local development without credentials or billing.

    .. note::
        This provider is **not** semantically meaningful.  It exists so
        tests and local development can exercise the full semantic pipeline
        without depending on a real embedding service.  For test cases
        that need precise control over similarity, supply a dedicated
        mapping provider (see :class:`EmbeddingProvider` protocol).
    """

    def __init__(self, dimensions: int = 384) -> None:
        if dimensions < 1:
            raise ValueError("dimensions must be >= 1")
        self._dimensions = dimensions

    @property
    def name(self) -> str:
        return f"deterministic({self._dimensions}d)"

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [_deterministic_vector(text, self._dimensions) for text in texts]


@dataclass(frozen=True, slots=True)
class SemanticSearchResult:
    available: bool
    hits: tuple[SemanticHit, ...] = ()
    reason: str | None = None


class SemanticSearchService:
    """Optional semantic layer.

    Any provider/index/budget failure becomes an explicit unavailable result.
    Callers must continue with lexical + ontology + structured retrieval.
    """

    def __init__(
        self,
        *,
        provider: EmbeddingProvider | None,
        index: SemanticIndex | None,
        budget: VectorBudgetManager | None = None,
        indexed_vector_count: int = 0,
    ) -> None:
        self.provider = provider
        self.index = index
        self.budget = budget
        self.indexed_vector_count = indexed_vector_count

    async def embed_profiles(
        self,
        profiles: Sequence[SearchProfile],
    ) -> SemanticSearchResult:
        if self.provider is None or self.index is None:
            return SemanticSearchResult(False, reason="semantic provider unavailable")

        if not profiles:
            return SemanticSearchResult(True)

        try:
            if self.budget is not None:
                self.budget.reserve_store(
                    vector_count=len(profiles),
                    dimensions=self.provider.dimensions,
                )
            values = await self.provider.embed([p.render() for p in profiles])
            if len(values) != len(profiles):
                raise ValueError("embedding provider returned unexpected batch size")
            vectors = [
                SemanticVector(profile.grant_call_version_id, tuple(vector))
                for profile, vector in zip(profiles, values, strict=True)
            ]
            self._validate_dimensions(vectors)
            await self.index.upsert(vectors)
            self.indexed_vector_count += len(profiles)
            return SemanticSearchResult(True)
        except Exception as exc:
            return SemanticSearchResult(
                False,
                reason=f"{type(exc).__name__}: {exc}",
            )

    async def search(
        self,
        text: str,
        *,
        top_k: int = 20,
    ) -> SemanticSearchResult:
        if self.provider is None or self.index is None:
            return SemanticSearchResult(False, reason="semantic provider unavailable")
        if not text.strip():
            return SemanticSearchResult(True)

        try:
            if self.budget is not None:
                self.budget.reserve_query(
                    indexed_vector_count=self.indexed_vector_count,
                    dimensions=self.provider.dimensions,
                )
            batch = await self.provider.embed([text])
            if len(batch) != 1:
                raise ValueError("embedding provider returned unexpected query batch")
            vector = batch[0]
            if len(vector) != self.provider.dimensions:
                raise ValueError("embedding dimension mismatch")
            hits = await self.index.query(vector, top_k=top_k)
            return SemanticSearchResult(True, tuple(hits))
        except Exception as exc:
            return SemanticSearchResult(
                False,
                reason=f"{type(exc).__name__}: {exc}",
            )

    def _validate_dimensions(self, vectors: Sequence[SemanticVector]) -> None:
        expected = self.provider.dimensions if self.provider else None
        for vector in vectors:
            if len(vector.values) != expected:
                raise ValueError(
                    f"embedding dimension mismatch for {vector.vector_id}: "
                    f"{len(vector.values)} != {expected}"
                )


class TimeoutEmbeddingProvider:
    """Wraps an :class:`EmbeddingProvider` with an explicit async deadline.

    On timeout raises :class:`EmbeddingTimeoutError`.  Other exceptions
    from the delegate are propagated unchanged so that
    :class:`SemanticSearchService` can convert them to unavailable results.
    """

    def __init__(self, delegate: EmbeddingProvider, timeout: float) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be > 0")
        self._delegate = delegate
        self._timeout = timeout

    @property
    def name(self) -> str:
        return f"timeout({self._delegate.name}, {self._timeout}s)"

    @property
    def dimensions(self) -> int:
        return self._delegate.dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        try:
            return await asyncio.wait_for(
                self._delegate.embed(texts),
                timeout=self._timeout,
            )
        except asyncio.TimeoutError as exc:
            raise EmbeddingTimeoutError(
                f"embedding provider {self._delegate.name} "
                f"timed out after {self._timeout}s"
            ) from exc


class FallbackEmbeddingProvider:
    """Embedding provider with primary/fallback semantics.

    Tries the primary provider first.  If it raises any exception, falls
    back to the secondary provider.  Both providers must report the same
    dimensions to avoid silent index pollution.
    """

    def __init__(
        self,
        primary: EmbeddingProvider,
        fallback: EmbeddingProvider,
    ) -> None:
        if primary.dimensions != fallback.dimensions:
            raise ValueError(
                f"primary dimensions ({primary.dimensions}) "
                f"must match fallback dimensions ({fallback.dimensions})"
            )
        self._primary = primary
        self._fallback = fallback

    @property
    def name(self) -> str:
        return f"fallback({self._primary.name} -> {self._fallback.name})"

    @property
    def dimensions(self) -> int:
        return self._fallback.dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        try:
            return await self._primary.embed(texts)
        except Exception:
            return await self._fallback.embed(texts)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b):
        raise ValueError("vectors must have equal dimensions")
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def _deterministic_vector(text: str, dimensions: int) -> list[float]:
    """Produce a deterministic, L2-normalized vector from ``text``.

    Each token in the text contributes to one or two dimensions via a
    hash, so texts with overlapping tokens share higher cosine similarity.
    Returns a zero vector for empty/whitespace-only text.
    """
    vec = [0.0] * dimensions
    tokens = _TOKEN_RE.findall(text.casefold()) if text else []
    for token in tokens:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        idx_a = int.from_bytes(digest[:4], "big") % dimensions
        idx_b = int.from_bytes(digest[4:8], "big") % dimensions
        weight = 1.0 / (1 + (digest[0] % 4))
        vec[idx_a] += weight
        if idx_a != idx_b:
            vec[idx_b] -= weight * 0.5
    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 0:
        vec = [x / norm for x in vec]
    return vec
