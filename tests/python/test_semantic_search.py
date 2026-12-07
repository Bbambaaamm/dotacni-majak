import asyncio
import json
import sys
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "search" / "src"))

from dotacni_majak_search.semantic import (
    DeterministicEmbeddingProvider,
    EmbeddingError,
    EmbeddingTimeoutError,
    FallbackEmbeddingProvider,
    InMemoryCosineIndex,
    SearchProfile,
    SemanticSearchService,
    TimeoutEmbeddingProvider,
    VectorBudgetExceeded,
    VectorBudgetLimits,
    VectorBudgetManager,
)
from dotacni_majak_search.providers import (
    WorkersAIEmbeddingProvider,
    _KNOWN_DIMENSIONS,
)


class MappingProvider:
    name = "test-mapping"
    dimensions = 3

    def __init__(self):
        self.mapping = {
            "sport": [1.0, 0.0, 0.0],
            "digital": [0.0, 1.0, 0.0],
        }

    async def embed(self, texts):
        result = []
        for text in texts:
            lowered = text.casefold()
            if "tenis" in lowered or "sport" in lowered:
                result.append(self.mapping["sport"])
            elif "digital" in lowered or "software" in lowered:
                result.append(self.mapping["digital"])
            else:
                result.append([0.0, 0.0, 1.0])
        return result


class SemanticSearchTest(unittest.IsolatedAsyncioTestCase):
    async def test_search_profile_is_compact_and_explainable(self):
        profile = SearchProfile(
            grant_call_version_id="v1",
            title="Regionální sportovní infrastruktura",
            purpose="Modernizace sportovních zařízení",
            supported_activities=("technické zhodnocení", "venkovní sportoviště"),
            ontology_terms=("SPORT_INFRASTRUCTURE", "TENNIS"),
        )
        rendered = profile.render()
        self.assertIn("Regionální sportovní infrastruktura", rendered)
        self.assertIn("SPORT_INFRASTRUCTURE", rendered)
        self.assertNotIn("None", rendered)

    async def test_tennis_query_prefers_sport_profile(self):
        provider = MappingProvider()
        index = InMemoryCosineIndex()
        service = SemanticSearchService(
            provider=provider,
            index=index,
            indexed_vector_count=0,
        )
        profiles = [
            SearchProfile(
                grant_call_version_id="sport-v1",
                title="Sportovní infrastruktura",
                supported_activities=("sportoviště", "modernizace"),
            ),
            SearchProfile(
                grant_call_version_id="digital-v1",
                title="Digitalizace podniků",
                supported_activities=("software", "digitalizace"),
            ),
        ]
        indexed = await service.embed_profiles(profiles)
        self.assertTrue(indexed.available)

        result = await service.search(
            "rekonstrukce tenisových kurtů",
            top_k=2,
        )
        self.assertTrue(result.available)
        self.assertEqual(result.hits[0].grant_call_version_id, "sport-v1")

    async def test_missing_semantic_backend_degrades_cleanly(self):
        service = SemanticSearchService(provider=None, index=None)
        result = await service.search("tenis")
        self.assertFalse(result.available)
        self.assertIn("unavailable", result.reason)

    async def test_budget_exhaustion_degrades_semantic_not_whole_search(self):
        provider = MappingProvider()
        index = InMemoryCosineIndex()
        budget = VectorBudgetManager(
            VectorBudgetLimits(
                max_stored_dimensions=3,
                max_queried_dimensions=3,
            )
        )
        service = SemanticSearchService(
            provider=provider,
            index=index,
            budget=budget,
        )
        first = await service.embed_profiles([
            SearchProfile(
                grant_call_version_id="sport-v1",
                title="Sport",
            )
        ])
        self.assertTrue(first.available)

        second = await service.embed_profiles([
            SearchProfile(
                grant_call_version_id="sport-v2",
                title="Sport 2",
            )
        ])
        self.assertFalse(second.available)
        self.assertIn("VectorBudgetExceeded", second.reason)

    def test_budget_math_is_explicit(self):
        budget = VectorBudgetManager(
            VectorBudgetLimits(
                max_stored_dimensions=6,
                max_queried_dimensions=12,
            )
        )
        budget.reserve_store(vector_count=2, dimensions=3)
        self.assertEqual(budget.usage.stored_dimensions, 6)
        budget.reserve_query(indexed_vector_count=2, dimensions=3)
        self.assertEqual(budget.usage.queried_dimensions, 9)
        with self.assertRaises(VectorBudgetExceeded):
            budget.reserve_query(indexed_vector_count=1, dimensions=3)


class _SlowProvider:
    """A provider that sleeps forever — used to test timeout wrapping."""

    name = "slow"
    dimensions = 3

    async def embed(self, texts):
        await asyncio.sleep(10)
        return [[0.0, 0.0, 1.0]] * len(texts)


class _FailingProvider:
    name = "failing"
    dimensions = 3

    async def embed(self, texts):
        raise EmbeddingError("primary provider is down")


class _GoodProvider:
    name = "good"
    dimensions = 3

    def __init__(self):
        self.calls = 0

    async def embed(self, texts):
        self.calls += 1
        return [[1.0, 0.0, 0.0]] * len(texts)


class DeterministicEmbeddingProviderTest(unittest.IsolatedAsyncioTestCase):
    async def test_same_text_produces_same_vector(self):
        provider = DeterministicEmbeddingProvider(dimensions=384)
        first = await provider.embed(["grant application text"])
        second = await provider.embed(["grant application text"])
        self.assertEqual(first, second)

    async def test_different_text_produces_different_vector(self):
        provider = DeterministicEmbeddingProvider(dimensions=384)
        a = await provider.embed(["sport infrastructure"])
        b = await provider.embed(["digital software"])
        self.assertNotEqual(a, b)

    def test_name_and_dimensions(self):
        provider = DeterministicEmbeddingProvider(dimensions=1024)
        self.assertEqual(provider.name, "deterministic(1024d)")
        self.assertEqual(provider.dimensions, 1024)

    def test_invalid_dimensions_rejected(self):
        with self.assertRaises(ValueError):
            DeterministicEmbeddingProvider(dimensions=0)
        with self.assertRaises(ValueError):
            DeterministicEmbeddingProvider(dimensions=-1)

    async def test_empty_text_returns_zero_vector(self):
        provider = DeterministicEmbeddingProvider(dimensions=16)
        result = await provider.embed([""])
        self.assertEqual(len(result), 1)
        self.assertEqual(len(result[0]), 16)
        self.assertEqual(result[0], [0.0] * 16)

    async def test_empty_input_returns_empty_list(self):
        provider = DeterministicEmbeddingProvider(dimensions=16)
        self.assertEqual(await provider.embed([]), [])

    async def test_vector_is_l2_normalized(self):
        provider = DeterministicEmbeddingProvider(dimensions=128)
        vectors = await provider.embed(["some text here"])
        norm = sum(x * x for x in vectors[0]) ** 0.5
        self.assertAlmostEqual(norm, 1.0, places=6)

    async def test_batch_preserves_order(self):
        provider = DeterministicEmbeddingProvider(dimensions=16)
        result = await provider.embed(["first", "second", "third"])
        self.assertEqual(len(result), 3)
        # each is a valid-dimension vector
        for vec in result:
            self.assertEqual(len(vec), 16)


class TimeoutEmbeddingProviderTest(unittest.IsolatedAsyncioTestCase):
    async def test_passes_through_when_delegate_is_fast(self):
        inner = _GoodProvider()
        wrapped = TimeoutEmbeddingProvider(inner, timeout=5.0)
        result = await wrapped.embed(["text"])
        self.assertEqual(result, [[1.0, 0.0, 0.0]])
        self.assertEqual(inner.calls, 1)

    async def test_timeout_raises_embedding_timeout_error(self):
        inner = _SlowProvider()
        wrapped = TimeoutEmbeddingProvider(inner, timeout=0.05)
        with self.assertRaises(EmbeddingTimeoutError):
            await wrapped.embed(["text"])

    def test_invalid_timeout_rejected(self):
        inner = _GoodProvider()
        with self.assertRaises(ValueError):
            TimeoutEmbeddingProvider(inner, timeout=0)
        with self.assertRaises(ValueError):
            TimeoutEmbeddingProvider(inner, timeout=-1)

    def test_name_and_dimensions_delegate(self):
        inner = _GoodProvider()
        wrapped = TimeoutEmbeddingProvider(inner, timeout=1.0)
        self.assertIn("good", wrapped.name)
        self.assertIn("1.0s", wrapped.name)
        self.assertEqual(wrapped.dimensions, 3)


class FallbackEmbeddingProviderTest(unittest.IsolatedAsyncioTestCase):
    async def test_uses_primary_when_primary_succeeds(self):
        primary = _GoodProvider()
        fallback = _GoodProvider()
        combined = FallbackEmbeddingProvider(primary, fallback)
        result = await combined.embed(["text"])
        self.assertEqual(result, [[1.0, 0.0, 0.0]])
        self.assertEqual(primary.calls, 1)
        self.assertEqual(fallback.calls, 0)

    async def test_falls_back_when_primary_fails(self):
        primary = _FailingProvider()
        fallback = _GoodProvider()
        combined = FallbackEmbeddingProvider(primary, fallback)
        result = await combined.embed(["text"])
        self.assertEqual(result, [[1.0, 0.0, 0.0]])
        self.assertEqual(fallback.calls, 1)

    async def test_propagates_when_both_fail(self):
        primary = _FailingProvider()
        fallback = _FailingProvider()
        combined = FallbackEmbeddingProvider(primary, fallback)
        with self.assertRaises(EmbeddingError):
            await combined.embed(["text"])

    def test_dimension_mismatch_rejected(self):
        class _Dim3:
            name = "d3"
            dimensions = 3

            async def embed(self, texts):
                return [[0.0, 0.0, 0.0]] * len(texts)

        class _Dim4:
            name = "d4"
            dimensions = 4

            async def embed(self, texts):
                return [[0.0, 0.0, 0.0, 0.0]] * len(texts)

        with self.assertRaises(ValueError):
            FallbackEmbeddingProvider(_Dim3(), _Dim4())

    def test_name_includes_both_providers(self):
        combined = FallbackEmbeddingProvider(_GoodProvider(), _FailingProvider())
        self.assertIn("good", combined.name)
        self.assertIn("failing", combined.name)
        self.assertEqual(combined.dimensions, 3)


class _MockResponse:
    """Minimal context-manager mock mimicking urllib response."""

    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._body


class WorkersAIEmbeddingProviderTest(unittest.IsolatedAsyncioTestCase):
    def _make(self, **kwargs):
        kwargs.setdefault("account_id", "test-account")
        kwargs.setdefault("api_token", "test-token")
        return WorkersAIEmbeddingProvider(**kwargs)

    # -- construction ------------------------------------------------

    def test_requires_account_id(self):
        with self.assertRaises(ValueError):
            WorkersAIEmbeddingProvider(account_id="", api_token="t")

    def test_requires_api_token(self):
        with self.assertRaises(ValueError):
            WorkersAIEmbeddingProvider(account_id="a", api_token="")

    def test_rejects_nonpositive_timeout(self):
        with self.assertRaises(ValueError):
            WorkersAIEmbeddingProvider(
                account_id="a", api_token="t", timeout=0,
            )
        with self.assertRaises(ValueError):
            WorkersAIEmbeddingProvider(
                account_id="a", api_token="t", timeout=-1,
            )

    def test_default_model_dimensions_known(self):
        provider = self._make()
        self.assertEqual(provider.dimensions, _KNOWN_DIMENSIONS["@cf/baai/bge-m3"])

    def test_unknown_model_dimensions_raise_on_access(self):
        provider = self._make(model_name="@cf/unknown/model-x")
        with self.assertRaises(EmbeddingError):
            _ = provider.dimensions

    def test_name_property(self):
        provider = self._make()
        self.assertEqual(provider.name, "workers-ai(@cf/baai/bge-m3)")

    # -- embedding ---------------------------------------------------

    async def test_empty_input_returns_empty_list(self):
        provider = self._make()
        self.assertEqual(await provider.embed([]), [])

    @patch("urllib.request.urlopen")
    async def test_embed_success(self, mock_open):
        model = "@cf/baai/bge-m3"
        dims = _KNOWN_DIMENSIONS[model]
        payload = {
            "success": True,
            "result": {"data": [[0.1] * dims, [0.2] * dims]},
        }
        mock_open.return_value = _MockResponse(payload)
        provider = self._make()
        vectors = await provider.embed(["first", "second"])
        self.assertEqual(len(vectors), 2)
        for vec in vectors:
            self.assertEqual(len(vec), dims)

    @patch("urllib.request.urlopen")
    async def test_embed_http_error_raises_embedding_error(self, mock_open):
        mock_open.side_effect = urllib.error.HTTPError(
            url="https://api.cloudflare.com/test",
            code=401,
            msg="Unauthorized",
            hdrs=Message(),
            fp=None,
        )
        provider = self._make()
        with self.assertRaises(EmbeddingError) as ctx:
            await provider.embed(["text"])
        self.assertIn("401", str(ctx.exception))

    @patch("urllib.request.urlopen")
    async def test_embed_api_rejection_raises_embedding_error(self, mock_open):
        payload = {"success": False, "errors": [{"code": "invalid_token"}]}
        mock_open.return_value = _MockResponse(payload)
        provider = self._make()
        with self.assertRaises(EmbeddingError) as ctx:
            await provider.embed(["text"])
        self.assertIn("rejected", str(ctx.exception).lower())

    @patch("urllib.request.urlopen")
    async def test_embed_no_data_raises_embedding_error(self, mock_open):
        payload = {"success": True, "result": {"data": None}}
        mock_open.return_value = _MockResponse(payload)
        provider = self._make()
        with self.assertRaises(EmbeddingError) as ctx:
            await provider.embed(["text"])
        self.assertIn("no embedding data", str(ctx.exception))

    @patch("urllib.request.urlopen")
    async def test_embed_batch_size_mismatch_raises_embedding_error(self, mock_open):
        dims = _KNOWN_DIMENSIONS["@cf/baai/bge-m3"]
        payload = {
            "success": True,
            "result": {"data": [[0.1] * dims]},  # only 1 vector for 2 texts
        }
        mock_open.return_value = _MockResponse(payload)
        provider = self._make()
        with self.assertRaises(EmbeddingError) as ctx:
            await provider.embed(["text1", "text2"])
        self.assertIn("1 vectors", str(ctx.exception))

    @patch("urllib.request.urlopen")
    async def test_embed_dimension_mismatch_raises_embedding_error(self, mock_open):
        payload = {
            "success": True,
            "result": {"data": [[0.1, 0.2, 0.3]]},  # 3 dims for 1024-dim model
        }
        mock_open.return_value = _MockResponse(payload)
        provider = self._make()
        with self.assertRaises(EmbeddingError) as ctx:
            await provider.embed(["text"])
        self.assertIn("dimension mismatch", str(ctx.exception))

    @patch("urllib.request.urlopen")
    async def test_embed_malformed_vector_raises_embedding_error(self, mock_open):
        dims = _KNOWN_DIMENSIONS["@cf/baai/bge-m3"]
        payload = {
            "success": True,
            "result": {"data": ["not-a-list"]},
        }
        mock_open.return_value = _MockResponse(payload)
        provider = self._make()
        with self.assertRaises(EmbeddingError) as ctx:
            await provider.embed(["text"])
        self.assertIn("malformed", str(ctx.exception))

    @patch("urllib.request.urlopen")
    async def test_embed_invalid_json_raises_embedding_error(self, mock_open):
        mock_response = MagicMock()
        mock_response.__enter__ = lambda self: self
        mock_response.__exit__ = lambda self, *args: False
        mock_response.read.return_value = b"not json"
        mock_open.return_value = mock_response
        provider = self._make()
        with self.assertRaises(EmbeddingError) as ctx:
            await provider.embed(["text"])
        self.assertIn("invalid JSON", str(ctx.exception))

    @patch("urllib.request.urlopen")
    async def test_embed_non_dict_response_raises_embedding_error(self, mock_open):
        mock_open.return_value = _MockResponse(["not", "a", "dict"])
        provider = self._make()
        with self.assertRaises(EmbeddingError) as ctx:
            await provider.embed(["text"])
        self.assertIn("rejected", str(ctx.exception).lower())


class DeterministicProviderIntegrationTest(unittest.IsolatedAsyncioTestCase):
    """End-to-end: DeterministicEmbeddingProvider + SemanticSearchService."""

    async def test_deterministic_provider_routes_query_to_matching_profile(self):
        provider = DeterministicEmbeddingProvider(dimensions=384)
        index = InMemoryCosineIndex()
        service = SemanticSearchService(
            provider=provider,
            index=index,
        )
        profiles = [
            SearchProfile(grant_call_version_id="sport-v1", title="Sport"),
            SearchProfile(grant_call_version_id="digital-v1", title="Software"),
        ]
        indexed = await service.embed_profiles(profiles)
        self.assertTrue(indexed.available)

        result = await service.search("sport", top_k=2)
        self.assertTrue(result.available)
        self.assertEqual(len(result.hits), 2)
        self.assertEqual(result.hits[0].grant_call_version_id, "sport-v1")
        self.assertGreater(result.hits[0].score, result.hits[1].score)

    async def test_provider_failure_degrades_to_unavailable(self):
        index = InMemoryCosineIndex()
        service = SemanticSearchService(
            provider=_FailingProvider(),
            index=index,
        )
        profiles = [SearchProfile(grant_call_version_id="v1", title="Test")]
        result = await service.embed_profiles(profiles)
        self.assertFalse(result.available)
        self.assertIn("EmbeddingError", result.reason)

    async def test_timeout_provider_degrades_to_unavailable(self):
        index = InMemoryCosineIndex()
        service = SemanticSearchService(
            provider=TimeoutEmbeddingProvider(_SlowProvider(), timeout=0.05),
            index=index,
        )
        result = await service.embed_profiles(
            [SearchProfile(grant_call_version_id="v1", title="Test")]
        )
        self.assertFalse(result.available)
        self.assertIn("EmbeddingTimeoutError", result.reason)

    async def test_fallback_provider_succeeds_when_primary_fails(self):
        index = InMemoryCosineIndex()
        service = SemanticSearchService(
            provider=FallbackEmbeddingProvider(_FailingProvider(), _GoodProvider()),
            index=index,
        )
        result = await service.embed_profiles(
            [SearchProfile(grant_call_version_id="v1", title="Test")]
        )
        self.assertTrue(result.available)


if __name__ == "__main__":
    unittest.main()
